"""The dashboard's engine: modelV4's live loop (live.py) in a background thread, keeping everything the page shows.

One measurement at a time, exactly as live.py: read a capture -> 42 kHz -> 7 features -> (after the 100-measurement
commissioning baseline) z-scores, detector score, 13 inputs -> the INT4 network (Tiny-TPU Version 1 integer flow) ->
status ladder and health %. On top of live.py it keeps the latest waveform and spectrum, the z-scores, an event log,
how long each stage took (the PC timing the ARM and FPGA runs will be compared with), and what went through the network
(the picture "Inside the network": display only, it computes nothing the status uses).

Sources (the same as live.py, plus one):
  sensor   the real accelerometer through sensor.py (folder of ADC captures, or a USB audio interface)
  replay   a recorded Paderborn bearing, paced for a demo
  chain    a recorded bearing passed through the simulated equipment-list chain (ADXL1005 + AD7988-1 at 96 kSPS,
           chainsim/chain.py): what the real sensor would deliver
"""
import sys, threading, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "chainsim"))
sys.dont_write_bytecode = True

import numpy as np
import pandas as pd

import config as c
import pipeline as F
import live
import anomaly_baseline as ab                      # modelV4/base/

LEVELS = ["Normal", "Anomaly", "Warning", "Failing"]
CLASSES = ["healthy", "developing", "faulty"]
FEATURE_NAMES = ["RMS", "Peak", "Kurtosis", "Crest", "10 Hz-1 kHz", "1-5 kHz", "5-15 kHz"]
WAVE_BINS = 600                                     # min/max pairs the waveform is reduced to
SPEC_BINS = 160                                     # log-spaced spectrum bins, 10 Hz .. 15 kHz


class ChainReplay(live.ReplaySource):
    """A recorded bearing as the equipment-list sensor would deliver it (chainsim/chain.py, variant bom96_5v)."""

    def read(self):
        import chain as CH
        adc = CH.AD7988(5.0, 5.0)
        for k, m in enumerate(super().read()):
            y, _ = CH.analog(m["samples"] * 10.0, m["fs"], seed=[int(self.exp[1:]), k, ord("D")])   # 10 g/V: the rig's sensor
            g = adc.to_g(adc.codes(CH.sample(y, 96000)))
            yield {**m, "samples": g / 10.0, "fs": 96000}                                         # back to volts for live's 10 g/V


INT4_RUN = c.V3 / "runs/20261118-230616_A_int4"   # the run the exported model comes from (final_seed0)
OTT_STAGES = ["healthy", "developing", "faulty"]


