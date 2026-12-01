"""The chain with the parts on the team's equipment list (MAC_Attack_Revised_Equipment_BOM_Clean.xlsx, 11 Nov 2026):
EVAL-ADXL1005Z (ADXL1005, ~20 kHz RC) -> EVAL-AD7988-1-PMDZ (16-bit SPI Pmod ADC, 0 V .. VREF, at most 100 kSPS) ->
ZCU104 ARM. The Pmod board's VREF is not confirmed (the AD7988-1 takes 2.5 to 5 V), so both likely setups are built.

  python modelV4/chainsim/build_bom.py           (about 15 min; tables cached in data/<variant>/)

Variants (each Paderborn development bearing and the Ottawa evaluation bearings):
  bom96_5v         ADXL1005 at 5 V (75 ug/rtHz), VREF 5 V (+/-125 g in the codes), 96 kSPS   <- recommended setup
  bom42_5v         the same at 42 kSPS, as the BOM's note plans: no anti-alias filter but the eval board's RC
  bom96_3v3_ref2v5 ADXL1005 at 3.3 V (13.2 mV/g, 125 ug/rtHz: datasheet figure at 3.0 V), VREF 2.5 V: codes hold
                   -125 .. +64 g, 96 kSPS
(VREF 2.5 V with the sensor at 5 V is not built: the sensor's 0 g level, 2.5 V, is the top of the ADC's range, so
every positive half wave is lost.) The ADC samples the analog output with no other filter (chain.sample), so
content between fs/2 and 64 kHz folds back as it will on the board.
"""
import json, sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True

import numpy as np
import pandas as pd
import scipy.io as sio

import config as c
import pipeline as F
import prep
import paderborn as pb                             # model/
import chain as CH
import build as B

VARIANTS = {"bom96_5v": dict(fs=96000, vref=5.0, vdd=5.0, noise=75.0),
            "bom42_5v": dict(fs=42000, vref=5.0, vdd=5.0, noise=75.0),
            "bom96_3v3_ref2v5": dict(fs=96000, vref=2.5, vdd=3.3, noise=125.0)}
OUT = B.OUT


def digitize(x, fs_in, seed, v, pcb=None):
    """One capture in g -> (the g the host computes from the AD7988 codes, at v's rate; fraction of codes at a rail)."""
    y, _ = CH.analog(x, fs_in, seed=seed, noise_ug=v["noise"], pcb=pcb)
    a = CH.AD7988(v["vref"], v["vdd"])
    code = a.codes(CH.sample(y, v["fs"]))
    return a.to_g(code), float(np.mean((code == 0) | (code == 65535)))


def pad_file(args):
    path, bnum, mid = args
    m = sio.loadmat(path, variable_names=["measTime", "accHorizRear_A"])
    fs = min(F.RESAMPLE, key=lambda n: abs(n - 1 / np.diff(m["measTime"].ravel()).mean()))
    x = m["accHorizRear_A"].ravel().astype(float) * pb.P["g_per_v"]
    out = {}
    for name, v in VARIANTS.items():
        g, rail = digitize(x, fs, [bnum, mid, ord("A")], v)      # same noise seed as build.py
        out[name] = {**B.feats(g, v["fs"]), "rail_frac": rail}
    return out


def paderborn(exp):
    if all((OUT / v / f"paderborn_{exp}.csv").exists() for v in VARIANTS):
        return {v: pd.read_csv(OUT / v / f"paderborn_{exp}.csv", parse_dates=["timestamp"]) for v in VARIANTS}
    folder = c.PADERBORN_RAW / exp
    files, ids = prep.mat_files(folder, exp)
    df = pb.load_csvs(folder, exp)
    with ProcessPoolExecutor(8) as ex:
        res = list(ex.map(pad_file, [(p, int(exp[1:]), i) for p, i in zip(files, ids)], chunksize=8))
    tables = {}
    for v in VARIANTS:
        f = pd.DataFrame([r[v] for r in res])
        f.insert(0, "measurement_id", ids)
        t = pb.annotate(pd.concat([f, df], axis=1), pb.META["experiments"].get(exp))
        t.insert(0, "experiment", exp)
        t.to_csv(c.writable(OUT / v / f"paderborn_{exp}.csv"), index=False, float_format="%.9g")
        tables[v] = pd.read_csv(OUT / v / f"paderborn_{exp}.csv", parse_dates=["timestamp"])
    print(exp, {v: f"max rail fraction {max(r[v]['rail_frac'] for r in res):.1e}" for v in VARIANTS}, flush=True)
    return tables


def ottawa_file(args):
    n, stage = args
    p = prep.ottawa_file(n, stage)
    a = sio.loadmat(p)[p.stem]
    raw = a[:, 0] * B.G_PER_MS2
    rows = {}
    for name, v in VARIANTS.items():
        g, _ = digitize(raw, c.FS, [1000 + n, stage, 0], v, pcb=False)
        x = F.to_42k(g, v["fs"])
        half = len(a) // 2
        rows[name] = [{"bearing": n, "stage": stage, "win": w, "speed_rpm": a[0, 2], "temp_diff": a[i:i + c.WIN, 4].mean(),
                       "role": "stage" if stage else "baseline" if i + c.WIN <= half else "healthy" if i >= half else "skip",
                       **F.window_features(x[i:i + c.WIN])}
                      for w, i in enumerate(range(0, len(x) - c.WIN + 1, c.WIN // 2))]
    return rows


def ottawa():
    if all((OUT / v / "ottawa.csv").exists() for v in VARIANTS):
        return {v: pd.read_csv(OUT / v / "ottawa.csv") for v in VARIANTS}
    with ProcessPoolExecutor(8) as ex:
        res = list(ex.map(ottawa_file, [(n, s) for n in c.OTT_DEV for s in (0, 1, 2)]))
    out = {}
    for v in VARIANTS:
        d = pd.DataFrame(sum((r[v] for r in res), []))
        d["ln_speed"] = np.log(d.speed_rpm)
        d.to_csv(c.writable(OUT / v / "ottawa.csv"), index=False, float_format="%.9g")
        out[v] = pd.read_csv(OUT / v / "ottawa.csv")
    return out


def main():
    pad = {b: paderborn(b) for b in c.PAD_DEV}
    ott = ottawa()
    for v in VARIANTS:
        rows, info = B.rows_for({b: pad[b][v] for b in c.PAD_DEV}, ott[v])
        np.savez(c.writable(OUT / v / "rows.npz"), **rows)
        (OUT / v / "summary.json").write_text(json.dumps({"paderborn": info, "chain": VARIANTS[v]}, indent=1, default=float) + "\n")
        (OUT / v / "folds.json").write_text(json.dumps(prep.folds(c.PAD_DEV), indent=1) + "\n")
        print(v, {b: (i["reference_start"], i["onset_row"], round(i["end_score_over_tau"], 1)) for b, i in info.items()}, flush=True)


if __name__ == "__main__":
    main()
