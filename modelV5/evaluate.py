"""Tests a run against the model in use. Every bearing is judged only by networks that never saw it.

  python modelV5/evaluate.py                               the newest run
  python modelV5/evaluate.py --run modelV5/runs/<folder>

Three systems take the same tests, each set up on the same 100 measurements:
  modelV5      this run's networks (the integer flow the TPU runs) with pipeline.status
  in use       modelV3's INT4 network with modelV4's rules: a detector gives Anomaly and Warning, the network Failing
  simple rule  no network: Warning when the last 32 measurements average 1.41 times healthy, Failing when the last 4 are
               all 2 times healthy. To see what the network itself adds.

The truth is judged with hindsight (pipeline.labels): damage starts when the vibration has risen to 1.25 times healthy for
good, and the bearing is faulty once it is 2 times for good. Measurements from the end of the set-up until 20 before the
damage count as healthy operation: a Warning or Failing there is false.

Writes evaluation.json and timelines.png into the run's folder.
"""
import argparse, functools, json
from pathlib import Path

import numpy as np
import pandas as pd

import config as c
import int4 as I
import pipeline as F
import prep
import anomaly_baseline as ab                      # modelV4/base

AMPLITUDES = [f"accA_{n}" for n, log in c.FEATURES if log]


# ---------- the systems: (bearing, its measurements, its set-up measurements) -> [(levels, health % shown) per seed] ----------

@functools.cache
def networks(run, bearing, seeds):
    """The run's networks that never saw this bearing: the ones trained without it or, if it was never in training, the final
    ones."""
    return [I.load(run / "models" / f"{bearing if bearing in c.PAD_DEV else 'final'}_seed{s}.pt") for s in seeds]


def model_v5(run, seeds):
    def system(b, d, ref):
        return [F.monitor(d, F.baseline(ref), lambda L: F.status(I.outputs(net, F.network_inputs(L)), c.REF_N))
                for net in networks(run, b, tuple(seeds))]
    return system


def in_use(b, d, ref):
    base = F.baseline(ref, np.array(c.SIGMA_FLOOR))
    s, Z = ab.score(d, base)
    return [status_in_use(s, base["tau"], I.outputs(net, inputs_in_use(Z, s, d.speed_rpm))) for net in networks(c.IN_USE, b, (0, 1, 2))]


def inputs_in_use(Z, s, rpm):
    """modelV4/pipeline.py's 13 inputs."""
    mean4 = pd.DataFrame(Z[:, [F.NAMES.index(n) for n in ("rms", "band_1k_5k", "band_5k_15k", "kurt")]]).rolling(4, min_periods=1).mean()
    return F.slog(np.column_stack([Z, 3 * np.log(np.maximum(s, 1e-6)), mean4, 4 * np.log(rpm / 2000)])).astype(np.float32)


def status_in_use(s, tau, out):
    """modelV4/pipeline.py's status(), started after the set-up as ours is."""
    n, above, cls = len(s), s > tau, out[:, :3].argmax(1)
    level, shown = np.zeros(n, int), np.full(n, 100.0)
    run = quiet = fault = 0
    warn = fail = False
    for k in range(c.REF_N, n):
        run, quiet = (run + 1, 0) if above[k] else (0, quiet + 1)
        warn = True if run >= 3 else False if quiet >= 20 else warn
        fault = fault + 1 if cls[k] == 2 else 0
        fail = fail or fault >= 3
        level[k] = 3 if fail else 2 if warn else 1 if above[k] else 0
    health = pd.Series(100 / (1 + np.exp(-out[c.REF_N:, 3]))).rolling(4, min_periods=1).median()
    shown[c.REF_N:] = np.minimum.accumulate(health)
    return level, shown


def simple_rule(b, d, ref):
    return [F.monitor(d, F.baseline(ref), simple_status)]


