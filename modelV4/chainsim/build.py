"""Feature tables of the development data through every simulated chain variant, then one rows.npz per variant.

  python modelV4/chainsim/build.py            (about 10-20 minutes; tables are cached, delete a CSV to redo it)

Each raw capture is read once; every variant is made from it:
  ideal          the recording through modelV4's pipeline as in training (must reproduce modelV3/data exactly)
  analog         ADXL1005 response + noise + eval-board RC + clipping, no ADC rounding
  adc16 .. adc8  analog + an N-bit ADC across +/-100 g
  frontC_ideal   the front horizontal accelerometer (accHorizFrontal_C) instead of the rear one, no chain
  frontC_adc16   the front one through the chain and a 16-bit ADC
Ottawa (held-out evaluation) gets ideal, analog and adc16 .. adc8; its accelerometer column is taken as m/s^2
(see README) and converted to g. Writes modelV4/chainsim/data/<variant>/{paderborn_<B>.csv, ottawa.csv, rows.npz,
folds.json, summary.json}. Nothing under model/, modelV2/ or modelV3/ is written.
"""
import json, sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))                 # modelV4/
sys.dont_write_bytecode = True

import numpy as np
import pandas as pd
import scipy.io as sio

import config as c
import pipeline as F
import prep
import paderborn as pb                             # model/
import chain as CH

OUT = HERE / "data"
BITS = (16, 14, 12, 10, 8)
PAD_VARIANTS = ["ideal", "analog", *[f"adc{b}" for b in BITS], "frontC_ideal", "frontC_adc16"]
OTT_VARIANTS = ["ideal", "analog", *[f"adc{b}" for b in BITS]]
G_PER_MS2 = 1 / 9.80665


def feats(x128_or_native, fs):
    x = F.to_42k(x128_or_native, fs)
    assert len(x) == c.WIN, len(x)
    return F.window_features(x)


def pad_file(args):
    """One Paderborn .mat file -> {variant: features}, plus the clipped fraction."""
    path, bnum, mid = args
    m = sio.loadmat(path, variable_names=["measTime", "accHorizRear_A", "accHorizFrontal_C"])
    fs = min(F.RESAMPLE, key=lambda n: abs(n - 1 / np.diff(m["measTime"].ravel()).mean()))
    out = {}
    for ch, key in (("A", "accHorizRear_A"), ("C", "accHorizFrontal_C")):
        x = m[key].ravel().astype(float) * pb.P["g_per_v"]
        pre = "" if ch == "A" else "frontC_"
        out[pre + "ideal"] = feats(x, fs)
        y, clip = CH.analog(x, fs, seed=[bnum, mid, ord(ch)])
        if ch == "A":
            out["analog"] = feats(y, CH.FS_ADC)
            out["_clipped"] = clip
            for b in BITS:
                out[f"adc{b}"] = feats(CH.adc(y, b)[1], CH.FS_ADC)
        else:
            out["frontC_adc16"] = feats(CH.adc(y, 16)[1], CH.FS_ADC)
    return out


def paderborn(exp):
    if all((OUT / v / f"paderborn_{exp}.csv").exists() for v in PAD_VARIANTS):
        return {v: pd.read_csv(OUT / v / f"paderborn_{exp}.csv", parse_dates=["timestamp"]) for v in PAD_VARIANTS}
    folder = c.PADERBORN_RAW / exp
    files, ids = prep.mat_files(folder, exp)
    df = pb.load_csvs(folder, exp)
    assert len(files) == len(df)
    with ProcessPoolExecutor(8) as ex:
        res = list(ex.map(pad_file, [(p, int(exp[1:]), i) for p, i in zip(files, ids)], chunksize=8))
    tables = {}
    for v in PAD_VARIANTS:
        feats_v = pd.DataFrame([r[v] for r in res])
        feats_v.insert(0, "measurement_id", ids)
        if v == "analog":
            feats_v["clipped_frac"] = [r["_clipped"] for r in res]
        t = pb.annotate(pd.concat([feats_v, df], axis=1), pb.META["experiments"].get(exp))
        t.insert(0, "experiment", exp)
        t.to_csv(c.writable(OUT / v / f"paderborn_{exp}.csv"), index=False, float_format="%.9g")
        tables[v] = pd.read_csv(OUT / v / f"paderborn_{exp}.csv", parse_dates=["timestamp"])
    print(f"{exp}: {len(files)} captures, clipped samples: max {max(r['_clipped'] for r in res):.2e}", flush=True)
    return tables


