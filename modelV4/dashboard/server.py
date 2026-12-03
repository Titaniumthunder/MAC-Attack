"""Machine Guardian live dashboard: modelV4 running on this PC, shown in a browser.

  python modelV4/dashboard/server.py --open                       start idle; pick the source and press Start on the page
  python modelV4/dashboard/server.py --replay B03                 start straight away with a recorded bearing
  python modelV4/dashboard/server.py --replay B03 --chain         the same through the simulated ADXL1005 + AD7988-1
  python modelV4/dashboard/server.py --sensor modelV4/sensor.json start straight away with the real sensor

Or double-click "Start Machine Guardian.bat" in this folder. The page is http://127.0.0.1:8050 . Only Python's
standard library serves it, and the page needs no internet. --open opens the browser; if the dashboard is already
running, --open just opens the page and exits. Other options: --model (default modelV3's INT4 export in modelV4/v3),
--speed (replay pace, measurements per second), --port, --host (0.0.0.0 lets another computer open it).
"""
import argparse, json, socket, sys, threading, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True

import config as c
import live
import engine as E
import devices as D

DEFAULT_MODEL = c.V3 / "export/20261118-230616_A_int4_int4/seed0"
STATIC = {"/": ("index.html", "text/html; charset=utf-8"), "/training.json": ("training.json", "application/json")}


_sources_cache = [0.0, None]
SAVED = False                                       # --saved-features: replay only the feature tables in git (no raw data)


def sensor_mod():
    import sensor
    return sensor


def available_sources():
    """What the page offers, in two groups that never mix:
      test      data the deployed model never trained on: Paderborn B01 and the 16 Ottawa development bearings
                (Ottawa trained neither version A nor any of its validation networks)
      training  the 7 Paderborn development bearings the deployed model was trained on; each can still be replayed
                as a fair test through the validation network that never saw it
    plus the sensor configuration files in modelV4/. Locked test bearings (Paderborn B06, B07, B13, B17; Ottawa 4, 7,
    15, 19) are never offered."""
    if time.monotonic() - _sources_cache[0] < 10 and _sources_cache[1]:
        return _sources_cache[1]
    if SAVED:
        return _saved_sources()
    on_disk = sorted(p.name for p in c.PADERBORN_RAW.glob("B*") if (p / "vibrationData").is_dir()
                     and any((p / "vibrationData").iterdir()) and p.name not in c.PAD_LOCKED)
    test = [{"id": b, "label": f"{b} (Paderborn run-to-failure bearing)", "kind": "replay",
             "note": f"{b} was never used to train any network. It has no documented failure point."}
            for b in on_disk if b not in c.PAD_DEV]
    import prep
    test += [{"id": f"U{n:02d}", "label": f"U{n:02d} (Ottawa, {c.OTT_TYPE[n]} fault)", "kind": "ottawa",
              "note": f"University of Ottawa bearing {n}, a different test rig, never used in training: its healthy, "
                      "developing and faulty recordings in a row, 26 windows after a 5-window baseline. Judge it by the "
                      "network's call under Status (healthy / faulty): with only 5 baseline windows the score's threshold "
                      "is tight, so Anomaly or Warning can show on healthy windows."}
             for n in c.OTT_DEV if all(prep.ottawa_file(n, st).exists() for st in (0, 1, 2))]
    training = [{"id": b, "label": f"{b} (Paderborn)", "kind": "replay",
                 "note": f"The deployed model was trained on {b}."} for b in on_disk if b in c.PAD_DEV]
    sensors = sorted(str(p.relative_to(c.REPO)).replace("\\", "/") for p in c.HERE.glob("*.json")
                     if p.name not in ("frozen.json", "sensor_example.json") and "sensor" in p.name)
    out = {"test": test, "training": training, "sensor_configs": sensors, "example": "modelV4/sensor_example.json"}
    _sources_cache[:] = [time.monotonic(), out]
    return out