def simple_status(L):
    n = len(L)
    now, mean4, mean32 = (L[:, len(c.RISE_FEATURES) * k:][:, c.LOUD] for k in range(len(c.SPANS)))
    bad = mean32.max(1) >= np.log(2) / 2
    faulty = pd.DataFrame(now).rolling(4).min().max(axis=1).to_numpy() >= np.log(2)
    level, shown, quiet, warn, fail = np.zeros(n, int), np.full(n, 100.0), 0, False, False
    for k in range(c.REF_N, n):
        quiet = 0 if bad[k] else quiet + 1
        warn = bad[k] or (warn and quiet < 20)
        fail = fail or faulty[k]
        level[k] = 3 if fail else 2 if warn else 0
    shown[c.REF_N:] = 100 * np.minimum.accumulate(F.health_target(mean4.max(1)[c.REF_N:]))
    return level, shown


# ---------- scoring ----------

def truth(rows, info):
    """What really happened to one bearing. rows, info: prep.paderborn_rows()."""
    return {"damage": info["damage_row"], "fault": info["fault_row"], "minutes": rows["minutes"],
            "health": 100 * np.minimum.accumulate(np.where(rows["k"] < c.REF_N, 1, rows["health"]))}


def healthy_hours(t):
    rows = t["minutes"][c.REF_N:max(t["damage"] - c.LABEL_BUF, c.REF_N + 1)]
    return float(rows[-1] - rows[0]) / 60


def score(level, shown, t):
    """One bearing, one network. t: the bearing's truth."""
    n, k, minutes = len(level), np.arange(len(level)), t["minutes"]
    healthy, warn = (k >= c.REF_N) & (k < t["damage"] - c.LABEL_BUF), level >= 2
    before = np.r_[False, warn[:-1]]
    went_on, went_off = np.flatnonzero(warn & ~before), np.flatnonzero(~warn & before)
    failing = int(np.argmax(level == 3)) if (level == 3).any() else None
    stays = int(np.flatnonzero(~warn)[-1]) + 1                    # from here on Warning or Failing stays on to the end
    stays = stays if stays < n else None
    left = lambda row: None if row is None else float(minutes[-1] - minutes[row])
    live, graded, err = k >= c.REF_N, healthy | (k >= t["damage"]), np.abs(shown - t["health"])
    return {"caught": bool(level[-1] == 3), "false_failing": bool((level[healthy] == 3).any()),
            "false_warning_rows": int(warn[healthy].sum()), "false_warnings": int(healthy[went_on].sum()),
            "status_changes": int((np.diff(level[healthy]) != 0).sum()),
            "warnings_taken_back": int((went_off < (n if failing is None else failing)).sum()),
            "warning_delay_rows": None if stays is None else stays - t["damage"], "warning_min_before_end": left(stays),
            "failing_delay_rows": None if failing is None else failing - t["fault"], "failing_min_before_end": left(failing),
            "health_at_end": float(shown[-1]), "health_error_before": float(err[live & (k < t["damage"])].mean()),
            "health_error_after": float(err[k >= t["damage"]].mean()) if t["damage"] < n else float("nan"),
            "warning_counts": counts(k[graded] >= t["damage"], warn[graded]),
            "failing_counts": counts(k[live] >= t["fault"], level[live] == 3)}


def counts(truth, called):
    return [int((truth & called).sum()), int((~truth & called).sum()), int((truth & ~called).sum()), int((~truth & ~called).sum())]


def rates(tp, fp, fn, tn):
    share = lambda part, of: part / of if of else float("nan")     # nan: there was nothing to find
    return {"right_alarms": tp, "false_alarms": fp, "missed": fn, "right_quiet": tn, "accuracy": share(tp + tn, tp + fp + fn + tn),
            "precision": share(tp, tp + fp), "recall": share(tp, tp + fn), "specificity": share(tn, tn + fp),
            "f1": share(2 * tp, 2 * tp + fp + fn)}


