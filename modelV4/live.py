"""Live inference (no training): reads measurements from a source, learns the healthy baseline during commissioning,
then prints the status level and health % for every measurement and keeps modelV4/live_status.html up to date
(open it in a browser; it refreshes itself).

  python modelV4/live.py --model modelV4/v3/export/20261118-230616_A_int4_int4/seed0 --sensor modelV4/sensor.json
  python modelV4/live.py --model modelV4/v3/export/20261118-230616_A_int4_int4/seed0 --replay modelV4/rawdata/paderborn/B08

--sensor: the real accelerometer (sensor.py, configured by a JSON file such as sensor_example.json). --replay: a
recorded Paderborn bearing. --save-raw DIR keeps every capture (in g, with a sidecar) so it can be replayed later
with the folder backend.

--model: an exported model folder, read only. With quant4.json (hardware_int4.py) the network runs as the
Tiny-TPU Version 1 integer flow (int4.forward_int, what the chip and its host compute); with quant.json
(hardware.py) as the bit-exact INT8 model of the 8x8 FPGA.
"""
import argparse, json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import scipy.io as sio

import config as c
import hardware
import page
import pipeline as F
import prep
import sensor
import anomaly_baseline as ab                      # model/
import paderborn as pb                             # model/
import sys; sys.path.insert(0, str(c.REPO / "tinytpu" / "board_link" / "pc")); import board_link

LEVELS = ["Normal", "Anomaly", "Warning", "Failing"]


class Source:
    """A source yields one measurement at a time, in time order:
       {"samples": 1.6 s or more of accelerometer samples (any unit, kept the same),
        "fs": their sample rate, 42000, 64000 or 128000 Hz,
        "rpm": shaft speed, "temp_c": bearing housing temperature, "time": pandas.Timestamp}"""

    def read(self):
        raise NotImplementedError


class ReplaySource(Source):
    """Streams a recorded Paderborn bearing folder (vibrationData/*.mat and its two CSVs), skipping warm-up rows."""

    def __init__(self, folder):
        self.folder, self.exp = Path(folder), Path(folder).name
        c.assert_unlocked([self.exp])

    def read(self):
        table = pb.annotate(pb.load_csvs(self.folder, self.exp), pb.META["experiments"].get(self.exp))
        for path, row in zip(prep.mat_files(self.folder, self.exp)[0], table.itertuples()):
            if row.warmup:
                continue
            m = sio.loadmat(path, variable_names=["measTime", "accHorizRear_A"])
            fs = min(F.RESAMPLE, key=lambda n: abs(n - 1 / np.diff(m["measTime"].ravel()).mean()))
            yield {"samples": m["accHorizRear_A"].ravel().astype(float), "fs": fs, "rpm": row.speed_rpm,
                   "temp_c": row.T1_C, "time": row.timestamp}


def plot(d, s, tau, level, shown):
    fig, axs = plt.subplots(3, 1, figsize=(10, 7), sharex=True)
    axs[0].plot(shown, color=ab.BLUE)
    axs[0].set_ylabel("health %")
    axs[0].set_ylim(0, 100)
    axs[1].step(range(len(level)), level, color=ab.INK2)
    axs[1].set_yticks(range(4), LEVELS)
    axs[2].semilogy(s / tau, ".", ms=3, color=ab.MUTED)
    axs[2].axhline(1, color=ab.ORANGE, linewidth=1)
    axs[2].set_ylabel("detector score / threshold")
    axs[2].set_xlabel("measurements since the start of the baseline")
    fig.tight_layout()
    return fig