def _saved_sources():
    """--saved-features: the recordings whose features are saved in git (modelV4/v3/data). No B01 (never processed)."""
    import pandas as pd
    data = c.V3 / "data"
    ott = set(pd.read_csv(data / "ottawa.csv", usecols=["bearing"]).bearing) if (data / "ottawa.csv").exists() else set()
    test = [{"id": f"U{n:02d}", "label": f"U{n:02d} (Ottawa, {c.OTT_TYPE[n]} fault)", "kind": "ottawa",
             "note": f"University of Ottawa bearing {n}, a different test rig, never used in training: its healthy, "
                     "developing and faulty recordings in a row, 26 windows after a 5-window baseline. Judge it by the "
                     "network's call under Status (healthy / faulty): with only 5 baseline windows the score's threshold "
                     "is tight, so Anomaly or Warning can show on healthy windows."}
            for n in c.OTT_DEV if n in ott]
    training = [{"id": b, "label": f"{b} (Paderborn)", "kind": "replay", "note": f"The deployed model was trained on {b}."}
                for b in c.PAD_DEV if (data / f"paderborn_{b}.csv").exists()]
    out = {"test": test, "training": training, "sensor_configs": [], "example": "modelV4/sensor_example.json",
           "saved": True}
    _sources_cache[:] = [time.monotonic(), out]
    return out


def live_config(device, rate, rpm_source, port=None, rpm=None, baud=115200, vdd=5.0, fullscale_v=1.0, interval_s=18.0):
    """A sensor.py configuration for the detected inputs: the ADXL1005 through an audio interface, speed from a USB
    serial port (a microcontroller counting the Hall pulses) or a fixed value."""
    import json as _json
    import sensor
    cfg = _json.loads(_json.dumps(sensor.DEFAULTS))
    cfg.update(backend="soundcard", fs=int(rate), units="fullscale", volts_per_count=float(fullscale_v), offset=0,
               vdd=float(vdd), interval_s=float(interval_s))
    cfg["soundcard"] = {"device": int(device), "channel": 0, "channels": 1}
    cfg["rpm"] = ({"source": "serial", "port": port, "baud": int(baud), "scale": 1.0} if rpm_source == "serial"
                  else {"source": "fixed", "value": float(rpm)})
    cfg["temperature"] = {"source": "none"}
    return cfg


