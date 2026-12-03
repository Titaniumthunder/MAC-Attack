"""The live sensor input for live.py: an analog accelerometer (the ADXL1005 on the EVAL-ADXL1005Z) through an ADC,
plus shaft speed and (optionally) housing temperature. Configured by a JSON file (sensor_example.json):

  python modelV3/live.py --model modelV3/export/<run>_int4/seed0 --sensor modelV3/sensor.json

Each measurement is one capture of at least 1.6 s. SensorSource.read() yields what live.py expects:
{"samples": acceleration in g, "fs": Hz, "rpm": shaft speed, "temp_c": deg C or NaN, "time": pandas.Timestamp,
 "clipped": fraction of samples near the sensor's range}.

Acquisition backends:
  folder     any DAQ program (oscilloscope, DAQ card, MCU over USB) writes one file per capture into a folder:
             .npy (1-D), .wav or .csv (one column, optional header). An optional sidecar <name>.json can give fs, rpm,
             temp_c, time (ISO 8601) and vdd for that capture. Write each file under another name and rename it
             when complete (or write the sidecar last): the source takes a capture once its file has stopped changing
             and, if "sidecar_required", once its sidecar exists. Files are taken in name order, each once.
  soundcard  a USB audio interface through the sounddevice package (24-bit, 96 or 192 kHz). Audio inputs are
             AC-coupled; the pipeline removes DC anyway. Its -3 dB low cutoff should be below 10 Hz.
  board      the ZedBoard or ZCU104 sensor build over its serial port (tinytpu/board_link): one 1.6 s window of the
             AD7988-1 at 96 kHz every interval_s, units "counts", and the shaft speed the board measured with its Hall
             sensor as the sidecar's rpm (sensor_board_example.json). board.port, or $BOARD_PORT; live.py's own board
             check uses the same link. Needs pyserial.

Sample rate: 42, 44.1, 48, 64, 96, 128 or 192 kHz (pipeline.RESAMPLE); 44.1 and 48 kHz only through a USB audio
interface, whose converter filters out the ADXL1005's resonance itself. The equipment list's ADC (EVAL-AD7988-1-PMDZ, 16-bit,
at most 100 kSPS) runs at 96 kHz: the default, and the rate chainsim/ checked. Not 42 kHz with only the eval board's
RC filter: the ADXL1005 resonates at about 42 kHz, and everything from 21 to 63 kHz would alias into the model's
bands. 128 kHz or more needs a faster ADC.

Units: "volts" (DC-coupled ADC in volts), "counts" (raw ADC codes, times volts_per_count), "fullscale" (sound card
floats in -1..1, times volts_per_count = the input's peak volts) or "g" (already converted, e.g. --save-raw files).
Volts -> g for the ADXL1005: g = (v - offset) / sensitivity, sensitivity = 20 mV/g at VDD = 5 V and ratiometric
(it scales with VDD). The pipeline compares every feature with this sensor's own healthy baseline, so a small
sensitivity error does not change the decisions; it only matters for the clipping check and the printed levels.

Speed (rpm, required: it is a network input and the baseline is corrected for it) and temperature: each "fixed"
(a value, e.g. the drive's set speed), "sidecar" (from the capture's sidecar, folder backend only), "serial" (the
last number in a line read from a serial port, pyserial), or for temperature "none" (the temperature rule is off).
"""
import json, re, sys, time
from pathlib import Path

import numpy as np
import pandas as pd

import pipeline as F

RANGE_G = 100.0                                     # ADXL1005 full-scale range
CLIP_G = 0.95 * RANGE_G                             # samples at or beyond this count as clipped
TRAIN_RPM = (748, 3001)                             # the development bearings' speed range (data/rows.npz)
TRAIN_GAP_S = (12, 23)                              # their median gap between measurements, per bearing

