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
import argparse, json, socket, sys, threading, webbrowser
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

DEFAULT_MODEL = c.V3 / "export/20261118-230616_A_int4_int4/seed0"
STATIC = {"/": ("index.html", "text/html; charset=utf-8"), "/training.json": ("training.json", "application/json")}


def available_sources():
    """What the page offers: the recorded bearings on disk, and the sensor configurations in modelV4/."""
    bearings = sorted(p.name for p in c.PADERBORN_RAW.glob("B*") if (p / "vibrationData").is_dir()
                      and any((p / "vibrationData").iterdir()) and p.name in c.PAD_DEV)
    sensors = sorted(str(p.relative_to(c.REPO)).replace("\\", "/") for p in c.HERE.glob("*.json")
                     if p.name not in ("frozen.json", "sensor_example.json") and "sensor" in p.name)
    return {"bearings": bearings, "sensor_configs": sensors, "example": "modelV4/sensor_example.json"}


class Controller:
    """Holds the running engine; the page starts, stops and replaces it."""

    def __init__(self, model):
        self.model, self.eng, self.run_id, self.lock = model, None, 0, threading.Lock()

    def start(self, kind, bearing=None, chain=False, speed=2.0, config=None):
        if kind == "replay":
            folder = c.PADERBORN_RAW / bearing
            if bearing not in available_sources()["bearings"]:
                raise ValueError(f"no recordings for {bearing!r} in {c.PADERBORN_RAW}")
            source, g_per_unit = (E.ChainReplay if chain else live.ReplaySource)(folder), 10.0   # files hold volts: 10 g/V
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
        eng = E.Engine(self.model, source, speed=speed, g_per_unit=g_per_unit)
        with self.lock:
            self.stop()
            self.eng, self.run_id = eng, self.run_id + 1
        threading.Thread(target=eng.run, daemon=True).start()
        print(f"started: {E.describe(source)}", flush=True)

    def stop(self):
        if self.eng is not None:
            self.eng.stop = True
            self.eng.paused = False

    def state(self, since, run):
        with self.lock:
            eng, rid = self.eng, self.run_id
        if eng is None:
            return {"idle": True, "run_id": rid, "sources": available_sources()}
        s = eng.state(since if run == rid else 0)
        s.update(idle=False, run_id=rid, stopped=eng.stop, sources=available_sources())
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
                    ctl.start(q.get("kind"), bearing=q.get("bearing"), chain=q.get("chain") == "1",
                              speed=float(q.get("speed", 2)), config=q.get("config"))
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
    ap.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    ap.add_argument("--speed", type=float, default=2.0, help="replay: measurements per second (real time is 1 per ~18 s)")
    ap.add_argument("--port", type=int, default=8050)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--open", action="store_true", help="open the page in the browser")
    a = ap.parse_args()
    url = f"http://127.0.0.1:{a.port}/"
    with socket.socket() as s:                      # already running (e.g. a second double-click): just show it
        if s.connect_ex(("127.0.0.1", a.port)) == 0:
            print(f"The dashboard is already running at {url}", flush=True)
            if a.open:
                webbrowser.open(url)
            return
    ctl = Controller(a.model)
    if a.replay:
        ctl.start("replay", bearing=a.replay, chain=a.chain, speed=a.speed)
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
