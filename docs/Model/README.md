# Machine Guardian model documents: reading order

Every document about the Machine Guardian model is in this folder, numbered in the order the work happened, so reading
01, 02, 03, ... follows our progress; the highest number is the newest document. **The current model** is
`13_modelV2_bearing_status_and_health.pdf`, the frozen modelV2 (its code was removed from the repo on 1 Dec 2026; `modelV4/` now runs modelV3, `17_modelV3_how_it_works.pdf`); `14` is a review of it, `15` is its first run on the ZedBoard, and `16` runs both models on the Tiny-TPU chip RTL. Lettered files (`07a`, `02b`) are
supporting records for the document with the same number and sit in a `supporting_*` subfolder.

## The progression

| # | Document | Date | Stage | What it established | What it led to |
|---|---|---|---|---|---|
| 01 | `01_Ottawa_three_accelerometer_model_E0-E3.pdf` | 27 Oct | First model: University of Ottawa motor dataset | healthy/faulty motor classifier (E3: 22 inputs from 3 accelerometers, 1,281 parameters); INT8 export; RTL check on our 8 × 8 accelerator | the final hardware has only one accelerometer |
| 02 | `02_Ottawa_single_accelerometer_model.pdf` | 28 Oct | One accelerometer | the same task with 8 inputs from 1 accelerometer (833 parameters), 28/28 test faults found; 382 cycles on the RTL | Ottawa has one healthy motor and no wear progression, so it cannot teach **deterioration** |
| 02a–c | `supporting_single_accel/` | 28 Oct | Single-accelerometer details | model report, comparison of the three accelerometers, INT8 and RTL report (Markdown) | – |
| 03 | `03_Paderborn_B01_first_bearing.pdf` | 1 Nov | Switch to the Paderborn run-to-failure bearings | the processing pipeline on the first bearing (B01), with data checks | a detector that needs no labels |
| 04 | `04_Paderborn_anomaly_detector_baseline.pdf` | 1 Nov | Label-free anomaly detector | each bearing calibrated on its own first 100 measurements; alarms before the stop on B01 and B03. It becomes **the reference every later model is compared with** | a network design that fits the hardware and can output both an alarm and a health index |
| 05 | `05_Multitask_MLP_architecture.pdf` | 1 Nov | The multi-task MLP | 8 inputs (one accelerometer, speed, temperature) → 32 → 16 → 2 outputs, **850 parameters**; INT8 and RTL verified; deliberately left untrained | the network needs honest labels |
| 06 | `06_Dataset_validation_and_training_plan.pdf` | 2 Nov | Dataset validation | what the Paderborn documents really say (damage type only at the end); the **locked test set** (B06, B07, B13, B17); the 42-kHz input profile; the rule "no invented labels" | label only the documented healthy start and damaged end |
| 07 | `07_B02_B04_processing_and_labels.pdf` | 2 Nov | Labels | B02 and B04 processed; healthy = first 100, end stage = last 5 before a documented stop, the rest unlabelled; B01 excluded; B04's speed logged at half scale (suspected) | the first training run |
| 07a–e | `supporting_label_review/` | 2 Nov | Label review records | the 15-item review packet, the reviewing instructions, and the records of each review step and wording change | – |
| 08 | `08_Training_run1.pdf` | 3 Nov | Run 1 | the first trained network, on B02–B04: no false alarms and every end stage caught, but the alarm flickered and came later than the anomaly detector | a steadier alarm |
| 09 | `09_Training_run2.pdf` | 3 Nov | Run 2 | the alarm is latched (flicker removed); the scores proved over-confident; first trained network through INT8 and RTL | more bearings and regularisation |
| 10 | `10_Training_run3.pdf` | 3 Nov | Run 3 | 7 bearings (4 new), 5 configurations, nested leave-one-bearing-out; **configuration E chosen**; much steadier; 6 of 7 bearings caught; still not earlier than the anomaly detector | a one-document summary of the Run 3 model (12) |
| 11 | `11_Development_history_Ottawa_to_Run3.pdf` | 3 Nov | Full history | one long document covering 01–10 | – |
| 12 | `12_Run3_model_summary.pdf` | 9 Nov | Run 3 model summary | the Run 3 model (configuration E) on its own: data, inputs, 850 parameters, training, outputs, results, hardware (was `00_Current_model`) | B12 is never caught, and the health head was never trained |
| 13 | `13_modelV2_bearing_status_and_health.pdf` | 10 Nov | **modelV2: the current model (frozen)** | 13 → 32 → 16 → 4 (1,044 parameters): status (healthy / developing / faulty) + a trained health %; faulty trained from the detector's onset, baseline restart after a step; 7 of 7 development bearings caught (B12 included), 0 healthy rows alarmed; **locked test run once: 4 of 4**; INT8 and RTL bit-exact, 474 cycles (2.21 µs). Not yet on the board | run on the ZedBoard (`MAC_model_V2` SDK app) |
| 14 | `14_modelV2_review_session.pdf` | 11 Nov | Review of modelV2 | ran on a PC (raw B03 replay, bit-exact, RTL on xsim); accuracy / precision / recall / F1 (about 99 %, labels from the detector); health index 4–7 points from its target; **on B02–B04 the network makes the same calls as the anomaly detector alone** | run it on the board; report a detector-only baseline; try features that could warn earlier |
| 15 | `15_ZedBoard_run_modelV2_and_TinyTPU.pdf` | 16 Nov | **Both models on the ZedBoard** | modelV2 and the professor's Tiny-TPU RSCL model (INT4 8-4-2) on the MAC Attack accelerator (`mac_attack_accel_MLP`) on the board; no RTL change, each model gets an interface (`modelV2/hardware.py`; new `tinytpu/mac_mlp/export_mac_mlp.py`); **modelV2 4/4, Tiny-TPU 5/5, every sum exact**; 474 clocks per modelV2 row, as in simulation; the 64 test rows mapped to their bearings and the health % explained | Release-build speedup; both models on the Tiny-TPU V2 chip RTL (`tinytpu/fpga_zed_v2`); a single-bearing test export |
| 16 | `16_TinyTPU_V1_V2_ZedBoard_run.pdf` | 16 Nov | **Both models on the Tiny-TPU chip RTL** | the same models, rows and checks as 15 on Tiny-TPU Version 1 (`tinytpu/fpga_zed`, 1 INT4 PE, 100 MHz) and Version 2 (`tinytpu/fpga_zed_v2`, 2 INT8 PEs, 50 MHz: 100 MHz missed timing) on the ZedBoard; **V2: modelV2 3/3, Tiny-TPU model 3/3, hardware test 8/8; V1: Tiny-TPU model 2/2, hardware test 5/5**; every sum and prediction identical to 15 and to simulation; the ARM alone is faster (bus-bound, as expected); board screenshots in `supporting_tinytpu_board_run/` | commit; Tiny Tapeout build of V2; train the Tiny-TPU model on real Ottawa data |
| 18 | `18_modelV4_sensor_chain_simulation.md` | 30 Nov | **modelV4: our sensor chain, simulated** | the equipment list's chain (EVAL-ADXL1005Z into the EVAL-AD7988-1-PMDZ 16-bit Pmod ADC) simulated on the development data; **modelV3 FP32 and INT4 keep every result** (21/21 end stages, 0/3150 healthy rows alarmed, Ottawa 1.00 / 1.00), so no retrain; ADC at 96 kSPS, not 42; sensor supply matched to the Pmod's VREF; single axis radial and horizontal; 100-measurement startup baseline; C feature spec and test vectors for the ZCU104 (`modelV4/chainsim/`) | measure VREF; Hall-sensor rpm; ZCU104 software; first run on the real parts |