def ottawa_file(args):
    n, stage = args
    p = prep.ottawa_file(n, stage)
    a = sio.loadmat(p)[p.stem]
    raw = a[:, 0] * G_PER_MS2
    sig = {"ideal": (raw, c.FS)}
    y, clip = CH.analog(raw, c.FS, seed=[1000 + n, stage, 0], pcb=False)   # Ottawa used a PCB 623C01: no 25 kHz undo
    sig["analog"] = (y, CH.FS_ADC)
    for b in BITS:
        sig[f"adc{b}"] = (CH.adc(y, b)[1], CH.FS_ADC)
    xs = {v: F.to_42k(s, f) for v, (s, f) in sig.items()}
    half, rows = len(a) // 2, {v: [] for v in OTT_VARIANTS}
    for w, i in enumerate(range(0, len(xs["ideal"]) - c.WIN + 1, c.WIN // 2)):
        role = "stage" if stage else "baseline" if i + c.WIN <= half else "healthy" if i >= half else "skip"
        for v in OTT_VARIANTS:
            rows[v].append({"bearing": n, "stage": stage, "win": w, "role": role, "speed_rpm": a[0, 2],
                            "temp_diff": a[i:i + c.WIN, 4].mean(), **F.window_features(xs[v][i:i + c.WIN])})
    return rows, clip


def ottawa():
    if all((OUT / v / "ottawa.csv").exists() for v in OTT_VARIANTS):
        return {v: pd.read_csv(OUT / v / "ottawa.csv") for v in OTT_VARIANTS}
    jobs = [(n, s) for n in c.OTT_DEV for s in (0, 1, 2)]
    with ProcessPoolExecutor(8) as ex:
        res = list(ex.map(ottawa_file, jobs))
    out = {}
    for v in OTT_VARIANTS:
        d = pd.DataFrame(sum((r[0][v] for r in res), []))
        d["ln_speed"] = np.log(d.speed_rpm)
        d.to_csv(c.writable(OUT / v / "ottawa.csv"), index=False, float_format="%.9g")
        out[v] = pd.read_csv(OUT / v / "ottawa.csv")
    print(f"Ottawa: {len(jobs)} recordings, clipped samples: max {max(r[1] for r in res):.2e}", flush=True)
    return out


def rows_for(tables, ott, ref_n=None):
    """prep.main's rows from one variant's tables (ref_n: another baseline length, for the baseline-size study)."""
    old = c.REF_N
    if ref_n:
        c.REF_N = ref_n
    try:
        floor = np.array(c.SIGMA_FLOOR)
        parts, info = [], {}
        for b, t in tables.items():
            r, info[b] = prep.paderborn_rows(b, t, floor)
            parts.append(r)
        if ott is not None:
            parts += [prep.ottawa_rows(n, t.reset_index(drop=True), floor) for n, t in ott.groupby("bearing")]
        return {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}, info
    finally:
        c.REF_N = old


def main():
    pad = {b: paderborn(b) for b in c.PAD_DEV}
    ott = ottawa()
    for v in PAD_VARIANTS:
        o = ott.get(v.replace("frontC_", "")) if v != "frontC_ideal" else ott["ideal"]
        rows, info = rows_for({b: pad[b][v] for b in c.PAD_DEV}, o)
        np.savez(c.writable(OUT / v / "rows.npz"), **rows)
        (OUT / v / "summary.json").write_text(json.dumps({"paderborn": info}, indent=1, default=float) + "\n")
        (OUT / v / "folds.json").write_text(json.dumps(prep.folds(c.PAD_DEV), indent=1) + "\n")
        print(v, {b: (i["reference_start"], i["onset_row"], round(i["end_score_over_tau"], 1)) for b, i in info.items()},
              flush=True)


if __name__ == "__main__":
    main()
