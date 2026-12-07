"""modelV5 on a board (tinytpu/modelv5_link), tested without one: the board's own C program on this PC, with the TPU's registers as
a small C model. (The TPU's real Verilog: tinytpu/fpga_zed/sim/xsim_cosim.) The board must say exactly what Python says for
every measurement of every recording. Needs gcc."""
import bisect, json, os, re, shutil, subprocess, threading

import numpy as np
import pandas as pd
import pytest

import board
import config as c
import live
import pipeline as F
import prep
import anomaly_baseline as ab
from test_live import PC, rows, stopped
from test_rules import table

T = c.REPO / "tinytpu"
LINK = T / "modelv5_link"
TPU_MODEL = T / "fpga_zcu104" / "test" / "pc_tpu_model.c"
PATH = os.pathsep.join([r"C:\msys64\ucrt64\bin", os.environ["PATH"]])       # MSYS2's gcc only finds its own files that way
GCC = shutil.which("gcc", path=PATH)
pytestmark = pytest.mark.skipif(GCC is None, reason="no gcc")


def build(folder, name, *flags, source=LINK / "modelv5_link.c", tpu=TPU_MODEL, more=()):
    exe = folder / f"{name}.exe"
    includes = [f"-I{p}" for p in (folder, T / "fpga_zed/sim/xsim_cosim/include", T / "fpga_zed/sw", LINK, T / "board_link", c.V4 / "chainsim/spec")]
    r = subprocess.run([GCC, "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror", "-Wno-missing-braces", "-ffp-contract=off", "-DMODELV5_PC", "-D_DEFAULT_SOURCE", "-static",
                        "-DPC_TPU_BASE=0x43C00000u", *flags, *includes, source, tpu, *more, "-lm", "-o", exe], env={**os.environ, "PATH": PATH}, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return exe


@pytest.fixture(scope="session")
def made(tmp_path_factory):
    return tmp_path_factory.mktemp("board")


@pytest.fixture(scope="session")
def program(made):
    return build(made, "modelv5_link")


def talk(program, lines):
    """The program's answers to these lines, and what it said at the start."""
    r = subprocess.run([program], input="\n".join(lines) + "\n", capture_output=True, text=True)
    assert r.returncode == 0
    first, *answers = r.stdout.splitlines()
    return answers, first


def request(k, features, rpm):
    return f"M {k} " + " ".join(repr(float(v)) for v in (rpm, *(features[f] for f in live.FEATURES)))


# ---------- the same numbers ----------

def test_the_board_has_the_same_settings():
    text = (LINK / "mv5_pipeline.h").read_text()
    number = lambda n: float(re.search(rf"#define MV5_{n} +(\S+)", text).group(1))
    numbers = lambda n: [int(v) for v in re.search(rf"MV5_{n}\[\w+\] = {{(.*?)}}", text).group(1).split(",")]
    for n in ("REF_N", "STEP_D", "RUN_IN", "QUIET_N", "QUIET_X", "SILENT_X", "SLOW_X", "RISE_UNIT", "WARN_K", "WARN_W", "WARN_CLEAR", "FAIL_N", "HEALTH_MED"):
        assert number(n) == getattr(c, n), n
    assert numbers("SPANS") == list(c.SPANS) and number("N_SPANS") == len(c.SPANS) and number("N_RISE") == len(c.RISE_FEATURES)
    assert [F.NAMES[j] for j in numbers("RISE")] == c.RISE_FEATURES
    assert [c.RISE_FEATURES[j] for j in numbers("STEP")] == ["rms", "band_1k_5k"]


def test_the_board_has_the_network(program):
    """The one live.py runs, on its 64 test rows and 2,000 random ones: the same outputs to the last bit."""
    assert (T / "fpga_zed/sw/modelv5_int4.h").read_text() == (live.MODEL / "modelv5_int4.h").read_text()
    answers, first = talk(program, ["I"])
    assert answers == [f"I {board.network_crc(live.MODEL):08x} {len(c.INPUTS)} 1 0"] and first == "READY modelv5_link v1 pe=1"
    test = json.loads((live.MODEL / "quant4.json").read_text())["test_rows"]
    rng = np.random.default_rng(0)
    X = np.vstack([test["x"], rng.uniform(-9.2, 9.2, (1000, len(c.INPUTS))), rng.normal(1, 1.5, (1000, len(c.INPUTS))).clip(-9.2, 9.2)])
    answers, _ = talk(program, [f"R {k} " + " ".join(map(repr, x.tolist())) for k, x in enumerate(X)])
    for k, (x, a) in enumerate(zip(X, answers, strict=True)):
        f, out = a.split(), PC(x)
        assert f[:3] == ["S", str(k), ("healthy", "developing", "faulty")[out[:3].argmax()]] and [float(v) for v in f[4:8]] == out.tolist()
        assert abs(float(f[3]) - 100 / (1 + np.exp(-out[3]))) < 1e-9 and (k >= 64 or out.tolist() == test["outputs"][k])


# ---------- the same status ----------

def python(d):
    """What Python makes of each measurement: "learning", "learned", or (level, health, the network's outputs or None)."""
    with np.errstate(all="ignore"):
        d = d.assign(ln_speed=np.where(d.speed_rpm > 0, np.log(d.speed_rpm), -np.inf))
        t = F.commission(d)[0]
        if t is None:
            return ["learning"] * len(d)
        done = bisect.bisect_left(range(len(d)), True, key=lambda n: F.commission(d.iloc[:n + 1])[0] is not None)
        base, outputs = F.baseline(t.iloc[:c.REF_N]), []

        def decide(L):
            outputs[:] = [np.zeros(4)] * c.REF_N + [PC(x) for x in F.network_inputs(L)[c.REF_N:]]
            return F.status(np.array(outputs), c.REF_N)
        level, health = F.monitor(t, base, decide)
        counts = F.running(t, F.rise(t, base), base)
    left = iter(outputs)
    status = list(zip(level, health, [next(left) if ok else None for ok in counts]))
    status[c.REF_N - 1] = "learned"
    return ["learning"] * done + status[done - len(d):]                # a set-up that starts over may be done only later


def check(program, d):
    answers, _ = talk(program, [request(k, features, rpm) for k, (features, rpm, _) in enumerate(rows(d))])
    want = python(d)
    for k, (a, w) in enumerate(zip(answers, want, strict=True)):
        f = a.split()
        assert f[:2] == ["M", str(k)]
        if isinstance(w, str):
            assert f[2] == w, (k, a)
        else:
            level, health, out = w
            assert (int(f[2]), f[4]) == (level, str(int(out is not None))) and abs(float(f[3]) - health) < 1e-9, (k, a, w)
            assert out is None or [float(v) for v in f[5:9]] == out.tolist(), (k, a, w)
    return [w[0] for w in want if not isinstance(w, str)]


@pytest.mark.parametrize("bearing", sorted(p.stem[-3:] for p in c.DATA.glob("paderborn_B*.csv")))
def test_every_measurement_of_a_recording(program, bearing):
    d = ab.prepare(prep.paderborn_table(bearing)).rename(columns={"timestamp": "time"})
    assert len(check(program, d)) == len(F.commission(d)[0]) - c.REF_N


def machine(*changes, n=700, seed=0, rpm=None):
    """A made-up machine. changes: (rows, how loud)."""
    d = table(n=n, seed=seed)
    d["speed_rpm"] = np.exp(d.pop("ln_speed"))
    d["time"] = pd.Timestamp("2026-01-01") + pd.to_timedelta(18 * np.arange(n), unit="s")
    if rpm is not None:
        d["speed_rpm"] = rpm
    for at, loud in changes:
        d.loc[at, live.FEATURES] *= loud if np.isscalar(loud) else np.reshape(loud, (-1, 1))
    return d


def standing(d, at):
    d.loc[at, live.FEATURES] *= 0.002
    d.loc[at, "speed_rpm"] = 0.0
    return d


def loose(d):
    d.loc[300:320, live.FEATURES] *= 0.2            # the sensor hangs loose, and later part of it is dead
    d.loc[340:345, "accA_band_1k_5k"] = 0.0
    return d


def flickering(seed):
    """A little too loud for a few measurements now and then: Warnings that go on and off."""
    rng, d = np.random.default_rng(seed), machine(n=1500, seed=seed)
    for start in rng.integers(120, 1480, 12):
        d.loc[start:start + rng.integers(2, 12), live.FEATURES] *= rng.uniform(1.4, 1.7)
    return d


MACHINES = {                                        # and the levels they show
    "healthy": (machine, {0}),
    "stops, dead sensors": (stopped, {0, 1, 2, 3}),
    "always the same speed": (lambda: machine((slice(300, None), np.geomspace(1, 5, 400)), rpm=1500.0), {0, 1, 2, 3}),
    "gets quieter, then fails": (lambda: machine((slice(100, 299), np.geomspace(1, 0.6, 200)), (slice(300, None), 0.6), (slice(450, None), np.geomspace(1, 6, 250))),
                                 {0, 1, 2, 3}),
    "a step in the set-up": (lambda: machine((slice(60, None), 2.0), (slice(500, None), 3.0)), {0, 1, 3}),
    "two steps in the set-up": (lambda: machine((slice(50, None), 1.8), (slice(110, None), 0.4), (slice(500, None), 3.0)), {0, 1, 3}),
    "off at first": (lambda: standing(machine((slice(500, None), 4.0)), slice(0, 149)), {0, 1, 3}),
    "often off at first": (lambda: standing(machine((slice(500, None), 4.0)), [k for k in range(160) if k % 3]), {0, 1, 3}),
    "off and on, and a step": (lambda: standing(machine((slice(90, None), 2.0), (slice(500, None), 4.0)), [k for k in range(400) if k % 4 == 0]), {-1, 0, 1, 3}),
    "a step, then quiet": (lambda: machine((slice(50, 59), 3.0), (slice(60, 199), 0.2), (slice(200, None), 3.0)), {3}),
    "a loose sensor": (lambda: loose(machine((slice(500, None), 4.0))), {-1, 0, 1, 3}),
    "never running": (lambda: standing(machine(n=250), slice(0, None)), set()),
    "flickers": (lambda: flickering(0), {0, 1, 2}),
    "flickers, then fails": (lambda: flickering(4), {0, 1, 2, 3}),
}


@pytest.mark.parametrize("name", MACHINES)
def test_a_made_up_machine(program, name):
    make, levels = MACHINES[name]
    assert set(check(program, make())) == levels


# ---------- what can go wrong ----------

def test_bad_requests_are_refused_and_change_nothing(program):
    d = machine(n=130)
    good = [request(k, features, rpm) for k, (features, rpm, _) in enumerate(rows(d))]
    bad = {"hello": "E - unknown command", "M": "E - bad sequence number", "M x 1": "E - bad sequence number", "M 12345678901 1": "E - bad sequence number",
           "M 7 1 2 3": "E 7 expected 8 numbers, got 3", "M 7 1 2 3 4 5 6 7 8 9": "E 7 more than 8 numbers", "M 7 1 2 3 4 5 6 7 x": "E 7 number 7 is not a number",
           "R 7 " + "1 " * 11 + "99": "E 7 an input is out of range", "R 7 " + "nan " * 12: "E 7 an input is out of range", "W 7": "E 7 this build has no sensor (use a sensor build)",
           "x" * 2000: "E - line too long", "PING": "PONG"}
    mixed = [line for k, g in enumerate(good) for line in (g, list(bad)[k % len(bad)])]
    answers, _ = talk(program, mixed)
    strip = lambda lines: [a.split()[:9] for a in lines]           # without the times
    assert answers[1::2] == [list(bad.values())[k % len(bad)] for k in range(len(good))]
    assert strip(answers[::2]) == strip(talk(program, good)[0])


def test_a_new_machine_starts_from_nothing(program):
    first, second = [[request(k, features, rpm) for k, (features, rpm, _) in enumerate(rows(machine((slice(110, None), 5.0), n=150, seed=s)))] for s in (1, 2)]
    strip = lambda lines: [a.split()[:9] for a in lines]
    answers, _ = talk(program, [*first, "N 5", *second])
    assert answers[150] == "N 5" and strip(answers[151:]) == strip(talk(program, second)[0]) and "M 149 3 " in answers[149]


def test_a_board_without_a_tpu_says_so(made):
    program = build(made, "no_tpu", "-UPC_TPU_BASE", "-DPC_TPU_BASE=0xA0000000u")
    answers, first = talk(program, ["I"])
    assert first.endswith("pe=0") and answers[0].split()[3] == "0"
    check(program, stopped())


def test_a_tpu_that_computes_wrongly_gives_no_result(made):
    wrong = made / "wrong_tpu.c"
    text = TPU_MODEL.read_text()
    assert text.count("acc = (int16_t)s;") == 1
    wrong.write_text(text.replace("acc = (int16_t)s;", "acc = (int16_t)(s + (cmd_word == 0x277u));"))     # one product of the 256: 7 x 7
    program = build(made, "wrong_tpu", tpu=wrong)
    d = machine((slice(110, None), 5.0), n=160)
    answers, _ = talk(program, [request(k, features, rpm) for k, (features, rpm, _) in enumerate(rows(d))])
    assert any("the TPU disagrees with the ARM" in a for a in answers[100:])
    right = [a for a in answers[100:] if not a.startswith("E")]
    assert all(a.split()[2] == str(w[0]) for a, w in zip(answers, python(d)) if a in right)


def test_a_set_up_that_never_ends(made):
    program = build(made, "short", "-DMV5_ROWS=200")
    lines = [request(k, features, rpm) for k, (features, rpm, _) in enumerate(rows(MACHINES["never running"][0]()))]
    answers, _ = talk(program, lines)
    assert answers[199] == "M 199 learning 200 0" and answers[200] == "E 200 the set-up never finished: send N to start over"


# ---------- the PC and the board together ----------

class Serial:
    """Stands in for a serial port: the board's program is at its other end."""

    def __init__(self, port, baudrate, timeout, write_timeout):
        self.port, self.baudrate, self.timeout, self.got, self.news = port, baudrate, timeout, bytearray(), threading.Condition()
        self.open()

    def open(self):
        self.program = subprocess.Popen([self.port], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        threading.Thread(target=self._listen, args=(self.program.stdout,), daemon=True).start()

    def _listen(self, pipe):
        while chunk := pipe.read(65536):
            with self.news:
                self.got += chunk
                self.news.notify()

    def write(self, data):
        self.program.stdin.write(data)

    in_waiting = property(lambda self: len(self.got))

    def read(self, n):
        with self.news:
            if not self.got:
                self.news.wait(self.timeout)
            chunk = bytes(self.got[:n])
            del self.got[:n]
            return chunk

    def reset_input_buffer(self):
        self.got.clear()

    def close(self):
        self.program.kill()
        self.program.wait()


@pytest.fixture
def port(monkeypatch):
    """Serial ports whose names are programs."""
    monkeypatch.setattr(board.link.serial, "Serial", Serial)
    monkeypatch.setattr(board.link, "_links", {})
    yield
    for b in board.link._links.values():
        b.close()


def test_the_live_program_and_the_board(program, port):
    """Every answer the same, also when the board is restarted in between, or was already at work when the PC joins in."""
    d, said = stopped(), []
    b, alone = live.Board(str(program), say=said.append), live.run(rows(d), live.Machine(PC), say=lambda *_: None)
    assert b.link.tpu and not b.link.sensor
    m, together = live.Machine(PC), []
    together += live.run(rows(d)[:250], m, say=lambda *_: None, board=b)
    b.link.ser.close()
    b.link.ser.open()
    together += live.run(rows(d)[250:], m, say=lambda *_: None, board=b)
    assert together == alone and b.same == b.asked == len(d) and said == ["  the board learns this machine's past: 250 measurements"]
    assert len(b.times) == len(alone) - 4 and "400 of 400" in b.summary()          # the 4 without a reading
    said.clear()
    m, joined = live.Machine(PC), live.Board(str(program), say=said.append)        # the program on the PC was restarted
    live.run(rows(d)[:350], m, say=lambda *_: None)
    joined.past = [(features, rpm) for features, rpm, _ in rows(d)[:350]]
    live.run(rows(d)[350:], m, say=lambda *_: None, board=joined)
    assert joined.same == joined.asked == 50 and said == ["  the board learns this machine's past: 350 measurements"]


def test_the_cable_comes_out(program, port):
    """That measurement is this PC's alone. The next finds the board again, and it learns the machine's past."""
    d, said, m = stopped(), [], live.Machine(PC)
    b = live.Board(str(program), say=said.append)
    out = live.run(rows(d)[:200], m, say=lambda *_: None, board=b)
    b.link.ser.close()
    out += live.run(rows(d)[200:], m, say=lambda *_: None, board=b)
    assert out == live.run(rows(d), live.Machine(PC), say=lambda *_: None) and b.same == b.asked - 1 == len(d) - 1
    assert len(said) == 2 and "This PC's answer counts" in said[0] and said[1] == "  the board learns this machine's past: 201 measurements"
    b.close()
    assert not board.link._links


def test_only_a_board_with_this_network_will_do(made, port):
    header = made / "modelv5_int4.h"
    text = (T / "fpga_zed/sw/modelv5_int4.h").read_text()
    try:
        header.write_text(re.sub(r"(MV4_W\[352\] = {\s*)-2", r"\1-3", text))       # one weight is another
        other = build(made, "other_network")
    finally:
        header.unlink()
    with pytest.raises(board.BoardError, match="another network"):
        live.Board(str(other))
    v3 = build(made, "board_link", "-DBOARD_LINK_PC", "-w", source=T / "board_link" / "board_link.c")
    with pytest.raises(board.BoardError, match="does not run modelV5's program"):
        live.Board(str(v3))


def test_the_sensor_of_a_sensor_build(made, port, monkeypatch):
    """modelV4/sensor.py gets its windows from the same board, over the same port."""
    vectors = c.V4 / "chainsim" / "spec" / "testvectors"
    program = build(made, "sensor", "-DPC_SENSOR", "-DPC_ADC_BASE=0x43D00000u", "-DPC_TMR_BASE=0x43C10000u", "-DADC_BASE=0x43D00000u", "-DHALL_TIMER_BASE=0x43C10000u",
                    "-DHALL_TIMER_HZ=100000000u", more=(T / "fpga_zed/sw/hall.c", T / "fpga_zcu104/test/pc_sensor_model.c"))
    shutil.copyfile(vectors / "healthy_0.adc.bin", made / "window.bin")
    for k, v in {"FAKE_WINDOW": "window.bin", "FAKE_CAPTURE_MS": "100"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.chdir(made)                         # the stand-in for the sensor splits its list of files at ":"
    cfg = made / "sensor.json"
    cfg.write_text(json.dumps({"backend": "board", "board": {"port": str(program)}, "fs": 96000, "interval_s": 0, "units": "counts", "volts_per_count": 5 / 65536,
                               "offset": "vdd/2", "rpm": {"source": "sidecar"}}))
    b = live.Board(str(program))
    features, rpm, _ = next(live.from_sensor(cfg))
    g = (np.fromfile(made / "window.bin", "<u2") * 5 / 65536 - 2.5) / 0.020
    want = F.window_features(F.to_42k(g, 96000)[:c.WIN])
    assert b.link.sensor and len(board.link._links) == 1 and all(abs(features[f] / want[f] - 1) < 1e-9 for f in live.FEATURES)
    assert b.link.measure(features, rpm)["state"] == "learning"