## In one paragraph

We began with a healthy/faulty motor classifier on the University of Ottawa dataset (01). We reduced it to the single
accelerometer the final hardware will have (02). Ottawa contains no bearing that wears out over time, so we moved to the
Paderborn run-to-failure bearings (03) and built a label-free anomaly detector as a reference (04). We designed an
850-parameter multi-task network that fits our 8 × 8 accelerator (05). Then we checked what the dataset documents
actually prove, locked away four test bearings (06), and labelled only what the documents support: a healthy start and
a damaged end (07). Three training runs followed. Run 1 worked but flickered (08). Run 2 latched the alarm (09). Run 3
added four bearings, regularisation and log-compressed inputs, and produced the current model (10, summarised in 00).
That model is stable, runs in 1.78 µs on the accelerator in simulation and catches 6 of 7 bearings, but it does not yet
warn earlier than the anomaly detector (summarised in 12). modelV2 (13) changed the labels (faulty from the detector's
onset onward, not only the last 5 rows), added a trained health % and a status ladder, caught B12, and was frozen and run
once on the locked test bearings (4 of 4 caught, no false alarms). Its alarm follows the anomaly detector closely
because the detector's score is one of its inputs.

## Other folders

| Folder | Contents |
|---|---|
| `supporting_label_review/` | 07a review packet, 07b review step report, 07c wording revision, 07d review instructions, 07e instructions report |
| `supporting_single_accel/` | 02a model report, 02b accelerometer comparison, 02c INT8 / RTL report (moved from `model/SINGLE_ACCEL_*.md`, 11 Nov) |
| `superseded/` | version 1 of the development history (Ottawa to Run 2), replaced by 11. Kept as a record |

## Where the old file names went (9 and 11 Nov reorganisation)

Older reports and source files still mention the former names.

