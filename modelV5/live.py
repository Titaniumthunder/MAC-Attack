"""The live program: one machine, measurement by measurement. Only the network decides its status.

  python modelV5/live.py --sensor FILE                      the real sensor: a copy of modelV4/sensor_example.json (or of
                                                            sensor_board_example.json), set up for yours
  python modelV5/live.py --replay B16                       a recorded Paderborn bearing, to try it out

First the set-up: 100 measurements of the running machine (half an hour at one every 18 s) teach it how loud this machine
is when it is healthy. Run it normally meanwhile. Then, for each measurement: how much louder than healthy -> the network
-> the status, with the same functions the tests used (pipeline.commission and monitor).

  --board COM5      a board decides, with the network on its TPU ($BOARD_PORT does the same). It gets every measurement; this
                    PC computes the same and says so if they ever differ. The board must run tinytpu/modelv5_link.
  --machine NAME    remembers the machine in modelV5/machines/NAME.csv: after a restart it goes on without a new set-up.
                    For another machine, a new bearing or a moved sensor, use another name.
  --speed 5         with --replay: 5 measurements a second (otherwise as fast as it goes)
  --quiet           print only when the status changes
  --out FILE        at the end, write every measurement's result to this CSV
"""
import argparse, csv, importlib.util, io, json, os, time
from pathlib import Path

import numpy as np
import pandas as pd

import config as c
import int4 as I
import pipeline as F

MODEL = c.EXPORT / "20261206-144714_int4" / "seed0"        # the network it runs
MACHINES = c.HERE / "machines"                             # gitignored
LEVELS = ["Normal", "Anomaly", "Warning", "Failing"]
FEATURES = [f"accA_{n}" for n in F.NAMES]


def level_name(level):
    return "No reading" if level < 0 else LEVELS[level]


# ---------- the network ----------

def network(m):
    """An integer model (int4.py) -> the network: one measurement's inputs -> its 4 outputs. .model: the numbers it learned."""
    run = lambda x: I.forward_int(np.asarray(x, float)[None], m)[2][0]
    run.model = m
    return run


def load_model(folder=MODEL):
    """An export of hardware_int4.py -> (its name, the network: one measurement's inputs -> its 4 outputs, as the TPU computes them)."""
    q = json.loads((Path(folder) / "quant4.json").read_text())
    same = lambda v, w: (list(v) if isinstance(v, (tuple, list)) else v) == (list(w) if isinstance(w, (tuple, list)) else w)
    wrong = [k for k in q["host"] if k.isupper() and not same(q["host"][k], getattr(c, k))]
    if q["inputs"] != c.INPUTS or wrong:
        raise SystemExit(f"{folder} was exported for other settings than config.py's ({', '.join(wrong) or 'inputs'}): export it again")
    m = {k: np.array(q[k]) for k in ("mu", "sd", "s_a")} | {"layers": [{k: np.array(L[k]) for k in ("W", "s_w", "b")} for L in q["layers"]]}
    return q["model"], network(m)


# ---------- one machine ----------