class Controller:
    """Holds the running engine; the page starts, stops and replaces it."""

    def __init__(self, model):
        self.model, self.eng, self.run_id, self.lock = model, None, 0, threading.Lock()

    def start(self, kind, bearing=None, chain=False, speed=2.0, config=None, model="unseen", live_cfg=None):
        """model: "unseen" (a dataset bearing is scored by the network that never saw it; the default) or "deployed"
        (the exported model, trained on all 7 development bearings: what runs on our motor)."""
        net = self.model
        if kind in ("replay", "ottawa") and not bearing:
            raise ValueError("No recording chosen. If the list is empty, the recordings are not on this computer: copy "
                             "the modelV4/rawdata folder (22 GB, not in git) from a computer that has it, then reload "
                             "the page, or use 'Start Machine Guardian (no raw data)', which needs none.")
        if SAVED and kind in ("replay", "ottawa"):  # no raw data: the saved features of the same recordings
            if chain:
                raise ValueError("The simulated sensor chain needs the raw recordings; this dashboard runs from saved features.")
            if kind == "replay":
                if bearing not in c.PAD_DEV:
                    raise ValueError(f"no saved features for {bearing!r}")
                source, g_per_unit = E.SavedPaderborn(bearing), 1.0                   # tables are in g
                if model == "unseen":
                    net = E.unseen_model(bearing)
            else:
                source, g_per_unit = E.SavedOttawa(int(str(bearing).lstrip("Uu"))), 1 / 9.80665   # m/s^2
            kind = "saved"
        elif kind == "replay":
            folder = c.PADERBORN_RAW / bearing
            src = available_sources()
            if bearing not in [b["id"] for b in src["test"] + src["training"] if b["kind"] == "replay"]:
                raise ValueError(f"no recordings for {bearing!r} in {c.PADERBORN_RAW}")
            source, g_per_unit = (E.ChainReplay if chain else live.ReplaySource)(folder), 10.0   # files hold volts: 10 g/V
            if model == "unseen" and bearing in c.PAD_DEV:
                net = E.unseen_model(bearing)
        elif kind == "ottawa":
            n = int(str(bearing).lstrip("Uu"))
            if n not in c.OTT_DEV:
                raise ValueError(f"Ottawa bearing {bearing!r} is not available")
            source, g_per_unit = E.OttawaReplay(n), 1 / 9.80665           # the recordings are in m/s^2
        elif kind == "live":
            import sensor
            source = sensor.SensorSource(live_config(**live_cfg))
            speed, g_per_unit = None, 1.0
        elif kind == "sensor":
            import sensor
            path = c.REPO / (config or "")
            if not config or not path.is_file():
                raise ValueError((f"sensor configuration not found: {config}. " if config else "No sensor configuration yet. ")
                                 + "Copy modelV4/sensor_example.json to modelV4/sensor.json and set it up for the "
                                 "sensors on this computer (see modelV4/dashboard/README.md), then press Start again.")
            source, speed, g_per_unit = sensor.SensorSource(sensor.load_config(path)), None, 1.0
        else:
            raise ValueError(f"unknown source {kind!r}")
        if net is self.model:                       # the export: say what it was trained on
            name, hist, floor, fn = live.load_model(self.model)
            seen = (f"{bearing} was never used in training" if kind in ("replay", "ottawa", "saved") and bearing not in c.PAD_DEV
                    else f"trained on {bearing}" if kind in ("replay", "saved") else "the model that runs on our motor")
            net = (f"deployed model ({name}; trained on all 7 development bearings; {seen})", hist, floor, fn)
        eng = E.Engine(net, source, speed=speed, g_per_unit=g_per_unit)
        if isinstance(getattr(source, "adc", None), sensor_mod().SoundCardADC):   # live audio: locked, stoppable capture
            source.adc = D.LockedSoundCard(source.adc, lambda: eng.stop)
        with self.lock:
            old = self.eng
            self.stop()
        t = getattr(old, "thread", None)            # let the old run's recording finish before the new one records
        if t is not None and t.is_alive():
            t.join(timeout=10)
        with self.lock:
            self.eng, self.run_id = eng, self.run_id + 1
        eng.thread = threading.Thread(target=eng.run, daemon=True)
        eng.thread.start()
        print(f"started: {E.describe(source)}", flush=True)

    def recording(self):
        """True while a live-sensor run's thread is alive, including the second or two after Stop while its last capture
        finishes: no rescan or signal check then (a rescan restarts the audio library under the recording)."""
        e = self.eng
        t = getattr(e, "thread", None)
        return e is not None and t is not None and t.is_alive() and E.describe(e.source) == "Live sensors on the motor"

    def stop(self):
        if self.eng is not None:
            self.eng.stop = True
            self.eng.paused = False

    def state(self, since, run):
        with self.lock:
            eng, rid = self.eng, self.run_id
        if eng is None:
            return {"idle": True, "run_id": rid, "sources": available_sources(), "saved": SAVED}
        s = eng.state(since if run == rid else 0)
        s.update(idle=False, run_id=rid, stopped=eng.stop, sources=available_sources(), saved=SAVED)
        return s


