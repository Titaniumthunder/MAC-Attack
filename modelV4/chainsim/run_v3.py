"""modelV3 (FP32 run and INT4 run, integer flow) on every simulated chain variant, with the same numbers as modelV3's
README: end stages caught, healthy rows alarmed, minutes before the end, health MAE, Ottawa.

  python modelV4/chainsim/run_v3.py                         every variant in data/, plus the original data
  python modelV4/chainsim/run_v3.py --runs <runA> <runB>    other runs (e.g. a modelV4 retrain on simulated data)

Validation folds only, as modelV3: each held-out bearing is scored by the networks that never saw it (7 bearings x 3
seeds). The baseline (z-scores, detector, threshold) is refitted on each variant's own data, as commissioning on our
sensor would. Writes results/<tag>.json and results/comparison.md.
"""
import argparse, json, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True

import numpy as np
import torch

import config as c
import evaluate as E
import int4 as I
import net as N
import pipeline as F

V3 = c.REPO / "modelV3"
RUNS = {"FP32": V3 / "runs/20261118-230326_A_fp32", "INT4": V3 / "runs/20261118-230616_A_int4"}
RES = HERE / "results"


def outputs(run, rows, folds, int4=False):
    """val_outputs as train.py / hardware_int4.py make them, for any rows: (seeds, rows, 4)."""
    cfg = json.loads((run / "config.json").read_text())
    hist = max(cfg["history"], 1)
    X = F.network_inputs(rows["Z"], rows["s"], rows["rpm"], rows["M"], np.full(len(rows["y"]), hist))
    out = np.full((len(cfg["seeds"]), len(X), 4), np.nan)
    for f in folds:
        every = np.isin(rows["bearing"], [f["pad"], *f["ott"]])
        for i, seed in enumerate(cfg["seeds"]):
            net = N.load(run / "models" / f"{f['pad']}_seed{seed}.pt", cfg)
            if int4:
                assert cfg.get("int4"), "INT4 outputs need an --int4 run"
                out[i, every] = I.forward_int(X[every], I.integer_model(net))[2]
            else:
                with torch.no_grad():
                    out[i, every] = net(torch.tensor(X[every])).numpy()
    return out, cfg["seeds"]


def score(rows, folds, out):
    P, O = {}, []
    for i in range(len(out)):
        for f in folds:
            b = f["pad"]
            m = rows["bearing"] == b
            r = {k: v[m] for k, v in rows.items()}
            e = E.paderborn_eval(r, out[i][m])
            lv, mins = e["_series"]["level"], r["minutes"]
            mon = r["k"] >= c.REF_N                 # after the baseline
            w = np.flatnonzero((lv >= 2) & mon)
            e["warning_min_before_end"] = float(mins[-1] - mins[w[0]]) if len(w) else None
            e["healthy_rows_warning"] = int(((lv >= 2) & (r["y"] == 0)).sum())
            del e["_series"]
            P.setdefault(b, []).append(e)
        O.append(E.ottawa_eval(rows, out[i]))
    flat = sum(P.values(), [])
    mean = lambda k: float(np.mean([e[k] for e in flat]))
    return {
        "end_stages_caught": f"{sum(e['end_caught'] for e in flat)}/{len(flat)}",
        "healthy_rows_failing": f"{sum(e['healthy_rows_alarmed'] for e in flat)}/{sum(e['healthy_rows'] for e in flat)}",
        "healthy_rows_warning": f"{sum(e['healthy_rows_warning'] for e in flat)}/{sum(e['healthy_rows'] for e in flat)}",
        "health_mae_before_after_onset": [round(mean("health_mae_before_onset"), 1), round(mean("health_mae_after_onset"), 1)],
        "failing_min_before_end": {b: [None if e["failing_min_before_end"] is None else round(e["failing_min_before_end"])
                                       for e in es] for b, es in P.items()},
        "warning_min_before_end": {b: [None if e["warning_min_before_end"] is None else round(e["warning_min_before_end"])
                                       for e in es] for b, es in P.items()},
        "ottawa_healthy_called_healthy": round(float(np.mean([o["healthy_called_healthy"] for o in O])), 3),
        "ottawa_damaged_called_faulty": round(float(np.mean([o["damaged_called_faulty"] for o in O])), 3),
        "ottawa_health_pct_by_stage": np.round(np.mean([o["health_pct_by_stage"] for o in O], axis=0), 0).tolist(),
        "per_bearing": P}


def table(results):
    """results: {tag: {model: summary}} -> markdown, one row per (tag, model)."""
    bears = c.PAD_DEV
    head = ("| Data | Model | End stages | Healthy rows Failing | Healthy rows Warning | Health MAE before / after | "
            "Ottawa H->H / D->F | Ottawa health % (H/D/F) | " + " | ".join(f"Failing min {b}" for b in bears) + " |")
    lines = [head, "|" + "---|" * (8 + len(bears))]
    for tag, by in results.items():
        for model, s in by.items():
            fm = [", ".join("-" if v is None else str(v) for v in s["failing_min_before_end"][b]) for b in bears]
            lines.append(f"| {tag} | {model} | {s['end_stages_caught']} | {s['healthy_rows_failing']} | "
                         f"{s['healthy_rows_warning']} | {s['health_mae_before_after_onset'][0]} / "
                         f"{s['health_mae_before_after_onset'][1]} % | {s['ottawa_healthy_called_healthy']:.2f} / "
                         f"{s['ottawa_damaged_called_faulty']:.2f} | "
                         f"{' / '.join(str(int(v)) for v in s['ottawa_health_pct_by_stage'])} | " + " | ".join(fm) + " |")
    return "\n".join(lines) + "\n"


def data_sets(only=None):
    sets = {"original": (V3 / "data")}
    for d in sorted((HERE / "data").iterdir()) if (HERE / "data").exists() else []:
        if (d / "rows.npz").exists():
            sets[d.name] = d
    return {k: v for k, v in sets.items() if not only or k in only}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="*", help="data sets (default: all)")
    ap.add_argument("--runs", nargs=2, type=Path, metavar=("FP32_RUN", "INT4_RUN"), help="default: modelV3's two runs")
    ap.add_argument("--tag", default="modelV3")
    a = ap.parse_args()
    runs = {"FP32": a.runs[0], "INT4": a.runs[1]} if a.runs else RUNS
    results = {}
    for name, folder in data_sets(a.only).items():
        rows = dict(np.load(folder / "rows.npz"))
        folds = json.loads((folder / "folds.json").read_text())
        results[name] = {}
        for model, run in runs.items():
            out, _ = outputs(run, rows, folds, int4=model == "INT4")
            results[name][f"{a.tag} {model}"] = s = score(rows, folds, out)
            print(f"{name:14s} {a.tag} {model}: end {s['end_stages_caught']}, healthy Failing {s['healthy_rows_failing']}, "
                  f"Warning {s['healthy_rows_warning']}, MAE {s['health_mae_before_after_onset']}, Ottawa "
                  f"{s['ottawa_healthy_called_healthy']}/{s['ottawa_damaged_called_faulty']}, B12 Failing min "
                  f"{s['failing_min_before_end']['B12']}", flush=True)
        c.writable(RES / f"{a.tag}_{name}.json").write_text(json.dumps(results[name], indent=1, default=float) + "\n")
    c.writable(RES / f"comparison_{a.tag}.md").write_text(table(results))
    print(table(results))


if __name__ == "__main__":
    main()
