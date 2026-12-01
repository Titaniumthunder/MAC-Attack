"""The feature chain written out the way the C code on the ARM should do it, step by step, with no scipy at run time.
It is the executable form of FEATURE_SPEC.md: every function here is one section of the spec, and check() proves it
gives the same numbers as modelV4's pipeline (pipeline.py + anomaly_baseline.py + int4.py) on real captures.

  python modelV4/chainsim/reference.py            check against the pipeline, write spec/coeffs.json + spec/feature_coeffs.h

Constants that the C code needs (the resampling FIR, the Butterworth sections and their initial state) are generated
here once with scipy and written to spec/; the C code only reads them.
"""
import json, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True

import numpy as np
from scipy import signal

import config as c

SPEC = HERE / "spec"
FS_OUT, N = 42000, 67200                            # samples per window after resampling (1.6 s)
RATES = {128000: (21, 64), 64000: (21, 32), 96000: (7, 16), 192000: (7, 32)}     # ADC rate -> (up, down)
BAND_BINS = {name: (int(np.ceil(lo * N / FS_OUT)), int(np.ceil(hi * N / FS_OUT)) - 1) for name, (lo, hi) in c.BANDS.items()}


# ---------- constants (generated once, written to spec/) ----------

def fir(up, down):
    """resample_poly's filter: firwin(2 * 10 * max + 1, 1 / max, Kaiser beta 5) times up."""
    m = max(up, down)
    return signal.firwin(2 * 10 * m + 1, 1.0 / m, window=("kaiser", 5.0)) * up


SOS = signal.butter(8, c.CUTOFF, fs=FS_OUT, output="sos")      # 4 biquads: b0 b1 b2 a0(=1) a1 a2
ZI = signal.sosfilt_zi(SOS)                                     # per section, the state of a unit step at rest
PADLEN = 3 * (2 * len(SOS) + 1)                                 # 27 (sosfiltfilt's default; no section has b2 = 0)


# ---------- 1. resample to 42 kHz ----------

