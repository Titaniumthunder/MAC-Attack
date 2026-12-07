"""The live program (live.py): measurement by measurement it gives exactly what the tests gave for whole recordings, also after
a restart and with the network on the board."""
import json

import numpy as np
import pandas as pd
import pytest

import config as c
import live
import pipeline as F
import prep
import anomaly_baseline as ab
from test_rules import table

PC = live.load_model()[1]


def rows(d):
    return [({f: r[f] for f in live.FEATURES}, r["speed_rpm"], r["time"]) for r in d.to_dict("records")]


def whole(d):
    """The status after each measurement as evaluate.py and fresh_test.py got it: the whole recording at once."""
    t, _, _ = F.commission(d.assign(ln_speed=np.log(d.speed_rpm.where(d.speed_rpm > 0, np.nan)).fillna(-np.inf)))
    base = F.baseline(t.iloc[:c.REF_N])
    with np.errstate(all="ignore"):
        return F.monitor(t, base, lambda L: F.status(np.array([np.zeros(4)] * c.REF_N + [PC(x) for x in F.network_inputs(L)[c.REF_N:]]), c.REF_N))


def recording():
    d = ab.prepare(prep.paderborn_table("B05"))[[*live.FEATURES, "speed_rpm", "timestamp"]].rename(columns={"timestamp": "time"})
    return d.reset_index(drop=True)


def stopped():
    """A made-up machine that fails, is switched off, and whose sensors break."""
    d = table(n=400)
    d["speed_rpm"] = np.exp(d.pop("ln_speed"))
    d["time"] = pd.Timestamp("2026-01-01") + pd.to_timedelta(18 * np.arange(len(d)), unit="s")
    d.loc[150:, live.FEATURES] *= np.geomspace(1.2, 4, 250)[:, None]
    d.loc[50:52, live.FEATURES] *= 0.001                    # stands still during the set-up,
    d.loc[50:52, "speed_rpm"] = 0.0
    d.loc[[300, 310], "speed_rpm"] = 0.0                    # and later; then a dead speed sensor and a dead vibration sensor
    d.loc[310, live.FEATURES] *= 0.001
    d.loc[320, live.FEATURES] = 0.0
    d.loc[330, live.FEATURES] = np.nan
    return d


@pytest.mark.parametrize("make", (recording, stopped))
def test_live_gives_what_the_tests_gave(make):
    d, machine, got = make(), live.Machine(PC), []
    for features, rpm, t in rows(d):
        r = machine.add(features, rpm, t)
        if "level" in r:
            got.append((r["level"], r["health"]))
    level, health = whole(d)
    assert len(got) == len(level) - c.REF_N + 1 and [a for a, _ in got] == level[c.REF_N - 1:].tolist()
    assert np.allclose([h for _, h in got], health[c.REF_N - 1:], atol=1e-12) and set(level[c.REF_N:]) >= {0, 3}


def test_a_machine_that_is_off_at_first():
    """It must not take "off" for this machine's healthy sound."""
    d, machine = stopped(), live.Machine(PC)
    off = [({f: 0.002 * v for f, v in features.items()}, 0.0, t) for features, _, t in rows(d)[:150]]
    res = [machine.add(*r) for r in off + rows(d)[:130]]
    assert all("set_up" in r for r in res[:250]) and [r["level"] for r in res[253:]] == [0] * 27


def test_why_there_is_no_reading():
    d, machine, why = stopped(), live.Machine(PC), {}
    for k, (features, rpm, t) in enumerate(rows(d)):
        r = machine.add(features, rpm, t)
        if r.get("why"):
            why[k] = r["why"]
    assert why == {300: "no speed reading, or it stands still", 310: "the machine stands still",
                   320: "the vibration reading is bad", 330: "the vibration reading is bad"}


def test_a_restart_goes_on_where_it_was(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "MACHINES", tmp_path)
    d = stopped()
    whole_run = live.run(rows(d), live.Machine(PC), say=lambda *_: None)
    first = live.run(rows(d)[:250], live.Machine(PC), say=lambda *_: None, diary=live.Diary("motor"))
    with open(tmp_path / "motor.csv", "a") as f:
        f.write("2026-01-01T")                              # the power went out in the middle of a line
    diary, machine = live.Diary("motor"), live.Machine(PC)
    machine.remember(list(diary))
    again = machine.results() + live.run(rows(d)[250:], machine, say=lambda *_: None, diary=diary)
    assert first == whole_run[:len(first)] and again == whole_run == machine.results() and len(whole_run) > 200
    assert len(pd.read_csv(tmp_path / "motor.csv")) == len(d)


class Link:
    """Stands in for the link to a board (board.Board): it answers as this PC would, except where told otherwise."""

    def __init__(self):
        self.new_machine()
        self.wrong, self.machines = {}, 0

    def new_machine(self):
        self.machine, self.machines = live.Machine(PC), getattr(self, "machines", 0) + 1

    def reopen(self):
        pass

    def measure(self, features, rpm):
        res = self.machine.add(features, rpm, None)
        wrong = self.wrong.pop(len(self.machine.out), None)
        if isinstance(wrong, Exception):
            raise wrong
        if "set_up" in res or res["set_up_done"]:
            return {"state": "learning" if "set_up" in res else "learned"}
        out = [0.0] * 4 if res["out"] is None else res["out"].tolist()
        return {"state": "status", "level": res["level"], "health": res["health"], "counts": res["out"] is not None, "out": out, "us": 90.0,
                "us_tpu": 84.0 if res["out"] is not None else -1.0} | (wrong or {})


def test_the_board_decides_and_its_mistakes_do_not_count(monkeypatch):
    import board
    link, said, d = Link(), [], rows(stopped())
    monkeypatch.setattr(board, "connect", lambda port, folder: link)
    b, m = live.Board("COM9", say=said.append), live.Machine(PC)
    link.wrong = {110: {"level": 2}, 120: {"health": 1.0}, 130: {"out": [0.0] * 4}, 140: board.BoardError("no answer in 2 s")}
    out = live.run(d, m, say=lambda *_: None, board=b)
    assert out == live.run(d, live.Machine(PC), say=lambda *_: None)                # what it shows is never the board's mistake
    assert all(s.startswith("  BOARD AND PC DIFFER") for s in said[:3]) and "no answer" in said[3] and len(said) == 5
    assert "learns this machine's past" in said[4] and link.machines == 2             # after "no answer": all of it again
    assert b.same == b.asked - 4 == len(d) - 4 and b.us is not None and f"{len(d) - 4} of {len(d)}" in b.summary()


def test_the_sensor_and_a_standing_machine(tmp_path):
    captures = tmp_path / "captures"
    captures.mkdir()
    rng, want = np.random.default_rng(0), []
    for k, rpm in enumerate((1500, 0)):
        x = rng.normal(0, 0.3, 153600)
        np.save(captures / f"{k}.npy", x)
        (captures / f"{k}.json").write_text(json.dumps({"fs": 96000, "rpm": rpm}))
        want.append(F.window_features(F.to_42k(x, 96000)[:c.WIN]))
    (tmp_path / "sensor.json").write_text(json.dumps({"backend": "folder", "units": "g", "rpm": {"source": "sidecar"},
        "folder": {"path": "captures", "settle_s": 0, "stop_when_empty": True}}))
    got = list(live.from_sensor(tmp_path / "sensor.json"))
    assert [g[0] for g in got] == want and got[0][1] == 1500 and got[1][1] == 0
