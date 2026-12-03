# Machine Guardian live dashboard (modelV4 on a PC)

Step 1 of the presentation sequence: the model running on a PC with live sensor readings from a motor, shown on a
dashboard. The same page will be reused for the later steps.

It runs modelV4's own live loop (`live.py`: the same pipeline, baseline and status rules), with the INT4 model computed
as the Tiny-TPU Version 1 integer flow. It shows:
- status (Normal / Anomaly / Warning / Failing), health %, score against threshold, shaft speed;
- health %, score and vibration RMS over time, with the commissioning baseline marked;
- the latest capture's waveform, its spectrum with the model's three bands, and its 7 z-scores;
- an event log;
- time per stage on this PC, the reference for the ZedBoard ARM, new-board and FPGA runs;
- the training numbers for the presentation (`training.json`).

Nothing to install beyond modelV4's packages: Python's built-in web server, and a single page that needs no internet.

## Run it (Windows, Mac or Linux)

| Computer | Double-click |
|---|---|
| Windows | `Start Machine Guardian.bat` |
| Mac | `Start Machine Guardian.command`. The first time macOS may refuse it: right-click it and choose Open. The first live-sensor run asks to let Terminal use the microphone (the audio interface counts as one): allow it. |
| Linux | `start_machine_guardian.sh` (or run it in a terminal) |

Each launcher:
- finds a Python 3 with modelV4's packages (on a Mac or Linux it offers to install them if they are missing);
- installs the sensor support (`sounddevice`, `pyserial`) once;
- starts the dashboard and opens http://127.0.0.1:8050.

Closing its window stops the dashboard, and starting it again while it runs just reopens the page. The code is plain
Python and the page needs no internet, so it runs the same on every system. The recorded data (`modelV4/rawdata/`,
22 GB) is not in git: copy it onto another computer to use Test data and Training data there.

**No raw recordings on this computer?** Use **Start Machine Guardian (no raw data)** instead: `.bat` on Windows,
`.command` on a Mac, `start_machine_guardian_no_raw_data.sh` on Linux. It replays the same recordings from the
features saved in git (`modelV4/v3/data`, a few MB), so it works straight after a clone or pull.
- **Same answers:** status, health %, alarms and the fair-test models are the same as with the raw recordings, because
  the model only ever sees these features. Checked: B03 fair test Failing at 550, B12 at 599, B03 deployed at 548, and
  Ottawa U05's calls and health all equal the raw replays.
- **What it cannot show:** the waveform and the spectrum (they need the signal), the simulated sensor chain, and B01
  (never processed into features).
- **Live sensors** work as usual.
- **Port 8051**, so it can run next to the full dashboard (8050). It is the same program started with
  `--saved-features`.

On the page, pick one of three sources and press **Start**:

| Choice | What runs | Model |
|---|---|---|
| **Live sensors** | The ADXL1005 and the speed sensor plugged into this computer, on our motor | The deployed model (trained on all 7 Paderborn development bearings) |
| **Test data** | Recordings no network was ever trained on: Paderborn **B01**, and **16 University of Ottawa bearings** (a different rig; each plays its healthy, developing and faulty recordings in a row) | The deployed model: it has never seen them |
| **Training data** | The 7 Paderborn bearings the deployed model was trained on (B02, B03, B04, B08, B09, B11, B12) | **Fair test** by default: the validation network trained on the other 6, which never saw this one. These are the networks the reported results (21/21, 0/3150, F1 0.995) were measured with (`modelV4/v3/runs/20261118-230616_A_int4/models/<bearing>_seed0.pt`). Or the deployed model, to show what runs on the motor (it has seen the recording) |

The two data groups never mix. The four locked Paderborn test bearings (B06, B07, B13, B17) are not available: their
recordings were deleted in November. Ottawa's four locked bearings (4, 7, 15, 19) are never offered. The page header
always names the model in use.

The other controls:
- **Replay speed:** how many recorded measurements per second are played. Real time is one every ~18 s, so 2/s shows
  B03's 614 measurements in about 5 minutes.
- **Through our simulated sensor chain:** plays a Paderborn recording as our ADXL1005 + AD7988-1 would deliver it
  (`chainsim/`).
- **Stop** ends a run, and **New run** brings the panel back. Replays can also be paused and sped up.

**Baselines.** Paderborn recordings and the live sensors use the first 100 measurements as the healthy baseline
("Learning baseline" until then; about 30 minutes live). An Ottawa recording is only 10 s long, so it uses its own 5
healthy baseline windows, exactly as the validation did. With so short a baseline the score's threshold is tight, so
on Ottawa judge the network's call under Status (healthy / faulty), not Anomaly/Warning.

Good demo recordings:
- **B03:** Failing near the end, health down to 10 %.
- **B04:** Failing about 210 minutes before the recording ends.
- **U05:** healthy windows called healthy, then faulty from the first developing window.

Without a launcher, from the repo root:

```
python modelV4/dashboard/server.py --open                         # idle, choose on the page
python modelV4/dashboard/server.py --replay B03 [--chain] [--deployed]   # start a replay straight away
python modelV4/dashboard/server.py --sensor modelV4/sensor.json   # start from a sensor configuration file
```

`--host 0.0.0.0` lets another computer on the same network open the page at this computer's address.

## Connecting the live sensors

Plug them in and choose **Live sensors**: the page lists what this computer sees, rescans every few seconds, and marks a
device plugged in after the dashboard started as **NEW**, which it picks first.

**Vibration: the ADXL1005 eval board's analog output into a USB audio interface** (line or instrument input).
- Class-compliant interfaces need no driver on a Mac, Linux, or (for most) Windows.
- Each input is listed with the best rate it accepts. 96 kHz is preferred; 44.1 and 48 kHz also work, because an audio
  interface filters out the ADXL1005's 42 kHz resonance itself.
