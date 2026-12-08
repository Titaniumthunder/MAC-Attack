"""The rules the model depends on: modelV4/ unchanged, locked bearings refused, nothing from the future or from a held-out
bearing gets in, and the status, labels and simulated faults do what config.py says."""
import importlib.util, json, subprocess

import numpy as np
import pandas as pd
import pytest

import config as c
import evaluate as E
import int4 as I
import pipeline as F
import prep
import simulate
import anomaly_baseline as ab


def rows():
    return dict(np.load(c.DATA / "rows.npz"))


# ---------- data ----------

def test_modelV4_unchanged():
    """modelV5 never changes modelV4/: git sees no change or new file there (but for its dashboard, whose page got modelV5's picture of
    the network), and writable() refuses it."""
    for args in (("status", "--porcelain"), ("diff", "HEAD")):
        r = subprocess.run(["git", *args, "--", "modelV4", ":(exclude)modelV4/dashboard"], cwd=c.REPO, capture_output=True, text=True)
        assert r.returncode == 0 and r.stdout == ""
    for p in (c.V4 / "x.txt", c.MODEL / "x.txt"):
        with pytest.raises(RuntimeError):
            c.writable(p)


@pytest.mark.skipif(c.FROZEN.exists(), reason="a model is frozen: the locked sets are open")
def test_locked_bearings_refused():
    for b in c.PAD_LOCKED:
        with pytest.raises(RuntimeError):
            prep.paderborn_table(b)
    with pytest.raises(RuntimeError):
        prep.ottawa_table([c.OTT_LOCKED[0]])
    assert not set(c.PAD_LOCKED) & set(c.PAD_DEV) and not set(c.OTT_LOCKED) & set(c.OTT_DEV)


def test_a_network_never_trains_on_its_held_out_bearing_or_on_ottawa():
    spec = importlib.util.spec_from_file_location("train5", c.HERE / "train.py")       # modelV4/base has a train.py too
    train5 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(train5)
    r = rows()
    idx = train5.draw(r, (r["ds"] == 0) & (r["bearing"] != "B12"), 300, np.random.default_rng(0), True)
    status, healthy, health, healthy2 = (idx[:, k].ravel() for k in range(4))
    assert set(np.unique(r["bearing"][idx])) == set(c.PAD_DEV) - {"B12"}
    assert (r["y"][status] >= 0).all() and (r["y"][np.r_[healthy, healthy2]] == 0).all() and not np.isnan(r["health"][health]).any()
    assert np.allclose(np.bincount(r["y"][status]) / len(status), c.PRIOR, atol=0.02)


# ---------- inputs ----------

def table(n=300, seed=0):
    rng = np.random.default_rng(seed)
    rpm = rng.uniform(1500, 3000, n)
    d = pd.DataFrame({f"accA_{name}": rpm / 2000 * np.exp(rng.normal(0, 0.05, n)) for name in F.NAMES})
    d["ln_speed"] = np.log(rpm)
    return d


def inputs_of(d):
    return F.network_inputs(F.louder(F.rise(d, F.baseline(d.iloc[:c.REF_N]))))


def test_inputs_are_causal():
    """Changing later measurements changes neither the healthy level nor any earlier input."""
    d = table()
    e = d.copy()
    e.iloc[200:, :len(F.NAMES)] *= 0.5
    a, b = inputs_of(d), inputs_of(e)
    assert np.array_equal(a[:200], b[:200]) and not np.array_equal(a[200:], b[200:])
    assert a.shape[1] == len(c.INPUTS)


def test_input_is_how_much_louder():
    d = table()
    d.loc[c.REF_N:, [f"accA_{n}" for n in F.NAMES]] *= 3.0
    L = F.louder(F.rise(d, F.baseline(d.iloc[:c.REF_N])))
    assert np.allclose(np.exp(L[-1]), 3.0, rtol=0.2) and np.allclose(L[:c.REF_N].mean(0), 0, atol=0.05)


def test_the_healthy_level_only_gets_quieter():
    R = np.zeros((600, len(c.RISE_FEATURES)))
    R[200:400] -= 0.2                                           # quieter for a while (running in), then louder than at first
    R[400:] += 1.0
    Q = F.quietest(R)
    assert (np.diff(Q, axis=0) <= 0).all() and (Q[:200] == 0).all() and np.allclose(Q[300:], -0.2)
    assert np.allclose(F.louder(R)[-1], 1.2)


