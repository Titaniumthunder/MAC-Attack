"""Finds the sensors connected to this computer, on Windows, macOS and Linux.

Vibration: the ADXL1005 eval board's analog output into a USB audio interface (any class-compliant one; no driver
needed on a Mac, and none on Windows for most). Every audio input is listed with the best sample rate it accepts
(96 kHz preferred; 44.1 / 48 kHz are fine through an audio interface, see pipeline.RESAMPLE). Virtual inputs
(Voicemeeter, Sonar, BlackHole, Stereo Mix ...) are marked and never picked by themselves; an input that appeared after
the dashboard started is picked first, because that is the one just plugged in.

Speed: a microcontroller counting the Hall sensor's pulses and printing the rpm, one number per line, over USB serial
(sensor.py's "serial" source). USB serial ports are listed; one is picked if there is exactly one.

Needs the sounddevice and pyserial packages; missing() says which are absent (the launchers install them).
"""
import re, sys, threading, time

import numpy as np

# One lock around every call into the audio library: rescanning restarts it, and a restart while another thread is
# recording or listing devices is a native crash (access violation), not a Python error.
AUDIO_LOCK = threading.Lock()

VIRTUAL = ("voicemeeter", "vb-audio", "sonar", "sound mapper", "primary sound capture", "stereo mix", "virtual",
           "cable output", "blackhole", "soundflower", "loopback", "teams audio", "zoomaudio", "nvidia broadcast",
           "what u hear", "wave out", "monitor of", "pulse", "default", "sysdefault")
HEADSET = ("headset", "arctis", "airpods", "webcam", "camera", "hands-free", "handsfree", "microphone array",
           "built-in", "macbook", "iphone")
RATES = (96000, 192000, 48000, 44100)            # in order of preference
HOST_PREF = ("Windows WASAPI", "Windows WDM-KS", "Core Audio", "ALSA", "Windows DirectSound", "MME")
_first_seen = None                                # audio input names when the dashboard started


def missing():
    out = []
    for mod, pkg in (("sounddevice", "sounddevice"), ("serial", "pyserial")):
        try:
            __import__(mod)
        except Exception:
            out.append(pkg)
    return out


def _key(name):
    """One key per physical input across host APIs (MME cuts names to 31 characters)."""
    return re.sub(r"\s+", " ", name.lower())[:31].strip()


def audio_inputs(rescan=True):
    """[{index, name, host, rate, channels, virtual, headset, new, score}], best first. rescan: ask the OS again (only
    while nothing is recording: it restarts the audio library)."""
    with AUDIO_LOCK:
        return _audio_inputs(rescan)


def _audio_inputs(rescan):
    global _first_seen
    import sounddevice as sd
    if rescan:
        sd._terminate()
        sd._initialize()
    hosts = [h["name"] for h in sd.query_hostapis()]
    best = {}
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] < 1:
            continue
        host = hosts[d["hostapi"]]
        rate = None
        for r in RATES:
            try:
                sd.check_input_settings(device=i, samplerate=r, channels=1)
                rate = r
                break
            except Exception:
                continue
        if rate is None:
            continue
        k = _key(d["name"])
        rank = (RATES.index(rate), HOST_PREF.index(host) if host in HOST_PREF else len(HOST_PREF))
        if k not in best or rank < best[k][0]:
            best[k] = (rank, {"index": i, "name": d["name"], "host": host, "rate": rate,
                              "channels": int(d["max_input_channels"])})
    if _first_seen is None:
        _first_seen = set(best)
    out = []
    for k, (_, dev) in best.items():
        low = dev["name"].lower()
        dev["virtual"] = any(v in low for v in VIRTUAL)
        dev["headset"] = any(h in low for h in HEADSET)
        dev["new"] = k not in _first_seen
        dev["score"] = (100 * dev["new"] - 100 * dev["virtual"] - 20 * dev["headset"] + 5 * (dev["channels"] >= 2)
                        + 3 * (dev["rate"] >= 96000))
        out.append(dev)
    return sorted(out, key=lambda d: -d["score"])