DEFAULTS = {
    "backend": "folder", "fs": 96000, "seconds": 1.6, "interval_s": 18.0,
    "units": "volts", "volts_per_count": 1.0, "vdd": 5.0, "sensitivity_mv_per_g_at_5v": 20.0, "ratiometric": True,
    "offset": "vdd/2",
    "folder": {"path": "captures", "poll_s": 0.5, "settle_s": 1.0, "sidecar_required": False, "stop_when_empty": False,
               "channel": 0},
    "soundcard": {"device": None, "channel": 0, "channels": 1},
    "board": {"port": None, "baud": None},
    "rpm": {"source": "fixed", "value": 1800.0},
    "temperature": {"source": "none"},
}


def load_config(path):
    """sensor.json merged over DEFAULTS (one level deep for the backend, rpm and temperature sections)."""
    cfg = json.loads(json.dumps(DEFAULTS))
    user = json.loads(Path(path).read_text()) if path else {}
    for k, v in user.items():
        if k.startswith("//"):
            continue
        cfg[k] = {**cfg[k], **v} if isinstance(cfg.get(k), dict) and isinstance(v, dict) else v
    if path and not Path(cfg["folder"]["path"]).is_absolute():
        cfg["folder"]["path"] = str(Path(path).resolve().parent / cfg["folder"]["path"])
    return cfg


def check_fs(fs):
    fs = int(round(fs))
    if fs not in F.RESAMPLE:
        raise ValueError(f"sample rate {fs} Hz: the pipeline takes {sorted(F.RESAMPLE)} Hz")
    return fs


def to_g(x, cfg, vdd=None):
    """Raw capture -> acceleration in g (see the module docstring)."""
    x = np.asarray(x, dtype=np.float64)
    units = cfg["units"]
    if units == "g":
        return x
    if units in ("counts", "fullscale"):
        x = x * cfg["volts_per_count"]
    elif units != "volts":
        raise ValueError(f"units {units!r}: use volts, counts, fullscale or g")
    vdd = float(vdd or cfg["vdd"])
    sens = cfg["sensitivity_mv_per_g_at_5v"] / 1000 * (vdd / 5.0 if cfg["ratiometric"] else 1.0)
    off = cfg["offset"]
    off = vdd / 2 if off == "vdd/2" else float(off) if off not in (None, "mean") else x.mean()
    return (x - off) / sens


def clipped_fraction(g):
    return float((np.abs(g) >= CLIP_G).mean())


# ---------------------------------------------------------------- speed and temperature

class Reading:
    """rpm or temperature: fixed, from the capture's sidecar, from a serial line, or none."""

    def __init__(self, spec, name):
        self.spec, self.name, self.port = spec, name, None
        src = spec.get("source", "none")
        if src not in ("fixed", "sidecar", "serial", "none"):
            raise ValueError(f"{name}: source {src!r}: use fixed, sidecar, serial or none")
        if src == "none" and name == "rpm":
            raise ValueError("rpm is required (a network input): use fixed, sidecar or serial")
        if src == "serial":
            import serial                           # pyserial, only needed for this source
            self.port = serial.Serial(spec["port"], spec.get("baud", 115200), timeout=spec.get("timeout_s", 2.0))

    def get(self, sidecar):
        src = self.spec.get("source", "none")
        if src == "none":
            return float("nan")
        if src == "fixed":
            return float(self.spec["value"])
        if src == "sidecar":
            key = self.spec.get("key", "rpm" if self.name == "rpm" else "temp_c")
            if key not in sidecar:
                raise ValueError(f"{self.name}: the capture's sidecar has no {key!r}")
            return float(sidecar[key])
        self.port.reset_input_buffer()               # serial: the next complete line, its last number
        for _ in range(5):
            line = self.port.readline().decode(errors="replace")
            nums = re.findall(r"[-+]?\d+(?:\.\d+)?", line)
            if nums:
                return float(nums[-1]) * float(self.spec.get("scale", 1.0))
        raise TimeoutError(f"{self.name}: no number from {self.spec['port']}")


