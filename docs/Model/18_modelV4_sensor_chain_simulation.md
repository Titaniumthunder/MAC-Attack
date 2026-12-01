# modelV4 Sensor Chain: Work Report

30 Nov 2026. Code and full results: `modelV4/chainsim/` (its `README.md`, `FEATURE_SPEC.md`, `results/`).

## Summary

The sensor chain on the equipment list does not hurt the model: modelV3 keeps every result through the simulated EVAL-ADXL1005Z and EVAL-AD7988-1-PMDZ at 96 kSPS. So no retrain was needed, and modelV4 keeps running modelV3's INT4 export.

The work simulated our real measurement chain on the Paderborn development data and scored modelV3 (FP32 and INT4) on it with the same numbers as before. It also wrote a C feature spec for the ZCU104 and tested modelV4's live program end to end. Everything is in `modelV4/chainsim/`. modelV3, modelV2 and model/ were not changed.

Decisions this settles:

- **ADC:** the AD7988-1's 16 bits are enough. In a generic sweep, 10 effective bits is the fewest that works and 8 fails.
- **Sample rate:** 96 kSPS, not the 42 kSPS in the equipment list's note.
- **Sensor supply:** match it to the Pmod board's VREF (5 V with 5 V; 3.3 V if VREF is 2.5 V). VREF still has to be measured.
- **Mounting:** single axis, radial and horizontal, rigid, on the monitored bearing's housing.
- **Startup baseline:** 100 healthy measurements, about 30 minutes.

## Hardware and the simulated chain

The simulation uses the parts on the equipment list of 11 Nov 2026 (`MAC_Attack_Revised_Equipment_BOM_Clean.xlsx`).

| Part | Role | Numbers used |
| --- | --- | --- |
| EVAL-ADXL1005Z | Vibration sensor, single axis | 42 kHz resonance, 23 kHz bandwidth, 75 ug/rtHz noise at 5 V, 20 mV/g at 5 V, +/-100 g; ~20 kHz RC on the board |
| EVAL-AD7988-1-PMDZ | ADC (Pmod, SPI) | 16-bit, 0 V to VREF (2.5-5 V), at most 100 kSPS |
| ZCU104 | Host (ARM) | Runs the features and the model |
| Hall effect sensor | Shaft speed | rpm is a model input |

The temperature sensor was dropped from the list, so the temperature rule stays off; temperature is not a model input.

The chain applied to each recorded capture (`chain.py`, `build_bom.py`):

1. Divide out the Paderborn rig's own sensor resonance (PCB 603C01, 25 kHz), so the ADXL1005 replaces it.
2. ADXL1005 response: 2nd-order resonance at 42 kHz.
3. Add the sensor's white noise (75 ug/rtHz at 5 V; 125 at 3.3 V).
4. The eval board's 20 kHz RC low-pass.
5. Clip at +/-100 g.
6. Sample at the ADC rate with no other anti-alias filter, so out-of-band content folds back as it will on the board.
7. AD7988-1 codes: straight binary 0-65535 for 0 V to VREF; the sensor sits at VDD/2 for 0 g.
8. Convert the codes back to g and run modelV4's pipeline unchanged.

The noise is seeded per capture, so reruns are identical. The setup with the chain switched off reproduces modelV3's training data to about 1e-6 and gives exactly its numbers, which checks the simulation itself.

## Results: modelV3 on each setup

Every equipment-list setup gives modelV3's original numbers, so the retrain step was skipped. Scoring is the same as modelV3's: 7 Paderborn bearings x 3 seeds, each bearing scored by networks that never saw it, with the baseline refitted on each setup's own data, as commissioning will do.

