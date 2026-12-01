"""End-to-end check of modelV4's live program with the equipment list's ADC format: one Paderborn bearing written as
EVAL-AD7988-1-PMDZ captures (uint16 codes, 96 kSPS, VREF 5 V, ADXL1005 at 5 V, through chain.py), then read by
live.py --sensor exactly as a DAQ program's files would be, and compared with live.py --replay of the recording.

  python modelV4/chainsim/e2e_bom.py --out <scratch folder> [--bearing B03]

Writes <out>/captures/NNNN.npy + NNNN.json (fs, rpm, time), <out>/sensor.json, <out>/sensor.csv, <out>/replay.csv,
and prints the comparison. Nothing is written inside the repo.
"""
import argparse, json, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True

import numpy as np
import pandas as pd
import scipy.io as sio

import config as c
import pipeline as F
import prep
import chain as CH
import build_bom as BB
import paderborn as pb                             # model/

MODEL = c.REPO / "modelV3/export/20261118-230616_A_int4_int4/seed0"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--bearing", default="B03")
    a = ap.parse_args()
    exp, v = a.bearing, BB.VARIANTS["bom96_5v"]
    adc = CH.AD7988(v["vref"], v["vdd"])
    cap = a.out / "captures"
    cap.mkdir(parents=True, exist_ok=True)
    folder = c.PADERBORN_RAW / exp
    table = pb.annotate(pb.load_csvs(folder, exp), pb.META["experiments"].get(exp))
    k = 0
    for path, row in zip(prep.mat_files(folder, exp)[0], table.itertuples()):
        if row.warmup:                              # as live.py's ReplaySource
            continue
        m = sio.loadmat(path, variable_names=["measTime", "accHorizRear_A", ])
        fs = min(F.RESAMPLE, key=lambda n: abs(n - 1 / np.diff(m["measTime"].ravel()).mean()))
        y, _ = CH.analog(m["accHorizRear_A"].ravel() * pb.P["g_per_v"], fs, seed=[int(exp[1:]), k, ord("E")])
        np.save(cap / f"{k:05d}.npy", adc.codes(CH.sample(y, v["fs"])))
        (cap / f"{k:05d}.json").write_text(json.dumps({"fs": v["fs"], "rpm": float(row.speed_rpm),
                                                        "time": row.timestamp.isoformat()}))
        k += 1
    cfg = json.loads((HERE.parent / "sensor_example.json").read_text())       # the shipped AD7988-1 settings
    cfg.update({"folder": {"path": "captures", "poll_s": 0.0, "settle_s": 0.0, "sidecar_required": True,
                           "stop_when_empty": True, "channel": 0},
                "rpm": {"source": "sidecar"}, "temperature": {"source": "none"}})
    (a.out / "sensor.json").write_text(json.dumps(cfg, indent=1))
    live = [sys.executable, str(HERE.parent / "live.py"), "--model", str(MODEL), "--quiet"]
    r1 = subprocess.run(live + ["--sensor", str(a.out / "sensor.json"), "--out", str(a.out / "sensor.csv")],
                        capture_output=True, text=True)
    r2 = subprocess.run(live + ["--replay", str(folder), "--out", str(a.out / "replay.csv")], capture_output=True, text=True)
    for r in (r1, r2):
        print(r.stdout.strip()[-600:], r.stderr.strip()[-1500:])
    s, p = pd.read_csv(a.out / "sensor.csv"), pd.read_csv(a.out / "replay.csv")
    n = min(len(s), len(p))
    first = lambda d, lv: int(np.argmax(d.level >= lv)) if (d.level >= lv).any() else None
    print(json.dumps({"captures_written": k, "rows_sensor": len(s), "rows_replay": len(p),
                      "status_level_same_rows": int((s.level[:n].values == p.level[:n].values).sum()), "rows_compared": n,
                      "first_warning_row": [first(s, 2), first(p, 2)], "first_failing_row": [first(s, 3), first(p, 3)],
                      "max_health_diff_pct": float(np.abs(s.health_shown[:n] - p.health_shown[:n]).max()),
                      "status_class_same_rows": int((s[["out0", "out1", "out2"]].values[:n].argmax(1) ==
                                                     p[["out0", "out1", "out2"]].values[:n].argmax(1)).sum())}, indent=1))


if __name__ == "__main__":
    main()
