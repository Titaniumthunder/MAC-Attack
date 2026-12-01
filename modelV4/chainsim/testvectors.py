"""Test vectors for the C port: raw ADC window -> features -> z -> 13 inputs -> INT4 inputs -> 4 outputs.

  python modelV4/chainsim/testvectors.py --model modelV3/export/20261118-230616_A_int4_int4/seed0

Bearing B03 through the BOM chain (build_bom.py, variant bom96_5v): ADXL1005 at 5 V on the EVAL-ADXL1005Z, the
EVAL-AD7988-1-PMDZ at VREF 5 V and 96 kSPS, unsigned 16-bit codes. The baseline is
fitted on B03's own commissioning rows (as the ARM will on our motor) and written as baseline.json. Vectors:
  healthy_0..3   the first 4 measurements after the baseline
  late_0..3      the last 4 measurements of the recording (end stage)
Every number is computed by reference.py and checked against the pipeline before it is written.
Writes spec/testvectors/: <name>.adc.bin (uint16 little-endian AD7988 codes, 153,600), <name>.json, baseline.json,
README.md.
"""
import argparse, json, sys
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
import chain as CH
import reference as RF
import build_bom as BB
import anomaly_baseline as ab                      # model/
import paderborn as pb                             # model/

OUT = HERE / "spec" / "testvectors"
EXP = "B03"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", default="bom96_5v", choices=list(BB.VARIANTS))
    ap.add_argument("--model", type=Path, default=c.REPO / "modelV3/export/20261118-230616_A_int4_int4/seed0")
    a = ap.parse_args()
    q = json.loads((a.model / "quant4.json").read_text())
    t = ab.prepare(pd.read_csv(HERE / "data" / a.variant / f"paderborn_{EXP}.csv", parse_dates=["timestamp"]))
    start, _ = F.commission(t)
    d = t.iloc[start:].reset_index(drop=True)
    Fm = np.column_stack([np.log(d[f"accA_{k}"]) if lg else d[f"accA_{k}"] for k, lg in c.FEATURES])
    rpm = d.speed_rpm.to_numpy()
    base = RF.fit_baseline(Fm[:c.REF_N], rpm[:c.REF_N])
    Z, s = RF.zscore(Fm, rpm, base)
    # the pipeline, for the check
    mb = F.baseline(d.iloc[:c.REF_N], np.array(c.SIGMA_FLOOR))
    s2, Z2 = ab.score(d, mb)
    assert np.allclose(Z, Z2, rtol=0, atol=1e-12) and abs(base["tau"] - mb["tau"]) < 1e-12
    files = dict(zip(*prep.mat_files(c.PADERBORN_RAW / EXP, EXP)[::-1]))
    v = BB.VARIANTS[a.variant]
    adc = CH.AD7988(v["vref"], v["vdd"])
    for old in OUT.glob("*.adc.bin"):
        old.unlink()                                # the earlier 128 kS/s int16 vectors
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "baseline.json").write_text(json.dumps({
        "bearing": EXP, "chain": a.variant, **v, "reference_rows": c.REF_N, "reference_start_measurement_id":
        int(d.measurement_id.iloc[0]), "speed_term": base["speed"], "B_rows_intercept_then_ln_rpm": base["B"].tolist(),
        "sigma": base["sigma"].tolist(), "tau": base["tau"], "feature_order": [k for k, _ in c.FEATURES]}, indent=1) + "\n")
    picks = {f"healthy_{i}": c.REF_N + i for i in range(4)} | {f"late_{i}": len(d) - 4 + i for i in range(4)}
    summary = []
    for name, i in picks.items():
        mid = int(d.measurement_id.iloc[i])
        m = sio.loadmat(files[mid], variable_names=["measTime", "accHorizRear_A"])
        fs = min(F.RESAMPLE, key=lambda n: abs(n - 1 / np.diff(m["measTime"].ravel()).mean()))
        y, _ = CH.analog(m["accHorizRear_A"].ravel() * pb.P["g_per_v"], fs, seed=[int(EXP[1:]), mid, ord("A")],
                         noise_ug=v["noise"])
        code = adc.codes(CH.sample(y, v["fs"]))
        g = adc.to_g(code)
        x42 = RF.lowpass(RF.resample(g, v["fs"]))
        raw, fm = RF.features(x42)
        assert np.allclose(fm, Fm[i], rtol=1e-8, atol=1e-8), (name, fm, Fm[i])  # = build.py's table (stored to 9 digits)
        z, sc = RF.zscore(fm, rpm[i], base)
        x = RF.inputs(Z[max(0, i - c.HIST + 1):i + 1], sc[0], rpm[i])
        a0 = RF.int4_inputs(x.astype(np.float64), q)
        out = RF.network(a0, q)
        code.astype("<u2").tofile(OUT / f"{name}.adc.bin")
        rec = {"measurement_id": mid, "row_after_reference_start": i, "adc": {"part": "AD7988-1", "fs": v["fs"], "bits": 16,
               "vref": v["vref"], "sensor_vdd": v["vdd"], "sensitivity_v_per_g": adc.sens,
               "to_g": "g = ((code + 0.5) * vref / 65536 - sensor_vdd / 2) / sensitivity_v_per_g",
               "file": f"{name}.adc.bin", "format": "uint16 little-endian, straight binary", "n": len(code),
               "first_8_codes": code[:8].tolist(), "sum_codes": int(code.sum())},
               "rpm": float(rpm[i]),
               "x42": {"n": len(x42), "first_8": x42[:8].tolist(), "last_8": x42[-8:].tolist(), "sum_sq": float((x42 ** 2).sum())},
               "features_raw_g": dict(zip([k for k, _ in c.FEATURES], raw.tolist())),
               "model_values": fm.tolist(), "z": z[0].tolist(), "s": float(sc[0]), "s_over_tau": float(sc[0] / base["tau"]),
               "z_previous_rows_oldest_first": Z[max(0, i - c.HIST + 1):i].tolist(),
               "inputs_float32": [float(v) for v in x], "int4_inputs": a0.tolist(), "outputs": out.tolist(),
               "status_class": ["healthy", "developing", "faulty"][int(np.argmax(out[:3]))],
               "health_pct": float(100 / (1 + np.exp(-out[3])))}
        (OUT / f"{name}.json").write_text(json.dumps(rec, indent=1) + "\n")
        summary.append(f"| {name} | {mid} | {rpm[i]:.0f} | {sc[0] / base['tau']:.2f} | {' '.join(map(str, a0))} | "
                       f"{rec['status_class']} | {rec['health_pct']:.1f} |")
    (OUT / "README.md").write_text(f"""# Test vectors (generated by testvectors.py)

Bearing {EXP} (Paderborn, rear accelerometer) through the BOM chain (`build_bom.py`, `{a.variant}`): ADXL1005 at
{v["vdd"]} V, AD7988-1 at VREF {v["vref"]} V and {v["fs"]} S/s, 16-bit straight-binary codes. Model: `{a.model.relative_to(c.REPO).as_posix()}` (quant4.json).

- `baseline.json`: B (rows: intercept, then ln rpm if speed_term), sigma, tau, fitted on the first {c.REF_N} rows from
  the reference start, exactly as FEATURE_SPEC.md section 6. Use it, do not refit, so the z values compare.
- `<name>.adc.bin`: the capture as the AD7988-1's uint16 little-endian codes ({int(1.6 * v["fs"])} of them);
  g = ((code + 0.5) * VREF / 65536 - VDD / 2) / (0.020 * VDD / 5) (FEATURE_SPEC.md section 1).
- `<name>.json`: every intermediate value. `z_previous_rows_oldest_first` are the z of the rows before it, needed
  for the history inputs (m4_*). `x42` gives the first and last 8 samples after resampling and filtering, and
  the sum of squares, to check steps 2 and 3 without dumping 67,200 numbers.

Expected agreement in double precision: x42 and the features to about 1e-12 relative, z to 1e-10, and the
`int4_inputs` and the `status_class` exactly. Outputs agree to 1e-9 if the INT4 inputs agree.

| Vector | Measurement | rpm | s / tau | INT4 inputs | Status | Health % |
|---|---|---|---|---|---|---|
""" + "\n".join(summary) + "\n")
    print("\n".join(summary))


if __name__ == "__main__":
    main()
