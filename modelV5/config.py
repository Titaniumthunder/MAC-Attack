"""Constants, paths and the two rules every modelV5 script relies on: modelV4/ (and the original model code in
modelV4/base) is read-only, and locked test bearings are refused."""
import json, sys
from pathlib import Path

sys.dont_write_bytecode = True                      # importing modelV4/base code must not create a __pycache__ there

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
V4 = REPO / "modelV4"                               # read-only for modelV5
MODEL = V4 / "base"                                 # the original model/ code and results
V3 = V4 / "v3"                                      # the model in use today (modelV3 INT4), to compare against
sys.path.insert(0, str(MODEL))                      # that code is imported, never copied or edited

RAW = V4 / "rawdata"                                # gitignored; shared with modelV4 (read only)
PADERBORN_RAW = RAW / "paderborn"                   # one folder per bearing: B02, B03, ...
OTTAWA_RAW = RAW / "ottawa" / "3_MatLab_Raw_Data_Files (.mat)"
PACKED_RAW = HERE / "rawdata" / "paderborn"         # gitignored; downloaded later, one file per bearing (fresh_test.py)
DATA, RUNS, EXPORT = (HERE / n for n in ("data", "runs", "export"))
FROZEN = HERE / "frozen.json"                       # would unlock the locked bearings; nothing writes it yet

# ---------- signal and features (as modelV4) ----------
FS, CUTOFF, WIN = 42000, 15000, 67200               # Hz, Hz, samples (1.6 s)
FEATURES = [("rms", True), ("peak", True), ("kurt", False), ("crest", False),
            ("band_10_1k", True), ("band_1k_5k", True), ("band_5k_15k", True)]      # (name, take the log)
BANDS = {"band_10_1k": (10, 1000), "band_1k_5k": (1000, 5000), "band_5k_15k": (5000, 15000)}

# ---------- set-up: the machine's own healthy level ----------
REF_N = 100                                         # measurements that set the healthy level
STEP_D = 3.0                                        # a step inside them restarts the set-up (pipeline.commission)
RUN_IN = 200                                        # for so many measurements more the level may get quieter (warming up,
QUIET_N, QUIET_X = 100, 2 ** -0.5                   # running in): it follows the lowest median of QUIET_N measurements so far,
                                                    # down to 0.71 of the set-up's. If the machine only ran idle then, normal
                                                    # work looks 1.41 times louder: perhaps a Warning, never Failing
SILENT_X = 1 / 3                                    # a measurement under a third of the set-up's rms or speed does not count:
                                                    # the machine stands still, or a sensor is loose or dead
SLOW_X = 0.9                                        # speeds under 0.9 of the set-up's slowest are taken as that: the correction
                                                    # for speed is fitted on faster ones and says nothing about them

# ---------- network inputs: how much louder than healthy ----------
RISE_FEATURES = ["rms", "band_10_1k", "band_1k_5k", "band_5k_15k"]
LOUD = [0, 2, 3]                                    # of those, the ones labels use (rms, 1-5 kHz, 5-15 kHz)
SPANS = (1, 4, 32)                                  # now, and the average of the last 4 and 32 measurements
RISE_UNIT = 0.1                                     # input 1 = about 10 % louder (ln units), before slog
INPUTS = [f"{n}_{s}" for s in SPANS for n in RISE_FEATURES]

# ---------- status and health display (pipeline.status) ----------
WARN_K, WARN_W, WARN_CLEAR = 6, 8, 60               # Warning: 6 of the last 8 not healthy; off after 60 healthy in a row
FAIL_N = 3                                          # Failing: called faulty 3 in a row; stays on
HEALTH_MED = 9                                      # health shown: median of the last 9, never rising

# ---------- training labels: judged with hindsight, in times louder than healthy (pipeline.labels) ----------
LABEL_WIN = 31                                      # centred running median, so a burst that goes away does not count
START_X, DEV_X, FAULT_X = 1.25, 2 ** 0.5, 2.0       # a rise that lasts: damage starts, developing (+3 dB), faulty (+6 dB)
LABEL_BUF, MIN_DEV = 20, 20                         # no label 20 rows before the start; developing needs 20 rows
HEALTH_X = (1.4, 2.0, 8.0)                          # health 100 % up to 1.4x, 50 % at 2x, 0 % at 8x

