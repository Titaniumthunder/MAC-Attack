# chainsim: our measurement chain, simulated on the development data

The question: does modelV3 still work when its input comes from the hardware on the team's equipment list
(`MAC_Attack_Revised_Equipment_BOM_Clean.xlsx`, 11 Nov 2026) instead of the Paderborn rig's sensors? That hardware
is the **EVAL-ADXL1005Z** wideband accelerometer eval board, the **EVAL-AD7988-1-PMDZ** 16-bit SPI Pmod ADC (at most
100 kSPS), the ZCU104's ARM, and the Hall-effect RPM sensor. No temperature sensor, so the temperature rule stays
off. The 30 Nov 2026 answers are below. Nothing here writes under `model/`, `modelV2/` or `modelV3/`
(`config.writable` refuses it); modelV3's runs and export are only read.

## Answers

1. **The BOM chain does not hurt modelV3.** With the EVAL-ADXL1005Z and the AD7988-1 at 96 kSPS, FP32 and INT4 give
   the same numbers as on the original data (table below). No retrain was needed, so there is no modelV4 network;
   modelV4 keeps running modelV3's INT4 export.
2. **The AD7988-1 (16-bit) is enough.** In the generic sweep, 10 effective bits is the fewest that works and 8
   fails. The AD7988-1's 16 bits leave about 6 bits of margin, and its rounding noise stays 27 dB under the
   sensor's own noise even on the quietest healthy band.