| Setup | Model | End stages caught | Healthy rows alarmed | Health MAE before / after onset | Ottawa healthy->healthy / damaged->faulty | B12 Failing, min before end (3 seeds) |
| --- | --- | --- | --- | --- | --- | --- |
| Original data | FP32 | 21/21 | 0/3150 | 4.8 / 11.1 % | 1.00 / 1.00 | 41, 41, 41 |
| Original data | INT4 | 21/21 | 0/3150 | 0.9 / 10.3 % | 1.00 / 1.00 | 33, 33, 3 |
| ADXL1005 5 V, VREF 5 V, 96 kSPS | FP32 | 21/21 | 0/3150 | 4.7 / 11.2 % | 1.00 / 1.00 | 41, 41, 41 |
| ADXL1005 5 V, VREF 5 V, 96 kSPS | INT4 | 21/21 | 0/3150 | 0.8 / 10.6 % | 1.00 / 1.00 | 33, 33, 1 |
| ADXL1005 3.3 V, VREF 2.5 V, 96 kSPS | FP32 / INT4 | 21/21 | 0/3150 | 4.7 / 11.2, 0.8 / 10.6 % | 1.00 / 1.00 | 41,41,41 / 33,33,1 |
| ADXL1005 5 V, VREF 5 V, 42 kSPS | FP32 / INT4 | 21/21 | 0/3150 | 4.8 / 11.3, 0.9 / 10.7 % | 1.00 / 1.00 | 41,41,41 / 33,33,3 |

- Failing comes at the same time as on the original data for every other bearing: B02 76, B03 20, B04 210, B08 214, B09 646-653, B11 339 minutes before the end.
- The first Warning is unchanged except on B12, where it comes earlier: 66 minutes before the end at 96 kSPS and 88 at 42 kSPS, against 41.
- The only loss is B12's weak INT4 seed: Failing 1 minute before the end instead of 3. B12 is the hardest bearing, and that seed was already modelV3's weak spot.
- No ADC code reached a rail on any bearing.

## ADC findings

**Bits.** The AD7988-1's 16 bits are enough with margin. A generic sweep (an ideal ADC across +/-100 g) found that 10 bits or more changes nothing, while 8 bits breaks: INT4 raises 18 false-alarm rows and Ottawa damaged->faulty drops to 0.97. 9 bits was not tested. The margin of the quietest healthy band (bearing B11, 5-15 kHz, 0.06 g RMS) above each noise source:

| Noise source | 5-15 kHz band margin |
| --- | --- |
| 8-bit rounding | -4 dB |
| 10-bit rounding | 8 dB |
| 12-bit rounding | 21 dB |
| 16-bit rounding | 45 dB |
| ADXL1005's own noise | 18 dB |

At 16 bits the ADC adds almost nothing to the sensor's own noise.

**Sample rate: 96 kSPS.** The equipment list's note plans 42 kSPS. At that rate the eval board's single 20 kHz RC is the only anti-alias filter, so content from 21 to 63 kHz, the sensor's 42 kHz resonance included, folds into the model's 0-15 kHz bands. In the simulation 42 kSPS still passed, but only because the Paderborn recordings have little energy there; our motor's content near 42 kHz is unknown, and the resonance amplifies it. At 96 kSPS only content above 81 kHz can fold below 15 kHz, and the RC and the sensor's roll-off have already cut that by more than 20 dB. 96 kSPS is within the AD7988-1's 100 kSPS limit, and modelV4's pipeline accepts it.

**VREF.** The Pmod board's reference voltage could not be confirmed from ADI's pages; the AD7988-1 accepts 2.5 to 5 V. It must be measured, because it decides the sensor supply:

- VREF 5 V: run the ADXL1005 at 5 V. The codes span +/-125 g, 3.8 mg per code.
- VREF 2.5 V: run the ADXL1005 at 3.3 V. The codes span -125 to +64 g, enough for this data.
- VREF 2.5 V with the sensor at 5 V does not work: the sensor's 0 g output (2.5 V) is the top of the ADC's range, so every positive half wave is lost.

Both working setups were simulated and give the same results.

## Mounting and startup baseline