def summary(results):
    """results: {bearing: [score() per seed]}. Counts are per seed, summed over the bearings."""
    flat = [r for v in results.values() for r in v]
    per_seed = lambda key: sum(r[key] for r in flat) * len(results) / len(flat)
    return {"failures_caught": f"{sum(r['caught'] for r in flat)} of {len(flat)}",
            **{k: per_seed(k) for k in ("false_failing", "false_warning_rows", "false_warnings", "status_changes", "warnings_taken_back")},
            **{k: {b: [r[k] for r in v] for b, v in results.items()} for k in ("warning_delay_rows", "warning_min_before_end",
               "failing_delay_rows", "failing_min_before_end", "health_at_end")},
            **{k: float(np.mean([r[k] for r in flat])) for k in ("health_error_before", "health_error_after")},
            **{k: rates(*np.sum([r[f"{k}_counts"] for r in flat], axis=0).tolist()) for k in ("warning", "failing")}}


# ---------- the tests ----------

def louder(x, d):
    """From the end of the set-up on, every reading is x times as loud (a sensor that moved, or a lasting fault)."""
    d = d.copy()
    d.loc[c.REF_N:, AMPLITUDES] *= x
    return d


def set_up(d):
    return d.iloc[:c.REF_N]


CASES = {"normal": (lambda d: d, set_up), "only 30 measurements of set-up": (lambda d: d, lambda d: d.iloc[:30]),
         **{f"sensor reads {x} times after the set-up": (lambda d, x=x: louder(x, d), set_up) for x in (0.82, 0.9, 1.11, 1.22)}}


def run_cases(system, tables, truths):
    return {case: summary({b: [score(*r, truths[b]) for r in system(b, change(d), ref(d))] for b, d in tables.items()})
            for case, (change, ref) in CASES.items()}