3. **Run it at 96 kSPS, not 42 kSPS** as the equipment list's note says. At 42 kSPS the only anti-alias filter is
   the eval board's first-order 20 kHz RC, so everything from 21 to 63 kHz folds into the model's bands, including
   the ADXL1005's 42 kHz resonance. The Paderborn recordings have little energy there, so 42 kSPS still passed in
   simulation (B12's first Warning even came earlier). But our motor's content near 42 kHz is unknown, and the
   resonance amplifies it. At 96 kSPS that content lands above 15 kHz, where the software filter removes it. 96
   kSPS is within the AD7988-1's 100 kSPS.
4. **Check the Pmod board's VREF before wiring.** The AD7988-1 reads 0 V to VREF (2.5 to 5 V allowed); the board's
   value could not be confirmed online. With VREF 5 V, run the ADXL1005 at 5 V. With VREF 2.5 V, run it at 3.3 V: at
   5 V its 0 g output (2.5 V) would be the top of the ADC's range and every positive half wave would be lost. Both
   working setups were simulated and give the same results.
5. **Mount the single axis radially and horizontally on the housing of the monitored bearing**, as the training
   data's rear accelerometer was. Fix it rigidly (stud or thin epoxy), as close to the bearing as possible.
6. **Startup baseline: 100 healthy measurements** (about 30 min at one every 18 s), the same as training. 75 already
   gives INT4 false alarms (46 of 1,050 healthy rows), and 50 or fewer gives many. The 16-bit generic chain and the
   BOM chain give the same numbers here.
7. **C port:** `FEATURE_SPEC.md` (written for the AD7988-1 at 96 kSPS), constants in `spec/feature_coeffs.h`, test
   vectors in `spec/testvectors/` (AD7988-1 codes, 96 kSPS).

## The BOM chain (`build_bom.py`, `results/comparison_modelV3_bom.md`)

| Setup | Model | End stages | Healthy rows alarmed (Failing / Warning) | Health MAE before / after | Ottawa H->H / D->F | Failing min before end, B02 B03 B04 B08 B09 B11 | B12 (3 seeds) | B12 first Warning |
|---|---|---|---|---|---|---|---|---|
| original data | FP32 | 21/21 | 0 / 0 of 3150 | 4.8 / 11.1 % | 1.00 / 1.00 | 76 20 210 214 646 339 | 41, 41, 41 | 41 |
| original data | INT4 | 21/21 | 0 / 0 | 0.9 / 10.3 % | 1.00 / 1.00 | 76 20 210 214 646-653 339 | 33, 33, 3 | 41 |
| **ADXL1005 5 V, AD7988-1 VREF 5 V, 96 kSPS** | FP32 | 21/21 | 0 / 0 | 4.7 / 11.2 % | 1.00 / 1.00 | the same | 41, 41, 41 | 66 |
| **ADXL1005 5 V, AD7988-1 VREF 5 V, 96 kSPS** | INT4 | 21/21 | 0 / 0 | 0.8 / 10.6 % | 1.00 / 1.00 | the same | 33, 33, 1 | 66 |
| ADXL1005 3.3 V, VREF 2.5 V, 96 kSPS | FP32 / INT4 | 21/21 | 0 / 0 | 4.7 / 11.2, 0.8 / 10.6 % | 1.00 / 1.00 | the same | as above | 66 |
| ADXL1005 5 V, VREF 5 V, **42 kSPS** | FP32 | 21/21 | 0 / 0 | 4.8 / 11.3 % | 1.00 / 1.00 | the same | 41, 41, 41 | 88 |
| ADXL1005 5 V, VREF 5 V, **42 kSPS** | INT4 | 21/21 | 0 / 0 | 0.9 / 10.7 % | 1.00 / 1.00 | the same | 33, 33, 3 | 88 |

The ADC model (`chain.AD7988`) gives straight-binary codes 0..65535 for 0 V..VREF, truncating as a SAR converter
does; it is sampled with no filter beyond the RC (`chain.sample`), so out-of-band content aliases. No code reached
a rail on any bearing. The 3.3 V setup uses 125 ug/rtHz (the datasheet's figure at 3.0 V) instead of 75.

**End to end through modelV4's live program** (`e2e_bom.py`): B03's 614 measurements written as AD7988-1 code files
(uint16 `.npy`, 96 kSPS, sidecar with fs, rpm and time), read by `live.py --sensor` with the shipped
`sensor_example.json` settings (units `counts`, VREF / 65536 per count). Compared with `live.py --replay` of the
recording: commissioning, baseline and every row run; the status level agrees on 612 of 614 measurements, and the
network's class on 613. The first Warning is the same row (548). The first Failing comes at row 550 instead of 548,
two measurements (about 40 s) later. The health % shown differs by at most 3.5 points.

The generic study below (an ideal N-bit ADC across +/-100 g at 128 kS/s) is how the bit count was settled.

## The generic chain (`chain.py`, `build.py`)

```
recording (g)  -> divide out the PCB 603C01's 25 kHz resonance (the rig's sensor; Paderborn only)
               -> ADXL1005: 2nd-order resonance 42 kHz (Q 8, assumed)
               -> + 75 ug/rtHz white noise (datasheet, 5 V)
               -> EVAL board RC low-pass, 20 kHz (product page: "about 20 kHz")
               -> clip at +/-100 g
               -> ADC, N bits across +/-100 g, round to nearest, at 128 kS/s
               -> modelV4's pipeline, unchanged (resample to 42 kHz, 15 kHz low-pass, features ...)
```
Net gain against the recording: -0.5 dB at 5 kHz, -2.0 dB at 10 kHz, -4.6 dB at 15 kHz. Recordings below 128 kHz
(B11, B12 at 64 kHz; Ottawa at 42 kHz) are resampled to 128 kHz first, so every variant digitizes at the same
rate. The noise is seeded per capture: reruns are identical. The Ottawa accelerometer column is taken as m/s^2,
because the dataset gives the sensor's range as +/-490 m/s^2 (only clipping depends on this).

## Results (`run_v3.py`, `results/comparison_modelV3.md`)

Validation folds as in modelV3: 7 Paderborn bearings x 3 seeds, each scored by the networks that never saw it.
Each variant's baseline is refitted on its own data, as commissioning on our sensor will. The "ideal" variant (the
recording through the pipeline, no chain) reproduces modelV3's data to about 1e-6 and gives exactly its numbers.

| Data | Model | End stages | Healthy rows alarmed (Failing / Warning) | Health MAE before / after | Ottawa H->H / D->F | Failing min before end: B02 B03 B04 B08 B09 B11 | B12 (3 seeds) |
|---|---|---|---|---|---|---|---|
| original | FP32 | 21/21 | 0 / 0 of 3150 | 4.8 / 11.1 % | 1.00 / 1.00 | 76 20 210 214 646 339 | 41, 41, 41 |
| original | INT4 | 21/21 | 0 / 0 | 0.9 / 10.3 % | 1.00 / 1.00 | 76 20 210 214 646-653 339 | 33, 33, 3 |
| chain, 16-bit | FP32 | 21/21 | 0 / 0 | 4.7 / 11.2 % | 1.00 / 1.00 | the same | 41, 41, 41 |
| chain, 16-bit | INT4 | 21/21 | 0 / 0 | 0.8 / 10.6 % | 1.00 / 1.00 | the same | 33, 33, 1 |
| chain, 12-bit | FP32 / INT4 | 21/21 | 0 / 0 | as 16-bit | 1.00 / 1.00 | the same | as 16-bit |
| chain, 10-bit | FP32 / INT4 | 21/21 | 0 / 0 | 4.7 / 11.0, 0.8 / 10.4 % | 1.00 / 1.00 | the same | as 16-bit |
| chain, 8-bit | FP32 | 21/21 | 0 / 0 | 4.7 / 9.7 % | 1.00 / **0.97** | B09 652, rest the same | 41, 41, 41 |
| chain, 8-bit | INT4 | 21/21 | **18** / 18 | 1.0 / 8.9 % | 1.00 / 1.00 | B09 652-662, rest the same | 35, 35, 1 |
| front accel., no chain | INT4 | 21/21 | **36** / 36 | 0.9 / 6.4 % | 1.00 / 1.00 | B03 18, B09 646-662, rest the same | 41, 41, 15 |
| front accel., 16-bit | INT4 | 21/21 | **18** / 18 | 0.8 / 6.3 % | 1.00 / 1.00 | B03 18, B09 646-662, rest the same | 41, 41, 13 |
| front accel., 16-bit | FP32 | 21/21 | 0 / 0 | 4.7 / 6.8 % | 1.00 / 1.00 | B03 18-19, rest the same | 41, 41, 41 |

- The first Warning comes at the same time as on the original data at every bit depth from 10 to 16. The one
  exception is B12, which now warns 66 min before the end instead of 41, slightly earlier. At 8 bits B08's first
  Warning moves from 424 to 341 min before the end.
- The only difference at 10-16 bits is B12's weak INT4 seed (Failing 1 min before the end instead of 3). B12 is the
  hardest bearing, and that seed was already the weak spot of modelV3.
- The 18 / 36 "healthy rows alarmed" (8-bit, front accelerometer) are all on B09. Failing comes at row 132 instead of
  about 170, roughly 15 min before B09's sustained onset; the detector itself fires at row 158. So they are early
  calls on a bearing that fails early, not alarms on a healthy one. They still count, as in modelV3's metric.
- Clipping at +/-100 g never happened on Paderborn (the rig's sensor was +/-50 g) and touched 4 samples per million
  on Ottawa. So +/-100 g is enough range. The ADXL1005's 42 kHz resonance can only ring with what the recordings
  hold below 64 kHz, so a machine with strong content near 42 kHz could still clip (see limits).

### ADC margin (`adc_margin.py`, `results/adc_margin.json`)

Healthy signal on the quietest bearing against the rounding noise of an ideal N-bit ADC (dB, higher is better). The
last row is the ADXL1005's own noise, which no ADC can beat.

| | 10 Hz-1 kHz | 1-5 kHz | 5-15 kHz | RMS |
|---|---|---|---|---|
| 8-bit | 18 | 12 | **-4** | 13 |
| 10-bit | 30 | 25 | 8 | 25 |
| 12-bit | 42 | 37 | 21 | 38 |
| 16-bit | 66 | 61 | 45 | 62 |
| sensor noise (75 ug/rtHz) | 40 | 34 | 18 | 35 |

At 12 bits the ADC adds about as much noise as the sensor already has; at 16 bits it adds almost none. 9 bits was
not tested.

### Baseline size (`baseline_size.py`, `results/baseline_size_adc16.json`)

16-bit chain; healthy rows = the 50 measurements right after the standard 100-row reference, 7 bearings x 3 seeds.

| Healthy measurements in the baseline | About | INT4: healthy rows alarmed | INT4: bearing-seeds with a false alarm | FP32: rows | End stages |
|---|---|---|---|---|---|
| 10 | 3 min | 1050/1050 | 21/21 | 1050/1050 | 21/21 |
| 20 | 6 min | 519/1050 | 12/21 | 519/1050 | 21/21 |
| 30 | 9 min | 240/1050 | 6/21 | 219/1050 | 21/21 |
| 50 | 15 min | 219/1050 | 6/21 | 196/1050 | 21/21 |
| 75 | 23 min | 46/1050 | 2/21 | 0/1050 | 21/21 |
| **100** | **30 min** | **0/1050** | **0/21** | **0/1050** | **21/21** |
| 150 | 45 min | (rows used as reference) | | | 21/21 |

In this study only, the commissioning step check scales with the reference length (k from n/5 to 4n/5). pipeline.py
is unchanged.

## Mounting

- **Direction:** radial and horizontal: perpendicular to the shaft, and across the direction of the radial load and
  gravity. Every Paderborn training channel was horizontal on the bearing housing (A rear, C front; the vertical
  sensor on the load lever is not in the data set). The eval board's sensitive axis is the one marked on the board
  and in the ADXL1005 data sheet's axis figure. Point that axis horizontally, not the board's face.
- **Place:** on the housing of the bearing you want to watch, as close to it as possible. The same model on the
  front accelerometer (also horizontal, on the same rig) still catches every end stage, but its warning times
  move (B02 warns 243 min before the end instead of 114, B08 215 instead of 424), and INT4 calls B09 early. Location
  matters about as much as the ADC choice, so do not move the sensor after commissioning. If it moves, redo the
  baseline.
- **Fixing:** rigid (stud, or a thin hard epoxy layer). A magnet or double-sided tape lowers the mounted resonance
  into the 5-15 kHz band the model uses.

## Startup baseline on our motor

- **100 measurements** with the motor healthy and running normally (about 30 min at one every 18 s). If its speed
  varies in service, run it across its normal speeds during these 30 min: the baseline then learns the speed
  effect (the speed term switches on when the sample std of ln rpm exceeds 0.02).
- The step check restarts the reference if the running conditions jump inside it (`pipeline.commission`). Budget up
  to an hour on a motor that is still settling.
- Redo it after a sensor remount, a new motor, or a change of operating point the baseline did not cover.

## Limits

- The recordings already passed through the rig's sensors. The PCB resonance was divided out with an assumed Q, so
  the chain's response above about 10 kHz is a model, not a measurement. The decisions did not change with it.
- Content above 64 kHz (and above 32 / 21 kHz for B11/B12 / Ottawa) is not in the data. Energy at the ADXL1005's
  42 kHz resonance on our machine is not simulated. At 96 kS/s it is filtered off in software; at 42 kS/s it would
  alias. That is why 42 kSPS passing here does not make it safe.
- The Pmod board's VREF, input buffering and SPI timing are not confirmed; the ADC is modelled as ideal truncation
  at 16 bits.
- The ADC is ideal (rounding only): no INL/DNL, no input-referred noise. Use its datasheet ENOB, not its bit count,
  against the table above.
- Validation folds only. The locked test bearings stay locked (modelV2's locked test was already used).

## Files

| File | What |
|---|---|
| `chain.py` | The chain model and its constants |
| `build.py` | Generic variants (ideal, analog, 16-8 bit, front accelerometer) into `data/` (gitignored; about 30 min) |
| `build_bom.py` | The BOM chain (EVAL-ADXL1005Z + EVAL-AD7988-1-PMDZ; 96 and 42 kSPS; VREF 5 V or 2.5 V) into `data/` |
| `run_v3.py` | modelV3 FP32 and INT4 on every variant; `--runs` scores other runs the same way |
| `adc_margin.py` | Signal against rounding and sensor noise per band |
| `baseline_size.py` | Startup baseline length study |
| `reference.py` | The feature chain written step by step for the C port, checked against the pipeline; writes `spec/` |
| `FEATURE_SPEC.md` | The spec for the ARM |
| `e2e_bom.py` | AD7988-1 code files through `live.py --sensor`, against `--replay` |
| `testvectors.py` | `spec/testvectors/`: AD7988-1 codes -> features -> INT4 inputs -> outputs |

Order: `build.py`, `build_bom.py`, `run_v3.py` (generic), `run_v3.py --only original bom96_5v bom42_5v
bom96_3v3_ref2v5 --tag modelV3_bom`, `adc_margin.py`, `baseline_size.py --variant bom96_5v`, `reference.py`,
`testvectors.py --variant bom96_5v`. All are run from the repo root with Python 3.12, numpy 2.1.2, scipy 1.18.1, torch 2.14.1.