# ---------------------------------------------------------------- acquisition backends

def read_capture(path, channel=0):
    """One capture file -> (samples, fs from the file or None)."""
    path = Path(path)
    if path.suffix == ".npy":
        x = np.load(path)
        return (x[:, channel] if x.ndim == 2 else x), None
    if path.suffix == ".wav":
        from scipy.io import wavfile
        fs, x = wavfile.read(path)
        if x.dtype.kind == "i":                     # integer WAV -> -1..1 full scale, like a sound card
            x = x / float(np.iinfo(x.dtype).max + 1)
        return (x[:, channel] if x.ndim == 2 else x), fs
    if path.suffix == ".csv":
        d = pd.read_csv(path, header=None)
        if not np.issubdtype(d.dtypes.iloc[channel], np.number):
            d = pd.read_csv(path)                   # it had a header
        return d.iloc[:, channel].to_numpy(np.float64), None
    raise ValueError(f"{path.name}: use .npy, .wav or .csv")


class FolderADC:
    """Captures written as files into a folder by any acquisition program (see the module docstring)."""
    SUFFIXES = (".npy", ".wav", ".csv")

    def __init__(self, spec):
        self.dir, self.spec, self.done = Path(spec["path"]), spec, set()
        if not self.dir.is_dir():
            raise FileNotFoundError(f"capture folder {self.dir} does not exist")

    def _ready(self):
        now, out = time.time(), []
        for p in sorted(self.dir.iterdir()):
            if p.suffix not in self.SUFFIXES or p.name in self.done:
                continue
            side = p.with_suffix(".json")
            if self.spec["sidecar_required"] and not side.exists():
                continue
            if now - p.stat().st_mtime < self.spec["settle_s"] or (side.exists() and now - side.stat().st_mtime < self.spec["settle_s"]):
                continue
            out.append(p)
        return out

    def captures(self):
        """Yields (samples, fs or None, sidecar dict, time)."""
        while True:
            ready = self._ready()
            if not ready:
                if self.spec["stop_when_empty"]:
                    return
                time.sleep(self.spec["poll_s"])
                continue
            for p in ready:
                self.done.add(p.name)
                side = p.with_suffix(".json")
                meta = json.loads(side.read_text()) if side.exists() else {}
                x, fs = read_capture(p, self.spec.get("channel", 0))
                t = pd.Timestamp(meta["time"]) if "time" in meta else pd.Timestamp(p.stat().st_mtime, unit="s")
                yield x, meta.get("fs", fs), meta, t


class SoundCardADC:
    """A USB audio interface (sounddevice). One blocking recording per measurement, every interval_s."""

    def __init__(self, spec, fs, seconds, interval_s):
        import sounddevice as sd                    # only needed for this backend
        self.sd, self.spec, self.fs, self.n, self.interval = sd, spec, fs, int(np.ceil(seconds * fs)), interval_s

    def captures(self):
        nxt = time.monotonic()
        while True:
            wait = nxt - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            nxt = time.monotonic() + self.interval
            t = pd.Timestamp.now()
            x = self.sd.rec(self.n, samplerate=self.fs, channels=self.spec["channels"], dtype="float32",
                            device=self.spec["device"], blocking=True)
            yield np.asarray(x)[:, self.spec["channel"]].astype(np.float64), self.fs, {}, t


class BoardADC:
    """The capture block on a board (tinytpu/board_link): one window per measurement over the serial link."""

    def __init__(self, spec, interval_s, log=print):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tinytpu" / "board_link" / "pc"))
        import board_link                            # pyserial is imported only when the link opens
        self.bl, self.interval, self.log = board_link, interval_s, log
        self.link = board_link.open_link(spec.get("port"), spec.get("baud"))

    def captures(self):
        nxt = time.monotonic()
        while True:
            wait = nxt - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            nxt = time.monotonic() + self.interval
            t = pd.Timestamp.now()
            try:
                w = self.link.window()
            except self.bl.BoardError as e:
                self.log(f"{t}: capture skipped, board: {e}")
                continue
            yield np.asarray(w["codes"], np.float64), w["fs"], {"rpm": w["rpm"]}, t


