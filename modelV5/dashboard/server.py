"""modelV5's live screen, in the browser.

  python modelV5/dashboard/server.py --open          then choose the sensors or a recording on the page
  python modelV5/dashboard/server.py --replay B05    starts with a recording
  python modelV5/dashboard/server.py --saved         for a computer without the recordings: the saved measurements in modelV5/data

Or double-click "Start Machine Guardian V5" here (.bat: Windows, .command: Mac), or the same with "(no data needed)". The page is
http://127.0.0.1:8052, with --saved 8053 (modelV4's dashboards have 8050 and 8051). It needs no internet. --host 0.0.0.0 lets other computers on the same network open it too.
"""
import argparse, copy, csv, io, json, re, socket, sys, threading, time, traceback, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import numpy as np
import pandas as pd
import scipy.io as sio

import config as c
import int4 as I
import live
import pipeline as F
import prep
import anomaly_baseline as ab                       # modelV4/base
import paderborn as pb                              # modelV4/base

devices = live.v4_module("dashboard/devices.py")    # finds the audio inputs and serial ports
RUN = c.RUNS / live.MODEL.parent.name               # the training run of the network it runs


def number(v, digits=5):
    """For the page: JSON has no NaN."""
    return float(f"{v:.{digits}g}") if v is not None and np.isfinite(v) else None


# ---------- recordings ----------

def recordings(saved):
    """The recorded bearings: those the network never trained on, and those it did. saved: from the measurements in modelV5/data
    (in git), else only those whose recording is on this computer."""
    saved = [b for b in sorted(p.stem[-3:] for p in c.DATA.glob("paderborn_B*.csv")) if saved or vibration(b)]
    return {"new": [b for b in saved if b not in c.PAD_DEV], "training": [b for b in saved if b in c.PAD_DEV]}


def network_without(bearing):
    """The network that never saw this training bearing: the tests used it."""
    return live.network(I.integer_model(I.load(RUN / "models" / f"{bearing}_seed0.pt")))


def vibration(bearing):
    """Measurement number -> its 1.6 s of vibration (g, at 42 kHz). None if the recording itself is not on this PC."""
    packed, folder = c.PACKED_RAW / bearing, c.PADERBORN_RAW / bearing
    if (packed / "vibration.npy").exists():
        meta, readings = json.loads((packed / "meta.json").read_text()), np.load(packed / "vibration.npy", mmap_mode="r")
        ch = meta["channels"].index("accHorizRear_A")
        read = lambda k: (meta["offset_volts"][ch] + meta["step_volts"][ch] * readings[k - 1][ch].astype(float), meta["sampling_rate_hz"])
    elif (folder / "vibrationData").is_dir():
        files = prep.mat_files(folder, bearing)

        def read(k):
            m = sio.loadmat(files[k - 1], variable_names=["measTime", "accHorizRear_A"])
            return m["accHorizRear_A"].ravel().astype(float), min(F.RESAMPLE, key=lambda n: abs(n - 1 / np.diff(m["measTime"].ravel()).mean()))
    else:
        return None

    def window(k):
        volts, fs = read(k)
        return F.to_42k(volts * pb.P["g_per_v"], fs)
    return window


def replay(bearing, saved):
    """Each measurement's features, speed, time, and a function that gives its vibration (None if saved). The features are worked out
    from the recorded vibration, as with a sensor, or are the saved ones: the same numbers."""
    window = None if saved else vibration(bearing)
    for r in ab.prepare(prep.paderborn_table(bearing)).itertuples():
        if saved:
            yield {f: getattr(r, f) for f in live.FEATURES}, float(r.speed_rpm), r.timestamp, None
        else:
            x = window(r.measurement_id)
            yield live.window_features(x), float(r.speed_rpm), r.timestamp, lambda x=x: x


# ---------- sensors ----------