class OttawaReplay:
    """One University of Ottawa bearing (UORED-VAFCLS; never used to train modelV3 version A) as a stream, the way
    prep.ottawa_table() and the validation scored it: its healthy, developing and faulty recordings (10 s each,
    42 kHz) cut into 1.6 s windows, 50 % overlap. The first half of the healthy recording is the bearing's baseline
    (5 windows, with the sigma floor, as prep.ottawa_rows), the window across the middle is skipped, and the rest is
    monitored: healthy, then developing, then faulty. Too short for the 100-measurement commissioning, so the engine
    takes the baseline from the windows marked as such."""

    baseline_n = 5                                  # the windows in the first half of the healthy recording

    def __init__(self, n):
        c.assert_unlocked([n])
        self.n, self.exp = int(n), f"U{int(n):02d}"
        self.kind = c.OTT_TYPE[self.n]

    def read(self):
        import scipy.io as sio
        import prep
        t0 = pd.Timestamp("2023-05-08 12:00")
        for stage in (0, 1, 2):
            p = prep.ottawa_file(self.n, stage)
            a = sio.loadmat(p)[p.stem]                  # Accelerometer, Acoustic, Speed, Load, Temperature Difference
            x = F.to_42k(a[:, 0], c.FS)                 # the whole recording filtered once, as prep.ottawa_table
            half = len(a) // 2
            for w, i in enumerate(range(0, len(x) - c.WIN + 1, c.WIN // 2)):
                role = "stage" if stage else "baseline" if i + c.WIN <= half else "healthy" if i >= half else "skip"
                if role == "skip":
                    continue
                yield {"x42": x[i:i + c.WIN], "samples": None, "fs": c.FS, "rpm": float(a[0, 2]), "temp_c": np.nan,
                       "time": t0 + pd.Timedelta(minutes=10 * stage, seconds=i / c.FS), "role": role,
                       "label": f"{OTT_STAGES[stage]} recording, {i / c.FS:.1f}-{(i + c.WIN) / c.FS:.1f} s"}


def load_model(folder):
    """live.load_model(folder), with the INT4 model's numbers as network.model (None for an INT8 export): the page draws them."""
    import json
    name, hist, floor, network = live.load_model(folder)
    network.model = None
    if (Path(folder) / "quant4.json").exists():
        q = json.loads((Path(folder) / "quant4.json").read_text())
        network.model = {**{k: np.array(q[k]) for k in ("mu", "sd", "s_a")}, "hmax": q["hmax"], "hshift": q["hshift"],
                         "layers": [{k: np.array(L[k]) for k in ("W", "s_w", "b", "corr")} for L in q["layers"]]}
    return name, hist, floor, network


def pushes(m):
    """For the picture of the network: how far one step of what comes in through a connection moves the neuron it goes to,
    in that neuron's own 4-bit steps (the last layer: in its output's units). [layer][to][from]"""
    return [[[float(f"{v:.4g}") for v in row]
             for row in L["W"] * L["s_w"][:, None] * m["s_a"][l] / (m["s_a"][l + 1] if l + 1 < len(m["layers"]) else 1.0)]
            for l, L in enumerate(m["layers"])]


def unseen_model(bearing, seed=0):
    """The network that never saw `bearing`: the INT4 run's validation network of that bearing's fold (trained on the
    other 6 development bearings), run as the Tiny-TPU Version 1 integer flow like the export. These are the networks
    the validation results (21/21, 0/3150, F1 0.995) were measured with. Returns live.load_model's tuple."""
    import json
    import int4 as I
    import net as N
    cfg = json.loads((INT4_RUN / "config.json").read_text())
    path = INT4_RUN / "models" / f"{bearing}_seed{seed}.pt"
    if not path.exists():
        raise ValueError(f"no validation network for {bearing}: {path.name} not in {INT4_RUN.name}/models")
    m = I.integer_model(N.load(path, cfg))
    others = [f["pad"] for f in cfg["folds"] if f["pad"] != bearing]
    name = f"validation network, trained without {bearing} (on {', '.join(others)}), seed {seed}, INT4"
    network = lambda X: I.forward_int(np.asarray(X, np.float64), m)[2]
    network.model = m                               # the page draws it
    return name, max(cfg["history"], 1), np.array(c.SIGMA_FLOOR), network


FEATURE_COLS = [f"accA_{k}" for k, _ in c.FEATURES]


class SavedPaderborn:
    """A Paderborn bearing replayed from its saved feature table (modelV4/v3/data/paderborn_<B>.csv, in git): the 7
    features of every measurement, as prep.py computed them from the raw recording, plus speed and temperature. Same
    rows, order and warm-up skip as the raw replay, so status, health and alarms are the same; only the signal itself
    (waveform, spectrum) is not there."""

    def __init__(self, exp):
        c.assert_unlocked([exp])
        self.exp, self.path = exp, c.V3 / "data" / f"paderborn_{exp}.csv"
        if not self.path.exists():
            raise ValueError(f"no saved features for {exp} ({self.path.name} is not in modelV4/v3/data)")

    def read(self):
        t = pd.read_csv(self.path, parse_dates=["timestamp"])
        for r in t[~t.warmup.astype(bool)].itertuples():
            yield {"features": {k: float(getattr(r, k)) for k in FEATURE_COLS}, "fs": None, "rpm": float(r.speed_rpm),
                   "temp_c": float(r.T1_C), "time": r.timestamp}


class SavedOttawa(OttawaReplay):
    """An Ottawa bearing replayed from the saved window features (modelV4/v3/data/ottawa.csv, in git), in the order and
    with the baseline windows of OttawaReplay."""

    def read(self):
        t = pd.read_csv(c.V3 / "data" / "ottawa.csv")
        t = t[(t.bearing == self.n) & (t.role != "skip")].sort_values(["stage", "win"])
        if t.empty:
            raise ValueError(f"no saved features for Ottawa bearing {self.n}")
        t0 = pd.Timestamp("2023-05-08 12:00")
        for r in t.itertuples():
            i = int(r.win) * (c.WIN // 2)
            yield {"features": {k: float(getattr(r, k)) for k in FEATURE_COLS}, "fs": None, "rpm": float(r.speed_rpm),
                   "temp_c": np.nan, "time": t0 + pd.Timedelta(minutes=10 * int(r.stage), seconds=i / c.FS), "role": r.role,
                   "label": f"{OTT_STAGES[int(r.stage)]} recording, {i / c.FS:.1f}-{(i + c.WIN) / c.FS:.1f} s"}


def _spectrum(x):
    """Amplitude spectrum of one 42 kHz window in log-spaced bins (g RMS per bin), for display only."""
    d = x - x.mean()
    P = np.abs(np.fft.rfft(d)) ** 2 * 2 / len(d) ** 2
    f = np.fft.rfftfreq(len(d), 1 / c.FS)
    edges = np.geomspace(10, 15000, SPEC_BINS + 1)
    idx = np.searchsorted(edges, f) - 1
    ok = (idx >= 0) & (idx < SPEC_BINS)
    s = np.bincount(idx[ok], weights=P[ok], minlength=SPEC_BINS)
    return np.sqrt(edges[:-1] * edges[1:]), np.sqrt(np.maximum(s, 1e-30))


def _envelope(x, n=WAVE_BINS):
    w = x[: len(x) // n * n].reshape(n, -1)
    return w.min(1), w.max(1)


class Engine:
    def __init__(self, model, source, speed=None, g_per_unit=1.0):
        """model: an exported model folder, or a (name, history, floor, network) tuple such as unseen_model() returns.
        speed: measurements per second for a replay (None: as fast as the source delivers, e.g. the real sensor)."""
        self.name, self.hist, self.floor, self.network = model if isinstance(model, tuple) else load_model(model)
        m = getattr(self.network, "model", None)
        self.weights = pushes(m) if m and len(m["layers"]) == 3 else None       # what the picture of the network needs
        self.model_path = self.name if isinstance(model, tuple) else str(model)
        self.source, self.speed, self.g_per_unit = source, speed, g_per_unit
        self.lock, self.paused, self.stop = threading.Lock(), False, False
        self.rows, self.events, self.latest, self.cal, self.error, self.done = [], [], None, None, None, False
        self.started, self.ref_n = time.time(), getattr(source, "baseline_n", c.REF_N)

    # ---------------------------------------------------------------- the loop

    def run(self):
        try:
            self._loop()
        except Exception as e:                      # shown on the page, not lost in a thread
            import traceback
            traceback.print_exc()
            with self.lock:
                self.error = f"{type(e).__name__}: {e}"
        with self.lock:
            self.done = True

    def _loop(self):
        raw, cal, level = [], None, None
        for k, meas in enumerate(self.source.read()):
            t0 = time.perf_counter()
            while self.paused and not self.stop:
                time.sleep(0.1)
            if self.stop:
                return
            t1 = time.perf_counter()
            x = None
            if meas.get("features") is not None:        # saved features (no raw recording on this computer)
                feats = meas["features"]
            else:
                if meas.get("x42") is not None:         # already at 42 kHz and filtered (Ottawa)
                    x = np.asarray(meas["x42"], float)
                else:
                    x = F.to_42k(np.asarray(meas["samples"], float), meas["fs"])[:c.WIN]
                if len(x) < c.WIN:
                    raise ValueError(f"capture {k}: {len(x)} samples at 42 kHz, need {c.WIN} (1.6 s)")
                feats = F.window_features(x)
            t2 = time.perf_counter()
            if not np.isfinite(list(feats.values())).all() or feats["accA_rms"] * self.g_per_unit < 1e-6:
                if not getattr(self, "_silent", False):  # a silent or unplugged input: say so once, skip it
                    self._event(str(pd.Timestamp(meas["time"]))[:19], "No signal",
                                "the vibration input is silent: check the cable, the input chosen and the gain. "
                                "Silent captures are skipped.")
                self._silent = True
                continue
            self._silent = False
            role = meas.get("role")                     # test sets with their own baseline windows (Ottawa)
            raw.append({**feats, "ln_speed": np.log(meas["rpm"]), "speed_rpm": meas["rpm"], "T1_C": meas.get("temp_c", np.nan),
                        "timestamp": pd.Timestamp(meas["time"]), "seq": meas.get("label", "").split(" ")[0]})
            d = pd.DataFrame(raw)
            row = {"i": k, "time": meas.get("label") or str(pd.Timestamp(meas["time"]))[:19], "rpm": float(meas["rpm"]),
                   "rms_g": float(feats["accA_rms"] * self.g_per_unit), "level": None, "health": None,
                   "s_over_tau": None, "cls": None, "p_faulty": None}
            z = None
            if cal is None and role is None:
                start, _ = F.commission(d)
                if start is not None:
                    cal = start, F.baseline(d.iloc[start:start + c.REF_N], self.floor)
                    self._event(row["time"], "Baseline ready", f"{c.REF_N} healthy measurements from #{start}; "
                                f"threshold {cal[1]['tau']:.2f}" + (", speed-corrected" if cal[1]["cond"] == "speed" else ""))
            elif cal is None and role != "baseline":    # the given baseline windows are all in: fit on them, score the rest
                nb = len(d) - 1
                cal = nb, F.baseline(d.iloc[:nb], self.floor)
                self.ref_n = nb
                self._event(row["time"], "Baseline ready", f"the bearing's own {nb} healthy baseline windows; "
                            f"threshold {cal[1]['tau']:.2f}")
            t3 = t4 = time.perf_counter()
            if cal is not None:
                dd = d.iloc[cal[0]:].reset_index(drop=True)
                s, Z = ab.score(dd, cal[1])
                seqs = dd.seq.to_numpy()                # history within each recording (prep.ottawa_rows)
                M = np.concatenate([F.history(Z[seqs == q]) for q in pd.unique(seqs)])
                X = F.network_inputs(Z, s, dd.speed_rpm, M, np.full(len(dd), self.hist))
                t3 = time.perf_counter()
                out = self.network(X)
                t4 = time.perf_counter()
                self.network(X[-1:])                # one row alone: what one inference costs
                t_one = time.perf_counter() - t4
                lv, shown = F.status(s, cal[1]["tau"], out[:, :3].argmax(1), out[:, 3])
                e = np.exp(out[-1, :3] - out[-1, :3].max())
                row.update(level=int(lv[-1]), health=round(float(shown[-1]), 2), s_over_tau=float(s[-1] / cal[1]["tau"]),
                           cls=int(out[-1, :3].argmax()), p_faulty=float(e[2] / e.sum()))
                z = Z[-1].tolist()
                if level is None or lv[-1] != level:
                    self._event(row["time"], LEVELS[lv[-1]], f"score {row['s_over_tau']:.2f} x threshold, "
                                f"network says {CLASSES[row['cls']]}, health {row['health']:.0f} %")
                level = int(lv[-1])
            else:
                t_one = 0.0
            t5 = time.perf_counter()
            row["ms"] = {"features": round(1e3 * (t2 - t1), 2), "baseline_inputs": round(1e3 * (t3 - t2), 2),
                         "network_1row": round(1e3 * t_one, 3), "total": round(1e3 * (t5 - t1), 2)}
            latest = {"i": k, "z": None if z is None else [round(v, 3) for v in z], "fs_in": int(meas.get("fs") or 0),
                      "wave_min": None, "wave_max": None, "spec_f": None, "spec_g": None, "wave_seconds": c.WIN / c.FS}
            if x is not None:                           # the signal itself (not there when replaying saved features)
                wmin, wmax = _envelope(x * self.g_per_unit)
                f, a = _spectrum(x * self.g_per_unit)
                latest.update(wave_min=np.round(wmin, 4).tolist(), wave_max=np.round(wmax, 4).tolist(),
                              spec_f=np.round(f, 1).tolist(), spec_g=[float(f"{v:.4g}") for v in a])
            if cal is not None:                         # the 13 inputs as people read them, and the way through the network
                latest["inputs"] = [float(v) for v in (*Z[-1], row["s_over_tau"], *M[-1, self.hist - 1], meas["rpm"])]
                latest["flow"] = self.inside(X[-1], out[-1])
            latest["features"] = {n: float(feats[f"accA_{k2}"]) for n, (k2, _) in zip(FEATURE_NAMES, c.FEATURES)}
            with self.lock:
                self.rows.append(row)
                self.latest = latest
                self.cal = None if cal is None else {"start": int(cal[0]), "tau": float(cal[1]["tau"]),
                                                     "speed_term": cal[1]["cond"] == "speed"}
            if self.speed:                          # replay pacing
                wait = 1.0 / self.speed - (time.perf_counter() - t0)
                if wait > 0:
                    time.sleep(wait)

    def inside(self, x, out):
        """One measurement inside the network, for the picture: what each layer is given (4-bit steps) and the 4 outputs.
        None if there is no INT4 model, or if this did not give exactly the outputs the status was made from."""
        if self.weights is None:
            return None
        import int4 as I
        m, steps = self.network.model, []
        a0 = I.q4(((np.asarray(x, np.float64) - m["mu"]) / m["sd"]) / m["s_a"][0]).astype(np.int64)
        _, z = I.forward_from_a0(a0[None], m, steps)
        if not np.array_equal(z[0], out):
            return None
        return [(a[0] + (m["hshift"] if l else 0)).tolist() for l, a in enumerate(steps)] + [z[0].tolist()]

    def _event(self, t, title, text):
        with self.lock:
            self.events.append({"time": t, "title": title, "text": text})

    # ---------------------------------------------------------------- what the page reads

    def state(self, since=0):
        with self.lock:
            return {"model": self.name, "model_path": self.model_path, "source": describe(self.source),
                    "speed": self.speed, "paused": self.paused, "done": self.done, "error": self.error,
                    "ref_n": self.ref_n, "baseline": self.cal, "n": len(self.rows), "rows": self.rows[since:],
                    "latest": self.latest, "events": self.events[-30:], "levels": LEVELS, "features": FEATURE_NAMES,
                    "weights": self.weights, "history": self.hist, "uptime_s": round(time.time() - self.started, 1)}


def describe(src):
    if isinstance(src, SavedOttawa):
        return f"Test data: Ottawa bearing {src.exp} ({src.kind} fault), from its saved features"
    if isinstance(src, SavedPaderborn):
        return f"Dataset bearing {src.exp} (Paderborn), from its saved features"
    if isinstance(src, OttawaReplay):
        return f"Test data: Ottawa bearing {src.exp} ({src.kind} fault), healthy -> developing -> faulty"
    if isinstance(src, ChainReplay):
        return f"Dataset bearing {src.exp} (Paderborn) through the simulated ADXL1005 + AD7988-1 chain (96 kSPS)"
    if isinstance(src, live.ReplaySource):
        return f"Dataset bearing {src.exp} (Paderborn)"
    return "Live sensors on the motor"
