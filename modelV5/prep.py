"""Data prep: raw Paderborn and Ottawa recordings -> feature tables -> inputs and labels -> modelV5/data/rows.npz, folds.json.

  python modelV5/prep.py

Feature tables are cached in modelV5/data/ (delete a CSV to recompute it). Locked bearings are refused.
"""
import json, re
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd
import scipy.io as sio

import config as c
import pipeline as F
import anomaly_baseline as ab                      # modelV4/base
import paderborn as pb                             # modelV4/base: CSV readers and row annotation

OTT_FOLDER = {"inner": ("2_Inner_Race_Faults", "I"), "outer": ("3_Outer_Race_Faults", "O"),
              "ball": ("4_Ball_Faults", "B"), "cage": ("5_Cage_Faults", "C")}


def pad_features(volts, fs):
    x = F.to_42k(volts * pb.P["g_per_v"], fs)
    if len(x) != c.WIN:
        raise ValueError(f"{len(x)} samples at 42 kHz, expected {c.WIN}")
    return F.window_features(x)


def pad_file(path):
    m = sio.loadmat(path, variable_names=["measTime", "accHorizRear_A"])
    fs = min(F.RESAMPLE, key=lambda n: abs(n - 1 / np.diff(m["measTime"].ravel()).mean()))
    return pad_features(m["accHorizRear_A"].ravel().astype(float), fs)


def pad_packed(folder):
    """The same for a recording packed into one file of 16-bit readings (nothing is lost: meta.json turns them into volts)."""
    meta, readings = json.loads((folder / "meta.json").read_text()), np.load(folder / "vibration.npy", mmap_mode="r")
    ch = meta["channels"].index("accHorizRear_A")
    offset, step = meta["offset_volts"][ch], meta["step_volts"][ch]
    return [pad_features(offset + step * m[ch].astype(float), meta["sampling_rate_hz"]) for m in readings]


def mat_files(folder, exp):
    """The bearing's .mat files in measurement order (by number: names have 4 or 5 digits), checked to be 1..n."""
    num = lambda p: int(re.fullmatch(rf"data_{exp}_M(\d{{4,5}})\.mat", p.name).group(1))
    files = sorted((folder / "vibrationData").glob("*.mat"), key=num)
    ids = [num(p) for p in files]
    if ids != list(range(1, len(ids) + 1)):
        raise SystemExit(f"{exp}: measurement ids are not 1..{len(ids)}")
    return files


def paderborn_table(exp):
    """One row per measurement: the 42-kHz rear-accelerometer features merged with the rig's CSVs."""
    c.assert_unlocked([exp])
    cache = c.DATA / f"paderborn_{exp}.csv"
    if cache.exists():
        return pd.read_csv(cache, parse_dates=["timestamp"])
    folder = c.PACKED_RAW / exp
    if folder.exists():
        feats = pad_packed(folder)
    else:
        folder = c.PADERBORN_RAW / exp
        with ProcessPoolExecutor(8) as ex:
            feats = list(ex.map(pad_file, mat_files(folder, exp), chunksize=16))
    df = pb.load_csvs(folder, exp)
    if len(feats) != len(df):
        raise SystemExit(f"{exp}: {len(feats)} vibration measurements but {len(df)} CSV rows")
    feats = pd.DataFrame(feats)
    feats.insert(0, "measurement_id", range(1, len(feats) + 1))
    df = pb.annotate(pd.concat([feats, df], axis=1), pb.META["experiments"].get(exp))
    df.insert(0, "experiment", exp)
    df.to_csv(c.writable(cache), index=False, float_format="%.9g")
    return df


def ottawa_file(n, stage):
    folder, letter = ("1_Healthy", "H") if stage == 0 else OTT_FOLDER[c.OTT_TYPE[n]]
    return c.OTTAWA_RAW / folder / f"{letter}_{n}_{stage}.mat"


