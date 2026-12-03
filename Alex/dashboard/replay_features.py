"""Runs modelV4/live.py on a bearing's saved feature table (modelV4/v3/data) instead of the raw recording.

  python Alex/dashboard/replay_features.py B08 | tee Alex/dashboard/live.log

Only the raw-vibration -> features step is skipped; commissioning, detector, INT4 network, status ladder and the
printed lines are live.py's own. Needs numpy, pandas, matplotlib and torch.
"""
import argparse, sys, time, types, warnings
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.dont_write_bytecode = True                      # nothing new inside modelV4/
sys.path.insert(0, str(REPO / "modelV4"))
sys.stdout.reconfigure(line_buffering=True)         # the dashboard reads the lines as they are printed
warnings.filterwarnings("ignore", message=".*encountered in matmul")    # Apple Accelerate noise; checked below

# shortcut: stands in for what only the skipped raw-signal step and the INT8 model use; remove once every computer
# has modelV4/base/requirements.txt installed
try:
    import scipy.signal
except ImportError:
    sc = types.ModuleType("scipy")
    sc.io, sc.signal = types.ModuleType("scipy.io"), types.ModuleType("scipy.signal")
    sc.signal.butter = lambda *a, **k: None         # pipeline.py designs its low-pass at import
    sys.modules.update({"scipy": sc, "scipy.io": sc.io, "scipy.signal": sc.signal})
try:
    import hardware
except ImportError:
    sys.modules["hardware"] = types.ModuleType("hardware")              # INT8 only; the INT4 model never calls it

import numpy as np
import pandas as pd
import config as c
import live

BEARINGS = ["B02", "B03", "B04", "B08", "B09", "B11", "B12"]            # all in the model's final training data

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("bearing", nargs="?", default="B08", choices=BEARINGS)
ap.add_argument("--rate", type=float, default=20.0, help="measurements per second; 0 = as fast as possible")
a = ap.parse_args()

table = pd.read_csv(c.V3 / f"data/paderborn_{a.bearing}.csv", parse_dates=["timestamp"])
table = table[~table.warmup].reset_index(drop=True)
current = {}


class FeatureReplay(live.Source):
    def __init__(self, folder):
        pass

    def read(self):
        for row in table.to_dict("records"):
            current.update({f"accA_{n}": row[f"accA_{n}"] for n, _ in c.FEATURES})
            if a.rate > 0:
                time.sleep(1 / a.rate)
            yield {"samples": np.zeros(c.WIN), "fs": c.FS, "rpm": row["speed_rpm"], "temp_c": row["T1_C"],
                   "time": row["timestamp"]}


live.ReplaySource = FeatureReplay
live.F.to_42k = lambda x, fs: x
live.F.window_features = lambda x: dict(current)
c.HERE = HERE                                       # live.py's own live_status.html lands here, not in modelV4/
results = HERE / f"{a.bearing}_results.csv"
print(f"replay: saved features of recorded bearing {a.bearing}, on this computer, not a live sensor. "
      f"{a.bearing} was in the model's training data, so this is a demo, not an accuracy test.")
sys.argv = ["live.py", "--model", str(c.V3 / "export/20261118-230616_A_int4_int4/seed0"), "--replay", a.bearing,
            "--out", str(results)]
live.main()
assert np.isfinite(pd.read_csv(results).select_dtypes("number").to_numpy()).all(), "non-finite output"
