# modelV4: modelV3 on a live accelerometer (ADXL1005)

modelV4 is its own folder, a copy of modelV3's code (30 Nov 2026) plus the live sensor input. It has **no trained
model of its own yet**: `live.py` runs modelV3's exported model, read only. `config.writable` refuses any write under
`modelV4/v3/` or `modelV4/base/` (modelV3 and the old `model/` folder, moved there on 1 Dec 2026), and the scripts that write outside the folder now use modelV4 names
(`docs/Model/19_modelV4_bearing_status_and_health.pdf`, `tinytpu/fpga_zed/sw/modelv4_int4.h`), so nothing run from
here can overwrite modelV3. `v3/README.md` and `v3/README_modelV2.md` explain the pipeline, the network and
the INT4 host flow; all of it applies here (their commands use the folders from before the move).

What is new:

| File | What |
|---|---|
| `sensor.py` | The live sensor: an analog accelerometer (ADXL1005 on the EVAL-ADXL1005Z) through an ADC, plus speed and temperature. Volts to g, checks on every capture |
| `sensor_example.json` | Its configuration; copy to `sensor.json` and edit |
| `live.py` | `--sensor` (new) or `--replay`; runs an INT4 export (`quant4.json`, the Tiny-TPU Version 1 integer flow) or an INT8 one; `--save-raw` keeps every capture; `--out` writes every row's results |
| `pipeline.py` | `RESAMPLE` also takes 96 and 192 kHz (sound cards); 42, 64, 128 kHz unchanged |
| `config.py` | `writable` also refuses `v3/` |
| `tests/test_sensor.py` | The sensor input and the model loading (no hardware needed) |

## Run it

```
copy modelV4\sensor_example.json modelV4\sensor.json        # then edit it
python modelV4/live.py --model modelV4/v3/export/20261118-230616_A_int4_int4/seed0 --sensor modelV4/sensor.json
```

It prints one line per measurement and keeps `modelV4/live_status.html` up to date. The first 100 measurements
(about 30 minutes at one every 18 s) are commissioning: the motor must run healthy and steady, ideally across its
normal speeds, because they become this sensor's healthy baseline. Add `--save-raw modelV4/captures_saved` to keep
every capture (our own data set, replayable later with the folder backend and `"units": "g"`).

## The sensor chain

```
ADXL1005 (EVAL-ADXL1005Z, 20 mV/g at 5 V, 0 g at VDD/2, ~20 kHz RC filter)
  -> ADC: EVAL-AD7988-1-PMDZ (equipment list), 16-bit, 96 kS/s, VREF = the sensor's VDD (the output is ratiometric)
  -> captures of 1.6 s or more, one every ~18 s          (sensor.py: folder or soundcard backend)
  -> g, checks (rate, length, speed range, clipping, pace)
  -> resample to 42 kHz, 15 kHz low-pass, 7 features     (pipeline.py, as in training)
  -> baseline z-features, detector score, 13 inputs -> INT4 network -> status ladder, health %
```

- **Sample rate**: 42, 64, 96, 128 or 192 kHz. Use **96 kHz** with the AD7988-1 (its limit is 100 kSPS; 128 kHz or
  more needs a faster ADC): the ADXL1005 resonates at about 42 kHz, which at 42 kHz sampling aliases into the model's
  bands and at 96 kHz or more is sampled cleanly and filtered off in
  software. 42 kHz only with a steep hardware anti-alias filter.
- **Backends** (the equipment list's ADC is the EVAL-AD7988-1-PMDZ; `sensor_example.json` is set for it, units
  `counts`, volts_per_count = VREF / 65536):
  - `folder`: any DAQ program writes one file per capture (`.npy`, `.wav` or `.csv`, one channel) into a folder,
    with an optional sidecar `<name>.json` (`fs`, `rpm`, `temp_c`, `time`, `vdd`). Write each file under another
    name and rename it when complete, or set `"sidecar_required": true` and write the sidecar last.
  - `soundcard`: a USB audio interface (`pip install sounddevice`), 24-bit at 96 or 192 kHz. AC-coupled, which is
    fine (the pipeline removes DC); its low cutoff should be below 10 Hz. `units` `"fullscale"`, `volts_per_count`
    = the input's peak volts, `offset` 0.
- **Units**: `volts`, `counts` (times `volts_per_count`), `fullscale` or `g`. Volts to g:
  `g = (v - VDD/2) / (0.020 * VDD / 5)`. Every feature is compared with this sensor's own baseline, so a small
  sensitivity error does not change a decision.
- **Speed is required** (a network input; the baseline is corrected for it): `fixed` (the drive's set speed),
  `sidecar`, or `serial` (`pip install pyserial`; the last number in each line, times `scale`). Temperature is
  optional (only the temperature rule uses it): `none`, `fixed`, `sidecar` or `serial`.
- **Warnings per capture**: too short (skipped), speed outside the training range (748 to 3,001 rpm), samples at
  the sensor's ±100 g range (kept, flagged), and a gap far from training's one measurement every 12 to 23 s (the
  history inputs and the status ladder's counts assume that pace).

## Checks (30 Nov 2026)

- `python -m pytest -q -p no:cacheprovider modelV4/tests`: 21 pass. Sensor tests: volts / counts / full scale to g
  (5 V and 3.3 V, ratiometric); every accepted rate gives a full window; at 128 kHz a 10 kHz tone passes and a
  42 kHz tone (the resonance) is removed; the folder backend reads `.npy`, `.csv` and `.wav` with sidecars and waits
  for complete captures; the warnings; serial speed and the sound card through stand-in modules; `--save-raw`
  round trip; `modelV3/` refused; and `live.load_model` on modelV3's INT4 export reproduces the export's 64
  reference outputs. The one failure, `test_model_folder_unchanged`, is not from modelV4: `model/__pycache__/`
  (from 2 Nov) is on disk, and the test fails the same way in modelV3.
- End to end, Paderborn B03 (614 measurements): converted to the voltages an ADXL1005 at 5 V would give and run
  through `--sensor` (folder backend) gives the same status on every measurement, network outputs identical, and the
  same first Failing (row 548) as `--replay` of the original recordings. The `--save-raw` copies replay identically.
- Not checked: a real ADC, sound card, serial tachometer or the ADXL1005 itself (none here yet). This model has never
  seen this sensor or our motor: after commissioning, healthy running must stay Normal before an alarm is trusted.

## Measurement chain simulation (`chainsim/`, 30 Nov 2026)

The equipment list's chain (EVAL-ADXL1005Z into the EVAL-AD7988-1-PMDZ 16-bit Pmod ADC, then the ZCU104's ARM)
simulated on the development data, with modelV3 FP32 and INT4 scored on it. No change against the original data,
so no retrain. Run the AD7988-1 at 96 kSPS (not 42: the eval board's RC is the only anti-alias filter), and match
the sensor's supply to the Pmod's VREF (5 V with 5 V; 3.3 V if VREF is 2.5 V). Mount the axis radially and
horizontally on the bearing housing; the startup baseline needs 100 healthy measurements. The C feature spec for
the ZCU104's ARM, its constants and test vectors are there too. See `chainsim/README.md`.

## Live dashboard (`dashboard/`, 1 Dec 2026)

Double-click `dashboard/Start Machine Guardian.bat`, choose live sensors or a simulated test (dataset), press Start:
modelV4 running on the PC with status, health %, score, waveform, spectrum, z-scores, events, per-stage timing and the
training numbers. See `dashboard/README.md`.