def make_handler(ctl):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):                  # quiet: one line per request would flood the console
            pass

        def _send(self, body, ctype, code=200):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(json.dumps(obj).encode(), "application/json", code)

        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path == "/api/state":
                return self._json(ctl.state(int(q.get("since", ["0"])[0]), int(q.get("run", ["-1"])[0])))
            if u.path == "/api/devices":
                miss = D.missing()
                if miss:
                    return self._json({"missing": miss})
                try:
                    busy = ctl.recording()
                    audio = D.audio_inputs(rescan=not busy and q.get("rescan", ["1"])[0] == "1")
                    ports = D.serial_ports()
                    return self._json({"missing": [], "busy": busy, "audio": audio, "audio_pick": D.pick_audio(audio),
                                       "serial": ports, "serial_pick": D.pick_serial(ports)})
                except Exception as e:
                    return self._json({"missing": [], "error": f"{type(e).__name__}: {e}", "audio": [], "serial": []})
            if u.path in STATIC:
                name, ctype = STATIC[u.path]
                return self._send((HERE / name).read_bytes(), ctype)
            self._send(b"not found", "text/plain", 404)

        def do_POST(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            eng = ctl.eng
            try:
                if u.path == "/api/start":
                    live_cfg = None
                    if q.get("kind") == "live":
                        live_cfg = {k: q[k] for k in ("device", "rate", "rpm_source", "port", "rpm", "vdd", "fullscale_v",
                                                  "interval_s", "baud") if q.get(k) not in (None, "")}
                    ctl.start(q.get("kind"), bearing=q.get("bearing"), chain=q.get("chain") == "1",
                              speed=float(q.get("speed", 2)), config=q.get("config"), model=q.get("model", "unseen"),
                              live_cfg=live_cfg)
                elif u.path == "/api/check_audio":
                    if ctl.recording():
                        raise ValueError("a live run is using the input: stop it first")
                    return self._json(D.check_audio(int(q["device"]), int(q["rate"]), fullscale_v=float(q.get("fullscale_v", 1)),
                                                    vdd=float(q.get("vdd", 5))))
                elif u.path == "/api/check_rpm":
                    return self._json(D.check_serial(q["port"], int(q.get("baud", 115200))))
                elif u.path == "/api/stop":
                    ctl.stop()
                elif u.path == "/api/pause" and eng:
                    eng.paused = q.get("on", "1") == "1"
                elif u.path == "/api/speed" and eng and eng.speed:
                    eng.speed = max(0.1, min(50.0, float(q.get("v", 2))))
                else:
                    return self._send(b"not found", "text/plain", 404)
            except Exception as e:                  # shown on the page
                return self._json({"error": f"{type(e).__name__}: {e}"}, 400)
            self._json({"ok": True})
    return H


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--replay", help="start with a recorded bearing: B02 .. B12")
    src.add_argument("--sensor", type=Path, help="start with the real sensor: a configuration JSON (sensor.py)")
    ap.add_argument("--chain", action="store_true", help="replay through the simulated ADXL1005 + AD7988-1 chain")
    ap.add_argument("--deployed", action="store_true", help="replay with the deployed model (trained on all 7 development "
                    "bearings) instead of the network that never saw the bearing")
    ap.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    ap.add_argument("--speed", type=float, default=2.0, help="replay: measurements per second (real time is 1 per ~18 s)")
    ap.add_argument("--port", type=int, default=8050)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--open", action="store_true", help="open the page in the browser")
    ap.add_argument("--saved-features", action="store_true", help="replay recordings from the feature tables saved in git "
                    "(modelV4/v3/data): no raw data needed; no waveform, spectrum, sensor chain or B01")
    a = ap.parse_args()
    global SAVED
    SAVED = a.saved_features
    url = f"http://127.0.0.1:{a.port}/"
    with socket.socket() as s:                      # already running (e.g. a second double-click): just show it
        if s.connect_ex(("127.0.0.1", a.port)) == 0:
            print(f"The dashboard is already running at {url}", flush=True)
            if a.open:
                webbrowser.open(url)
            return
    ctl = Controller(a.model)
    if a.replay:
        ctl.start("replay", bearing=a.replay, chain=a.chain, speed=a.speed, model="deployed" if a.deployed else "unseen")
    elif a.sensor:
        ctl.start("sensor", config=str(a.sensor.resolve().relative_to(c.REPO)))
    srv = ThreadingHTTPServer((a.host, a.port), make_handler(ctl))
    print(f"Machine Guardian dashboard: {url}  (model {Path(a.model).name}; close this window to stop it)", flush=True)
    if a.open:
        threading.Timer(0.5, webbrowser.open, [url]).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        ctl.stop()


if __name__ == "__main__":
    main()