# ---------- simulated faults for training (simulate.py) ----------
SIM_X = ((1.0, 1.4), (1.6, 1.9), (2.1, 12.0))       # times louder: healthy, developing, faulty
SIM_LONG, SIM_ROWS = 0.5, 64                        # half the rises started long ago, the others up to 64 rows ago
SIM_KNOCK, KNOCK_X = 0.3, (1.5, 12.0)               # share of the simulated healthy rows that had a passing knock, how loud
KNOCK_ROWS, KNOCK_AGO = 8, 31                       # the knock lasted up to 8 rows and ended up to 31 rows ago
JITTER = 0.05                                       # 5 % random error on every feature (a healthy level is never exact)

# ---------- network and training ----------
HIDDEN, STEPS, QUICK_STEPS, LR, WD, SEEDS = (16, 8), 8000, 400, 1e-3, 0.01, (0, 1, 2)
BATCH = 24                                          # x 4: real and simulated rows, for the status and the health output
PRIOR = (0.65, 0.15, 0.20)                          # healthy / developing / faulty share of the status rows
HEALTH_W = 4.0                                      # weight of the health loss
# INT4 for Tiny-TPU Version 1 (int4.py): FP32 for the first QAT_START of the steps, then INT4 fake quantization, with each
# layer's activation scale starting at the CALIB_PCT percentile of its |input| / 7 on the training rows.
QAT_START, CALIB_PCT = 0.5, 99.0

# ---------- only to score the model in use (evaluate.py): modelV3's INT4 network with modelV4's detector rules ----------
IN_USE = V3 / "runs/20261118-230616_A_int4"
SIGMA_FLOOR = (0.04, 0.08, 0.04, 0.29, 0.07, 0.05, 0.056)

# ---------- bearings ----------
PAD_DEV = ["B02", "B03", "B04", "B08", "B09", "B11", "B12"]
PAD_LOCKED = sorted(json.loads((MODEL / "results/splits/splits.json").read_text())["split"]["test"].values())
OTT_TYPE = {n: t for t, ns in {"inner": range(1, 6), "outer": range(6, 11), "ball": range(11, 16),
                               "cage": range(16, 21)}.items() for n in ns}
OTT_LOCKED = [4, 7, 15, 19]     # random.Random(20261110).choice per fault type; 1 and 10 were not eligible (seen)
OTT_DEV = [n for n in OTT_TYPE if n not in OTT_LOCKED]


def assert_unlocked(bearings):
    """Refuses a locked bearing (Paderborn "B06", Ottawa 4 or "U04", any letter case) unless frozen.json exists."""
    def locked(b):
        s = str(b).strip().upper()
        return s in PAD_LOCKED or (s.lstrip("U").isdigit() and int(s.lstrip("U")) in OTT_LOCKED)
    if isinstance(bearings, str):
        raise TypeError("pass a list of bearings")
    bad = sorted(str(b) for b in bearings if locked(b))
    if bad and not FROZEN.exists():
        raise RuntimeError(f"{bad} are locked test bearings: freeze a model first")


def writable(path):
    """For outputs whose folder may not exist yet; refuses anything under modelV4/ (modelV5 reads it, never changes it)."""
    path = Path(path).resolve()
    if V4 in path.parents or path == V4:
        raise RuntimeError(f"refusing to write under {V4.name}/: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def rows_sha256():
    """Fingerprint of the prepared data: a run is only evaluated or exported against the data it was trained on.
    Hashes the arrays, not the file, so running prep.py again on unchanged data gives the same fingerprint."""
    import hashlib
    import numpy as np
    h, rows = hashlib.sha256(), np.load(DATA / "rows.npz")
    for k in sorted(rows.files):
        h.update(k.encode() + np.ascontiguousarray(rows[k]).tobytes())
    return h.hexdigest()


def stale(run_cfg, name):
    """True (with a message) if prep.py has rebuilt the data since this run was trained."""
    if run_cfg.get("rows_sha256") != rows_sha256():
        print(f"{name}: skipped, prep.py has rebuilt the data since this run was trained")
        return True
    return False