**Mounting.** Point the single axis radially and horizontally (perpendicular to the shaft, across the load and gravity), on the housing of the bearing being watched, rigidly fixed with a stud or thin epoxy. That matches the training data's rear accelerometer. Every Paderborn channel was horizontal on the bearing housing; the vertical sensor on the load lever is not in the data set, so vertical mounting cannot be tested. Align the axis marked on the eval board, not the board's face. A magnet or tape lowers the mounted resonance into the 5-15 kHz band the model uses.

Location matters about as much as the ADC. The same model on the rig's front horizontal accelerometer still catches every end stage, but warning times move (B02 243 minutes before the end instead of 114, B08 215 instead of 424), and INT4 calls B09 early, about 15 minutes before its detector onset. Do not move the sensor after commissioning; if it moves, redo the baseline.

**Startup baseline: 100 healthy measurements** (about 30 minutes at one every 18 s). On the equipment-list chain, scored on the 50 healthy rows after the standard reference (7 bearings x 3 seeds):

| Baseline length | About | INT4 false-alarm rows | FP32 false-alarm rows | End stages |
| --- | --- | --- | --- | --- |
| 10 | 3 min | 1050/1050 | 1050/1050 | 21/21 |
| 20 | 6 min | 519/1050 | 519/1050 | 21/21 |
| 30 | 9 min | 240/1050 | 219/1050 | 21/21 |
| 50 | 15 min | 219/1050 | 196/1050 | 21/21 |
| 75 | 23 min | 46/1050 | 0/1050 | 21/21 |
| **100** | **30 min** | **0/1050** | **0/1050** | **21/21** |

The 10-30 rows come from the generic 16-bit chain; 50-100 were rerun on the equipment-list chain with the same numbers. Run the baseline with the motor healthy and across its normal speeds if the speed varies. Budget up to an hour if the motor is still settling, because the step check restarts the reference after a jump. Redo it after a remount, a new motor, or a new operating point.

## C feature spec for the ZCU104

`modelV4/chainsim/FEATURE_SPEC.md` gives every step from AD7988-1 codes to the four network outputs. A step-by-step reference (`reference.py`) matches modelV4's pipeline: the resampling and filter to 4e-15, the features to 7e-16 relative, and the z-scores, inputs, INT4 inputs and outputs exactly.

| Step | What the spec fixes |
| --- | --- |
| Capture | 153,600 codes at 96 kSPS (1.6 s), one every ~18 s; codes to g with VREF and the sensor's VDD |
| Resample | Remove the mean; 96 to 42 kHz with a 321-tap Kaiser FIR, given as an explicit sum |
| Low-pass | 15 kHz, 8th-order Butterworth (4 biquads), run forward and backward with scipy's exact edge padding |
| Features | rms, peak, kurtosis, crest; one 67,200-point real FFT, no window, no zero-padding; bands at bins 16-1599, 1600-7999, 8000-23999 |
| Logs | ln of rms, peak and the three bands |
| Baseline | 100 rows; step check; least squares on [1, ln rpm] when speed varies; sigma floor; tau = 99th percentile |
| Inputs | z (7), g_score = 3 ln s, 4-row history (4), rpm = 4 ln(rpm/2000); slog; rounded to float32 |
| INT4 | a0 = clip(rint((x - mu)/sd/s_a), -7, 7); Tiny-TPU V1 layer flow; status ladder and health % |

One catch the C code must copy: the pipeline rounds the 13 inputs to float32 before INT4 quantization. Without that, an INT4 input can differ at a rounding edge. The cost is about 3.1 M multiply-adds plus one FFT per capture, tens of milliseconds on one Cortex-A53.

The constants are generated into `modelV4/chainsim/spec/feature_coeffs.h`, not retyped. The 8 test vectors (`spec/testvectors/`) are bearing B03 through the equipment-list chain:

