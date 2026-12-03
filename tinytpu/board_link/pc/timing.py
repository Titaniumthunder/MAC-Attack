"""Times on this PC, with modelV4's own code: feature extraction for one capture, and the model on one measurement.

  model/.venv/bin/python tinytpu/board_link/pc/timing.py            (needs modelV4's packages: numpy, scipy, pandas, torch)

Prints a Markdown table (median and 95th percentile over --runs runs).
"""
import argparse, platform, subprocess, sys, time
from pathlib import Path

sys.dont_write_bytecode = True                          # importing modelV4/ must not write into it
REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "modelV4"))

import numpy as np
import scipy.io as sio
import torch

import pandas as pd

import config as c                                      # modelV4/
import live
import net as N
import pipeline as F
import sensor

sys.path.insert(0, str(REPO / "modelV4" / "chainsim"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import reference as ref
import board_link
import make_bench_window

EXPORT = REPO / "modelV4/v3/export/20261118-230616_A_int4_int4/seed0"
RECORDING = REPO / "modelV4/base/newdata/B08/vibrationData/data_B08_M00001.mat"       # raw data, not in git


def bench(fn, runs):
    for _ in range(10):                                 # warm-up: filter design caches, first-call overheads
        fn()
    t = np.empty(runs)
    for k in range(runs):
        a = time.perf_counter()
        fn()
        t[k] = time.perf_counter() - a
    return np.median(t), np.percentile(t, 95)


def fmt(s):
    return f"{s * 1e3:.2f} ms" if s >= 1e-3 else f"{s * 1e6:.1f} us"


def cpu():
    try:
        return subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return platform.processor() or platform.machine()


def python_bench(int4, runs):
    """The same window and the same stages as the board's B command, with modelV4's code."""
    codes, rpm, base, prev, raw_py, a0_py, out_py = make_bench_window.values()
    cfg = sensor.load_config(REPO / "modelV4/sensor_board_example.json")
    x16 = codes.astype(np.uint16)

    def features():
        g = sensor.to_g(x16.astype(np.float64), cfg)
        return F.window_features(F.to_42k(g, 96000)[: c.WIN])

    def inputs(f):
        Fm = np.array([np.log(f[f"accA_{n}"]) if lg else f[f"accA_{n}"] for n, lg in c.FEATURES])
        Z, s = ref.zscore(Fm, rpm, base)
        rows = np.vstack([prev, Z])
        return F.network_inputs(rows, np.full(4, s[0]), np.full(4, rpm), F.history(rows), np.full(4, c.HIST))[-1:]

    f = features()
    x = inputs(f)
    t_features, t_model = bench(features, runs)[0], bench(lambda: int4(x), runs)[0]
    t_total = bench(lambda: int4(inputs(features())), runs)[0]
    got = np.array([f[f"accA_{n}"] for n, _ in c.FEATURES])
    return {"us_features": t_features * 1e6, "us_arm": t_model * 1e6, "us_pe": -1, "us_total": t_total * 1e6,
            "diff": float(np.abs(got / raw_py - 1).max()), "in_ok": True,
            "out_ok": bool(np.abs(int4(x)[0] - out_py).max() < 1e-9)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs", type=int, default=300)
    a = ap.parse_args()
    torch.set_num_threads(1)
    rng = np.random.default_rng(0)
    captures = []
    if RECORDING.exists():
        m = sio.loadmat(RECORDING, variable_names=["measTime", "accHorizRear_A"])
        fs = min(F.RESAMPLE, key=lambda n: abs(n - 1 / np.diff(m["measTime"].ravel()).mean()))
        captures.append((f"recorded capture (Paderborn B08, {fs // 1000} kHz)", m["accHorizRear_A"].ravel().astype(float), fs))
    fs = 96000                                          # modelV4/sensor_example.json
    captures.append((f"synthetic capture ({fs // 1000} kHz, as sensor_example.json)", rng.standard_normal(int(1.6 * fs)), fs))
    rows = []
    for label, x, rate in captures:
        assert len(F.to_42k(x, rate)) >= c.WIN, f"{label}: shorter than one 1.6 s window"
        rows.append((f"features: resample to 42 kHz + 7 features, {label}",
                     bench(lambda x=x, rate=rate: F.window_features(F.to_42k(x, rate)[:c.WIN]), a.runs)))
    name, _, _, int4 = live.load_model(EXPORT)          # exactly what live.py runs for this export
    one = rng.uniform(-2, 2, (1, len(c.INPUTS))).astype(np.float32)
    rows.append(("model, INT4: live.py's flow (int4.forward_int), one measurement", bench(lambda: int4(one), a.runs)))
    fp32, t = N.mlp().eval(), torch.from_numpy(one)     # untrained weights: the time does not depend on them
    with torch.no_grad():
        rows.append(("model, FP32: the same 13-32-16-4 network in PyTorch, 1 thread, one measurement", bench(lambda: fp32(t), a.runs)))
    print(f"CPU: {cpu()}; Python {platform.python_version()}, numpy {np.__version__}, torch {torch.__version__}; {a.runs} runs each\n")
    print("| Stage (on the PC) | Median | 95th percentile |\n|---|---|---|")
    for label, (med, p95) in rows:
        print(f"| {label} | {fmt(med)} | {fmt(p95)} |")
    if not RECORDING.exists():
        print("\nNo recorded capture on this computer: synthetic signal only (the time does not depend on the content).")
    print("\nThe speed bench's window in Python (the row beside board_link.py --bench):\n")
    print(board_link.BENCH_HEADER)
    print(board_link.bench_row(f"PC, Python and NumPy ({cpu()})", python_bench(int4, min(a.runs, 100))))


if __name__ == "__main__":
    main()