class Machine:
    """One machine, its measurements added one at a time. network: one measurement's inputs -> the network's 4 outputs. Every result is
    what pipeline.commission() and monitor() give for all its measurements so far."""

    def __init__(self, network):
        self.network, self.raw, self.table, self.base, self.out = network, [], None, None, []

    def add(self, features, rpm, time):
        """One measurement: {"accA_rms": ..., ...}, speed in rpm (0 or less: standing still), time. Returns {"set_up": n,
        "restarts"} while it learns the machine (n measurements since the set-up last started), else {"level", "health", "out" (the
        network's 4 outputs), "times" (how many times as loud as healthy, per feature, now and the last 4 and 32), "why" (no
        reading), "set_up_done" (on the first)}."""
        row = self._row(features, rpm, time)
        with np.errstate(all="ignore"):
            if self.table is None:
                self.raw.append(row)
                start, steps = self._set_up()
                if self.table is None:
                    return {"set_up": len(self.raw) - start, "restarts": len(steps)}
            else:
                self.table = pd.concat([self.table, pd.DataFrame([row])], ignore_index=True)
            before = len(self.out)
            level, health = F.monitor(self.table, self.base, self._decide)
        counts = len(self.out) > before             # or it stands still, or a sensor is dead (pipeline.running)
        return {"level": int(level[-1]), "health": float(health[-1]), "set_up_done": len(level) == c.REF_N, "why": None if counts else self._why(),
                "out": self.out[-1] if counts else None,
                "times": {s: dict(zip(c.RISE_FEATURES, t)) for s, t in zip(c.SPANS, self.times.reshape(len(c.SPANS), -1))} if counts else None}

    def remember(self, past):
        """This machine's past, [(features, rpm, time), ...]: what add() would do with each of them, but all at once."""
        self.raw = [self._row(*m) for m in past]
        with np.errstate(all="ignore"):
            if past:
                self._set_up()
            if self.table is not None:
                F.monitor(self.table, self.base, self._decide)

    def results(self):
        """Every measurement since the set-up, as run() returns them."""
        if self.table is None:
            return []
        with np.errstate(all="ignore"):
            R = F.rise(self.table, self.base)
            ok = F.running(self.table, R, self.base)
            level, health = F.monitor(self.table, self.base, self._decide)
            times = iter(np.exp(F.louder(R[ok])[c.REF_N:, :len(c.RISE_FEATURES)]).tolist())
        return [result(t, rpm, int(lv), float(h), next(times) if counts else None) for t, rpm, lv, h, counts in
                list(zip(self.table.time, self.table.speed_rpm, level, health, ok))[c.REF_N:]]

    def _row(self, features, rpm, time):
        return {**features, "speed_rpm": rpm, "ln_speed": np.log(rpm) if rpm > 0 else -np.inf, "time": time}

    def _set_up(self):
        table, start, steps = F.commission(pd.DataFrame(self.raw))
        if table is not None:
            self.table, self.base = table, F.baseline(table.iloc[:c.REF_N])
        return start, steps

    def _decide(self, L):
        X = F.network_inputs(L)
        while len(self.out) < len(X):               # normally one row: the measurement just added
            self.out.append(np.zeros(4) if len(self.out) < c.REF_N else self.network(X[len(self.out)]))
        self.times, self.inputs = np.exp(L[-1]), X[-1]
        return F.status(np.array(self.out), c.REF_N)

    def _why(self):
        """Why the last measurement does not count (pipeline.running)."""
        d = self.table.iloc[[-1]]
        with np.errstate(all="ignore"):
            R = F.rise(d, self.base)[0]
        if not np.isfinite(R).all():
            return "the vibration reading is bad"
        slow = d.ln_speed.iloc[0] <= np.log(c.SILENT_X) + self.base["slowest"]
        quiet = R[c.RISE_FEATURES.index("rms")] <= np.log(c.SILENT_X)
        return ("the machine stands still" if slow and quiet else "no speed reading, or it stands still" if slow else
                "almost no vibration: it stands still, or the sensor is loose")


# ---------- the same on a board ----------

class Board:
    """modelV5 on a board: it gets every measurement and decides by itself, with the network on its TPU. This PC computes the same
    and compares: if the board fails or ever differs, this PC's answer counts and it says so. A board that was restarted, or
    whose cable was out, learns the machine's past again. Its TPU's time for the last measurement: .us (microseconds, None if it
    computed none)."""

    def __init__(self, port, folder=MODEL, say=print):
        import board                                # pyserial only now
        self.link, self.error, self.say, self.close = board.connect(port, folder), board.BoardError, say, lambda: board.disconnect(port)
        self.past, self.knows_it, self.lost, self.us = [], False, False, None
        self.asked, self.same, self.times = 0, 0, []

    def add(self, features, rpm, res):
        """A measurement, and what this PC makes of it (Machine.add). True if the board says the same."""
        self.past.append((features, rpm))
        self.asked, self.us = self.asked + 1, None
        want = "learning" if "set_up" in res else "learned" if res["set_up_done"] else "status"
        try:
            if self.lost:
                self.link.reopen()
            r = self.link.measure(features, rpm) if self.knows_it else None
            if r is None or r["state"] != want:     # it does not know this machine yet, or it was restarted
                r = self._teach()
            self.knows_it, self.lost = True, False
        except self.error as e:
            self.knows_it, self.lost = False, True
            self.say(f"  board: {e}. This PC's answer counts")
            return False
        bad = [] if r["state"] == want else [f"its set-up is at {r['state']!r}, this PC's at {want!r}"]
        if not bad and want == "status":
            if (r["level"], r["counts"]) != (res["level"], res["out"] is not None):
                bad.append(f"it says {level_name(r['level'])}, this PC {level_name(res['level'])}")
            if abs(r["health"] - res["health"]) > 1e-6:
                bad.append(f"health {r['health']:.6f} %, this PC {res['health']:.6f} %")
            if r["counts"] and res["out"] is not None and np.abs(np.subtract(r["out"], res["out"])).max() > 1e-9:
                bad.append(f"the network's outputs {r['out']}, this PC {list(res['out'])}")
        if bad:
            self.say(f"  BOARD AND PC DIFFER (this PC's answer counts): {'; '.join(bad)}")
            return False
        self.same += 1
        if want == "status" and r["us_tpu"] >= 0:
            self.us = r["us_tpu"]
            self.times.append(self.us)
        return True

    def _teach(self):
        """Everything about this machine, from its first measurement. Returns the board's answer to the newest."""
        if len(self.past) > 1:
            self.say(f"  the board learns this machine's past: {len(self.past) - 1} measurements")
        self.link.new_machine()
        return [self.link.measure(features, rpm) for features, rpm in self.past][-1]

    def summary(self):
        tpu = f", the network took its TPU {np.median(self.times):.0f} us" if self.times else ""
        return f"the board said the same as this PC for {self.same} of {self.asked} measurements{tpu}"


