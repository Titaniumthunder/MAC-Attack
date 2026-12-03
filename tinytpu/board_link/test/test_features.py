"""The C feature chain (fpga_zed/sw/mg_features.h) against modelV4's Python, window by window: raw features, the 13
inputs, the INT4 inputs and the model's outputs. Windows: James's 8 chainsim vectors (bearing B03), synthetic signals,
and, if RECORDINGS_DIR points at the University of Ottawa motor data's "3_MatLab_Data_Files" folder (outside the repo),
one window of every recording put through chainsim's sensor chain to 96 kHz AD7988-1 codes.
usage: test_features.py <features_cli> [<features_cli built another way> ...]"""
import json, os, re, subprocess, sys, tempfile
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "modelV4"))
sys.path.insert(0, str(REPO / "modelV4" / "chainsim"))

import numpy as np
import pandas as pd
from scipy import signal

import config as c
import pipeline as F
import sensor
import int4
import reference as ref
import anomaly_baseline as ab

VEC = REPO / "modelV4/chainsim/spec/testvectors"
N = 153600
NAMES = [n for n, _ in c.FEATURES]
fails = 0


def check(ok, what):
    global fails
    print(f"{'PASS' if ok else 'FAIL'}  {what}", flush=True)
    fails += not ok


def to_codes(volts):
    return np.clip(np.floor(volts / (5.0 / 65536)), 0, 65535).astype(np.uint16)


def synthetic():
    rng = np.random.default_rng(5)
    t = np.arange(N) / 96000
    sine = lambda f, a: to_codes(2.5 + a * np.sin(2 * np.pi * f * t) + 0.001 * rng.standard_normal(N))
    yield "noise, full scale", rng.integers(0, 65536, N).astype(np.uint16)
    yield "noise, a few codes", (32768 + rng.integers(-3, 4, N)).astype(np.uint16)
    for f in (10.0, 999.4, 1000.0, 5000.0, 14999.4, 15000.0, 21000.0, 41000.0):
        yield f"sine {f:g} Hz", sine(f, 0.2)
    x = np.full(N, 32768, np.uint16)
    x[[5, 70000, N - 7]] = (65535, 0, 60000)
    yield "impulses", x
    yield "ramp", np.linspace(0, 65535, N).astype(np.uint16)
    yield "square, rails", np.where((t * 330) % 1 < 0.5, 65535, 0).astype(np.uint16)


def recordings(folder):
    """The University of Ottawa motor recordings (42 kHz, column 0 an accelerometer): real vibration, only to compare
    C with Python. Their level is taken as m/s^2, and the speed given to both sides is made up."""
    import scipy.io as sio
    import chain as CH
    adc = CH.AD7988(5.0, 5.0)
    for k, p in enumerate(sorted(Path(folder).rglob("*.mat"))):
        data = [v for n, v in sio.loadmat(p).items() if not n.startswith("__")][0]
        y, _ = CH.analog(data[: c.WIN + 4200, 0] / 9.80665, c.FS, seed=[9, k], pcb=False)
        codes = adc.codes(CH.sample(y, 96000))
        if len(codes) >= N:
            yield f"recording {p.stem}", codes[:N]


# ---------- the filter constants are scipy's ----------
h = (REPO / "modelV4/chainsim/spec/feature_coeffs.h").read_text()
taps = np.array([float(v) for v in re.search(r"MG_FIR\[321\] = \{(.*?)\};", h, re.S)[1].split(",")])
scipy_taps = signal.firwin(321, 1 / 16, window=("kaiser", 5.0)) * 7
x = np.random.default_rng(1).standard_normal(N)
# the header was generated on another computer: its math library may round a tap one unit in the last place differently
worst = np.abs(taps - scipy_taps).max()
check(len(taps) == 321 and worst < 1e-16 and np.abs(signal.resample_poly(x, 7, 16) - signal.resample_poly(x, 7, 16, window=taps / 7)).max() < 1e-12,
      f"feature_coeffs.h: the 321 taps are scipy's resample_poly(7, 16) filter (largest difference {worst:.1e}, {int((taps != scipy_taps).sum())} taps not bit-equal)")
sos = np.array([float(v) for v in re.findall(r"[-+]?\d+\.?\d*(?:e[-+]?\d+)?", re.search(r"MG_SOS\[4\]\[6\] = \{(.*?)\};", h, re.S)[1])]).reshape(4, 6)
check(np.array_equal(sos, F.LP), "feature_coeffs.h: the 4 biquads are exactly the pipeline's")

# ---------- the windows ----------
items = []
for i in range(4):
    for kind in ("healthy", "late"):
        meta = json.loads((VEC / f"{kind}_{i}.json").read_text())
        items.append((f"chainsim B03 {kind}_{i}", np.fromfile(VEC / f"{kind}_{i}.adc.bin", "<u2"), meta["rpm"]))