# ---------------------------------------------------------------- the source live.py reads

class SensorSource:
    """The real sensor (live.py --sensor). Checks every capture: sample rate, length, speed range, clipping, gap."""

    def __init__(self, cfg, log=print):
        self.cfg, self.log = cfg, log
        self.fs = check_fs(cfg["fs"])
        self.rpm = Reading(cfg["rpm"], "rpm")
        self.temp = Reading(cfg["temperature"], "temperature")
        if cfg["backend"] == "folder":
            self.adc = FolderADC(cfg["folder"])
        elif cfg["backend"] == "soundcard":
            self.adc = SoundCardADC(cfg["soundcard"], self.fs, cfg["seconds"], cfg["interval_s"])
        elif cfg["backend"] == "board":
            self.adc = BoardADC(cfg["board"], cfg["interval_s"], log)
        else:
            raise ValueError(f"backend {cfg['backend']!r}: use folder, soundcard or board")
        if self.fs == 42000:
            log("note: 42 kHz sampling needs a steep hardware anti-alias filter (ADXL1005 resonance ~42 kHz); "
                "with only the EVAL-ADXL1005Z's RC, use 96 kHz (chainsim/README.md)")

    def read(self):
        last = None
        for x, fs, meta, t in self.adc.captures():
            fs = check_fs(fs or self.fs)
            need = int(np.ceil(1.6 * fs))
            if len(x) < need:
                self.log(f"{t}: capture skipped, {len(x)} samples at {fs} Hz, need {need} (1.6 s)")
                continue
            g = to_g(x, self.cfg, meta.get("vdd"))
            rpm, temp = self.rpm.get(meta), self.temp.get(meta)
            if not rpm > 0:                          # the model takes ln(rpm): a board without Hall pulses sends 0
                self.log(f"{t}: capture skipped, speed {rpm:.0f} rpm (is the Hall sensor giving pulses?)")
                continue
            clip = clipped_fraction(g)
            notes = []
            if clip > 0:
                notes.append(f"{100 * clip:.3f} % of samples at the sensor's +-{RANGE_G:.0f} g range")
            if not TRAIN_RPM[0] <= rpm <= TRAIN_RPM[1]:
                notes.append(f"speed {rpm:.0f} rpm is outside the training range {TRAIN_RPM[0]}-{TRAIN_RPM[1]}")
            if last is not None:
                gap = (t - last).total_seconds()
                if not TRAIN_GAP_S[0] / 3 <= gap <= TRAIN_GAP_S[1] * 5:
                    notes.append(f"{gap:.0f} s since the last capture (training: one every {TRAIN_GAP_S[0]}-{TRAIN_GAP_S[1]} s; "
                                 "the history inputs and the status ladder's counts assume that pace)")
            last = t
            for n in notes:
                self.log(f"{t}: warning: {n}")
            yield {"samples": g, "fs": fs, "rpm": rpm, "temp_c": temp, "time": t, "clipped": clip}


def save_raw(folder, k, meas):
    """--save-raw: the capture in g as .npy plus its sidecar, replayable with the folder backend (units "g")."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"cap_{k:06d}"
    np.save(folder / f"{stem}.tmp.npy", np.asarray(meas["samples"], np.float32))
    (folder / f"{stem}.json").write_text(json.dumps({"fs": int(meas["fs"]), "rpm": float(meas["rpm"]),
                                                    "temp_c": None if np.isnan(meas["temp_c"]) else float(meas["temp_c"]),
                                                    "time": pd.Timestamp(meas["time"]).isoformat()}))
    (folder / f"{stem}.tmp.npy").replace(folder / f"{stem}.npy")
