"""How far each ADC's rounding noise sits below the healthy signal, per feature band: the margin behind the bit choice.

  python modelV4/chainsim/adc_margin.py

Signal: median over each bearing's first 150 rows after its reference start (healthy) of the analog-chain features.
Noise: an ideal N-bit converter across +/-100 g adds white noise of LSB / sqrt(12) spread over 0..64 kHz (128 kS/s), so
a band of width W holds LSB / sqrt(12) * sqrt(W / 64 kHz) (the 20 kHz RC and the 15 kHz low-pass act on signal and
noise alike). The sensor's own noise in the band: 75 ug/rtHz * sqrt(W). Margin in dB = 20 log10(signal / noise).
Writes results/adc_margin.json.
"""
import json, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True
import numpy as np, pandas as pd
import config as c, chain as CH, anomaly_baseline as ab

BW = {"band_10_1k": 990, "band_1k_5k": 4000, "band_5k_15k": 10000, "rms": 14990}
out = {"bands_hz": BW, "bearings": {}}
for b in c.PAD_DEV:
    t = ab.prepare(pd.read_csv(HERE / "data/analog" / f"paderborn_{b}.csv"))
    s = json.loads((HERE / "data/analog/summary.json").read_text())["paderborn"][b]["reference_start"]
    out["bearings"][b] = {k: float(t[f"accA_{k}"].iloc[s:s + 150].median()) for k in BW}
lvl = pd.DataFrame(out["bearings"]).T
out["quietest_healthy_g"] = lvl.min().to_dict()
rows = {}
for bits in (8, 10, 12, 14, 16):
    lsb = 2 * CH.RANGE_G / 2 ** bits
    rows[bits] = {k: round(20 * np.log10(lvl[k].min() / (lsb / np.sqrt(12) * np.sqrt(w / (CH.FS_ADC / 2)))), 1) for k, w in BW.items()}
rows["sensor_noise"] = {k: round(20 * np.log10(lvl[k].min() / (CH.NOISE_UG * 1e-6 * np.sqrt(w))), 1) for k, w in BW.items()}
out["margin_db_quietest_bearing"] = rows
(HERE / "results/adc_margin.json").write_text(json.dumps(out, indent=1) + "\n")
print(lvl.round(4).to_string()); print(pd.DataFrame(rows).T.to_string())