# ---------- where measurements come from: each yields (features, rpm, time) ----------

class Speed:
    """sensor.py skips a capture with 0 rpm. For modelV5 that is a machine standing still, not a fault: it gets STILL instead."""
    STILL = 1e-6

    def __init__(self, reading, say=print):
        self.reading, self.say = reading, say

    def get(self, sidecar):
        try:
            return max(self.reading.get(sidecar), self.STILL)
        except TimeoutError as e:
            self.say(f"  speed: {e}; this measurement is skipped")
            return float("nan")


def v4_module(path):
    """A file of modelV4/ as a module (read, never changed). It uses this folder's pipeline."""
    spec = importlib.util.spec_from_file_location(Path(path).stem, c.V4 / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sensor = v4_module("sensor.py")


def open_sensor(cfg):
    source = sensor.SensorSource(cfg)
    source.rpm = Speed(source.rpm)
    return source


def windows(source):
    """1.6 s of vibration (g, at 42 kHz), the speed and the time of each measurement."""
    for m in source.read():
        x = F.to_42k(np.asarray(m["samples"], float), m["fs"])[:c.WIN]
        if len(x) < c.WIN:
            print(f"  {m['time']}: too short a capture ({len(x)} samples at 42 kHz), skipped")
            continue
        yield x, float(m["rpm"]) if m["rpm"] > Speed.STILL else 0.0, m["time"]


def window_features(x):
    with np.errstate(all="ignore"):                 # a dead sensor: 0 / 0
        return F.window_features(x)


def from_sensor(config_file):
    for x, rpm, t in windows(open_sensor(sensor.load_config(config_file))):
        yield window_features(x), rpm, t


def from_recording(bearing, speed=None):
    """A recorded Paderborn bearing: its operating measurements (prep.bearing without the cut at the end)."""
    import prep, anomaly_baseline as ab
    bearing = bearing.upper()
    c.assert_unlocked([bearing])
    d = ab.prepare(prep.paderborn_table(bearing))
    if bearing in c.PAD_DEV:
        print(f"note: the network trained on {bearing}, so this is not a fair test of it (B01, B05, B10 and B16 are)")
    for r in d.itertuples():
        start = time.monotonic()
        yield {f: getattr(r, f) for f in FEATURES}, float(r.speed_rpm), r.timestamp
        if speed:
            time.sleep(max(0.0, 1 / speed - (time.monotonic() - start)))


# ---------- remembering a machine ----------

class Diary:
    """modelV5/machines/NAME.csv: every measurement of one machine, to go on after a restart exactly where it was."""

    def __init__(self, name):
        self.path = MACHINES / f"{name}.csv"
        self.old = None
        if self.path.exists():
            text = open(self.path, newline="").read()
            if not text.endswith("\n"):              # the last line was cut off (the PC went down while writing it)
                text = text[:text.rfind("\n") + 1]
                open(self.path, "w", newline="").write(text)
            self.old = pd.read_csv(io.StringIO(text), float_precision="round_trip")
        self.file = None

    def __iter__(self):
        """What it remembers: (features, rpm, time)."""
        for r in ([] if self.old is None else self.old.to_dict("records")):
            yield {f: r[f] for f in FEATURES}, r["speed_rpm"], pd.Timestamp(r["time"])

    def add(self, features, rpm, time):
        if self.file is None:
            new = not self.path.exists()
            MACHINES.mkdir(exist_ok=True)
            self.file = open(self.path, "a", newline="")
            self.csv = csv.DictWriter(self.file, ["time", "speed_rpm", *FEATURES])
            if new:
                self.csv.writeheader()
        self.csv.writerow({"time": pd.Timestamp(time).isoformat(), "speed_rpm": repr(float(rpm)),
                           **{f: repr(float(features[f])) for f in FEATURES}})
        self.file.flush()


# ---------- the program ----------

def describe(res):
    """One line about a measurement (Machine.add)."""
    if "set_up" in res:
        again = f" (the machine's sound changed {res['restarts']} time{'s' * (res['restarts'] > 1)}: started over)" if res["restarts"] else ""
        return f"set-up: {res['set_up']} measurements so far, {c.REF_N} of the running machine are needed{again}"
    if res["times"] is None:
        return f"{level_name(res['level']):10s} health {res['health']:3.0f} %   ({res['why']})"
    loud = {s: max(t.values()) for s, t in res["times"].items()}
    return f"{level_name(res['level']):10s} health {res['health']:3.0f} %   {loud[1]:.2f} times as loud as healthy now, {loud[c.SPANS[-1]]:.2f} on average"


def result(t, rpm, level, health, times):
    """What run() returns about a measurement. times: how many times as loud as healthy it is now, per feature (None: no reading)."""
    return {"time": t, "rpm": rpm, "level": level, "health": health, **({f"{f}_x": v for f, v in zip(c.RISE_FEATURES, times)} if times else {})}


def run(rows, machine, say=print, quiet=False, diary=None, board=None):
    """Feeds (features, rpm, time) rows into the machine, printing as it goes. Returns the results after the set-up."""
    out, last = [], None
    for features, rpm, t in rows:
        if diary is not None:
            diary.add(features, rpm, t)
        res = machine.add(features, rpm, t)
        if board is not None:
            board.add(features, rpm, res)
        if res.get("set_up_done"):
            say(f"{str(t)[:19]}  set-up done: it knows this machine now. From here on the network decides")
            last = res["level"]
            continue
        if "level" in res:
            out.append(result(t, rpm, res["level"], res["health"], res["times"] and [*res["times"][1].values()]))
        if not quiet or "set_up" in res and res["set_up"] == 1 or "level" in res and res["level"] != last:
            say(f"{str(t)[:19]}  {describe(res)}" + (f"   TPU {board.us:.0f} us" if board is not None and board.us is not None else ""))
        last = res.get("level", last)
    return out


def summary(out, say=print):
    if not out:
        return say("no status yet: the set-up was not finished")
    d = pd.DataFrame(out)
    first = lambda lv: d.time[d.level >= lv].min() if (d.level >= lv).any() else None
    changes = int((d.level.diff().fillna(0) != 0).sum())
    say(f"end: {len(d)} measurements after the set-up, {changes} status changes; first Warning or worse {first(2) or 'never'}, "
        f"first Failing {first(3) or 'never'}; now {level_name(d.level.iloc[-1])}, health {d.health.iloc[-1]:.0f} %")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--sensor", type=Path, help="a sensor configuration (modelV4/sensor.py; modelV4/sensor_example.json)")
    src.add_argument("--replay", metavar="BEARING", help="a recorded Paderborn bearing: B02, B16, ...")
    ap.add_argument("--board", metavar="PORT", default=os.environ.get("BOARD_PORT"), help="the board's serial port: the board decides")
    ap.add_argument("--machine", metavar="NAME", help="remember this machine's measurements under this name")
    ap.add_argument("--speed", type=float, help="with --replay: measurements a second")
    ap.add_argument("--quiet", action="store_true", help="print only when the status changes")
    ap.add_argument("--out", type=Path, help="write the results to this CSV at the end")
    ap.add_argument("--model", type=Path, default=MODEL, help="an export of hardware_int4.py")
    a = ap.parse_args()
    name, network = load_model(a.model)
    machine, board, diary = Machine(network), None, Diary(a.machine) if a.machine else None
    if a.board:
        try:
            board = Board(a.board, a.model)
        except Exception as e:                      # no pyserial, no such port, another program on the board
            raise SystemExit(f"{a.board}: {e}")
    print(f"{name}, on {f'the board at {a.board}' + ('' if board.link.tpu else ' (it has no TPU: its ARM computes)') if board else 'this PC'}")
    past = list(diary) if diary else []
    machine.remember(past)
    out = machine.results()
    if past:
        print(f"going on with {a.machine}: {len(past)} measurements since {str(past[0][2])[:16]}. A new bearing or a moved sensor "
              f"needs another --machine name.\nnow: {level_name(out[-1]['level']) if out else 'its set-up is not finished'}")
    if board:
        board.past = [(features, rpm) for features, rpm, _ in past]
    try:
        out += run(from_sensor(a.sensor) if a.sensor else from_recording(a.replay, a.speed), machine, quiet=a.quiet, diary=diary, board=board)
    except KeyboardInterrupt:
        print("stopped")
    summary(out)
    if board:
        print(board.summary())
    if a.out:
        pd.DataFrame(out).to_csv(c.writable(a.out), index=False)


if __name__ == "__main__":
    main()
