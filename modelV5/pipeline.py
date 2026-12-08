"""The host-side pipeline, the same code for Paderborn, Ottawa and live input:
signal chain -> window features -> how much louder than this machine's healthy level -> network inputs -> status.

Set-up, once per machine: baseline() learns the healthy level from 100 measurements. After that nothing but the network
decides (monitor): no score and no threshold is used, only "how much louder than healthy" goes in and the status comes
out. The one check before it: a machine that stands still, or a dead sensor, is not measured at all (running).
Tables use modelV4/base/anomaly_baseline.py's columns (accA_<feature>, ln_speed) so its fit() and score() are reused."""
import numpy as np
import pandas as pd
from scipy import signal

import config as c
import anomaly_baseline as ab                      # modelV4/base

ab.FSETS["V2"] = c.FEATURES                         # in memory only
NAMES = [n for n, _ in c.FEATURES]
LP = signal.butter(8, c.CUTOFF, fs=c.FS, output="sos")
RESAMPLE = {192000: (7, 32), 128000: (21, 64), 96000: (7, 16), 64000: (21, 32), 48000: (7, 8), 44100: (20, 21),
            42000: None}
# modelV4: + 96, 192 kHz, and 44.1 and 48 kHz for USB audio interfaces only: their converters filter everything above
# about 0.45 fs themselves, so the ADXL1005's 42 kHz resonance cannot alias into the model's bands (up to 15 kHz). An
# ADC without such a filter (the AD7988-1 Pmod) needs 96 kHz or more.


def to_42k(x, fs):
    """DC removed, resampled to 42 kHz (anti-alias FIR), zero-phase low-pass at 15 kHz."""
    x = x - x.mean()
    if RESAMPLE[fs]:
        x = signal.resample_poly(x, *RESAMPLE[fs])
    return signal.sosfiltfilt(LP, x)


def window_features(x):
    """One 1.6-s window of to_42k()'s output."""
    d = x - x.mean()
    rms, peak = np.sqrt((d * d).mean()), np.abs(d).max()
    out = {"rms": rms, "peak": peak, "kurt": (d ** 4).mean() / rms ** 4, "crest": peak / rms}
    spec, f = np.abs(np.fft.rfft(d)) ** 2, np.fft.rfftfreq(len(d), 1 / c.FS)
    for name, (lo, hi) in c.BANDS.items():
        out[name] = np.sqrt(2 * spec[(f >= lo) & (f < hi)].sum()) / len(d)
    return {f"accA_{k}": v for k, v in out.items()}


# ---------- baseline ----------

def baseline(ref, floor=None):
    """The healthy level of each feature, fitted on a machine's reference rows: b0 + b1 ln(rpm), the rpm term only if the
    speed varied. Also the detector's sigma and tau (with sigma at least `floor`), which only the model in use needs."""
    m = ab.fit(ref, "A", "V2", "speed" if ref.ln_speed.std() > 0.02 else "none")
    m["slowest"] = ref.ln_speed.min()
    if floor is not None:
        m["sigma"] = np.maximum(m["sigma"], floor)
        m["tau"] = float(np.percentile(ab.score(ref, m)[0], ab.Q))
    return m


def commission(d):
    """A machine's set-up. d: its measurements in order, rows 0, 1, 2, ... The set-up is the first REF_N of them in which the
    machine runs: those under SILENT_X of their typical rms or speed are left out, or they would spoil the healthy level. A
    step inside it (mean shift of the RMS or 1-5 kHz residual larger than STEP_D within-sigma) restarts it at the step.
    Returns d from the set-up on (None if there are too few rows), the row it starts at, and the D of each try."""
    start, Ds = 0, []
    while True:
        t = d.iloc[start:]
        typical = t.iloc[:c.REF_N].median(numeric_only=True)
        runs = (t.accA_rms > c.SILENT_X * typical.accA_rms) & (t.ln_speed > np.log(c.SILENT_X) + typical.ln_speed)
        t = t[runs | (runs.cumsum() >= c.REF_N)]
        if len(t) < c.REF_N:
            return None, start, Ds
        ref = t.iloc[:c.REF_N]
        Z = ab.score(ref, baseline(ref))[1]
        D, k = max((abs(r[k:].mean() - r[:k].mean()) / np.sqrt((r[:k].var() * k + r[k:].var() * (len(r) - k)) / len(r)), k)
                   for r in (Z[:, NAMES.index("rms")], Z[:, NAMES.index("band_1k_5k")]) for k in range(20, 81))
        Ds.append(float(D))
        if D <= c.STEP_D:
            return t.reset_index(drop=True), start, Ds
        start = t.index[k]


# ---------- network inputs ----------

RISE = [NAMES.index(n) for n in c.RISE_FEATURES]


def slog(v):
    return np.sign(v) * np.log1p(np.minimum(np.abs(v), 1e4))


def rise(d, base):
    """ln(reading / healthy level at this speed) of the RISE_FEATURES, per row of d: 0 = healthy, 0.69 = twice as loud."""
    d = d.assign(ln_speed=d.ln_speed.clip(lower=np.log(c.SLOW_X) + base["slowest"]))
    return (ab.score(d, base)[1] * base["sigma"])[:, RISE]