def knocks(system, healthy):
    """Single knocks in healthy operation, 1 to 3 measurements long: how often a Warning follows, and on how many bearings
    Failing (which stays on). healthy: {bearing: its healthy measurements}."""
    out = {}
    for rows in (1, 2, 3):
        for x in (2, 3, 5, 10):
            warned, failed = [], []
            for b, d in healthy.items():
                places = np.linspace(140, len(d) - 30, min(6, max(1, (len(d) - 170) // 60))).astype(int)
                e = d.copy()
                for k in places:
                    e.loc[k:k + rows - 1, AMPLITUDES] *= x
                for level, _ in system(b, e, set_up(d)):
                    warned += [bool((level[k:k + 12] >= 2).any()) for k in places]
                    failed.append(bool((level == 3).any()))
            out[f"{x} times, {rows} measurement{'s' * (rows > 1)}"] = {"warning_share": float(np.mean(warned)),
                                                                       "failing": f"{sum(failed)} of {len(failed)}"}
    return out


def lasting_rise(system, healthy):
    """A lasting rise of x times in healthy operation: the share of bearings where Warning / Failing is on at the end."""
    out = {}
    for x in (1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.75, 2, 2.25, 2.5, 3):
        last = np.array([level[-1] for b, d in healthy.items() for level, _ in system(b, louder(x, d), set_up(d))])
        out[f"{x} times"] = {"warning_share": float((last >= 2).mean()), "failing_share": float((last == 3).mean())}
    return out


def drops(system, healthy, rows=120, later=90):
    """In healthy operation the readings fall to x times for 120 measurements and then come back (the machine was stopped,
    ran idle, or the sensor was loose): how much of that is shown as Normal, and on how many bearings Warning or worse, and
    Failing, is on 90 measurements after it. Once while the machine is still running in and once after. Stopped: the speed
    reads 1 rpm too."""
    out = {}
    for when, at in (("running in", c.REF_N + c.RUN_IN // 4), ("after running in", c.REF_N + c.RUN_IN)):
        for name, x, rpm in (("stopped", 0.01, 1), ("0.01 times", 0.01, None), ("0.25 times", 0.25, None), ("0.5 times", 0.5, None)):
            normal, after = [], []
            for b, d in healthy.items():
                e = d.copy()
                e.loc[at:at + rows - 1, AMPLITUDES] *= x
                if rpm:
                    e.loc[at:at + rows - 1, ["speed_rpm", "ln_speed"]] = rpm, np.log(rpm)
                if len(d) >= at + rows + later:
                    for level, _ in system(b, e, set_up(d)):
                        normal.append((level[at:at + rows] == 0).mean())
                        after.append(level[at + rows + later - 1])
            on = lambda least: f"{sum(v >= least for v in after)} of {len(after)}"
            out[f"{name}, {when}"] = {"shown_normal_meanwhile": float(np.mean(normal)), "warning_after": on(2), "failing_after": on(3)}
    return out


def ottawa(out, rows):
    """Another rig's recordings: the share of windows called healthy (healthy bearings) and called damaged (damaged ones,
    stage 1 and 2). out: (seeds, rows, 4), each bearing by networks that never saw it."""
    bad, stage = out[:, rows["ds"] == 1, :3].argmax(2) != 0, rows["y"][rows["ds"] == 1]
    return {"healthy_called_healthy": float(1 - bad[:, stage == 0].mean()), "stage_1_called_damaged": float(bad[:, stage == 1].mean()),
            "stage_2_called_damaged": float(bad[:, stage == 2].mean())}


def held_out_outputs(run, cfg, rows):
    X, out = F.network_inputs(rows["L"]), np.full((len(cfg["seeds"]), len(rows["y"]), 4), np.nan)
    for f in cfg["folds"]:
        m = np.isin(rows["bearing"], [f["pad"], *f["ott"]])
        for i, s in enumerate(cfg["seeds"]):
            out[i, m] = I.outputs(I.load(run / "models" / f"{f['pad']}_seed{s}.pt"), X[m])
    return out


# ---------- showing the results ----------

def show(name, cases):
    n = cases["normal"]
    print(f"\n== {name}: failures caught {n['failures_caught']}; health error before / after damage {n['health_error_before']:.1f} / "
          f"{n['health_error_after']:.1f} %")
    for k in ("warning_min_before_end", "failing_min_before_end", "warning_delay_rows", "failing_delay_rows", "health_at_end"):
        print(f"   {k:23s}", {b: [None if v is None else round(v) for v in x] for b, x in n[k].items()})
    for k in ("warning", "failing"):
        print(f"   {k:23s}", ", ".join(f"{m} {100 * n[k][m]:.2f} %" for m in ("accuracy", "precision", "recall", "specificity", "f1")))
    for case, s in cases.items():
        print(f"   {case:40s} caught {s['failures_caught']}, false Failing {s['false_failing']:.1f}, false Warning "
              f"{s['false_warnings']:.1f} times ({s['false_warning_rows']:.0f} measurements), status changes while healthy "
              f"{s['status_changes']:.0f}, Warnings taken back {s['warnings_taken_back']:.1f}")


def timelines(path, truths, levels):
    """levels: {system name: {bearing: levels}}. A strip per system and bearing: taller and redder is worse."""
    import page                                     # sets the fonts and greys
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch
    grey, step = "#d9d9d9", 1.4                     # grey: set-up, and the level -1 "no reading", which is the lists' last
    colors, heights = ["#0aac23", "#fbb315", "#f18a59", "#dc3c3d", grey], [0.25, 0.5, 0.75, 1.0, 0.25]
    fig, axs = plt.subplots(len(truths), 1, figsize=(10, 1.3 * len(truths) + 0.8), layout="constrained", squeeze=False)
    for ax, (b, t) in zip(axs.flat, truths.items()):
        x = t["minutes"] - t["minutes"][-1]
        edge, top = np.r_[x, 2 * x[-1] - x[-2]], step * len(levels)
        for row, per_bearing in enumerate(levels.values()):
            lv, y0 = per_bearing[b], step * (len(levels) - 1 - row)
            ax.broken_barh([(edge[0], edge[c.REF_N] - edge[0])], (y0, heights[0]), color=grey, linewidth=0)
            change = [c.REF_N, *(c.REF_N + 1 + np.flatnonzero(np.diff(lv[c.REF_N:]))), len(lv)]
            for k, end in zip(change, change[1:]):
                ax.broken_barh([(edge[k], edge[end] - edge[k])], (y0, heights[lv[k]]), color=colors[lv[k]], linewidth=0.4)
        for k, fill in ((t["damage"], "white"), (t["fault"], page.INK)):
            ax.plot(x[k:k + 1], [top] * len(x[k:k + 1]), "v", color=page.INK, markerfacecolor=fill, markersize=7, clip_on=False)
        ax.set(yticks=[step * (len(levels) - 1 - r) + 0.3 for r in range(len(levels))], yticklabels=list(levels),
               xlim=(edge[0], edge[-1]), ylim=(-0.05, top))
        ax.set_title(b, loc="left", fontsize=10)
        ax.grid(False)
        ax.spines["left"].set_visible(False)
        ax.tick_params(length=0)
        ax.xaxis.set_major_formatter(lambda v, _: f"{abs(v):.0f}")
    axs.flat[-1].set_xlabel("minutes before the end of the test")
    key = [Patch(color=k, label=n) for k, n in zip([grey, *colors], ("set-up", "Normal", "Anomaly", "Warning", "Failing"))]
    key += [plt.Line2D([], [], marker="v", linestyle="none", color=page.INK, markerfacecolor=f, label=n)
            for f, n in (("white", "damage really starts"), (page.INK, "really faulty"))]
    fig.legend(handles=key, loc="outside upper center", ncols=len(key), handlelength=1.2, columnspacing=1.4)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", type=Path)
    a = ap.parse_args()
    done = sorted(p.parent for p in c.RUNS.glob("*/results.json"))
    if not (a.run or done):
        raise SystemExit("no finished run: train.py first")
    run = (a.run or done[-1]).resolve()
    cfg, rows = json.loads((run / "config.json").read_text()), dict(np.load(c.DATA / "rows.npz"))
    if c.stale(cfg, run.name):
        raise SystemExit(1)
    info, tables = json.loads((c.DATA / "summary.json").read_text())["paderborn"], {b: prep.bearing(b)[0] for b in c.PAD_DEV}
    truths = {b: truth({k: v[rows["bearing"] == b] for k, v in rows.items()}, info[b]) for b in tables}
    healthy = {b: tables[b].iloc[:t["damage"] - c.LABEL_BUF] for b, t in truths.items() if t["damage"] - c.LABEL_BUF >= 170}
    hours = sum(map(healthy_hours, truths.values()))
    systems = {"modelV5": model_v5(run, cfg["seeds"]), "in use": in_use, "simple rule": simple_rule}
    res = {"run": run.name, "healthy_hours": hours,
           "systems": {name: {"cases": run_cases(f, tables, truths), "knocks": knocks(f, healthy), "lasting_rise": lasting_rise(f, healthy),
                              "drops": drops(f, healthy)} for name, f in systems.items()}}
    res["systems"]["modelV5"]["ottawa"] = ottawa(held_out_outputs(run, cfg, rows), rows)
    res["systems"]["in use"]["ottawa"] = ottawa(np.load(c.IN_USE / "val_outputs_int4.npz")["out"], rows)
    (run / "evaluation.json").write_text(json.dumps(res, indent=1) + "\n")
    timelines(run / "timelines.png", truths, {n: {b: systems[n](b, d, set_up(d))[0][0] for b, d in tables.items()} for n in ("in use", "modelV5")})

    print(f"{run.name}: {hours:.0f} hours of healthy operation on {len(tables)} bearings; counts are per seed")
    for name, r in res["systems"].items():
        show(name, r["cases"])
        if "ottawa" in r:
            print("   Ottawa:", ", ".join(f"{k} {100 * v:.0f} %" for k, v in r["ottawa"].items()))
        print("   knocks:", "; ".join(f"{k}: Warning {100 * v['warning_share']:.0f} %, Failing {v['failing']}" for k, v in r["knocks"].items()))
        print("   lasting rise, Warning / Failing on:", "; ".join(f"{k} {100 * v['warning_share']:.0f} / {100 * v['failing_share']:.0f} %"
                                                                for k, v in r["lasting_rise"].items()))
        print("   readings drop for a while:", "; ".join(f"{k}: {100 * v['shown_normal_meanwhile']:.0f} % shown as Normal, then Warning on "
                                                          f"{v['warning_after']}, Failing on {v['failing_after']}" for k, v in r["drops"].items()))
    print(f"\nwritten: {run / 'evaluation.json'}, {run / 'timelines.png'}")


if __name__ == "__main__":
    main()
