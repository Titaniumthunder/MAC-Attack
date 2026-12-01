"""How many healthy measurements the startup baseline needs: modelV3 (FP32 and INT4) on one chain variant, with the
commissioning reference shortened or lengthened from REF_N = 100.

  python modelV4/chainsim/baseline_size.py --variant adc16 [--sizes 20 30 50 75 100 150]

For a fair comparison every size is scored on the same rows, by measurement id: the 50 rows right after the standard
100-row reference (rows 100-149, the rows modelV3's evaluation counts as healthy). A false alarm is a Warning or a
Failing there (sizes above 100 use those rows as reference, so they get no false-alarm count). Also counted: a
Failing raised more than 30 minutes before the bearing's sustained onset under the standard reference ("premature").
End stages and minutes before the end as run_v3.py. The networks are modelV3's validation networks
(each bearing scored by the ones that never saw it). Writes results/baseline_size_<variant>.json.
"""
import argparse, json, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True

import numpy as np
import pandas as pd

import config as c
import pipeline as F
import build as B
import run_v3 as R
import anomaly_baseline as ab                      # model/

NAMES = F.NAMES


def commission(d):
    """pipeline.commission with the step search scaled to the reference length (k = 20 .. 80 for 100 rows, the
    pipeline's own range; n/5 .. 4n/5 otherwise). In this study only; pipeline.py is unchanged."""
    n, start, Ds = c.REF_N, 0, []
    lo = max(5, n // 5)
    while len(d) >= start + n:
        ref = d.iloc[start:start + n]
        Z = ab.score(ref, F.baseline(ref))[1]
        D, k = max((abs(r[k:].mean() - r[:k].mean()) / np.sqrt((r[:k].var() * k + r[k:].var() * (len(r) - k)) / len(r)), k)
                   for r in (Z[:, NAMES.index("rms")], Z[:, NAMES.index("band_1k_5k")]) for k in range(lo, n - lo + 1))
        Ds.append(float(D))
        if D <= c.STEP_D:
            return start, Ds
        start += k
    return None, Ds


F.commission = commission


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", default="adc16")
    ap.add_argument("--sizes", nargs="*", type=int, default=[20, 30, 50, 75, 100, 150])
    a = ap.parse_args()
    d = HERE / "data" / a.variant
    tables = {b: pd.read_csv(d / f"paderborn_{b}.csv", parse_dates=["timestamp"]) for b in c.PAD_DEV}
    folds = [{"pad": f["pad"], "ott": []} for f in json.loads((d / "folds.json").read_text())]
    std, _ = B.rows_for(tables, None)
    onset_min = {b: float(std["minutes"][(std["bearing"] == b) & std["post"]][0]) for b in c.PAD_DEV}
    healthy_mid = {b: set(std["mid"][(std["bearing"] == b) & (std["k"] >= 100) & (std["k"] < 150)].tolist()) for b in c.PAD_DEV}
    res = {}
    for n in a.sizes:
        rows, info = B.rows_for(tables, None, ref_n=n)
        res[n] = {"reference_minutes": {b: round(float(np.median(np.diff(t.timestamp[~t.warmup].iloc[:n + 1])
                                                               .astype("timedelta64[s]").astype(float)) * n / 60))
                                        for b, t in tables.items()}}
        for model, run in R.RUNS.items():
            out, seeds = R.outputs(run, rows, folds, int4=model == "INT4")
            fa_rows = fa_runs = fail_rows = caught = tot = mon = early = 0
            fail_min = {}
            for i in range(len(seeds)):
                for b in c.PAD_DEV:
                    m = rows["bearing"] == b
                    r = {k: v[m] for k, v in rows.items()}
                    e = R.E.paderborn_eval(r, out[i][m])
                    lv = e["_series"]["level"]
                    pre = (r["k"] >= n) & np.isin(r["mid"], list(healthy_mid[b]))
                    fa = (lv >= 2) & pre
                    fa_rows += int(fa.sum())
                    fail_rows += int(((lv == 3) & pre).sum())
                    fa_runs += int(fa.any())
                    mon += int(pre.sum())
                    first = e["failing_row"]
                    early += int(first is not None and r["minutes"][first] < onset_min[b] - 30)
                    caught += e["end_caught"]
                    tot += 1
                    fail_min.setdefault(b, []).append(None if e["failing_min_before_end"] is None
                                                      else round(e["failing_min_before_end"]))
            res[n][model] = {"healthy_rows_warning_or_failing": f"{fa_rows}/{mon}", "healthy_rows_failing": f"{fail_rows}/{mon}",
                             "bearing_seeds_with_a_false_alarm": f"{fa_runs}/{tot}", "premature_failing": f"{early}/{tot}",
                             "end_stages_caught": f"{caught}/{tot}", "failing_min_before_end": fail_min,
                             "reference_start_rows": {b: i["reference_start"] for b, i in info.items()}}
            print(n, model, res[n][model]["healthy_rows_warning_or_failing"], res[n][model]["healthy_rows_failing"],
                  res[n][model]["bearing_seeds_with_a_false_alarm"], "premature", res[n][model]["premature_failing"],
                  res[n][model]["end_stages_caught"], fail_min, flush=True)
    c.writable(HERE / "results" / f"baseline_size_{a.variant}.json").write_text(json.dumps(res, indent=1) + "\n")


if __name__ == "__main__":
    main()