| Vectors | s / tau | Status | Health % |
| --- | --- | --- | --- |
| healthy_0 to healthy_3 (measurements 101-104) | 0.20-0.40 | healthy | 99.3-99.9 |
| late_0 to late_3 (measurements 611-614) | 9.03-9.30 | faulty | 12.2-17.7 |

Each vector has the raw uint16 codes and every intermediate value. A shared `baseline.json` holds the fitted baseline.

## End-to-end check of modelV4's live program

modelV4's live program runs correctly on files in the AD7988-1's format. Bearing B03's 614 measurements were written as AD7988-1 code files (uint16, 96 kSPS, each with fs, rpm and time), and `live.py --sensor` read them with the shipped `sensor_example.json` settings. It was compared with `live.py --replay` of the original recording (`e2e_bom.py`).

| Check | Sensor files | Replay |
| --- | --- | --- |
| Measurements processed | 614 | 614 |
| First Warning | row 548 | row 548 |
| First Failing | row 550 | row 548 |
| Status level agreeing | 612 of 614 | - |
| Network class agreeing | 613 of 614 | - |
| Largest health % difference | 3.5 points | - |

Failing comes 2 measurements (about 40 s) later through the simulated chain, because the simulated sensor response and noise shift the features slightly. The modelV4 tests pass (22), including a new check that a 96 kHz capture keeps a 10 kHz tone and removes the 42 kHz resonance. The one failing test is the old `model/__pycache__` folder from 2 Nov, already noted in the modelV4 README.

## Files, open items and limits

All changes are in modelV4. modelV3, modelV2 and model/ are unchanged (checked with git).

| File | Change |
| --- | --- |
| `modelV4/chainsim/` (new) | Chain model, builds, scoring, ADC margin, baseline study, end-to-end check, C spec, constants, test vectors, README |
| `modelV4/sensor.py` | Default rate 96 kHz; 42 kHz warning points to the eval board's RC |
| `modelV4/sensor_example.json` | Set for the AD7988-1: units counts, 5/65536 V per count, 96 kHz |
| `modelV4/tests/test_sensor.py` | Resonance test also at 96 kHz |
| `modelV4/README.md` | AD7988-1 at 96 kHz; chainsim section |

Not done yet:

- [ ] Measure the Pmod board's VREF and set the ADXL1005's supply to match
- [ ] Turn the Hall sensor's pulses into rpm for each capture (no code for it yet; modelV4 takes rpm from a sidecar, a serial line or a fixed value)
- [ ] ZCU104 software: SPI capture from the AD7988-1 at 96 kSPS, the features in C per the spec, the INT4 network
- [ ] Pass the 8 test vectors on the ZCU104
- [ ] First run on the real parts, then commission on our motor (100 healthy measurements)

Limits:

- The recordings already went through the rig's own sensor. Its resonance was divided out with an assumed Q, so the chain above about 10 kHz is a model, not a measurement.
- Content above 64 kHz is not in the data, so energy at the ADXL1005's resonance on our machine is not simulated. That is why 42 kSPS passing here does not make it safe.
- The ADC is modelled as ideal truncation: no INL, DNL or input noise.
- Ottawa's accelerometer units are taken as m/s^2 (only clipping depends on it).
- Validation folds only; the locked test bearings stay locked.

Sources: [ADXL1005 datasheet](https://www.analog.com/media/en/technical-documentation/data-sheets/adxl1005.pdf), [EVAL-ADXL1005 page](https://www.analog.com/en/resources/evaluation-hardware-and-software/evaluation-boards-kits/EVAL-ADXL1005.html), [AD7988-1 product page](https://www.analog.com/en/products/ad7988-1.html), [EVAL-AD7988-1-PMDZ page](https://www.analog.com/en/resources/evaluation-hardware-and-software/evaluation-boards-kits/eval-ad7988-1-pmdz.html), [UORED-VAFCLS dataset](https://data.mendeley.com/datasets/y2px5tg92h).