def resample(x, fs):
    """x: one capture in g at the ADC rate. DC removed (mean of the capture), then
    y[j] = sum_n x[n] * h[down*j + H - up*n], 0 <= down*j + H - up*n <= 2H, H = 10 * max(up, down), j = 0 .. N-1."""
    x = np.asarray(x, float)
    x = x - x.mean()
    up, down = RATES[fs]
    h = fir(up, down)
    H = (len(h) - 1) // 2
    n_out = (len(x) * up + down - 1) // down
    y = np.zeros(n_out)
    for j in range(n_out):                          # C: for each output, the input samples whose tap index is in range
        n_lo = max(0, -(-(down * j - H) // up))     # ceil((down j - H) / up)
        n_hi = min(len(x) - 1, (down * j + H) // up)
        n = np.arange(n_lo, n_hi + 1)
        y[j] = np.dot(x[n], h[down * j + H - up * n])
    return y


# ---------- 2. zero-phase 15 kHz low-pass ----------

def biquads(x, zi):
    """Direct form II transposed, section after section (scipy.signal.sosfilt):
       y = b0 x + z1;  z1 = b1 x - a1 y + z2;  z2 = b2 x - a2 y."""
    y = np.array(x, float)
    for (b0, b1, b2, _, a1, a2), (z1, z2) in zip(SOS, zi):
        out = np.empty_like(y)
        for k, v in enumerate(y):
            o = b0 * v + z1
            z1 = b1 * v - a1 * o + z2
            z2 = b2 * v - a2 * o
            out[k] = o
        y = out
    return y


def lowpass(x):
    """sosfiltfilt: odd extension by PADLEN at both ends, forward pass started at ZI * first sample, backward pass
    started at ZI * the last forward output, extension removed."""
    p = PADLEN
    ext = np.concatenate([2 * x[0] - x[p:0:-1], x, 2 * x[-1] - x[-2:-p - 2:-1]])
    y = biquads(ext, ZI * ext[0])
    y = biquads(y[::-1], ZI * y[-1])[::-1]
    return y[p:-p]


# ---------- 3. window features ----------

def features(x):
    """x: the N = 67200 samples of lowpass(resample(...)). Returns the 7 raw features in g, then the 7 model values
    (ln of rms, peak and the three bands; kurtosis and crest as they are)."""
    d = x - x.mean()
    rms = np.sqrt(np.mean(d * d))
    peak = np.max(np.abs(d))
    kurt = np.mean(d ** 4) / rms ** 4
    crest = peak / rms
    P = np.abs(np.fft.rfft(d)) ** 2                 # N = 67200-point real FFT, no window (rectangular), no scaling
    band = {k: np.sqrt(2 * P[lo:hi + 1].sum()) / N for k, (lo, hi) in BAND_BINS.items()}
    raw = [rms, peak, kurt, crest, band["band_10_1k"], band["band_1k_5k"], band["band_5k_15k"]]
    return np.array(raw), np.array([np.log(v) if lg else v for v, (_, lg) in zip(raw, c.FEATURES)])


# ---------- 4. baseline (commissioning) and z-scores ----------

def fit_baseline(Fref, rpm_ref):
    """Fref: the reference rows' 7 model values (REF_N x 7). Least squares per feature on [1, ln rpm] if the reference
    speed varied (sample std of ln rpm > 0.02), else on [1] (the mean). sigma = population std of the residuals, at least
    SIGMA_FLOOR. tau = 99th percentile (linear interpolation) of the reference rows' scores."""
    lr = np.log(rpm_ref)
    speed = lr.std(ddof=1) > 0.02                   # pandas' std: sample standard deviation
    X = np.column_stack([np.ones(len(lr)), lr]) if speed else np.ones((len(lr), 1))
    B = np.linalg.lstsq(X, Fref, rcond=None)[0]
    R = Fref - X @ B
    sigma = np.maximum(np.where(R.std(axis=0) > 1e-12, R.std(axis=0), 1.0), c.SIGMA_FLOOR)
    base = {"speed": bool(speed), "B": B, "sigma": sigma}
    base["tau"] = float(np.percentile(zscore(Fref, rpm_ref, base)[1], 99))
    return base


def zscore(Fm, rpm, base):
    lr = np.log(np.atleast_1d(rpm))
    X = np.column_stack([np.ones(len(lr)), lr]) if base["speed"] else np.ones((len(lr), 1))
    Z = (np.atleast_2d(Fm) - X @ base["B"]) / base["sigma"]
    return Z, np.sqrt((Z ** 2).mean(axis=1))


# ---------- 5. network inputs and INT4 ----------

HIST_IDX = [[n for n, _ in c.FEATURES].index(k) for k in c.HIST_FEATURES]     # rms, band_1k_5k, band_5k_15k, kurt


def inputs(Z_hist, s, rpm):
    """Z_hist: this row's z (last) and up to HIST - 1 = 3 rows before it, oldest first (fewer at the start of the
    baseline). 13 inputs = slog of [z (7), 3 ln max(s, 1e-6), mean of the history rows' z for HIST_FEATURES (4),
    4 ln(rpm / 2000)]; slog(v) = sign(v) ln(1 + min(|v|, 10^4))."""
    m = np.asarray(Z_hist)[-c.HIST:][:, HIST_IDX].mean(axis=0)
    raw = np.concatenate([Z_hist[-1], [3 * np.log(max(s, 1e-6))], m, [4 * np.log(rpm / 2000)]])
    return (np.sign(raw) * np.log1p(np.minimum(np.abs(raw), 1e4))).astype(np.float32)   # float32, as the pipeline


def int4_inputs(x, q):
    """q: quant4.json. a0 = clip(rint(((x - mu) / sd) / s_a[0]), -7, 7), rint = round half to even."""
    return np.clip(np.rint(((x - np.array(q["mu"])) / np.array(q["sd"])) / q["s_a"][0]), -7, 7).astype(int)


def network(a0, q):
    """int4.forward_from_a0 for one row, in the host's order of operations."""
    a = a0
    for l, L in enumerate(q["layers"]):
        W = np.array(L["W"])
        acc = W @ a                                 # on the PE: exact, |acc| <= 49 * K
        z = (acc + np.array(L["corr"])) * q["s_a"][l] * np.array(L["s_w"]) + np.array(L["b"])
        if l + 1 < len(q["layers"]):
            a = np.clip(np.rint(np.maximum(z, 0.0) / q["s_a"][l + 1]), 0, q["hmax"]).astype(int) - q["hshift"]
    return z


# ---------- constants to files, and the check ----------

ADC_FS = 96000                                      # the AD7988-1 Pmod at 96 kSPS (BOM; it tops out at 100 kSPS)


def write_constants(fs=ADC_FS):
    SPEC.mkdir(exist_ok=True)
    up, down = RATES[fs]
    h = fir(up, down)
    d = {"fs_adc": fs, "up": up, "down": down, "fir_half_len": (len(h) - 1) // 2, "fir": h.tolist(),
         "other_rates_up_down": {str(k): v for k, v in RATES.items()},
         "sos": SOS.tolist(), "sos_zi": ZI.tolist(), "filtfilt_padlen": PADLEN, "n": N, "fs": FS_OUT,
         "band_bins_inclusive": BAND_BINS, "sigma_floor": list(c.SIGMA_FLOOR), "ref_n": c.REF_N, "hist": c.HIST}
    (SPEC / "coeffs.json").write_text(json.dumps(d, indent=1) + "\n")
    f = lambda v: ", ".join(f"{x:.17g}" for x in np.ravel(v))
    hdr = ["/* Generated by modelV4/chainsim/reference.py: constants of FEATURE_SPEC.md. Do not edit. */",
           "#ifndef MG_FEATURE_COEFFS_H", "#define MG_FEATURE_COEFFS_H", "",
           f"#define MG_FS_ADC {fs}", f"#define MG_N_ADC {int(round(1.6 * fs))}   /* samples per capture */",
           f"#define MG_UP {up}", f"#define MG_DOWN {down}",
           f"#define MG_FIR_HALF {(len(h) - 1) // 2}", f"#define MG_FIR_LEN {len(h)}",
           f"#define MG_N {N}", f"#define MG_FS {FS_OUT}", f"#define MG_PADLEN {PADLEN}", f"#define MG_NSEC {len(SOS)}",
           f"#define MG_REF_N {c.REF_N}", f"#define MG_HIST {c.HIST}", ""]
    for k, (lo, hi) in BAND_BINS.items():
        hdr.append(f"#define MG_{k.upper()}_LO {lo}\n#define MG_{k.upper()}_HI {hi}   /* inclusive */")
    hdr += ["", f"static const double MG_FIR[{len(h)}] = {{{f(h)}}};",
            f"/* rows: b0 b1 b2 a0 a1 a2 */\nstatic const double MG_SOS[{len(SOS)}][6] = {{{', '.join('{' + f(r) + '}' for r in SOS)}}};",
            f"static const double MG_SOS_ZI[{len(SOS)}][2] = {{{', '.join('{' + f(r) + '}' for r in ZI)}}};",
            f"/* rms, peak, kurt, crest, band_10_1k, band_1k_5k, band_5k_15k */\nstatic const double MG_SIGMA_FLOOR[7] = {{{f(c.SIGMA_FLOOR)}}};",
            "", "#endif", ""]
    (SPEC / "feature_coeffs.h").write_text("\n".join(hdr))


def check(n_caps=3):
    """Reference vs the pipeline on real captures (B03 at 128 kHz, B11 at 64 kHz) and on a fitted baseline."""
    import scipy.io as sio
    import pandas as pd
    import pipeline as F
    import prep
    import paderborn as pb
    import anomaly_baseline as ab
    worst = {}
    for exp in ("B03", "B11", "B03@96k"):
        e = exp.split("@")[0]
        files, _ = prep.mat_files(c.PADERBORN_RAW / e, e)
        for p in files[:: len(files) // n_caps][:n_caps]:
            m = sio.loadmat(p, variable_names=["measTime", "accHorizRear_A"])
            fs = min(F.RESAMPLE, key=lambda n: abs(n - 1 / np.diff(m["measTime"].ravel()).mean()))
            x = m["accHorizRear_A"].ravel() * pb.P["g_per_v"]
            if exp.endswith("@96k"):
                x, fs = signal.resample_poly(x, 3, 4), 96000
            r1, x1 = resample(x, fs), signal.resample_poly(x - x.mean(), *RATES[fs])
            ref, pip = lowpass(r1), F.to_42k(x, fs)
            raw, _ = features(ref)
            want = F.window_features(pip)
            rel = np.abs(raw / np.array([want[f"accA_{k}"] for k, _ in c.FEATURES]) - 1).max()
            for k, v in {"resample": np.abs(r1 - x1).max(), "to_42k": np.abs(ref - pip).max(), "features_rel": rel}.items():
                worst[k] = max(worst.get(k, 0), float(v))
    # baseline, z, inputs on a bearing's table (the pipeline's own features)
    t = ab.prepare(pd.read_csv(c.REPO / "modelV3/data/paderborn_B03.csv", parse_dates=["timestamp"]))
    Fm = np.column_stack([np.log(t[f"accA_{k}"]) if lg else t[f"accA_{k}"] for k, lg in c.FEATURES])
    base = fit_baseline(Fm[:c.REF_N], t.speed_rpm.to_numpy()[:c.REF_N])
    mb = F.baseline(t.iloc[:c.REF_N], np.array(c.SIGMA_FLOOR))
    Z, s = zscore(Fm, t.speed_rpm.to_numpy(), base)
    s2, Z2 = ab.score(t, mb)
    X = np.array([inputs(Z[max(0, i - 3):i + 1], s[i], t.speed_rpm.iloc[i]) for i in range(len(Z))])
    X2 = F.network_inputs(Z2, s2, t.speed_rpm, F.history(Z2), np.full(len(Z2), c.HIST))
    import int4 as I
    q = json.loads((c.REPO / "modelV3/export/20261118-230616_A_int4_int4/seed0/quant4.json").read_text())
    m = {"mu": np.array(q["mu"]), "sd": np.array(q["sd"]), "s_a": np.array(q["s_a"]), "hmax": q["hmax"], "hshift": q["hshift"],
         "layers": [{k: np.array(L[k]) for k in ("W", "s_w", "b", "corr")} for L in q["layers"]]}
    a0, _, out = I.forward_int(X2, m)
    mine = np.array([network(int4_inputs(x, q), q) for x in X2])
    worst.update({"tau": abs(base["tau"] - mb["tau"]), "z": float(np.abs(Z - Z2).max()), "inputs": float(np.abs(X - X2).max()),
                  "int4_inputs_differ": int((np.array([int4_inputs(x, q) for x in X2]) != a0).sum()),
                  "outputs": float(np.abs(mine - out).max())})
    return worst


if __name__ == "__main__":
    write_constants()
    print(json.dumps(check(), indent=1))