| Former path | Now |
|---|---|
| `docs/Model/00_Current_model.md` / `.pdf` (9 Nov) | `docs/Model/12_Run3_model_summary.md` / `.pdf` |
| `modelV2/report/report.pdf` | `docs/Model/13_modelV2_bearing_status_and_health.pdf` |
| `model/SINGLE_ACCEL_MODEL_REPORT.md` | `docs/Model/supporting_single_accel/02a_Single_accel_model_report.md` |
| `model/SINGLE_ACCEL_COMPARISON.md` | `docs/Model/supporting_single_accel/02b_Single_accel_comparison.md` |
| `model/SINGLE_ACCEL_HARDWARE_REPORT.md` | `docs/Model/supporting_single_accel/02c_Single_accel_hardware_report.md` |
| `docs/Machine_Guardian_model_report.pdf` | `docs/Model/01_Ottawa_three_accelerometer_model_E0-E3.pdf` |
| `docs/Machine_Guardian_single_accel_report.pdf` | `docs/Model/02_Ottawa_single_accelerometer_model.pdf` |
| `docs/Paderborn_B01_report.pdf` | `docs/Model/03_Paderborn_B01_first_bearing.pdf` |
| `docs/Paderborn_baseline_report.pdf` | `docs/Model/04_Paderborn_anomaly_detector_baseline.pdf` |
| `docs/Multitask_MLP_reports/Multitask_architecture_report.pdf` | `docs/Model/05_Multitask_MLP_architecture.pdf` |
| `docs/Multitask_MLP_reports/Dataset_validation_report.pdf` | `docs/Model/06_Dataset_validation_and_training_plan.pdf` |
| `docs/Multitask_MLP_reports/Label_review_report.pdf` | `docs/Model/07_B02_B04_processing_and_labels.pdf` |
| `docs/Multitask_MLP_reports/Label_review_packet.pdf` | `docs/Model/supporting_label_review/07a_Label_review_packet.pdf` |
| `docs/Multitask_MLP_reports/Review_step_report.pdf` | `docs/Model/supporting_label_review/07b_Review_step_report.pdf` |
| `docs/Multitask_MLP_reports/Wording_revision_report.pdf` | `docs/Model/supporting_label_review/07c_Wording_revision_report.pdf` |
| `docs/Multitask_MLP_reports/Label_review_instructions.pdf` | `docs/Model/supporting_label_review/07d_Label_review_instructions.pdf` |
| `docs/Multitask_MLP_reports/Review_instructions_report.pdf` | `docs/Model/supporting_label_review/07e_Review_instructions_report.pdf` |
| `docs/Multitask_MLP_reports/Training_run1_report.pdf` | `docs/Model/08_Training_run1.pdf` |
| `docs/Multitask_MLP_reports/Training_run2_report.pdf` | `docs/Model/09_Training_run2.pdf` |
| `docs/Multitask_MLP_reports/Machine_Guardian_Training_Run3_Report.md` / `.pdf` | `docs/Model/10_Training_run3.md` / `.pdf` |
| `docs/Multitask_MLP_reports/Machine_Guardian_ML_Development_and_Training_Results_v2.md` / `.pdf` | `docs/Model/11_Development_history_Ottawa_to_Run3.md` / `.pdf` |
| `docs/Multitask_MLP_reports/Machine_Guardian_ML_Development_and_Training_Results.md` / `.pdf` | `docs/Model/superseded/Development_history_v1_Ottawa_to_Run2.md` / `.pdf` |

## Adding the next document

Give it the next number (`15_...`), the date in the table above, one line of what it established and what it led to,
and, if it describes a new model, update "The current model" at the top. Never renumber old files: the numbers are the record
of the order. A document that replaces an older one keeps its own number; move the old one into `superseded/` only if
it is wrong, not just because it is old.

Markdown sources and raw outputs (results tables, `*_REPORT.md` files that the builders turn into these PDFs, run
folders) stay next to the code that writes them, in `modelV4/base/results/`; this folder holds the finished
documents.

## Rebuilding

Since 1 Dec 2026 `model/` below is `modelV4/base/`, and `modelV2/` is only in git history (commit `f8d6c87d`). The
builders were not rerun after the move.

The builder scripts (in `model/report/` unless shown) write to these names:

| Document | Builder |
|---|---|
| 01 | `make_report.py` |
| 02 | `make_single_accel_report.py` |
| 03 | `make_b01_report.py` |
| 04 | `make_paderborn_baseline_report.py` |
| 05 | `make_multitask_report.py` |
| 06 | `make_phase2_report.py` |
| 07 | `make_label_review_report.py` |
| 07a–e | `make_review_docs.py` |
| 08 | `make_training_run1_report.py` |
| 09 and the superseded v1 | `make_run2_reports.py` |
| 10 and 11 | `make_run3_reports.py` and `make_dev_report_v2.py` |
| 12 | `make_run3_summary_report.py` |
| 13 | `modelV2/report.py` (run from the repo root) |
| 14 | exported from a Claude Doc (no builder script) |
| 15 | `15_ZedBoard_run_modelV2_and_TinyTPU.html`, printed with Chrome: `chrome --headless=new --no-pdf-header-footer --print-to-pdf=15_ZedBoard_run_modelV2_and_TinyTPU.pdf 15_ZedBoard_run_modelV2_and_TinyTPU.html` |
| 16 | `16_TinyTPU_V1_V2_ZedBoard_run.html`, printed with Chrome the same way as 15 |
| 18 | exported from a Claude Doc (no builder script); code and results in `modelV4/chainsim/` |