def load_model(folder):
    """An exported model -> (name, history, sigma floor, network: inputs -> the 4 outputs per row)."""
    folder = Path(folder)
    if (folder / "quant4.json").exists():           # INT4, Tiny-TPU Version 1 (hardware_int4.py)
        import int4
        q = json.loads((folder / "quant4.json").read_text())
        m = {"mu": np.array(q["mu"]), "sd": np.array(q["sd"]), "s_a": np.array(q["s_a"]), "hmax": q["hmax"],
             "hshift": q["hshift"], "layers": [{k: np.array(L[k]) for k in ("W", "s_w", "b", "corr")} for L in q["layers"]]}
        assert q["inputs"] == c.INPUTS, "the export's inputs differ from this pipeline's"
        return q["model"], q["history"], np.array(c.SIGMA_FLOOR), lambda X: int4.forward_int(np.asarray(X, np.float64), m)[2]
    layers, last, quant = hardware.load_export(folder)   # INT8 (hardware.py)
    return (quant["model"], quant["history"], np.array(list(quant["sigma_floor"].values())),
            lambda X: hardware.int8(X, layers, last))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", type=Path, required=True, help="an exported model folder (quant4.json or quant.json)")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--sensor", type=Path, help="sensor configuration JSON (sensor.py, sensor_example.json)")
    src.add_argument("--replay", type=Path, help="a recorded Paderborn bearing folder")
    ap.add_argument("--save-raw", type=Path, help="keep every capture here (g, .npy + sidecar), replayable later")
    ap.add_argument("--quiet", action="store_true", help="print only the final line")
    ap.add_argument("--out", type=Path, help="write every row's results here as CSV when the source ends")
    a = ap.parse_args()
    name, hist, floor, network = load_model(a.model)
    source = ReplaySource(a.replay) if a.replay else sensor.SensorSource(sensor.load_config(a.sensor))
    print(f"model {name}; source {a.replay or a.sensor}")
    rows, cal, hot, d = [], None, False, None
    board = board_link.from_env()
    for k, meas in enumerate(source.read()):
        if a.save_raw:
            sensor.save_raw(c.writable(a.save_raw / "x").parent, k, meas)
        x = F.to_42k(np.asarray(meas["samples"], float), meas["fs"])[:c.WIN]
        if len(x) < c.WIN:
            raise ValueError(f"{meas['time']}: {len(x)} samples at 42 kHz, need {c.WIN} (1.6 s)")
        rows.append({**F.window_features(x), "ln_speed": np.log(meas["rpm"]), "speed_rpm": meas["rpm"],
                     "T1_C": meas["temp_c"], "timestamp": meas["time"]})
        d = pd.DataFrame(rows)
        if cal is None:
            start, _ = F.commission(d)              # None until 100 rows without a step are in
            if start is None:
                if not a.quiet:
                    print(f"{meas['time']}  commissioning: {len(d)} measurements")
                continue
            cal = start, F.baseline(d.iloc[start:start + c.REF_N], floor)
        d = d.iloc[cal[0]:].reset_index(drop=True)
        s, Z = ab.score(d, cal[1])
        out = network(F.network_inputs(Z, s, d.speed_rpm, F.history(Z), np.full(len(d), hist)))
        board_link.compare(board, F.network_inputs(Z, s, d.speed_rpm, F.history(Z), np.full(len(d), hist))[-1], out[-1])
        level, shown = F.status(s, cal[1]["tau"], out[:, :3].argmax(1), out[:, 3])
        hot = bool(F.temperature_warning(d.timestamp, d.T1_C)[-1])
        if len(d) % 20 == 0:
            page.write_atomic(c.HERE / "live_status.html", page.html(
                f"{LEVELS[level[-1]]}, health {shown[-1]:.0f} %{', TEMPERATURE RISING FAST' if hot else ''} ({meas['time']})",
                plot(d, s, cal[1]["tau"], level, shown), refresh=True))
        if not a.quiet:
            print(f"{meas['time']}  {LEVELS[level[-1]]:8s} health {shown[-1]:5.1f} %  score/threshold {s[-1] / cal[1]['tau']:6.2f}"
                  f"{'  TEMPERATURE RISING FAST' if hot else ''}")
    if cal is None:
        print(f"source ended during commissioning ({len(rows)} measurements; {c.REF_N} without a step are needed)")
        return
    print(f"end: {len(d)} measurements after the baseline start; last {LEVELS[level[-1]]}, health {shown[-1]:.1f} %; "
          f"first Failing at row {int(np.argmax(level == 3)) if (level == 3).any() else None}")
    if a.out:
        res = pd.DataFrame({"time": d.timestamp, "rpm": d.speed_rpm, "score_over_tau": s / cal[1]["tau"], "level": level,
                            "health_shown": shown, **{f"out{j}": out[:, j] for j in range(4)}})
        res.to_csv(c.writable(a.out), index=False)


if __name__ == "__main__":
    main()
