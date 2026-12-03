"""The dashboard's engine: modelV4's live loop (live.py) in a background thread, keeping everything the page shows.

One measurement at a time, exactly as live.py: read a capture -> 42 kHz -> 7 features -> (after the 100-measurement
commissioning baseline) z-scores, detector score, 13 inputs -> the INT4 network (Tiny-TPU Version 1 integer flow) ->
status ladder and health %. On top of live.py it keeps the latest waveform and spectrum, the z-scores, an event log,
and how long each stage took (the PC timing the ARM and FPGA runs will be compared with).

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
        """speed: measurements per second for a replay (None: as fast as the source delivers, e.g. the real sensor)."""
        self.name, self.hist, self.floor, self.network = live.load_model(model)
        self.model_path, self.source, self.speed, self.g_per_unit = str(model), source, speed, g_per_unit
        self.lock, self.paused, self.stop = threading.Lock(), False, False
        self.rows, self.events, self.latest, self.cal, self.error, self.done = [], [], None, None, None, False
        self.started = time.time()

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
            samples = np.asarray(meas["samples"], float)
            t1 = time.perf_counter()
            x = F.to_42k(samples, meas["fs"])[:c.WIN]
            if len(x) < c.WIN:
                raise ValueError(f"capture {k}: {len(x)} samples at 42 kHz, need {c.WIN} (1.6 s)")
            feats = F.window_features(x)
            t2 = time.perf_counter()
            raw.append({**feats, "ln_speed": np.log(meas["rpm"]), "speed_rpm": meas["rpm"], "T1_C": meas.get("temp_c", np.nan),
                        "timestamp": pd.Timestamp(meas["time"])})
            d = pd.DataFrame(raw)
            row = {"i": k, "time": str(pd.Timestamp(meas["time"]))[:19], "rpm": float(meas["rpm"]),
                   "rms_g": float(feats["accA_rms"] * self.g_per_unit), "level": None, "health": None,
                   "s_over_tau": None, "cls": None, "p_faulty": None}
            z = None
            if cal is None:
                start, _ = F.commission(d)
                if start is not None:
                    cal = start, F.baseline(d.iloc[start:start + c.REF_N], self.floor)
                    self._event(row["time"], "Baseline ready", f"{c.REF_N} healthy measurements from #{start}; "
                                f"threshold {cal[1]['tau']:.2f}" + (", speed-corrected" if cal[1]["cond"] == "speed" else ""))
            t3 = t4 = time.perf_counter()
            if cal is not None:
                dd = d.iloc[cal[0]:].reset_index(drop=True)
                s, Z = ab.score(dd, cal[1])
                X = F.network_inputs(Z, s, dd.speed_rpm, F.history(Z), np.full(len(dd), self.hist))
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
            wmin, wmax = _envelope(x * self.g_per_unit)
            f, a = _spectrum(x * self.g_per_unit)
            latest = {"i": k, "wave_min": np.round(wmin, 4).tolist(), "wave_max": np.round(wmax, 4).tolist(),
                      "wave_seconds": c.WIN / c.FS, "spec_f": np.round(f, 1).tolist(), "spec_g": [float(f"{v:.4g}") for v in a],
                      "z": None if z is None else [round(v, 3) for v in z], "fs_in": int(meas["fs"]),
                      "features": {n: float(feats[f"accA_{k2}"]) for n, (k2, _) in zip(FEATURE_NAMES, c.FEATURES)}}
            with self.lock:
                self.rows.append(row)
                self.latest = latest
                self.cal = None if cal is None else {"start": int(cal[0]), "tau": float(cal[1]["tau"]),
                                                     "speed_term": cal[1]["cond"] == "speed"}
            if self.speed:                          # replay pacing
                wait = 1.0 / self.speed - (time.perf_counter() - t0)
                if wait > 0:
                    time.sleep(wait)

    def _event(self, t, title, text):
        with self.lock:
            self.events.append({"time": t, "title": title, "text": text})

    # ---------------------------------------------------------------- what the page reads

    def state(self, since=0):
        with self.lock:
            return {"model": self.name, "model_path": self.model_path, "source": describe(self.source),
                    "speed": self.speed, "paused": self.paused, "done": self.done, "error": self.error,
                    "ref_n": c.REF_N, "baseline": self.cal, "n": len(self.rows), "rows": self.rows[since:],
                    "latest": self.latest, "events": self.events[-30:], "levels": LEVELS, "features": FEATURE_NAMES,
                    "uptime_s": round(time.time() - self.started, 1)}


def describe(src):
    if isinstance(src, ChainReplay):
        return f"Simulated test: dataset bearing {src.exp} through the simulated ADXL1005 + AD7988-1 chain (96 kSPS)"
    if isinstance(src, live.ReplaySource):
        return f"Simulated test: dataset bearing {src.exp} (Paderborn)"
    return "Live sensors on the motor"