- Virtual inputs (Voicemeeter, Sonar, BlackHole, Stereo Mix ...) are listed separately and never picked by themselves,
  and neither is a headset, webcam or built-in microphone.
- **Check signal** listens for 0.5 s and shows the level in g. Tap the motor: it should jump. "Clipping" means the
  input gain is too high; "no signal" means a cable or input problem.
- Set **Sensor supply** to the eval board's supply (sets the volts per g) and **Input full scale** to the voltage at
  which the interface reads full scale (its spec sheet). Neither changes a decision, because everything is compared
  with the motor's own baseline; they only make the printed g values right.
- An input that goes silent is reported ("No signal") and its captures are skipped.

**Speed: a microcontroller counting the Hall sensor's pulses and printing the rpm, one number per line, over USB**
(115200 baud). For example an Arduino or Pico; Alex's `tinytpu/fpga_zcu104/sw/hall.c` does the same counting on the
board.
- USB serial ports are listed, and one is picked if there is exactly one. **Check speed** reads it for 3 s.
- Without one, choose **Fixed speed** and type the motor's rpm. Training covered 748 to 3,001 rpm.

**One measurement every** 18 s is the training pace (12-23 s). Shorter works but warns: the history inputs and the
status ladder's counts assume that pace.

**Mounting and baseline.** Mount the single axis radially and horizontally, rigidly, on the motor housing next to the
bearing. Leave the motor running healthy for the first 100 measurements, and do not move the sensor afterwards.

Advanced: the AD7988-1 Pmod path (a board writing capture files into a folder) still works through a sensor
configuration file (`modelV4/sensor_example.json`; "Advanced" on the page, or `--sensor`).

## Checked (2 Dec 2026: no-raw-data version, live-run crash fix)

- Saved-features mode lists the 7 training and 16 Ottawa bearings, with the results above. It refuses the sensor
  chain and B01 with a clear message.
- A Start with no recording chosen (the empty list on a computer without the raw data) now says what to do instead of
  "TypeError ... PosixPath".
- **Crash fixed:** starting a live run while the previous one was still finishing its last capture crashed the server
  (Windows access violation), because two recordings overlapped in the audio library. Every recording, rescan and
  signal check now holds one lock; Stop interrupts the wait between captures; and a new run waits for the old one's
  recording to end. A soak test (8 live start/stop cycles, including Start right after Stop, with rescans and signal
  checks fired at the same time) passes. Before the fix it crashed in cycle 2.

## Checked (2 Dec 2026: test / training data, Ottawa, live sensors, Mac and Linux)

- Data groups: Test = B01 + 16 Ottawa bearings; Training = the 7 development bearings.
- Ottawa U05 and U12 through the dashboard: every window's score and network call equal the saved Ottawa validation
  rows (26 of 26).
- Live sensors on this PC: about 30 audio inputs found, the virtual ones marked. No input is preselected (the only real
  one is a headset). COM1 (built-in) is not treated as a speed sensor.
- Check signal on a virtual input reports "no signal". A live run on a virtual input captures at 96 kHz without error.
- modelV4 tests: 25 pass (44.1 / 48 kHz added).
- The Mac / Linux launchers pass a shell syntax check and are executable in git (LF line endings pinned in
  `.gitattributes`). They have not been run on a Mac or Linux machine.

Not checked: a real USB audio interface, a real Hall sensor board, a Mac.

## Checked (2 Dec 2026: fair-test networks and B01)

- B03 replayed through its unseen network: first Failing at measurement 550, the same as the validation scoring of
  that network. B12: 599, also the same.
- B01 runs with the deployed model: 326 measurements, Failing from measurement 158.
- The page lists B01 as "never trained on" and fixes its model choice. The header names the model used for B04 with
  either choice.

## Checked (2 Dec 2026: Start / Stop and the launcher)

- The page opens idle with the Start panel.
- **Live sensors** without a configuration says what to set up. With one (AD7988-1-format capture files standing in
  for the hardware), it runs to the same result as live.py.
- A simulated test starts, stops, and is replaced by a new run (B03, then B12 through the sensor chain). An unknown
  bearing is refused with a message.
- The launcher picks the right Python from `cmd` and starts the server.

## Checked (1 Dec 2026)

- `--replay B03` gives exactly live.py's result: Failing first at measurement 548, final health 9.86 %.
- `--replay B03 --chain` runs at 96 kSPS through the simulated sensor chain.
- `--sensor`, with folder-backend AD7988-1 capture files, ends as live.py does.
- About 8-14 ms per measurement on this PC (resampling and features take nearly all of it). One INT4 inference takes
  about 0.1 ms in Python.
- Light and dark themes; no console errors.

Not checked: a real sensor, a USB audio interface or a serial rpm source (none here yet).

## Files

| File | What |
|---|---|
| `Start Machine Guardian.bat` / `.command` / `start_machine_guardian.sh` | Double-click launchers for Windows / Mac / Linux |
| `Start Machine Guardian (no raw data).bat` / `.command` / `start_machine_guardian_no_raw_data.sh` | The same, replaying saved features (no raw data needed), port 8051 |
| `devices.py` | Finds the audio inputs and serial ports, signal and speed checks (`python devices.py` lists them) |
| `server.py` | Serves the page, `/api/state` (JSON) and Start / Stop / Pause; starts and replaces the engine |
| `engine.py` | live.py's loop in a thread, plus waveform, spectrum, z-scores, events and timing; the Ottawa replay and the fair-test networks |
| `index.html` | The dashboard (plain HTML and JavaScript; charts drawn on canvas) |
| `training.json` | The training and result numbers shown at the bottom of the page |