rng = np.random.default_rng(2)
items += [(n, x, float(rng.uniform(750, 3000))) for n, x in synthetic()]
if os.environ.get("RECORDINGS_DIR"):
    items += [(n, x, float(rng.uniform(750, 3000))) for n, x in recordings(os.environ["RECORDINGS_DIR"])]
else:
    print("      RECORDINGS_DIR not set: no extra real recordings in this run")

cfg = sensor.load_config(REPO / "modelV4/sensor_board_example.json")
rows = []
for label, codes, rpm in items:
    y = F.to_42k(sensor.to_g(codes.astype(np.float64), cfg), 96000)[: c.WIN]
    rows.append({**F.window_features(y), "ln_speed": np.log(rpm), "speed_rpm": rpm})
d = pd.DataFrame(rows)
Fm = np.column_stack([np.log(d[f"accA_{n}"]) if lg else d[f"accA_{n}"] for n, lg in c.FEATURES])
base = ref.fit_baseline(Fm[:40], d.speed_rpm.to_numpy()[:40])      # a baseline with the speed term, from these windows
mb = F.baseline(d.iloc[:40], np.array(c.SIGMA_FLOOR))
s, Z = ab.score(d, mb)
X = F.network_inputs(Z, s, d.speed_rpm, F.history(Z), np.full(len(d), c.HIST))
q = json.loads((c.V3 / "export/20261118-230616_A_int4_int4/seed0/quant4.json").read_text())
m = {"mu": np.array(q["mu"]), "sd": np.array(q["sd"]), "s_a": np.array(q["s_a"]), "hmax": q["hmax"], "hshift": q["hshift"],
     "layers": [{k: np.array(L[k]) for k in ("W", "s_w", "b", "corr")} for L in q["layers"]]}
A, _, O = int4.forward_int(X.astype(np.float64), m)
py_raw = d[[f"accA_{n}" for n in NAMES]].to_numpy()

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    B_ = base["B"] if base["speed"] else np.vstack([base["B"], np.zeros(7)])
    (tmp / "base.txt").write_text(" ".join([str(int(base["speed"]))] + [repr(float(v)) for v in np.concatenate([B_[0], B_[1], base["sigma"]])]))
    args = [str(tmp / "base.txt")]
    for k, (label, codes, rpm) in enumerate(items):
        path = tmp / f"w{k}.bin"
        codes.astype("<u2").tofile(path)
        args += [repr(float(rpm)), str(path)]
    runs = []
    for cli in sys.argv[1:]:
        out = subprocess.run([cli] + args, capture_output=True, text=True, check=True).stdout.split("\n")
        got = {tag: np.array([[float(v) for v in t.split()[1:]] for t in out if t.startswith(tag + " ")]) for tag in "FXAO"}
        runs.append((Path(cli).name, got))

for name, got in runs:
    print(f"\n{name}: {len(items)} windows ({sum(n.startswith('recording ') for n, *_ in items)} from the Ottawa motor recordings)")
    rel = np.abs(got["F"] - py_raw) / np.maximum(np.abs(py_raw), 1e-300)
    print("| Feature | largest difference from Python | relative | window |\n|---|---|---|---|")
    for j, n in enumerate(NAMES):
        k = int(rel[:, j].argmax())
        print(f"| {n} | {np.abs(got['F'][:, j] - py_raw[:, j]).max():.2e} | {rel[:, j].max():.2e} | {items[k][0]} |")
    check(rel.max() < 1e-9, f"{name}: features within 1e-9 relative of Python (largest {rel.max():.1e})")
    differ = int((got["X"].astype(np.float32) != X).sum())
    check(len(got["A"]) == len(items) and np.array_equal(got["A"].astype(int), A),
          f"{name}: INT4 inputs identical on all {len(items)} windows ({int((got['A'].astype(int) != A).sum())} differ); "
          f"float32 inputs that differ: {differ} of {X.size}")
    out_diff = np.abs(got["O"] - O).max()
    check(out_diff < 1e-9, f"{name}: model outputs within 1e-9 of Python's (largest {out_diff:.1e})")

# James's vectors carry their own Python values (codes read at mid step, +0.5: the same after the mean is removed)
want = np.array([[json.loads((VEC / f"{kind}_{i}.json").read_text())["features_raw_g"][n] for n in NAMES]
                 for i in range(4) for kind in ("healthy", "late")])
worst = np.abs(runs[0][1]["F"][:8] / want - 1).max()
check(worst < 1e-10, f"the 8 chainsim test vectors' stored features: within {worst:.1e} relative")
if len(runs) > 1:
    for name, got in runs[1:]:
        same = {t: bool(np.array_equal(got[t], runs[0][1][t])) for t in "FXAO"}
        print(f"      {name} against {runs[0][0]}: bit-identical features {same['F']}, inputs {same['X']}, INT4 inputs {same['A']}, "
              f"outputs {same['O']}; largest feature difference {np.abs(got['F'] / runs[0][1]['F'] - 1).max():.1e} relative")
print(f"\n{'ALL FEATURE TESTS PASSED' if not fails else f'FAILED: {fails} check(s)'}")
sys.exit(fails != 0)
