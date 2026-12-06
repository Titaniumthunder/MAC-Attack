# How modelV4 was built: full development report

## 1. What we use today

> **IN USE (5 Dec 2026):** the network is **modelV3's INT4 model** (13 → 32 → 16 → 4, run `20261118-230616_A_int4`, seed 0). It runs inside the **modelV4** software (`live.py`, dashboard, sensor input, board link). On the boards it runs on **Tiny-TPU Version 1** (one INT4 × INT4 processing element) on the ZedBoard and the ZCU104. modelV4 has **no trained network of its own**: the simulated sensor chain changed no result, so there was nothing to retrain.

Every older stage in this report is marked **HISTORICAL**. Those stages explain how we got here, but their networks are not what runs today. Some of their *ideas* are still in use (the per-machine baseline, the anomaly detector, the status ladder); the tables below say exactly which.

![The system in use today](supporting_modelV4_history/current_system.png)

### 1.1 The current system, piece by piece

| Piece | What we use now | Where it lives | Came from |
|---|---|---|---|
| Network | modelV3 INT4, 13 → 32 → 16 → 4, 1,044 parameters, seed 0 | `modelV4/v3/export/20261118-230616_A_int4_int4/seed0` (PC), `tinytpu/fpga_zed/sw/modelv3_int4.h` (boards) | modelV3, 18 Nov |
| Training recipe | Quantization-aware INT4: 3,000 FP32 steps, then 3,000 INT4 steps, weight decay off in the INT4 phase | `modelV4/train.py --int4`, `modelV4/int4.py` | modelV3 (fixed from modelV2's failed first INT4 run) |
| Training data | 7 Paderborn bearings: B02, B03, B04, B08, B09, B11, B12 | `modelV4/v3/data/` | modelV2 |
| Inputs | 13: 7 z-scores, detector score, 4 history means, rpm; all slog-compressed | `modelV4/pipeline.py` | modelV2 |
| Baseline | Each machine's own first 100 healthy measurements, with a step check | `pipeline.commission`, `pipeline.baseline` | Paderborn redesign (1 Nov), step check from modelV2 |
| Outputs | Status (healthy / developing / faulty) + health % | `modelV4/net.py` | modelV2 |
| Alarm logic (host) | Normal / Anomaly / Warning / Failing, Failing latched; health % never rises | `pipeline.status` | modelV2 |
| Temperature rule | Written, but **off** in the current setup: the equipment list has no temperature sensor | `pipeline.temperature_warning` | modelV2 |
| Sensor | EVAL-ADXL1005Z accelerometer, radial and horizontal on the bearing housing | `modelV4/sensor.py`, `sensor_example.json` | modelV4 |
| ADC | EVAL-AD7988-1-PMDZ, 16-bit, **96 kSPS** | `tinytpu/fpga_zed/ad7988_capture.v`, `sensor.py` | modelV4 |
| Speed | Hall-effect RPM sensor (or a fixed speed setting) | `tinytpu/fpga_zed/sw/hall.c`, `sensor.py` | modelV4 |
| Feature code on the boards | C port of the Python pipeline | `tinytpu/fpga_zed/sw/mg_features.h` | modelV4 (2 Dec) |
| Accelerator | Tiny-TPU Version 1: one INT4 PE, 16-bit sum, CLEAR / MAC / READ | `tinytpu/chip`, `tinytpu/fpga_zed`, `tinytpu/fpga_zcu104` | Tiny-TPU V1 |
| Boards | ZedBoard (Cortex-A9) and ZCU104 (Cortex-A53) | `tinytpu/fpga_zed`, `tinytpu/fpga_zcu104` | 2 Dec board run |
| PC side | `live.py`, the dashboard, `board_link.py` | `modelV4/`, `modelV4/dashboard/`, `tinytpu/board_link/` | modelV4 |

### 1.2 What is no longer used

| Item | Status now | Why |
|---|---|---|
| Ottawa models E0–E3, single-accelerometer a1 | Not used | No temperature or RPM, no degradation levels, one healthy motor |
| Run 1–3 networks (8 → 32 → 16 → 2) | Not used | Missed B12; a learned copy of the end stage only |
| modelV2's **INT8** network (frozen 10 Nov) | Not used | Replaced by the INT4 retrain for Tiny-TPU V1. Its design (inputs, labels, outputs, ladder) is kept |
| 8 × 8 INT8 systolic array and on-chip MLP engine | Not used for the model | Its project folders were removed on 1 Dec; the RTL is kept in `modelV4/base/accel/` only for bit-exact checks |
| Tiny-TPU Version 2 (`tinytpu/chip_v2`, `fpga_zed_v2`) and `mac_attack_accel_MLP_TinyTPU` | Not used | Removed from the repo on 1 Dec; the team kept Version 1 |
| Ottawa data as training data (modelV2 version B) | Not used | Added 23 healthy false alarms; the Ottawa pre-checks failed. Ottawa is used only for evaluation |
| Temperature as a network input | Not used | It was a shortcut (0 on every healthy label by construction) |
| ADXL345 digital accelerometer drivers | Replaced on 2 Dec | The ADXL1005 + AD7988-1 chain replaced it |

### 1.3 What is verified and what is not

| Verified | Not verified yet |
|---|---|
| The INT4 model on both boards: `modelv3_int4_test` 4/4 on the ZedBoard and the ZCU104; 3,328/3,328 PE sums exact; no overflow | The real sensors: on 2 Dec they had not arrived and were not wired |
| `board_link.py --golden`: 64/64 rows identical on both boards | The AD7988-1 board's VREF (5 V assumed) and its external +7.5 V / -2.5 V supplies |
| The C features equal Python within 6.5e-13 relative, with identical INT4 inputs | A live capture through the ADC capture block on a board |
| The sensor chain simulation: no change to any decision with the ADXL1005 + AD7988-1 at 96 kSPS | The model on our own motor: it has never seen this sensor or motor |
| End-to-end through `live.py --sensor` with simulated AD7988-1 codes: 612/614 statuses agree with the original replay | The locked test for the INT4 model (the locked bearings were already used once on modelV2) |

## 2. Timeline at a glance

| Date (2026) | Stage | Status now | Main result |
|---|---|---|---|
| 14–24 Oct | 8 × 8 INT8 accelerator | HISTORICAL | 250 MHz matrix multiply (24/24 board tests); on-chip MLP at 214.286 MHz (30/30) |
| 20–21 Oct | Requirements | Rules kept | Multi-task MLP on vibration, temperature and RPM; at most 64 inputs, 4 layers, widths at most 64 |
| 27–28 Oct | Ottawa models E0–E3, a1 | HISTORICAL | 27/28 test faults found, 0 false alarms; the 8 → 32 → 16 → 1 shape |
| 1–2 Nov | Paderborn redesign | Ideas in use | Anomaly detector, per-machine baseline, locked split, labels |
| 3 Nov | Training Runs 1, 2, 3 | HISTORICAL | Latch, weight decay, log inputs; 6 of 7 bearings caught; B12 missed |
| 10–11 Nov | modelV2 (INT8) | Design in use, weights not | 7/7 development and 4/4 locked bearings caught; 0 healthy false alarms |
| 18 Nov | modelV3 (INT4) | **IN USE (the network)** | Same detection as FP32; health error before onset 0.9 % |
| 30 Nov–2 Dec | modelV4 (live system) | **IN USE (the software)** | Sensor input, chain simulation, dashboard, C features, board link; model on both boards |

![Project timeline up to Run 3](../../modelV4/base/results/supervised/run3/analysis/figures/diagram_timeline_v2.png)

## 3. Stage 1: the Ottawa motor model (27–28 Oct)

> **HISTORICAL:** none of these networks is used today. This stage fixed the hardware-sized network shape (8 → 32 → 16 → 1) and the INT8 export and RTL checking method.

### 3.1 Data

The University of Ottawa electric-motor dataset: 128 recordings of 10 s at 42 kHz from one motor, 16 healthy and 112 with one of 7 faults. The split was by speed code: train on codes 3, 4, 5, 8; validate on 2, 7; test on 1, 6. Each model was a small MLP (K → 32 → 16 → 1) trained with Adam, and the decision averaged ten 1-second windows.

### 3.2 Each iteration and what it changed

| Experiment | What changed | Test faults found (of 28) | False alarms (of 4) | Test ROC-AUC |
|---|---|---|---|---|
| E0 | Rebuilt James's baseline: 16 statistics per recording, accelerometers 2 + 3 | 18 | 0 | 0.875 |
| E1 | Log amplitudes, shape features and ln(frequency) | 15 | 0 | 0.929 |
| E2 | E1 on 1-second windows instead of whole recordings | 24 | 0 | 1.000 |
| E3 (22 → 32 → 16 → 1) | 7 statistics × 3 accelerometers + ln f | **27** | 0 | 1.000 |
| E3 single accelerometer a1 (8 → 32 → 16 → 1, 833 parameters) | One accelerometer, sized for the hardware | 28 | 0 | 1.000 |

![Ottawa results](../../modelV4/base/results/supervised/run2/figures/dev_ottawa.png)

- E3 over three seeds: test accuracy 0.948 ± 0.029, recall 0.940 ± 0.034, F1 0.969 ± 0.018.
- INT8 export of E3 and a1 changed 0 decisions. Both passed a bit-exact RTL check: E3 takes 566 cycles per window, a1 takes 382 cycles (1.78 µs).
- A health index (H1, a distance from the healthy reference) reached a test ROC-AUC of only 0.527, no better than chance.
- a1 was chosen after the test, because of where its accelerometer is mounted, so its 28/28 is not an unbiased estimate.

### 3.3 Why we left the Ottawa data

1. **No temperature or RPM.** The approved design uses three sensors.
2. **No degradation levels.** Each fault appears at one severity, so a "how far gone" output can be neither trained nor tested.
3. **One healthy motor.** "Healthy" could simply mean "this motor".
4. **Bandwidth.** 42 kHz sampling hides the 20–64 kHz band where early damage shows best.

Run-to-failure data, where a bearing is recorded from new until it fails, fixes the first three.

## 4. Stage 2: the Paderborn redesign (1–2 Nov)

> **HISTORICAL network, ideas IN USE:** the anomaly detector, the per-machine baseline of 100 healthy measurements, the 1.6 s measurement, the locked test split and the bearing-level validation all survive into the current model.

### 4.1 Data

The Paderborn LDM run-to-failure dataset (Aimiyekagbon, Zenodo, CC BY 4.0): 17 bearings of type 61806-2RS, each run from new until a vibration or temperature limit stopped the test. One measurement is 1.6 s of vibration, taken every 18–19 s, sampled at 128 kHz (B01–B09) or 64 kHz (from B10). Speed, load and housing temperatures are recorded too.

| Bearing | Measurements | Test ended by | Defect found |
|---|---|---|---|
| B02 | 1,116 | vibration limit | inner race |
| B03 | 614 | temperature (110 °C) | inner race |
| B04 | 1,114 | vibration limit | inner race, ball |
| B08 | 1,827 | temperature limit | inner race, ball |
| B09 | 1,813 | accelerometer limit | outer race, ball |
| B11 | 1,953 | accelerometer limit | inner race, outer race, ball |
| B12 | 767 | accelerometer limit | inner race, ball |

### 4.2 Steps

1. **B01 analysis.** Every vibration feature changes abruptly at measurement M0208: change detection works, but B01 has no labels.
2. **Anomaly detector, the reference to beat.** Per bearing, every feature is corrected for speed and z-scored against that bearing's first 100 measurements. Score = RMS of the z-scores; threshold = the 99th percentile of the commissioning scores; alarm after 3 scores in a row above it. It needs no labels. **This detector is still at the core of the current model.**
3. **Multi-task network** 8 → 32 → 16 → 2 (850 parameters): the Ottawa hardware trunk plus two heads, a deterioration score and a reserved health index.
4. **Data validation.** A common 42.67 kHz profile; problems recorded, not hidden (for example B04's speed logged at half scale).
5. **Locked test split** (drawn once, seed 20261102): B06, B07, B13 and B17, refused by the code until a model is frozen.
6. **Labels:** healthy = the first 100 operating rows; end-stage = the last 5 rows; everything between unlabelled.

![Anomaly detector scores on B01 and B03](../../modelV4/base/results/paderborn/anomaly/figures/anomaly_scores.png)

## 5. Stage 3: Training Runs 1–3 (3 Nov)

> **HISTORICAL:** the 8 → 32 → 16 → 2 networks are not used. These runs found the problems that modelV2 was designed to fix.

### 5.1 Run by run

| Run | What we did | What we found | What it led to |
|---|---|---|---|
| **Run 1** | Trained the deterioration head with leave-one-bearing-out on B02–B04, 3 seeds; alarm when 3 scores in a row are above 0.5 | Labelled rows perfect (they are the easiest extremes). The alarm flickered 8–47 times, came later than the anomaly detector on every bearing, and the outputs were over-confident (0.000 or 1.000) | Latch the alarm |
| **Run 2** | Same network (byte-identical weights); latched alarm; calibration study; INT8 + RTL check of the trained networks | Flicker down to 1 state change. Over-confidence explained: the classes separate perfectly, so cross-entropy keeps growing the weights. Temperature was a shortcut. Weight decay 0.01 removed the flicker even without the latch | Weight decay, log inputs, no temperature, more bearings |
| **Run 3** | Added B08, B09, B11, B12 (7 bearings); 5 candidates (A–E) by nested leave-one-bearing-out, 5 seeds, 1,225 trainings | Selected E (weight decay + log inputs + no temperature): flicker 30.3 → 2.8 per run; over-confident outputs 88.9 % → 0.8 %. 6/7 caught; **B12 missed by every candidate**; never earlier than the detector. An INT8 bias-overflow bug from dead neurons found and fixed; 16 networks bit-exact on the RTL | Redesign labels and inputs (modelV2) |

### 5.2 Run 2: the effect of the latch

| Bearing | Rule | First alarm, min before end | Alarm-state changes |
|---|---|---|---|
| B02 | Run 1 rule | 76.6–79.5 | 9–17 |
| B02 | Run 2 latched | 76.6–79.5 | **1** |
| B03 | Run 1 rule | 7.4 | 1–3 |
| B03 | Run 2 latched | 7.4 | **1** |
| B04 | Run 1 rule | 194.6–204.4 | 43–47 |
| B04 | Run 2 latched | 194.6–204.4 | **1** |

![Run 2: alarm state of every detector on each held-out bearing](../../modelV4/base/results/supervised/run2/figures/alarm_timeline_run2.png)

### 5.3 Run 3: timing against the anomaly detector (configuration E)

| Bearing | Detector first alarm (measurement) | Detector, min before end | E's lag (measurements; + = later) |
|---|---|---|---|
| B02 | 865 | 81.0 | +2, +3 |
| B03 | 549 | 20.4 | +12 |
| B04 | 442 | 209.6 | +3 |
| B08 | 614 | 424.5 | +602 |
| B09 | 211 | 651.7 | +15, +19 |
| B11 | 706 | 339.7 | +6, +7 |
| B12 | 563 | 40.8 | never |

### 5.4 Why B12 was missed

B12's end-stage rows reach a largest vibration z-score of only 2.5–3.2, inside its own healthy range; on the other bearings they reach 18–51. Two causes: its stop was probably triggered by the front accelerometer, which the model does not use (8.5 g against 4.9 g on the rear), and an undocumented vibration step at M0061 sits inside its commissioning window and inflates its baseline spread. Trained on extreme end-stage labels only, the network had learned that only extreme deviation means damage.

![Why B12 is missed](../../modelV4/base/results/supervised/run3/analysis/figures/diagram_why_b12.png)

## 6. Stage 4: modelV2 (10–11 Nov)

> **HISTORICAL weights, design IN USE:** modelV2's frozen INT8 network is no longer run. But everything the current model is built from was designed here: the 13 inputs, the onset labels, the severity health target, the four outputs, the status ladder and the commissioning step check.

### 6.1 What changed from Run 3, and why

| Run 3 weakness | modelV2 change |
|---|---|
| Learned from 5 extreme end-stage rows only | **Faulty = every row after the detector's sustained onset**, so it also learns moderate damage |
| B12's baseline polluted by a step | **Commissioning step check:** a mean shift larger than 3 σ inside the 100-row reference restarts it after the step (B12 restarts at row 60) |
| Health head never trained | **Health target = log-scale severity of the detector score:** 100 % at a score of 2.5 or less, 0 % at 25 |
| One output | **4 outputs:** status logits (healthy / developing / faulty) + a health logit |
| Temperature shortcut | Temperature removed from the network; a separate host rule instead |
| Simple latch | **Status ladder:** Normal / Anomaly / Warning / Failing |
| 8 inputs, ±16 clip | **13 inputs** with the detector score and history, all slog-compressed |

![B02: the 7 z-features (after slog) and the detector score over the whole run](supporting_modelV4_history/modelV2_features.png)

### 6.2 The six training runs

| Run | What changed | End stages caught | Healthy rows alarmed | Health error before / after onset |
|---|---|---|---|---|
| A | Paderborn only, history inputs, an earlier (linear) health target | 21/21 | 0 | 4.2 / 20.7 % |
| B | + Ottawa stage labels on the status head | 21/21 | **23** | 4.5 / 22.1 % |
| B_nohist | B without the history inputs | 21/21 | 23 | 4.6 / 22.7 % |
| A_nohist | A without the history inputs | 21/21 | 0 | 4.6 / 21.3 % |
| A_severity | Health target switched to the severity scale | **18/21 (B12 lost)** | 0 | 4.8 / 12.0 % |
| **A_severity_onset (frozen)** | + faulty labels from the sustained onset | **21/21** | 0 | 4.8 / 11.1 % |

Health errors of the first four runs are measured against their own (older) target and are not directly comparable with the last two. What these runs taught:

- Training on Ottawa (B) added false alarms, and the Ottawa pre-checks had failed, so the Paderborn-only version A was kept.
- History inputs helped slightly.
- The severity health target halved the health error after onset.
- Onset labels brought B12 back: Failing 41 minutes before the end.

### 6.3 Frozen modelV2 results

| Locked bearing (tested once) | End caught | Healthy rows alarmed | Failing, min before end | Health error before / after onset |
|---|---|---|---|---|
| B06 | yes | 0/150 | 957 | 5.0 / 51.0 % |
| B07 | yes | 0/150 | 102 | 4.7 / 12.2 % |
| B13 | yes | 0/150 | 360 | 5.1 / 5.4 % |
| B17 | yes | 0/150 | 196 | 2.9 / 6.2 % |

- INT8 changed 0.06 % of status decisions and no first-Failing row. Bit-exact on the RTL: 474 cycles = 2.21 µs per measurement.
- Row-level, on clearly labelled rows: accuracy, precision and recall 100 % with the latched alarm; about 99 % on every measurement.

> **Caution:** the 11 Nov review found that the network makes the same calls as the anomaly detector it was trained from (correlation 0.96–0.99). The labels and the health target come from the detector, so the network is a learned copy of it. It is a valid hardware demonstration, but it does not yet detect damage earlier than the detector. This is still true of the current model.

## 7. Stage 5: modelV3, INT4 for Tiny-TPU Version 1 (18 Nov)

> **IN USE:** modelV3's INT4 network, seed 0, is the network that runs today, both on the PC and on the boards.

### 7.1 Why a new network was needed

Tiny-TPU Version 1 is a single INT4 × INT4 processing element with a signed 16-bit sum. modelV2's INT8 network cannot run on it, so the same 13 → 32 → 16 → 4 network was retrained for INT4.

### 7.2 Iterations

| Step | What we did | Result |
|---|---|---|
| 1 | Rounded the FP32 network to INT4 without retraining | Detection kept, but health up to 45 points off |
| 2 | First quantization-aware INT4 run (in modelV2) | **Failed:** weight decay was still on in the INT4 phase and, with per-neuron scales, shrank every output |
| 3 | Fixed recipe: 6,000 steps, FP32 for the first half, then INT4 fake quantization with straight-through rounding and learned activation scales (LSQ); weight decay off in the INT4 phase; activation scales start at the 99th percentile | Same detection as FP32; health error before onset 0.8 % |
| 4 | Tried 16 hidden levels instead of 8 (the PE's full -8..7 range) | No improvement; B12's weak seed unchanged. **8 levels kept**: INT4 resolution is not the limit |
| 5 | modelV3: a fresh training run of this recipe in its own folder, with its own ZedBoard program | Matches modelV2's INT4 model within run-to-run variation. **This is the network in use** |

## 8. Stage 6: modelV4, the live system (30 Nov – 2 Dec)

> **IN USE:** modelV4 is the software that runs the model today. It adds the live sensor, the measurement chain study, the dashboard and the board link. It runs modelV3's INT4 export read-only and cannot overwrite it (`config.writable` refuses any write under `v3/` or `base/`).

### 8.1 What was built

| Part | What it does |
|---|---|
| `sensor.py` | Live sensor input: volts or ADC counts to g, g = (v − VDD/2) / (0.020 · VDD / 5); folder, sound-card or board backend; RPM required, temperature optional; checks every capture (length, speed inside the training range 748–3,001 rpm, clipping at ±100 g, measurement pace) |
| `pipeline.py` | Also accepts 96 and 192 kHz input |
| `live.py` | Runs the INT4 (or INT8) export on a live sensor or a replay; the first 100 measurements (about 30 min) are commissioning; writes `live_status.html`; `--save-raw` keeps every capture |
| `chainsim/` | Simulates the equipment-list chain on the development data, with modelV3 scored on it |
| `chainsim/FEATURE_SPEC.md`, `spec/` | The feature spec for the ARM, its constants and test vectors |
| `dashboard/` | Live page: status, health %, score, waveform, spectrum, z-scores, events, per-stage timing; a no-raw-data version replays saved features |
| `tinytpu/board_link/` | Serial link: the PC sends 13 inputs and the board answers with the status and outputs; `W` returns a raw 1.6 s window from the board's ADC; `B` runs the speed bench |
| `mg_features.h` | The Python features in C, for both boards and the PC |
| `ad7988_capture.v` | Reads the AD7988-1 at 96 kSPS into block RAM (153,600 samples per window) |

### 8.2 Measurement-chain simulation: findings

| Question | Answer |
|---|---|
| Does the ADXL1005 + AD7988-1 chain hurt the model? | **No.** FP32 and INT4 give the same results as on the original data, so no retrain was needed |
| Is a 16-bit ADC enough? | Yes, with about 6 bits of margin. 10 bits is the fewest that works; 8 bits fails |
| Which sample rate? | **96 kSPS, not 42.** At 42 kSPS the ADXL1005's 42 kHz resonance would fold into the model's bands; at 96 kSPS it is filtered off in software |
| ADC reference | Match the sensor supply to VREF: 5 V sensor with VREF 5 V, or 3.3 V sensor with VREF 2.5 V |
| Mounting | Radial and horizontal on the monitored bearing's housing, rigid (stud or thin epoxy) |
| Startup baseline | **100 healthy measurements** (about 30 min). 75 already gives 46 false alarms on 1,050 healthy rows |

| Setup | Model | End stages | Healthy rows alarmed | Health error before / after onset | B12 Failing, min before end (3 seeds) |
|---|---|---|---|---|---|
| Original data | FP32 | 21/21 | 0/3,150 | 4.8 / 11.1 % | 41, 41, 41 |
| Original data | INT4 | 21/21 | 0/3,150 | 0.9 / 10.3 % | 33, 33, 3 |
| **ADXL1005 5 V, AD7988-1 VREF 5 V, 96 kSPS** | FP32 | 21/21 | 0 | 4.7 / 11.2 % | 41, 41, 41 |
| **ADXL1005 5 V, AD7988-1 VREF 5 V, 96 kSPS** | **INT4** | 21/21 | 0 | 0.8 / 10.6 % | 33, 33, 1 |
| ADXL1005 5 V, VREF 5 V, 42 kSPS | INT4 | 21/21 | 0 | 0.9 / 10.7 % | 33, 33, 3 |
| Generic chain, 8-bit ADC | INT4 | 21/21 | **18** | 1.0 / 8.9 % | 35, 35, 1 |

| Healthy measurements in the baseline | About | INT4: healthy rows alarmed (of 1,050) | End stages |
|---|---|---|---|
| 10 | 3 min | 1,050 | 21/21 |
| 20 | 6 min | 519 | 21/21 |
| 50 | 15 min | 219 | 21/21 |
| 75 | 23 min | 46 | 21/21 |
| **100** | **30 min** | **0** | **21/21** |

**End to end through `live.py`:** B03's 614 measurements written as AD7988-1 code files at 96 kSPS and read with `--sensor` agree with `--replay` of the original recording on 612 of 614 statuses. The first Warning is the same measurement (548); Failing comes 2 measurements later (550 instead of 548).

## 9. How the current model works

### 9.1 Step 1: capture

The ADXL1005 (20 mV/g at 5 V, 0 g at VDD/2, ±100 g) is read by the AD7988-1 at 96 kSPS for 1.6 s, about once every 18 s. The codes are converted to g. DC is removed, the signal is resampled to 42 kHz with an anti-alias filter and low-passed at 15 kHz (8th-order Butterworth, zero phase). The result is a 67,200-sample window.

### 9.2 Step 2: seven features per window

| Feature | Formula |
|---|---|
| rms | ln of the root-mean-square |
| peak | ln of the largest absolute value |
| kurt | mean((x − mean)^4) / rms^4 |
| crest | peak / rms |
| band_10_1k | ln RMS of the 10 Hz – 1 kHz band (FFT) |
| band_1k_5k | ln RMS of the 1 – 5 kHz band |
| band_5k_15k | ln RMS of the 5 – 15 kHz band |

### 9.3 Step 3: the machine's own healthy baseline (commissioning)

- The first 100 healthy measurements fit each feature as b0 + b1·ln(rpm). The rpm term is used only if the speed varied (standard deviation of ln rpm above 0.02).
- σ, the spread of each feature around its fit, is never allowed below a fixed floor per feature.
- **Step check:** if the RMS or 1–5 kHz residual shifts by more than 3 σ inside the reference, the reference restarts after the step.
- z = (feature − fit) / σ for each of the 7 features.
- **Detector score** s = √mean(z²); its threshold τ is the 99th percentile of s on the baseline.

### 9.4 Step 4: the 13 network inputs

| Inputs | Count | What they are |
|---|---|---|
| z-features | 7 | each feature's distance from this machine's healthy baseline |
| detector score | 1 | 3·ln(s) |
| history means | 4 | mean z of rms, band_1k_5k, band_5k_15k and kurt over the last 1–4 measurements |
| speed | 1 | 4·ln(rpm / 2000) |

Every input goes through slog(v) = sign(v)·ln(1 + |v|), so one huge value cannot swamp the others. There is no time, measurement-number or temperature input.

### 9.5 Step 5: the network

13 → 32 → 16 → 4, ReLU between layers: 992 weights and 52 biases (1,044 parameters). Outputs 0–2 are status logits (healthy, developing, faulty); output 3 is the health logit, health % = 100 · sigmoid. Both heads share one last layer, so the chip runs one network.

### 9.6 Step 6: INT4 on Tiny-TPU Version 1

| Step | Done by | What happens |
|---|---|---|
| Standardize | host | u = (x − MU) / SD per input (MU, SD from the training rows) |
| Quantize | host | a = q4(u / S_A[0]), q4(v) = clip(rint(v), −7, 7) |
| Multiply-add | **PE** | acc[j] = Σ a[i] · W[j][i], exact in 16 bits (CLEAR, one MAC per input, READ) |
| Rescale | host | z[j] = acc[j] · S_A[l] · S_W[l][j] + B[l][j], double precision |
| Hidden layers | host | ReLU, then requantize to 0..7 for the next layer |
| Last layer | host | the 4 outputs |

- Weights: INT4 in [−7, 7] with one scale per neuron. Activations: one learned scale per layer. Biases stay floating point on the host.
- One inference is 1,096 PE commands. The largest possible sum is 49 × 32 = 1,568, far inside 16 bits, so overflow cannot happen.

### 9.7 Step 7: host rules

| Level | Raised when |
|---|---|
| Normal | detector score at or below τ |
| Anomaly | score above τ on this measurement; clears itself |
| Warning | score above τ 3 measurements in a row; clears after 20 quiet ones |
| Failing | the network calls 3 measurements in a row faulty; **latched** |

The displayed health % is the median of the last 4 measurements, shown as a running minimum so it never rises. The temperature rule (6 °C above its own 50-measurement median, 3 in a row, ignoring the first hour after a start or stop) exists in the code but is off today: there is no temperature sensor in the current setup.

### 9.8 How it was trained

- **Data:** the 7 Paderborn development bearings. The Ottawa bearings are used only for evaluation.
- **Labels:** healthy = the first 150 rows (the 100 baseline rows and the 50 after them). Faulty = every row after the detector's **sustained onset** (the first row above τ after which every 20-row window is at least 80 % above τ). Scoring still uses the last 20 rows as the end stage.
- **Health target:** a log-scale severity of the detector score (median of the last 4): 100 % at s ≤ 2.5, 0 % at s = 25.
- **Batches:** 64 rows; half status rows balanced over the classes, half health rows balanced before and after onset; a random history length of 1–4 per row.
- **Loss:** cross-entropy on the status logits (status rows) + squared error between sigmoid(health logit) and the target (health rows). Each row trains only the head it has a label for.
- **Optimizer:** Adam, learning rate 0.001 with a cosine schedule; 6,000 steps; FP32 with weight decay 0.01 for the first 3,000; INT4 fake quantization without weight decay for the last 3,000.
- **Validation:** leave one bearing out; each of the 7 bearings held out once, 3 seeds each. The exported model is trained on all 7.

| Bearing | Rows | Onset row | End score / τ | Onset, min before end |
|---|---|---|---|---|
| B02 | 1,065 | 804 | 14.1 | 79 |
| B03 | 614 | 546 | 9.0 | 21 |
| B04 | 1,064 | 389 | 14.4 | 210 |
| B08 | 1,777 | 1,162 | 8.3 | 215 |
| B09 | 1,763 | 171 | 4.8 | 647 |
| B11 | 1,953 | 703 | 13.9 | 340 |
| B12 | 707 | 659 | 1.2 | 9 |

## 10. Results of the model in use

### 10.1 Validation (7 bearings × 3 seeds)

| | FP32 twin | **INT4, integer flow (what the chip computes)** |
|---|---|---|
| End stages caught | 21/21 | **21/21** |
| Healthy rows alarmed | 0/3,150 | **0/3,150** |
| Health error before / after onset | 4.8 / 11.1 % | **0.9 / 10.3 %** |
| Ottawa (held out): healthy called healthy / damaged called faulty | 1.00 / 1.00 | **1.00 / 1.00** |
| Ottawa health % (healthy, developing, faulty) | 97 / 21 / 16 | 100 / 16 / 13 |

| Failing, minutes before the end | FP32 (3 seeds) | INT4 (3 seeds) |
|---|---|---|
| B02 | 76 | 76 |
| B03 | 20 | 20 |
| B04 | 210 | 210 |
| B08 | 214 | 214 |
| B09 | 646, 646, 646 | 653, 646, 646 |
| B11 | 339 | 339 |
| B12 | 41, 41, 41 | 33, 33, **3** |

- The integer flow changes **0** status decisions compared with the trained INT4 model; health moves by at most 0.00001 points.
- Failing comes within about a minute of the detector's onset on every bearing except B12. The one real loss is B12 seed 2, which warns only 3 minutes before the end.

![INT4 model, seed 0, each bearing held out: health, network outputs and status over time](../../modelV4/v3/runs/20261118-230616_A_int4/timelines.png)

### 10.2 On the boards (2 Dec)

| Test | ZedBoard | ZCU104 |
|---|---|---|
| `modelv3_int4_test` | 4/4: 64/64 rows, 3,328/3,328 PE sums exact, no overflow | 4/4 |
| `tinytpu_test` | 5/5 | 5/5 |
| `board_link.py --golden` | 64/64 rows identical | 64/64 rows identical |

| Platform | Features (codes → 7) | Model, ARM alone | Model with the PE | Total |
|---|---|---|---|---|
| ZedBoard (Cortex-A9) | 163.29 ms | 19.58 µs | 224.61 µs | 163.31 ms |
| ZCU104 (Cortex-A53) | 78.94 ms | 12.11 µs | 89.92 µs | 78.96 ms |
| Mac, C | 1.63 ms | 0.17 µs | – | 1.63 ms |
| Mac, Python | 3.06 ms | 16.04 µs | – | 3.31 ms |

Feature extraction is almost all of the time; a measurement arrives only every 18 s, so either board keeps up easily. The model is slower with the PE than on the ARM alone because every multiply-add is a bus write: the PE shows the arithmetic in hardware, not a speedup.

## 11. Accuracy, precision, recall, F1 and related metrics

> **IN USE:** every number in this section is for the model in use (modelV3 INT4, the integer flow the chip computes), on the validation folds: 7 Paderborn bearings × 3 seeds, each row scored by networks that never saw its bearing. Computed on 6 Dec 2026 by `modelV4/classification_metrics.py` from the saved validation outputs; results in `modelV4/report/classification_metrics.json`.

### 11.1 What is being counted

The **positive** class is **faulty**. For each measurement:

| Outcome | Meaning |
|---|---|
| TP (true positive) | faulty, and the model says faulty |
| FP (false positive, false alarm) | not faulty, but the model says faulty |
| FN (false negative, miss) | faulty, but the model does not say faulty |
| TN (true negative) | not faulty, and the model does not say faulty |

| Metric | Formula | What it answers |
|---|---|---|
| Accuracy | (TP + TN) / all | What share of all calls is right? |
| Precision | TP / (TP + FP) | When it says faulty, how often is it right? |
| Recall (sensitivity) | TP / (TP + FN) | Of the faulty measurements, how many does it catch? |
| Specificity | TN / (TN + FP) | Of the healthy measurements, how many does it leave alone? |
| False-positive rate | FP / (FP + TN) = 1 − specificity | How often does a healthy measurement raise an alarm? |
| F1 score | 2 · precision · recall / (precision + recall) | One number that is high only when precision and recall are both high (0 to 1) |
| Balanced accuracy | (recall + specificity) / 2 | Accuracy that is not flattered by the larger class |
| MCC (Matthews correlation) | (TP·TN − FP·FN) / √((TP+FP)(TP+FN)(TN+FP)(TN+FN)) | Agreement from −1 to +1; 0 = no better than chance; uses all four counts |
| ROC-AUC | area under the true-positive vs false-positive curve of P(faulty) | How well P(faulty) ranks faulty above healthy at every threshold (0.5 = chance, 1 = perfect) |
| PR-AUC | area under the precision vs recall curve of P(faulty) | The same, focused on the faulty class |

**Four ways of scoring**, because "faulty" can mean two things and the model has two kinds of output:

| Scoring | Rows | Truth | Model output |
|---|---|---|---|
| **A. Labelled rows, latched alarm** | the clearly labelled rows: each bearing's first 150 (healthy) and last 20 (end stage) | end stage = faulty | the host's latched **Failing** alarm (3 faulty calls in a row) |
| **B. Labelled rows, single call** | the same rows | end stage = faulty | the network's call on each measurement alone (faulty logit is the largest) |
| **C. Every measurement, single call** | all 8,943 measurements of the 7 bearings | faulty = after the detector's sustained onset | the network's call on each measurement alone |
| **D. Every measurement, latched alarm** | all 8,943 measurements | faulty = after the detector's sustained onset | the latched **Failing** alarm: what a user would see |

Each row is counted once per seed, so the counts below are three times the number of measurements (3 × 1,190 labelled rows = 3,570; 3 × 8,943 = 26,829).

### 11.2 Main results (INT4 model in use, 3 seeds pooled)

| Scoring | Rows | TP | FP | FN | TN | Accuracy | Precision | Recall | Specificity | F1 | Balanced acc. | MCC |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A. Labelled, latched | 3,570 | 418 | 0 | 2 | 3,150 | **99.94 %** | **100.00 %** | **99.52 %** | **100.00 %** | **0.998** | 99.76 % | 0.997 |
| B. Labelled, single call | 3,570 | 413 | 29 | 7 | 3,121 | 98.99 % | 93.44 % | 98.33 % | 99.08 % | 0.958 | 98.71 % | 0.953 |
| C. Every measurement, single call | 26,829 | 13,433 | 176 | 94 | 13,126 | 98.99 % | 98.71 % | 99.31 % | 98.68 % | 0.990 | 98.99 % | 0.980 |
| D. Every measurement, latched | 26,829 | 13,424 | 254 | 103 | 13,048 | **98.67 %** | **98.14 %** | **99.24 %** | **98.09 %** | **0.987** | 98.66 % | 0.973 |

**Threshold-free scores of P(faulty):**

| Rows | ROC-AUC | PR-AUC | Share of rows that are faulty |
|---|---|---|---|
| Every measurement (truth: after onset) | 0.9987 | 0.9992 | 50.4 % |
| Labelled rows (truth: end stage) | 0.9994 | 0.9959 | 11.8 % |

What the four scorings say:

- **A (the headline):** on the clearly labelled rows, the alarm the user sees never fires on a healthy row (0 false alarms in 3,150) and catches 418 of 420 end-stage rows. The 2 misses are both in B12's weak seed, whose Failing alarm comes only about 3 minutes before the end.
- **B vs A:** the network's call on a single measurement is noisier: 29 single healthy rows are called faulty, all of them on B09 (spread over all 3 seeds). None of them becomes an alarm, because Failing needs 3 faulty calls in a row. This is what the 3-in-a-row rule is for.
- **C and D:** over every measurement, about 99 % of calls agree with the onset-based truth. Most misses (FN) are the few measurements right after onset, before 3 faulty calls in a row have built up. Most false positives come from one bearing, B12 (section 11.4).

### 11.3 Confusion matrices

**A. Labelled rows, latched alarm** (3 seeds pooled):

| | Alarm: Failing | Alarm: not Failing |
|---|---|---|
| **True end stage (420)** | 418 (TP) | 2 (FN) |
| **True healthy (3,150)** | 0 (FP) | 3,150 (TN) |

**D. Every measurement, latched alarm** (3 seeds pooled):

| | Alarm: Failing | Alarm: not Failing |
|---|---|---|
| **After onset (13,527)** | 13,424 (TP) | 103 (FN) |
| **Before onset (13,302)** | 254 (FP) | 13,048 (TN) |

### 11.4 Per bearing (INT4, 3 seeds pooled, every measurement)

| Bearing | Single call: accuracy | Precision | Recall | F1 | Latched: accuracy | Precision | Recall | F1 | Latched FP | Latched FN |
|---|---|---|---|---|---|---|---|---|---|---|
| B02 | 99.25 % | 100.00 % | 96.93 % | 0.984 | 99.06 % | 100.00 % | 96.17 % | 0.981 | 0 | 30 |
| B03 | 99.78 % | 100.00 % | 98.04 % | 0.990 | 99.35 % | 100.00 % | 94.12 % | 0.970 | 0 | 12 |
| B04 | 100.00 % | 100.00 % | 100.00 % | 1.000 | 99.81 % | 100.00 % | 99.70 % | 0.999 | 0 | 6 |
| B08 | 99.94 % | 100.00 % | 99.84 % | 0.999 | 99.83 % | 100.00 % | 99.51 % | 0.998 | 0 | 9 |
| B09 | 98.64 % | 98.72 % | 99.79 % | 0.993 | 99.62 % | 99.67 % | 99.92 % | 0.998 | 16 | 4 |
| B11 | 99.90 % | 100.00 % | 99.84 % | 0.999 | 99.80 % | 100.00 % | 99.68 % | 0.998 | 0 | 12 |
| **B12** | 92.41 % | **45.97 %** | 67.36 % | **0.547** | 87.36 % | **32.39 %** | 79.17 % | **0.460** | **238** | 30 |

- **Six of seven bearings score F1 0.97–1.00**, with no false alarms on five of them.
- **B12 is the exception.** Its detector onset is very late (row 659 of 707, only 9 minutes before the end) and its end stage is only 1.2 × its threshold. The network calls faulty well before that onset, so those measurements count as false positives against the onset-based truth: 238 of the 254 latched false positives are B12's (120 from seed 0, 118 from seed 1; seed 2 alarms late instead). Whether they are real early warnings cannot be known; the true onset of damage is not recorded.
- **B09's 16 false positives** come from one seed raising Failing a little before the detector's sustained onset on a bearing that fails early.

### 11.5 Seed to seed (INT4)

| Seed | A: accuracy / F1 | B: accuracy / F1 | C: accuracy / F1 | D: accuracy / F1 |
|---|---|---|---|---|
| 0 | 100.00 % / 1.000 | 99.08 % / 0.962 | 98.80 % / 0.988 | 98.22 % / 0.983 |
| 1 | 100.00 % / 1.000 | 98.99 % / 0.959 | 98.94 % / 0.990 | 98.40 % / 0.984 |
| 2 | 99.83 % / 0.993 | 98.91 % / 0.954 | 99.24 % / 0.992 | 99.38 % / 0.994 |

The three seeds agree to within about one percentage point; seed 2 is the one with B12's late alarm.

### 11.6 Against the FP32 twin and the detector alone

| Scoring | Model | Accuracy | Precision | Recall | F1 | False alarms |
|---|---|---|---|---|---|---|
| A. Labelled, latched | **INT4 (in use)** | 99.94 % | 100.00 % | 99.52 % | 0.998 | 0 |
| A. Labelled, latched | FP32 twin | 100.00 % | 100.00 % | 100.00 % | 1.000 | 0 |
| A. Labelled, latched | Detector alone | 100.00 % | 100.00 % | 100.00 % | 1.000 | 0 |
| B. Labelled, single call | **INT4 (in use)** | 98.99 % | 93.44 % | 98.33 % | 0.958 | 29 |
| B. Labelled, single call | FP32 twin | 99.58 % | 96.55 % | 100.00 % | 0.983 | 15 |
| C. Every measurement, single call | **INT4 (in use)** | 98.99 % | 98.71 % | 99.31 % | 0.990 | 176 |
| C. Every measurement, single call | FP32 twin | 99.13 % | 98.67 % | 99.62 % | 0.991 | 182 |
| D. Every measurement, latched | **INT4 (in use)** | 98.67 % | 98.14 % | 99.24 % | 0.987 | 254 |
| D. Every measurement, latched | FP32 twin | 98.00 % | 96.64 % | 99.49 % | 0.980 | 468 |
| D. Every measurement, latched | Detector alone | 90.15 % | 83.78 % | 99.78 % | 0.911 | 2,613 |

"Detector alone" is the anomaly detector with the same rule: 3 scores in a row above its threshold, latched. It has no single-call scoring.

- **INT4 vs FP32:** almost the same. INT4 loses a little on the labelled rows (B12's weak seed) and gains on every measurement (fewer early calls on B12).
- **Detector alone vs the network:** on the labelled rows both are perfect. On every measurement the detector looks worse (precision 83.8 %), but read this with care: the truth here is the detector's own *sustained* onset, and the detector's first alarm usually comes earlier than that (for example on B02 at row 687 against an onset of 804). Those earlier alarms count as false positives here, yet they may be real early warnings. **These metrics do not show that the network detects damage better than the detector; they show it follows the onset definition it was trained on more closely.**

### 11.7 Ottawa bearings (held out, never trained on)

416 windows × 3 seeds = 1,248 scored windows.

| True stage \ predicted | Healthy | Developing | Faulty |
|---|---|---|---|
| **Healthy (192)** | 192 | 0 | 0 |
| **Developing (528)** | 0 | 0 | 528 |
| **Faulty (528)** | 0 | 0 | 528 |

| Scoring | Accuracy | Precision | Recall | Specificity | F1 |
|---|---|---|---|---|---|
| Healthy vs damaged (developing or faulty = damaged) | 100.00 % | 100.00 % | 100.00 % | 100.00 % | 1.000 |
| Three stages (healthy / developing / faulty) | 57.69 % | | | | |

The model separates healthy from damaged Ottawa bearings perfectly, but it never predicts "developing": that class is never in its training data (version A, Paderborn only), so every developing window is called faulty. The three-stage accuracy of 57.7 % is capped by this, not by errors between healthy and damaged.

### 11.8 How to read these numbers

> **Caution:** these metrics are high partly by construction. (1) The "faulty" truth in C and D and the health target both come from the anomaly detector, and the network was trained on them, so high agreement partly measures how well it copies the detector. (2) The labelled rows in A and B are the two easiest extremes: a brand-new bearing and a worn-out one. (3) The independent unit is the bearing, not the row: 7 bearings is a small sample, and one hard bearing (B12) moves the results. (4) These are validation folds only. The locked test bearings were spent on modelV2, so this INT4 model has no separate test-set result.

## 12. Limitations and next steps

### 12.1 Limitations

- **The network copies the detector.** Its labels and health target come from the detector, so it does not yet detect damage earlier than the detector.
- **Few bearings.** 7 development and 4 locked. The locked test was used once, on modelV2's INT8 model, so the current INT4 model is judged on validation folds only.
- **"Developing" is never learned.** Version A trains on Paderborn only; on Ottawa every developing window is called faulty.
- **Health % is severity, not remaining life.** It says how far the vibration is from healthy, not how long the bearing has left.
- **B12 is the weak spot.** Its end stage is only 1.2 × its threshold; one INT4 seed warns only 3 minutes before the end.
- **New sensor and new motor.** The model has never seen the ADXL1005 or our motor. After commissioning, healthy running has to stay Normal before an alarm is trusted. Content near the ADXL1005's 42 kHz resonance on our machine is not in the data.

### 12.2 Open hardware items (from the 2 Dec log)

- The sensors had not arrived and were not wired.
- The EVAL-AD7988-1-PMDZ needs external +7.5 V and −2.5 V supplies; its VREF (5 V assumed) and logic level are not confirmed.
- The Hall sensor's output must stay at or below 3.3 V.
- Serial transfer times for a raw window (3.3 s at 921,600 baud on the ZCU104, 13.3 s at 230,400 on the ZedBoard) are arithmetic, not measured.

### 12.3 Next steps

1. Wire the sensors, measure VREF, run a 100-measurement commissioning on our motor and confirm it stays Normal.
2. Report the detector-only baseline beside the network everywhere.
3. To earn the network's place: try envelope or bearing-defect-frequency (BPFO/BPFI) features and longer trend inputs, and use the unused bearings B10, B14 and B15 (B14 and B15 cover the constant-speed regime).
4. Any new model is judged on leave-one-bearing-out only, unless new test bearings are set aside first.

## 13. Sources in the repository

| Topic | Files |
|---|---|
| Accuracy, precision, recall, F1 | `modelV4/classification_metrics.py`, `modelV4/report/classification_metrics.json` |
| Current model and software | `modelV4/README.md`, `modelV4/v3/README.md`, `modelV4/v3/README_modelV2.md`, `modelV4/config.py`, `modelV4/pipeline.py`, `modelV4/net.py`, `modelV4/int4.py` |
| Sensor chain | `modelV4/chainsim/README.md`, `docs/Model/18_modelV4_sensor_chain_simulation.md` |
| Boards | `tinytpu/board_link/README.md`, `tinytpu/fpga_zed/board_run_2026-12-02.txt`, `tinytpu/fpga_zcu104/board_run_2026-12-02.txt`, `docs/log.md` |
| modelV2 and its review | `docs/Model/13_modelV2_bearing_status_and_health.pdf`, `docs/Model/14_modelV2_review_session.pdf`, commit `d01b9c51` |
| modelV3 | `docs/Model/17_modelV3_how_it_works.pdf`, `modelV4/v3/runs/` |
| Ottawa to Run 3 | `docs/Model/11_Development_history_Ottawa_to_Run3.md`, `docs/Model/10_Training_run3.md`, `modelV4/base/results/` |