def audio_input(q):
    """modelV4/sensor.py's configuration for the ADXL1005 on an audio input, with the speed from a serial port or given."""
    return copy.deepcopy(live.sensor.DEFAULTS) | {
        "backend": "soundcard", "fs": int(q["rate"]), "units": "fullscale", "volts_per_count": float(q["fullscale"]), "offset": 0, "vdd": float(q["vdd"]),
        "interval_s": float(q["every"]), "soundcard": {"device": int(q["device"]), "channel": 0, "channels": 1},
        "rpm": {"source": "serial", "port": q["port"], "baud": 115200, "scale": 1.0} if q.get("port") else {"source": "fixed", "value": float(q["rpm"])}}


def sensor_files():
    return sorted(p.name for p in c.V4.glob("sensor*.json") if "example" not in p.name)


# ---------- pictures of a window ----------

def wave(x, n=500):
    """The lowest and highest value in each of n stretches."""
    w = x[:len(x) // n * n].reshape(n, -1)
    return [[number(v, 4) for v in m] for m in (w.min(1), w.max(1))]


def spectrum(x, n=150):
    """g in each of n bands from 10 Hz to 15 kHz: [their middles, the g]."""
    f, edges = np.fft.rfftfreq(len(x), 1 / c.FS), np.geomspace(10, 15000, n + 1)
    power = 2 * np.abs(np.fft.rfft(x - x.mean())) ** 2 / len(x) ** 2
    band = np.searchsorted(edges, f, "right") - 1
    ok = (band >= 0) & (band < n)
    g = np.sqrt(np.bincount(band[ok], power[ok], n))
    return [[number(v, 4) for v, k in zip(m, g) if k > 0] for m in (np.sqrt(edges[:-1] * edges[1:]), g)]


# ---------- the picture of the network ----------

def pushes(m):
    """For each connection, how far one step of what comes in moves the neuron it goes to: in that neuron's own 4-bit steps, and for
    the last layer in its output's units. [layer][to][from]."""
    return [L["W"] * L["s_w"][:, None] * m["s_a"][l] / (m["s_a"][l + 1] if l + 1 < len(m["layers"]) else 1.0) for l, L in enumerate(m["layers"])]


# ---------- one run ----------

class Run:
    """One machine's measurements, what the network makes of them, and what the page shows of that.
    source: yields (features, rpm, time, a function that gives the vibration or None)."""

    def __init__(self, title, source, network, speed=None, diary=None):
        self.title, self.source, self.speed, self.diary = title, source, speed, diary
        self.machine, self.board, self.close = live.Machine(network), None, []
        self.weights = pushes(network.model)
        self.lock, self.stop, self.paused, self.error, self.drawn = threading.Lock(), threading.Event(), False, None, -1.0
        self.rows, self.events, self.latest, self.set_up, self.level = [], [], {}, {"n": 0, "restarts": 0}, None
        self.thread = threading.Thread(target=self.go, daemon=True)

    def go(self):
        try:
            self.remember()
            for features, rpm, t, window in self.source:
                start = time.monotonic()
                while self.paused and not self.stop.wait(0.1):
                    pass
                if self.stop.is_set():
                    break
                if self.diary:
                    self.diary.add(features, rpm, t)
                res = self.machine.add(features, rpm, t)
                if self.board:
                    self.board.add(features, rpm, res)
                self.show(features, rpm, t, res, window)
                if self.speed:
                    self.stop.wait(max(0.0, 1 / self.speed - (time.monotonic() - start)))
        except Exception as e:                      # for the page: nobody sees a thread's error
            traceback.print_exc()
            self.error = f"{e or type(e).__name__}"
        finally:
            self.end()

    def end(self):
        for close in self.close:
            close()

    def remember(self):
        """What the diary knows of this machine."""
        past = list(self.diary) if self.diary else []
        if not past:
            return
        self.machine.remember(past)
        if self.board:
            self.board.past = [(features, rpm) for features, rpm, _ in past]
        table, results = self.machine.table if self.machine.table is not None else pd.DataFrame(self.machine.raw), self.machine.results()
        for r, res in zip(table.itertuples(), [{}] * (len(table) - len(results)) + results):
            self.rows.append(self.row(r.time, r.speed_rpm, r.accA_rms, res.get("level"), res.get("health"), [v for k, v in res.items() if k.endswith("_x")]))
        self.level = self.rows[-1]["level"]
        self.event(past[-1][2], "Going on", f"{len(past)} measurements of this machine are remembered")

    @staticmethod
    def row(t, rpm, rms, level, health, times):
        return {"time": str(t)[:19], "level": level, "health": number(health), "loud": number(max(times)) if times else None, "rms": number(rms), "rpm": number(rpm)}

    def show(self, features, rpm, t, res, window):
        learning, times = "set_up" in res or res["set_up_done"], res.get("times")
        row = self.row(t, rpm, features["accA_rms"], *(None, None, []) if learning else (res["level"], res["health"], times and list(times[1].values())))
        latest = {k: self.latest[k] for k in ("wave", "spectrum") if k in self.latest}
        if window and time.monotonic() - self.drawn > 0.5:
            x = np.nan_to_num(window()[:c.WIN])
            latest, self.drawn = {"wave": wave(x), "spectrum": spectrum(x)}, time.monotonic()
        if not learning:
            latest["why"] = res["why"]
            if times:
                share = np.exp(res["out"][:3] - res["out"][:3].max())
                latest["flow"] = self.flow()
                latest |= {"times": [[number(v, 4) for v in times[s].values()] for s in c.SPANS], "answer": [number(100 * v, 3) for v in share / share.sum()]}
        with self.lock:
            self.rows.append(row)
            self.latest = latest
        if "set_up" in res:
            if res["restarts"] > self.set_up["restarts"]:
                self.event(t, "Set-up started over", "the machine's sound changed")
            self.set_up = {"n": res["set_up"], "restarts": res["restarts"]}
        elif learning:
            self.event(t, "Set-up done", "from here on the network decides")
        elif res["level"] != self.level:
            self.event(t, live.level_name(res["level"]), res["why"] or f"{row['loud']:.2f} times as loud as healthy", res["level"])
        self.level = row["level"]

    def flow(self):
        """The newest measurement inside the network: what each layer passes on (INT4), and the 4 outputs."""
        operands, _, z = I.forward_int(self.machine.inputs[None], self.machine.network.model)
        return [a[0].tolist() for a in operands] + [[number(v) for v in z[0]]]

    def event(self, t, title, text, level=None):
        with self.lock:
            self.events.append({"time": str(t)[:19], "title": title, "text": text, "level": level})

    def board_says(self, text):
        self.event(pd.Timestamp.now(), "Board", text.strip())

    def state(self, since):
        b = self.board
        with self.lock:
            return {"title": self.title, "running": self.thread.is_alive() and not self.stop.is_set(), "paused": self.paused, "error": self.error,
                    "speed": self.speed, "need": c.REF_N, "set_up": self.set_up, "rows": self.rows[since:], "latest": self.latest, "events": self.events[-50:],
                    "weights": [[[number(v, 6) for v in row] for row in w] for w in self.weights],
                    "board": b and {"tpu": b.link.tpu, "asked": b.asked, "same": b.same, "us": number(np.median(b.times), 3) if b.times else None}}


def make_run(q, saved):
    """A run as chosen on the page. q: the choices, all text. saved: as recordings()."""
    board, (_, network) = q.get("board"), live.load_model()
    if q["kind"] == "recording":
        b, known = q["bearing"], recordings(saved)
        if b not in known["new"] + known["training"]:
            raise ValueError(f"there is no recording {b}" + " on this computer. \"Start Machine Guardian V5 (no data needed)\" needs none" * (not saved))
        if b in known["training"] and not board:
            network = network_without(b)
        about = ("never trained on" if b in known["new"] else "the board's network was trained on it: not a fair test" if board else "by a network that never saw it")
        run = Run(f"Recording {b} ({about})", replay(b, saved), network, speed=float(q.get("speed", 5)))
    else:
        name = q.get("machine", "").strip()
        if not re.fullmatch(r"[\w -]{0,40}", name, re.ASCII):
            raise ValueError("machine name: only letters, digits, spaces, - and _")
        if q["kind"] == "file" and q["file"] not in sensor_files():
            raise ValueError(f"there is no modelV4/{q['file']}")
        source = live.open_sensor(audio_input(q) if q["kind"] == "audio" else live.sensor.load_config(c.V4 / q["file"]))
        run = Run("Live sensors" + f": {name}" * bool(name), ((live.window_features(x), rpm, t, lambda x=x: x) for x, rpm, t in live.windows(source)), network,
                  diary=live.Diary(name) if name else None)
        if q["kind"] == "audio":
            source.adc = devices.LockedSoundCard(source.adc, run.stop.is_set)
        if source.rpm.reading.port is not None:
            run.close.append(source.rpm.reading.port.close)
    if board:
        try:
            run.board = live.Board(board, say=run.board_says)
        except Exception:
            run.end()
            raise
        run.close.append(run.board.close)
    return run


class Dashboard:
    """One run at a time."""

    def __init__(self, saved):
        self.saved, self.run, self.number, self.starting = saved, None, 0, threading.Lock()

    def start(self, q):
        with self.starting:
            self.stop()
            if self.busy():                         # its last capture: the next run may need the same port or input
                self.run.thread.join(20)
            run = make_run(q, self.saved)
            self.run, self.number = run, self.number + 1
            run.thread.start()

    def stop(self):
        if self.run:
            self.run.stop.set()

    def busy(self):
        return self.run is not None and self.run.thread.is_alive()

    def state(self, number, since):
        n, run = self.number, self.run
        return {"run": n, **(run.state(since if number == n else 0) if run else {})}

    def table(self):
        text = io.StringIO()
        w = csv.DictWriter(text, ["time", "status", "health", "loud", "rms", "rpm"], extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        for r in list(self.run.rows) if self.run else []:
            w.writerow({**r, "status": "set-up" if r["level"] is None else live.level_name(r["level"])})
        return text.getvalue()


# ---------- how good it is: from the files the tests wrote ----------

def results():
    """The tests' results as a table: {"columns", "rows"}."""
    e = json.loads((RUN / "evaluation.json").read_text())
    tests = [("7 training bearings", None, e["healthy_hours"], e["systems"]["modelV5"]["cases"]["normal"])]
    for b in ("B10", "B16", "B05"):
        t = json.loads((RUN / f"fair_test_{b}" / "fresh_test.json").read_text())[b]
        tests.append((f"Fair test {b}", t["passed"] if "passed" in t else t["passed_when_run"], t["healthy_hours"], t["systems"]["modelV5"]["normal"]))
    percent = lambda v: "–" if v is None or v != v else f"{100 * v:.2f} %"
    rows = [["Passed", *("–" if p is None else "yes" if p else "no" for _, p, _, _ in tests)],
            ["Failures caught", *(r["failures_caught"] for *_, r in tests)],
            ["Healthy hours", *(f"{h:.1f}" for _, _, h, _ in tests)],
            ["False Warnings in them", *(f"{r['false_warnings']:.1f}".replace(".0", "") for *_, r in tests)],
            ["Status changes in them", *(f"{r['status_changes']:.0f}" for *_, r in tests)]]
    for alarm in ("warning", "failing"):
        for k, name in (("accuracy", "accuracy"), ("precision", "precision"), ("recall", "recall"), ("f1", "F1")):
            rows.append([f"{alarm.capitalize()}: {name}", *(percent(r[alarm][k]) for *_, r in tests)])
    return {"columns": [t[0] for t in tests], "rows": rows}


# ---------- the server ----------

def make_handler(dash):
    def choices(q):
        return {"saved": dash.saved, "recordings": recordings(dash.saved), "files": sensor_files(), "machines": sorted(p.stem for p in live.MACHINES.glob("*.csv"))}

    def found(q):
        missing = devices.missing()
        if missing:
            return {"missing": missing, "audio": [], "ports": []}
        ports, audio = devices.serial_ports(), []
        if q.get("audio"):
            audio = devices.audio_inputs(rescan=not dash.busy())
        return {"missing": [], "audio": audio, "audio_pick": devices.pick_audio(audio), "ports": ports, "port_pick": devices.pick_serial(ports)}

    def listen(q):
        if dash.busy():
            raise ValueError("stop the run first")
        return devices.check_audio(int(q["device"]), int(q["rate"]), fullscale_v=float(q["fullscale"]), vdd=float(q["vdd"]))

    def pause(q):
        dash.run.paused = q["on"] == "1"

    def speed(q):
        if dash.run.speed:
            dash.run.speed = min(max(float(q["v"]), 0.1), 100.0)

    get = {"/api/state": lambda q: dash.state(int(q.get("run", -1)), int(q.get("since", 0))), "/api/choices": choices, "/api/results": lambda q: results()}
    post = {"/api/start": dash.start, "/api/stop": lambda q: dash.stop(), "/api/pause": pause, "/api/speed": speed, "/api/devices": found, "/api/listen": listen,
            "/api/listen_speed": lambda q: devices.check_serial(q["port"])}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def reply(self, body, kind="application/json", code=200):
            body = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body, allow_nan=False)).encode()
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def call(self, table):
            u = urlsplit(self.path)
            if u.path not in table:
                return self.reply({"error": "not found"}, code=404)
            try:
                self.reply(table[u.path](dict(parse_qsl(u.query))) or {})
            except Exception as e:                  # for the page
                self.reply({"error": f"{type(e).__name__}: {e}" if isinstance(e, (KeyError, AttributeError)) else str(e) or type(e).__name__}, code=400)

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/":
                return self.reply((HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
            if path == "/measurements.csv":
                return self.reply(dash.table(), "text/csv")
            self.call(get)

        def do_POST(self):
            if self.headers.get("X-Machine-Guardian") != "1":       # only this page sends it: another web site cannot
                return self.reply({"error": "refused"}, code=403)
            self.call(post)

    return Handler


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--replay", metavar="BEARING", help="start with a recording: B05, B16, ...")
    ap.add_argument("--speed", default="5", help="with --replay: measurements a second")
    ap.add_argument("--board", metavar="PORT", default="", help="with --replay: the board's serial port")
    ap.add_argument("--open", action="store_true", help="open the page in the browser")
    ap.add_argument("--saved", action="store_true", help="recordings from the saved measurements in modelV5/data: no raw data needed, no picture of the vibration")
    ap.add_argument("--port", type=int, help="8052, or 8053 with --saved")
    ap.add_argument("--host", default="127.0.0.1")
    a = ap.parse_args()
    a.port = a.port or (8053 if a.saved else 8052)
    url = f"http://127.0.0.1:{a.port}/"
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", a.port)) == 0:
            print(f"It is already running: {url}")
            if a.open:
                webbrowser.open(url)
            return
    dash = Dashboard(a.saved)
    if a.replay:
        dash.start({"kind": "recording", "bearing": a.replay.upper(), "speed": a.speed, "board": a.board})
    server = ThreadingHTTPServer((a.host, a.port), make_handler(dash))
    print(f"Machine Guardian, modelV5: {url}\nClose this window to stop it.", flush=True)
    if a.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        dash.stop()


if __name__ == "__main__":
    main()
