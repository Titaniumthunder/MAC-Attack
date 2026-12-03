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

## Run it

**Double-click `Start Machine Guardian.bat`** in this folder. You can drag a shortcut to it onto the desktop.
- A console window starts the dashboard and the browser opens it at http://127.0.0.1:8050. Closing the window stops it.
- Double-clicking again while it runs just reopens the page.
- The launcher finds a Python with modelV4's packages; if there is none, it says how to install them.

On the page, choose one of two sources and press **Start**:

| Choice | What runs |
|---|---|
| **Live sensors** | The accelerometer and speed sensor connected to this computer, using `modelV4/sensor.json` (set up below) |
| **Simulated test (dataset)** | One bearing from the Paderborn run-to-failure data set, replayed as if it were live. Pick the bearing and the speed. Tick "through our simulated sensor chain" to hear it as our ADXL1005 + AD7988-1 would |

**Stop** ends a run; **New run** brings the panel back to start another one, with a fresh baseline. Simulated tests can
also be paused and their speed changed.

Without the launcher, from the repo root:

```
python modelV4/dashboard/server.py --open                         # idle, choose on the page
python modelV4/dashboard/server.py --replay B03 [--chain]         # start a simulated test straight away
python modelV4/dashboard/server.py --sensor modelV4/sensor.json   # start the live sensors straight away
``` Real time is one measurement
every ~18 s, so a whole bearing takes hours; 2/s shows B03's 614 measurements in about 5 minutes. Good demo bearings:
- **B03**: Failing at measurement 548, health down to 10 %;
- **B04**: Failing about 210 minutes before the recording ends;
- **B09**: Failing early (about 646 minutes before the end), then a long faulty stretch.

`--host 0.0.0.0` lets a second computer (for example the projector laptop) open the page at this PC's address.

The first 100 measurements are the commissioning baseline: the page shows "Learning baseline" until then, and status
and health start after it. That is also what happens on a new motor (about 30 minutes at real speed).

## Connecting the real sensor (when it arrives)

`--sensor` reads `sensor.json` (copy `modelV4/sensor_example.json`; every key is explained in `modelV4/sensor.py`).
The model needs the vibration capture **and the shaft speed** for every measurement.

**Vibration.** Two ways to get the ADXL1005 into the PC:
1. **USB audio interface** (quickest for the PC demo). The eval board's analog output goes into a line input; the
   input must reach 96 kHz.
   - Settings: `"backend": "soundcard"`, `"fs": 96000`, `"units": "fullscale"`, `"volts_per_count"` = the input's
     peak volts, `"offset": 0`.
   - Needs `pip install sounddevice`.
   - Line inputs are AC-coupled, which is fine. They typically clip around +/-1 to 2 V, roughly +/-50 to 100 g, far
     above a healthy motor.
2. **The AD7988-1 Pmod** read by a board or microcontroller that writes one file per capture (153,600 codes at 96
   kSPS) into a folder.
   - Settings: `"backend": "folder"`, `"units": "counts"`, `"volts_per_count"` = VREF / 65536, `"fs": 96000`.
   - Measure the Pmod's VREF first, and power the sensor to match (`modelV4/chainsim/README.md`).

**Speed.** `"rpm": {"source": "fixed", "value": ...}` if the motor runs at one set speed. Otherwise the Hall sensor's
rpm comes over a serial line (`"source": "serial"`, `pip install pyserial`): any microcontroller that counts pulses
and prints the rpm. Alex's `tinytpu/fpga_zcu104/sw/hall.c` does the same counting on the board. Training covered 748
to 3,001 rpm.

**Mounting and baseline.** Mount the single axis radially and horizontally, rigidly, on the motor housing next to the
bearing. Leave the motor running healthy for the first 100 measurements. Do not move the sensor afterwards.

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
| `Start Machine Guardian.bat` | Double-click launcher: finds Python, starts the server, opens the browser |
| `server.py` | Serves the page, `/api/state` (JSON) and Start / Stop / Pause; starts and replaces the engine |
| `engine.py` | live.py's loop in a thread, plus waveform, spectrum, z-scores, events and timing |
| `index.html` | The dashboard (plain HTML and JavaScript; charts drawn on canvas) |
| `training.json` | The training and result numbers shown at the bottom of the page |