def pick_audio(devs):
    """The input to preselect, or None (then the page asks): one plugged in after the dashboard started, else a real
    input that is not a headset, webcam or built-in microphone. Never a virtual one."""
    for d in devs:
        if not d["virtual"] and (d["new"] or not d["headset"]):
            return d
    return None


def serial_ports():
    """[{device, description, usb}], USB ports first (Bluetooth and built-in COM ports last)."""
    from serial.tools import list_ports
    out = []
    for p in list_ports.comports():
        desc = p.description or p.device
        usb = p.vid is not None and "bluetooth" not in desc.lower()
        out.append({"device": p.device, "description": desc, "usb": usb})
    return sorted(out, key=lambda p: (not p["usb"], p["device"]))


def pick_serial(ports):
    usb = [p for p in ports if p["usb"]]
    return usb[0] if len(usb) == 1 else None


class LockedSoundCard:
    """sensor.SoundCardADC for the dashboard: every recording holds AUDIO_LOCK (so a rescan or a signal check can never
    restart the audio library under it, nor two recordings overlap), and the wait between captures ends as soon as
    should_stop() says so, so Stop takes effect within a capture instead of after the whole interval."""

    def __init__(self, base, should_stop):
        self.sd, self.spec, self.fs, self.n, self.interval = base.sd, base.spec, base.fs, base.n, base.interval
        self.should_stop = should_stop

    def captures(self):
        import pandas as pd
        nxt = time.monotonic()
        while not self.should_stop():
            while time.monotonic() < nxt:
                if self.should_stop():
                    return
                time.sleep(0.05)
            nxt = time.monotonic() + self.interval
            t = pd.Timestamp.now()
            with AUDIO_LOCK:
                x = self.sd.rec(self.n, samplerate=self.fs, channels=self.spec["channels"], dtype="float32",
                                device=self.spec["device"], blocking=True)
            yield np.asarray(x)[:, self.spec["channel"]].astype(np.float64), self.fs, {}, t


def check_audio(index, rate, seconds=0.5, fullscale_v=1.0, vdd=5.0):
    """Record briefly from one input: is anything there? Returns levels in input full scale and in g."""
    import sounddevice as sd
    with AUDIO_LOCK:
        x = sd.rec(int(seconds * rate), samplerate=rate, channels=1, dtype="float32", device=index, blocking=True)[:, 0]
    x = x.astype(float) - x.mean()
    sens = 0.020 * vdd / 5                          # V/g, ratiometric
    rms, peak = float(np.sqrt((x * x).mean())), float(np.abs(x).max())
    verdict = ("clipping: turn the input gain down" if peak >= 0.98 else
               "no signal: check the cable, the input selected and the gain" if rms < 1e-4 else "signal present")
    return {"rms_fullscale": rms, "peak_fullscale": peak, "rms_g": rms * fullscale_v / sens,
            "peak_g": peak * fullscale_v / sens, "verdict": verdict, "seconds": seconds, "rate": rate}


def check_serial(port, baud=115200, seconds=3.0):
    """Read lines for a few seconds: the last number seen is the rpm."""
    import serial
    nums, lines = [], []
    with serial.Serial(port, baud, timeout=0.5) as s:
        s.reset_input_buffer()
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            line = s.readline().decode(errors="replace").strip()
            if line:
                lines.append(line)
                nums += re.findall(r"[-+]?\d+(?:\.\d+)?", line)
    return {"rpm": float(nums[-1]) if nums else None, "lines": lines[-3:],
            "verdict": "reading" if nums else "no numbers received: check the port, the baud rate and the board's program"}


if __name__ == "__main__":
    print("missing packages:", missing() or "none")
    devs = audio_inputs()
    for d in devs:
        print(f"{d['score']:5d}  [{d['index']:3d}] {d['name']}  ({d['host']}, {d['rate']} Hz, {d['channels']} ch)"
              + ("  virtual" if d["virtual"] else "") + ("  headset/built-in" if d["headset"] else ""))
    print("would pick:", (pick_audio(devs) or {}).get("name"))
    print("serial:", serial_ports(), "-> would pick:", (pick_serial(serial_ports()) or {}).get("device"))
    sys.exit(0)