def test_idling_never_makes_normal_work_look_faulty():
    R = np.zeros((600, len(c.RISE_FEATURES)))
    R[150:190] -= 0.9                                           # idle for 40 measurements, or for any time once run in:
    R[c.REF_N + c.RUN_IN:500] -= 0.9                            # no effect on the healthy level
    assert (F.quietest(R) == 0).all()
    R[190:c.REF_N + c.RUN_IN] -= 0.9                            # for long before that: normal work looks 1.41 times louder
    assert np.allclose(np.exp(F.louder(R)[-1]), c.DEV_X)


@pytest.mark.parametrize("failing", (False, True))
def test_a_stopped_machine_or_a_dead_sensor_is_not_normal_and_leaves_no_trace(failing):
    """It shows "no reading", or Failing if that was on already."""
    never = -99 if not failing else 0                           # made up, but it depends on the measurements; with `never` it
    decide = lambda L: F.status(np.column_stack([-L[:, 0], L[:, 0], L[:, 8] + never, -L[:, 4]]) * 50, c.REF_N)     # never calls faulty
    d, names = table(), [f"accA_{n}" for n in F.NAMES]
    off = d.iloc[100:200].copy()
    off.iloc[20:, :len(names)] *= 0.01                          # 100 measurements: 20 in which only the speed sensor is dead, then a
    off.iloc[:80, len(names)] = np.log([0.7, 20, 400, 1e-9] * 20)                                # stop, and then a dead vibration sensor
    off.iloc[90:95, :len(names)] = 0.0
    off.iloc[95:, :len(names)] = np.nan
    e, base, kept = pd.concat([d[:200], off, d[200:]], ignore_index=True), F.baseline(d.iloc[:c.REF_N]), np.r_[0:200, 300:400]
    with np.errstate(divide="ignore", invalid="ignore"):
        (a, health_a), (b, health_b) = F.monitor(d, base, decide), F.monitor(e, base, decide)
    assert (b[200:300] == (3 if failing else -1)).all() and (health_b[200:300] == health_b[199]).all()
    assert np.array_equal(b[kept], a) and np.array_equal(health_b[kept], health_a) and len(set(a)) > 1 and (a[199] == 3) == failing


def test_standing_still_during_the_set_up_changes_nothing():
    """Two such measurements in B10's set-up gave it a wrong speed correction, and that a flickering status."""
    d, still = table(), table()[:3]
    still.iloc[:2, :len(F.NAMES)] *= 0.002                      # two stops, and a speed sensor that misses its pulses
    still.iloc[[0, 2], len(F.NAMES)] = np.log(0.7)
    a, b = F.commission(d), F.commission(pd.concat([d[:1], still[:1], d[1:60], still[1:], d[60:]], ignore_index=True))
    pd.testing.assert_frame_equal(a[0], b[0])
    assert len(a[0]) == len(d) and a[1:] == b[1:]


def test_running_slowly_does_not_look_faulty():
    """No machine gets quieter and quieter the slower it runs, but the correction for speed would expect that."""
    d, names = table(), [f"accA_{n}" for n in F.NAMES]
    slow = d.assign(ln_speed=np.log(np.linspace(600, 1400, len(d))))
    slow[names] = slow[names].mul(1500 / np.exp(d.ln_speed), axis=0)                             # as loud as at 1500 rpm
    assert F.rise(slow, F.baseline(d.iloc[:c.REF_N])).mean() < np.log(c.START_X)


# ---------- labels and simulated faults ----------

def test_labels_want_a_rise_that_lasts():
    U = np.zeros((600, 3))
    U[200:230] = np.log(3.0)                                    # a burst that goes away: healthy
    U[400:, 1] = np.log(1.3)
    U[430:, 1] = np.log(1.6)
    U[500:, 1] = np.log(2.5)
    y, damage, fault = F.labels(U)
    assert (damage, fault) == (400, 500)
    assert (y[:380] == 0).all() and (y[380:430] == -1).all() and (y[430:500] == 1).all() and (y[500:] == 2).all()
    U[430:, 1] = np.log(2.5)                                    # straight to faulty: the rows in between get no label
    assert not (F.labels(U)[0] == 1).any() and F.labels(np.zeros((600, 3)))[1:] == (600, 600)