def running(d, R, base):
    """Which rows count (R: their rise()). In the others the machine stands still or a sensor is loose or dead: the rms is
    under SILENT_X of the set-up's, the speed is under SILENT_X of its slowest, or there is no number at all. The set-up
    itself counts: see commission()."""
    ok = np.isfinite(R).all(1) & (R[:, c.RISE_FEATURES.index("rms")] > np.log(c.SILENT_X))
    ok &= (d.ln_speed > np.log(c.SILENT_X) + base["slowest"]).to_numpy()
    ok[:c.REF_N] = True
    return ok


def quietest(R):
    """How much quieter the healthy level has become since the set-up (ln). Per feature: the lowest median of QUIET_N rows so
    far against the first such median, from 0 down to ln QUIET_X. After RUN_IN rows it stays."""
    m = pd.DataFrame(R).rolling(c.QUIET_N, min_periods=c.QUIET_N).median()
    change = (m - m.bfill().iloc[0]).fillna(0).to_numpy(copy=True)      # a copy: pandas 3's own must not be changed
    change[c.REF_N + c.RUN_IN:] = 0
    return np.clip(np.minimum.accumulate(change, axis=0), np.log(c.QUIET_X), 0)


def louder(R, Q=None):
    """The inputs before network_inputs(), one sequence, causal: for each span in SPANS, the mean rise of the last `span`
    rows (rows available so far) above the quietest healthy level. (rows, spans x features), order config.INPUTS."""
    Q = quietest(R) if Q is None else Q
    return np.hstack([pd.DataFrame(R).rolling(s, min_periods=1).mean().to_numpy() - Q for s in c.SPANS])


def network_inputs(L):
    return slog(L / c.RISE_UNIT).astype(np.float32)


# ---------- training labels and targets: hindsight, never available live ----------

def hindsight(R, Q):
    """The rise of the LOUD features, smoothed with a centred running median (uses later rows)."""
    return pd.DataFrame((R - Q)[:, c.LOUD]).rolling(c.LABEL_WIN, center=True, min_periods=8).median().to_numpy()


def lasting(u, x):
    """The first row (from REF_N) after which u stays at x times healthy or more to the end of the recording, or None."""
    low = np.flatnonzero(u < np.log(x))
    k = max(int(low[-1]) + 1 if len(low) else 0, c.REF_N)
    return k if k < len(u) else None


def labels(U):
    """U: hindsight(). Per row 0 healthy, 1 developing, 2 faulty, -1 no label; and the rows where damage and fault start
    (the number of rows if they never do)."""
    n, u = len(U), U.max(1)
    start, dev, fault = (n if k is None else k for k in (lasting(u, x) for x in (c.START_X, c.DEV_X, c.FAULT_X)))
    y = np.full(n, -1)
    y[:max(start - c.LABEL_BUF, 0)] = 0
    if fault - dev >= c.MIN_DEV:
        y[dev:fault] = 1
    y[fault:] = 2
    return y, start, fault


def health_target(u):
    """Health (1 to 0) of a rise u (ln): HEALTH_X gives the rises where it is 100 %, 50 % and 0 %. So above 50 % is Normal
    or Warning territory and below 50 % is Failing."""
    return np.interp(u, np.log(c.HEALTH_X), [1.0, 0.5, 0.0])


# ---------- host status ----------

def status(out, start=0):
    """Every level from the network. out: (n, 4) network outputs of one machine's rows in order. start: the first row after
    set-up (earlier rows are never shown and carry nothing over). Per row: level 0 Normal, 1 Anomaly (this row not called
    healthy), 2 Warning (WARN_K of the last WARN_W rows not called healthy; off after WARN_CLEAR healthy rows in a row),
    3 Failing (called faulty FAIL_N rows in a row; stays on); and the health % shown (never rising)."""
    out = np.asarray(out, float)
    call, n = out[:, :3].argmax(1), len(out)
    level, shown = np.zeros(n, int), np.full(n, 100.0)
    recent, quiet, fault, warn, fail = [], 0, 0, False, False
    for k in range(start, n):
        bad = bool(call[k] != 0)
        recent, quiet = (recent + [bad])[-c.WARN_W:], 0 if bad else quiet + 1
        warn = sum(recent) >= c.WARN_K or (warn and quiet < c.WARN_CLEAR)
        fault = fault + 1 if call[k] == 2 else 0
        fail = fail or fault >= c.FAIL_N
        level[k] = 3 if fail else 2 if warn else 1 if bad else 0
    health = pd.Series(100 / (1 + np.exp(-out[start:, 3]))).rolling(c.HEALTH_MED, min_periods=1).median()
    shown[start:] = np.minimum.accumulate(health)
    return level, shown


def monitor(d, base, decide):
    """One machine, its measurements in order from the start of its set-up: the level and the health % shown after each.
    decide: louder()'s rows -> the same for the rows that count (running()). The others show -1, "no reading" (or Failing, if
    it was on: switching a failing machine off must not hide it), and leave no trace: they are in no average, and the health
    shown stays."""
    R = rise(d, base)
    ok = running(d, R, base)
    level, shown = np.full(len(R), -1), np.full(len(R), np.nan)
    level[ok], shown[ok] = decide(louder(R[ok]))
    level[~ok & (np.maximum.accumulate(level) == 3)] = 3
    return level, pd.Series(shown).ffill().to_numpy()