def ottawa_table(bearings=c.OTT_DEV):
    """One row per 1.6-s window (50 % overlap). role: baseline (first 5 s of the healthy recording), healthy (last
    5 s), skip (the window across the middle), or stage (a stage-1 or stage-2 recording)."""
    c.assert_unlocked(bearings)
    cache = c.DATA / "ottawa.csv"
    if cache.exists() and bearings == c.OTT_DEV:
        return pd.read_csv(cache)
    rows = []
    for n in bearings:
        for stage in (0, 1, 2):
            p = ottawa_file(n, stage)
            a = sio.loadmat(p)[p.stem]              # Accelerometer, Acoustic, Speed, Load, Temperature Difference
            x, half = F.to_42k(a[:, 0], c.FS), len(a) // 2
            for w, i in enumerate(range(0, len(x) - c.WIN + 1, c.WIN // 2)):
                role = "stage" if stage else "baseline" if i + c.WIN <= half else "healthy" if i >= half else "skip"
                rows.append({"bearing": n, "stage": stage, "win": w, "role": role, "speed_rpm": a[0, 2],
                             "temp_diff": a[i:i + c.WIN, 4].mean(), **F.window_features(x[i:i + c.WIN])})
    df = pd.DataFrame(rows)
    df["ln_speed"] = np.log(df.speed_rpm)
    if bearings == c.OTT_DEV:
        df.to_csv(c.writable(cache), index=False, float_format="%.9g")
    return df


def bearing(exp):
    """One Paderborn bearing's operating measurements, from the start of its set-up to the last one in which the machine runs (after
    B16's last one it had stopped): (table, the set-up's first row, its D)."""
    d = ab.prepare(paderborn_table(exp))
    return F.commission(d[:np.flatnonzero(d.speed_rpm > c.SILENT_X * d.speed_rpm.median())[-1] + 1])


def paderborn_rows(exp):
    d, start, Ds = bearing(exp)
    base = F.baseline(d.iloc[:c.REF_N])
    R = F.rise(d, base)
    Q = F.quietest(R)
    U = F.hindsight(R, Q)
    y, damage, fault = F.labels(U)
    n, mins = len(d), d.operating_min.to_numpy()
    E = np.column_stack([d[f"accA_{b}"] ** 2 for b in c.BANDS])
    left = lambda k: float(mins[-1] - mins[min(k, n - 1)])
    info = {"rows": n, "set_up_starts_at": int(start), "step_D": Ds, "speed_term": base["cond"] == "speed",
            "damage_row": damage, "fault_row": fault, "damage_min_before_end": left(damage), "fault_min_before_end": left(fault),
            "loudest_before_damage_x": float(np.exp(U[c.REF_N:max(damage - c.LABEL_BUF, c.REF_N + 1)].max())),
            "loudest_at_end_x": float(np.exp(U[-1].max())),
            "quietest_healthy_level_x": dict(zip(c.RISE_FEATURES, np.exp(Q[-1]).round(3).tolist()))}
    return {"ds": np.zeros(n, int), "bearing": np.full(n, exp), "seq": np.zeros(n, int), "k": np.arange(n), "minutes": mins,
            "mid": d.measurement_id.to_numpy(), "rpm": d.speed_rpm.to_numpy(), "L": F.louder(R, Q), "U": U,
            "E": E / E.sum(1, keepdims=True), "y": y, "damaged": np.arange(n) >= damage,
            "health": F.health_target(U.max(1))}, info


def ottawa_rows(n, t):
    """t: the windows of one bearing, against its own healthy baseline (5 windows). Only ever tested on, never trained on."""
    R = F.rise(t, F.baseline(t[t.role == "baseline"]))
    recordings = [np.flatnonzero(t.role.isin(["healthy", "stage"]) & (t.stage == st)) for st in (0, 1, 2)]
    i, k = np.concatenate(recordings), sum(map(len, recordings))
    L = np.concatenate([F.louder(R[p], np.zeros((len(p), R.shape[1]))) for p in recordings])   # averages within a recording
    stage = t.stage.to_numpy()[i]
    return {"ds": np.ones(k, int), "bearing": np.full(k, f"U{n:02d}"), "seq": stage, "k": t.win.to_numpy()[i], "minutes": np.zeros(k),
            "mid": np.zeros(k, int), "rpm": t.speed_rpm.to_numpy()[i], "L": L, "U": np.zeros((k, len(c.LOUD))),
            "E": np.full((k, len(c.BANDS)), 1 / len(c.BANDS)), "y": stage, "damaged": stage > 0, "health": np.full(k, np.nan)}


def folds(pad, ott=c.OTT_DEV):
    """Leave one Paderborn bearing out per fold; the Ottawa bearings are dealt round the folds, fault types interleaved."""
    by_type = [[n for n in ott if c.OTT_TYPE[n] == t] for t in OTT_FOLDER]
    order = [(i, g[i]) for i in range(max(map(len, by_type))) for g in by_type if i < len(g)]
    # (j + i): without it, 4 folds and 4 fault types would hold out one whole fault type per fold
    return [{"pad": b, "ott": [f"U{n:02d}" for j, (i, n) in enumerate(order) if (j + i) % len(pad) == f]}
            for f, b in enumerate(pad)]


def main():
    have = [b for b in c.PAD_DEV if (c.DATA / f"paderborn_{b}.csv").exists() or (c.PADERBORN_RAW / b).exists()]
    missing = [b for b in c.PAD_DEV if b not in have]
    if not (c.DATA / "ottawa.csv").exists() and not c.OTTAWA_RAW.exists():
        raise SystemExit(f"Ottawa UORED-VAFCLS not found: put its folder (or a link to it) at {c.RAW / 'ottawa'}")
    parts, info = [], {"paderborn": {}, "missing": missing}
    for b in have:
        rows, info["paderborn"][b] = paderborn_rows(b)
        parts.append(rows)
    parts += [ottawa_rows(n, t.reset_index(drop=True)) for n, t in ottawa_table().groupby("bearing")]
    rows = {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}
    np.savez(c.writable(c.DATA / "rows.npz"), **rows)
    info["counts"] = {f"{'paderborn' if ds == 0 else 'ottawa'} label {y}": int(((rows["ds"] == ds) & (rows["y"] == y)).sum())
                      for ds in (0, 1) for y in (-1, 0, 1, 2)}
    c.writable(c.DATA / "summary.json").write_text(json.dumps(info, indent=1) + "\n")
    c.writable(c.DATA / "folds.json").write_text(json.dumps(folds(have), indent=1) + "\n")
    for b, i in info["paderborn"].items():
        print(f"{b}: {i['rows']} rows; damage from row {i['damage_row']} ({i['damage_min_before_end']:.0f} min before the end), faulty from "
              f"row {i['fault_row']} ({i['fault_min_before_end']:.0f} min); loudest before damage {i['loudest_before_damage_x']:.2f}x, "
              f"at the end {i['loudest_at_end_x']:.1f}x")
    print("rows per label:", info["counts"])
    if missing:
        print(f"\nMISSING raw data: {missing}. Put each bearing's folder in {c.PADERBORN_RAW}/ and run prep again.")


if __name__ == "__main__":
    main()