def test_the_prepared_data_is_what_these_rules_make():
    r, info = rows(), json.loads((c.DATA / "summary.json").read_text())["paderborn"]
    for b in c.PAD_DEV:
        m = r["bearing"] == b
        y, damage, fault = F.labels(r["U"][m])
        assert np.array_equal(y, r["y"][m]) and (damage, fault) == (info[b]["damage_row"], info[b]["fault_row"])


def test_simulated_faults_are_as_loud_as_asked_and_knocks_are_over():
    r = rows()
    sim, i = simulate.Simulator(r, 0), np.flatnonzero((r["ds"] == 0) & (r["y"] == 0))[:400]
    u = np.full(len(i), np.log(3.0))
    d = sim.change(i, u, np.zeros(len(i), bool))
    assert np.allclose((r["U"][i] + d[:, c.LOUD]).max(1), u)    # span 1 (now): the loudest of rms, 1-5 and 5-15 kHz
    k = sim.change(i, u, np.ones(len(i), bool))
    assert (k[:, :len(c.RISE_FEATURES)] == 0).all() and (k[:, -len(c.RISE_FEATURES):].max(1) > 0).all()     # now: nothing; average: still there
    dx, y = sim.status(i)
    assert dx.shape == (len(i), len(c.INPUTS)) and set(y) == {0, 1, 2}
    dx, h = sim.health(i)
    assert h.min() >= 0 and h.max() <= 1


def test_health_scale():
    assert np.allclose(F.health_target(np.log([1, 1.4, 2, 8, 20])), [1, 1, 0.5, 0, 0])


# ---------- status ----------

CALL = {"h": [5.0, 0, 0, 6.0], "d": [0, 5.0, 0, 6.0], "f": [0, 0, 5.0, -3.0]}


def shown(calls, start=0):
    return F.status(np.array([CALL[k] for k in calls]), start)


def test_a_knock_gives_neither_warning_nor_failing():
    assert shown("h" * 50 + "ff" + "h" * 50)[0].max() == 1
    assert shown(("h" * 20 + "ddddd" + "h" * 20) * 3)[0].max() == 1


def test_warning_comes_once_and_does_not_flicker():
    level = shown("h" * 50 + "d" * 6 + ("h" * 30 + "d") * 5 + "h" * 100)[0]
    on = np.flatnonzero(level == 2)
    assert on[0] == 55 and (np.diff(on) == 1).all()             # on at the 6th; the gaps of 30 do not switch it off ...
    assert on[-1] == 56 + 5 * 31 + c.WARN_CLEAR - 2 and level[-1] == 0                # ... 60 healthy in a row do


def test_failing_stays_on_and_health_never_rises():
    level, health = shown("h" * 50 + "fff" + "h" * 100 + "f" * 20 + "h" * 100)
    assert level[51] < 3 and (level[52:] == 3).all() and (np.diff(health) <= 0).all() and health[-1] < 10


def test_set_up_measurements_show_nothing_and_carry_nothing_over():
    level, health = shown("f" * 20 + "h" * 40, start=20)
    assert (level == 0).all() and (health[20:] > 99).all()


# ---------- the comparison ----------

def test_the_model_in_use_is_reproduced():
    """evaluate.py's copy of the model in use gives the outputs modelV4 saved for it."""
    r, saved = rows(), np.load(c.IN_USE / "val_outputs_int4.npz")["out"]
    for b in ("B09", "B12"):
        d = prep.bearing(b)[0]
        base = F.baseline(d.iloc[:c.REF_N], np.array(c.SIGMA_FLOOR))
        s, Z = ab.score(d, base)
        out = I.outputs(I.load(c.IN_USE / "models" / f"{b}_seed1.pt"), E.inputs_in_use(Z, s, d.speed_rpm))
        assert np.abs(out - saved[1, r["bearing"] == b]).max() < 1e-2
        assert (out[:, :3].argmax(1) == saved[1, r["bearing"] == b, :3].argmax(1)).all()
