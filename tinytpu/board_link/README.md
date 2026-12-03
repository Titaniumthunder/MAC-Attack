# board_link: the same model on the PC, the ZedBoard's ARM and the ZCU104's ARM, over a serial line

Two jobs over one serial port. **The model:** the PC sends a measurement's 13 inputs, the board runs the INT4 model
(modelV3's, `../fpga_zed/sw/modelv3_int4.h`: the same numbers as `quant4.json` in
`modelV4/v3/export/20261118-230616_A_int4_int4/seed0`, checked) and answers with the result and its timing. **The
sensor** (sensor builds only): a Mac or PC has no SPI, so the board captures the ADC and sends the raw window to the PC.

**Status (2 Dec 2026): built and tested on a laptop only. Nothing has run on a board.**

| File | What |
|---|---|
| `board_link.c` | The board program. One source for the ZedBoard, the ZCU104 and the PC build. The model flow is `../fpga_zed/sw/modelv3_int4_flow.h`; the capture is `../fpga_zed/sw/sensor_io.h` |
| `pc/board_link.py` | PC side (pyserial): `BoardLink(port).run(inputs)` / `.window()`, `open_link()`, the `compare()` hook, `--golden`, `--window` |
| `pc/timing.py` | Times feature extraction and the model on the PC |
| `bench_window.h`, `pc/make_bench_window.py` | The speed bench's fixed window (generated, 940 KB) with Python's values for it |
| `../fpga_zed/sw/mg_features.h` | The features in C (pipeline.to_42k + window_features + the 13 inputs), used by the bench |
| `run_tests.sh`, `test/` | Every test that runs without a board |

## Protocol (8N1, lines end in `\n` or `\r\n`)

| Direction | Line |
|---|---|
| board, at boot | `READY board_link v1 pe=<0\|1>` (pe=1: the Tiny-TPU ID register reads correctly) |
| PC / board | `PING` / `PONG` |
| PC | `R <seq> <13 inputs>` (`pipeline.network_inputs()` of one measurement) |
| board | `S <seq> <status> <health%> <out0> <out1> <out2> <out3> <us_arm> <us_pe>` (`us_pe` = -1 without a PE) |
| PC | `W <seq>` (sensor builds) |
| board | `W <seq> <samples> <fs> <rpm>`, then 153,600 samples as raw uint16 little-endian, then 4 bytes: CRC-32 (zlib's) of the header text and the samples. About 1.6 s of capture first. `rpm` 0 = fewer than two Hall pulses |
| PC | `B <seq> <n>` (n = 1 to 1000) |
| board | `B <seq> <n> <us_features> <us_arm> <us_pe> <us_total> <features rel diff> <inputs ok> <outputs ok>` |
| board | `E <seq or -> <reason>` for anything malformed, a build without the capture block, or a failed capture; it keeps running |

`status` is the network's class (healthy / developing / faulty, the largest of out0..2) and `health%` is
`100 * sigmoid(out3)`, as `modelv3_int4_test` prints them. It is **not** live.py's Normal/Anomaly/Warning/Failing level,
which the PC makes from several measurements. With a PE the board runs the model twice (ARM alone, then with the PE)
and answers `E` instead of a result if the PE's sums differ from the ARM's or it flags an overflow. Lines that do not
start with `S`, `E`, `PONG` or `READY` are ignored by the PC.

### Baud rate

| Program | Baud | A window (307,204 bytes) takes |
|---|---|---|
| ZedBoard PE-only build (the committed project) | 115200, unchanged; it has no capture block | |
| ZCU104 (`BOARD_LINK_BAUD` in `../fpga_zcu104/zcu104_map.tcl`) | 921600 (FT4232HL bridge) | 3.3 s |
| ZedBoard sensor build (`BAUD` in `../fpga_zed/sdk_build.tcl`) | 230400 | 13.3 s |

The times are arithmetic (10 bits per byte); **the real ones must be measured on the boards** with `--window`. The
ZedBoard's bridge (Cypress CY7C64225) is reported on the element14 forum to stop at 230400, not confirmed from a
datasheet. Capture (1.6 s) plus transfer fits in the 18 s between measurements at 230400, not at 115200 (26.7 s).
The PC tries 115200, 921600 and 230400 and uses the one that answers (`--baud`, `$BOARD_BAUD` fix it). A terminal
(PuTTY) on a sensor build's `board_link` must be set to its baud.

## Live demo: sensor -> board -> live.py on the PC

1. Build and start `board_link` in a **sensor build** (below). Copy `modelV4/sensor_board_example.json` to
   `modelV4/sensor.json`.
2. At the repo root (Python with modelV4's packages **and pyserial**):
```
set BOARD_PORT=COM5
python -u modelV4/live.py --model modelV4/v3/export/20261118-230616_A_int4_int4/seed0 --sensor modelV4/sensor.json
```
`BOARD_PORT` gives both the sensor (`board.port` is null) and the board check: each measurement is captured on the board,
turned into the 13 inputs on the PC, run on the PC **and** on the board, and compared (`board: same result`). One link
owns the port. Commissioning needs 100 healthy measurements (about 30 minutes).

## Speed bench (the slide): features and model on the PC, the ZedBoard and the ZCU104

Every platform processes the same window (chainsim's `healthy_0`: 153,600 codes at 96 kHz, built into the program) and
reports medians. **Features** = codes to g, `to_42k`, `window_features`. **Model** = the INT4 inference alone (13 inputs
to 4 outputs, quantization included). **Total** = features, baseline z-scores, the 13 inputs and the model on the ARM
without the PE. Boards are timed with `XTime`, as `modelv3_int4_test` does. The last column compares with Python's
values stored beside the window.

```
python board_link.py --port COM5 --bench 20 --name "ZedBoard (Cortex-A9)"      # any board_link build, PE-only too
python board_link.py --port COM6 --bench 20 --name "ZCU104 (Cortex-A53)"
python pc/timing.py                                                            # the Python row (modelV4's packages)
```

This Mac (Apple M5 Pro, macOS 27.2.1, 2 Dec; the C row is the PC build at -O2, 500 runs; Python 200 runs):

| Platform | Features (codes -> 7) | Model, ARM alone | Model with the PE | Total: features + inputs + model (no PE) | Against Python's values |
|---|---|---|---|---|---|
| PC, C (Apple M5 Pro Mac) | 1.63 ms | 0.17 us | - | 1.63 ms | features within 3.7e-15; INT4 inputs same; outputs same |
| PC, Python and NumPy (Apple M5 Pro Mac) | 3.06 ms | 16.04 us | - | 3.31 ms | (the reference) |
| ZedBoard (Cortex-A9) | 163.29 ms | 19.58 us | 224.61 us | 163.31 ms | features within 3.7e-15; INT4 inputs same; outputs same |
| ZCU104 (Cortex-A53) | 78.94 ms | 12.11 us | 89.92 us | 78.96 ms | features within 3.7e-15; INT4 inputs same; outputs same |

The ZCU104 row was measured on the board on 2 Dec (`sdk_build.tcl` Release build, -O2, 20 runs, the board's own counter;
`--golden` on the same board: 64/64), with only the ZCU104 connected. The ZedBoard row likewise (committed PE-only
bitstream, `sdk_build.tcl` -O2, `--golden` 64/64), from the later run with both boards on one Windows PC, benched at the
same time; in that run the ZCU104 gave 78.93 ms / 12.11 us / 90.59 us / 78.95 ms, the same as its row. The boards' own
test programs agree with the bench: `modelv3_int4_test` prints 224 us with the PE on the ZedBoard and 90 us on the
ZCU104 (`../fpga_zed/board_run_2026-12-02.txt`, `../fpga_zcu104/board_run_2026-12-02.txt`).

For the slide: the model is a negligible part of the time and the features are the work. The model with the PE is
expected to be slower than the ARM alone (every multiply-add is a bus write): the PE shows the arithmetic in hardware,
not a speedup. The Python model time is NumPy's per-call overhead, not arithmetic.

## Floating-point rounding (fused multiply-add)

Every board program is built with `-ffp-contract=off` (both `sdk_build.tcl` scripts). Measured on this Mac (Apple M5 Pro,
Apple clang 21, arm64, which fuses by default), 2 Dec, `fast` (162 fused instructions in the feature build) against `off`:

| | `-ffp-contract=off` | `-ffp-contract=fast` |
|---|---|---|
| model flow (`modelv3_int4_test`, 64 rows) | 64/64 rows bit-equal to Python | 55/64: 9 rows' double outputs differ in the last bits; INT4 inputs, all 3,328 PE sums and the classes identical |
| C features, 149 windows, against Python | within 6.5e-13 relative; outputs bit-equal | within 6.5e-13 relative; outputs within 8.9e-16 |
| `fast` against `off`, features | | not bit-equal; largest difference 2.7e-15 relative; **INT4 inputs identical** |

So a fused multiply-add changes last bits, never an INT4 input, a PE sum or a decision in these tests; it only breaks the
exact output comparison. **The ZedBoard's Cortex-A9 cannot fuse:** its builds use `-mcpu=cortex-a9 -mfpu=vfpv3` (the
committed SDK projects), and VFPv3 has no fused multiply-add instruction (VFMA came with VFPv4). The ZCU104's A53 can.

## Run all tests (macOS / Linux, or WSL on Windows)

```bash
sh tinytpu/board_link/run_tests.sh
```

It needs a C compiler and pyserial; it uses the repo's `.venv` if there is one. It covers: all 64 golden rows through the
PC build, ARM alone and with the PE (a C model of the registers); a virtual serial pair (Python `pty`) with
`board_link.py --golden` on the other end; bad input; the PC against a board that is silent, frozen, dying, slow or
junk; the W command (every sample, rpm, CRC, retry, a cut-off window, a build without the capture block); and, with
modelV4's packages and node, **live.py end to end**: the sensor build's PC version serving chainsim windows as the
ADC, `live.py --sensor` with `BOARD_PORT`, through 100 commissioning measurements to a Failing status, read back with
`Alex/dashboard/parse.js`.

## Thursday: on the real boards (Windows, Vivado / SDK 2019.1)

**PC once:** `git pull`, then in a Command Prompt at the repo root:
```
py -m venv tinytpu\board_link\.venv
tinytpu\board_link\.venv\Scripts\pip install pyserial
```

**ZedBoard, PE-only** (use the committed project: `build_bitstream.tcl` would overwrite it; for `--golden` and `--bench`)
1. Open `tinytpu\fpga_zed\tinytpu_zed_project\tinytpu_zed.xpr`; File > Export > Export Hardware (include bitstream,
   Local to Project); File > Launch SDK.
2. BSP `model_v2_test_bsp` (standalone, `ps7_cortexa9_0`) as in `../fpga_zed/README.md`. File > New > Application
   Project `board_link`, Empty Application; copy into its `src`: `board_link\board_link.c`, `board_link\bench_window.h`,
   `fpga_zed\sw\modelv3_int4_flow.h`, `fpga_zed\sw\modelv3_int4.h`, `fpga_zed\sw\mg_features.h`,
   `modelV4\chainsim\spec\feature_coeffs.h`. Release (-O2); add library `m` and the compiler flag `-ffp-contract=off`.
   Without the GUI: `xsct.bat sdk_build.tcl` after `build_bitstream.tcl` (which overwrites the committed project).
3. Board: J17 (JTAG) and J14 (UART), boot jumpers on JTAG. Run As > Run Configurations: Reset entire system, Program
   FPGA, ps7_init, ps7_post_config.
4. COM port: the one the J14 cable adds (Device Manager > Ports).

**ZedBoard sensor build** (for the live demo; never built yet: `../fpga_zed/README.md`, "Sensor build")
1. `cd tinytpu\fpga_zed`, `vivado.bat -mode batch -source build_sensor_bitstream.tcl`, `xsct.bat sdk_build.tcl sensor`,
   `xsct.bat run_on_board.tcl board_link sensor`.

**ZCU104** (built and run on the board 2 Dec: `../fpga_zcu104/board_run_2026-12-02.txt`)
1. `cd tinytpu\fpga_zcu104`, `vivado.bat -mode batch -source build_bitstream.tcl`, `xsct.bat sdk_build.tcl` (builds
   `board_link` too), `xsct.bat run_on_board.tcl board_link`.
2. COM port: PS UART0 on the J164 cable, the bridge's channel B: normally the lowest-numbered COM port it adds
   (unverified; it is the one that answers).
3. Building in the SDK GUI instead: the compiler flags and symbols are the `-D` list in `sdk_build.tcl`.

**Both:** close PuTTY (Windows gives a port to one program), then
```
tinytpu\board_link\.venv\Scripts\python tinytpu\board_link\pc\board_link.py --port COM5 --golden
```
It must end with `golden: 64/64 rows identical ... PE used on 64 rows` and print the board's median times. On a sensor
build also `... board_link.py --port COM5 --window` (repeat it a few times: every CRC ok, note the transfer time). (`READY` sent before the port was opened is lost; the client then uses `PING`.)

- No answer at all: wrong COM port, or the program is not running.
- `READY` shows in a terminal but `PING` gets no `PONG`: the BSP's stdin is not delivering the UART; add the symbol
  `BOARD_LINK_INBYTE` and rebuild.
- The program hangs before `READY`: the bitstream with the Tiny-TPU is not loaded (reading its address then hangs the bus).

## Changes in modelV4 (James: additions only, 2 Dec)

- `sensor.py`: a third backend, `"board"` (`BoardADC`), its `board` section in `DEFAULTS`, and one new check in
  `SensorSource.read`: a capture whose speed is not above 0 rpm is skipped with a warning (it would give ln(0)).
- `live.py`: the three hook lines (import, `board = board_link.from_env()`, `board_link.compare(...)`). Without
  `BOARD_PORT` nothing changes, and pyserial is only needed when a board is used.
- `sensor_board_example.json`: new.
- pyserial is not in `modelV4/base/requirements.txt`; add it there if you want it installed with the rest.

Use the INT4 export above with the board check; with an INT8 export the board's results differ, as they should.
`status` from the board is not live.py's level, and a board that stops answering is reported while live.py carries on.

## Timing on the PC (2 Dec 2026, `pc/timing.py`, 300 runs each)

CPU: Apple M5 Pro; Python 3.14.7, numpy 2.5.4, torch 2.14.1.

| Stage (on the PC) | Median | 95th percentile |
|---|---|---|
| features: resample to 42 kHz + 7 features, recorded capture (Paderborn B08, 128 kHz) | 3.42 ms | 3.53 ms |
| features: resample to 42 kHz + 7 features, synthetic capture (96 kHz, as sensor_example.json) | 2.90 ms | 3.04 ms |
| model, INT4: live.py's flow (int4.forward_int), one measurement | 15.7 us | 16.1 us |
| model, FP32: the same 13-32-16-4 network in PyTorch, 1 thread, one measurement | 6.8 us | 7.0 us |

Features: `pipeline.to_42k` + `window_features` on one 1.6 s window; the baseline score and history that complete the 13
inputs are not in these rows. The INT4 flow is NumPy overhead more than arithmetic; the FP32 row uses untrained weights
(the time does not depend on them). Times printed by the PC **build** of `board_link.c` mean nothing: the board's do.

## Not tested without hardware

- The SDK builds of `board_link` (ARM compiler, both boards), and the ZCU104 bitstream and BSP at all.
- Reading lines from the PS UART through `stdin` on the standalone BSP (and the `BOARD_LINK_INBYTE` fallback, which is
  only compiled here), `printf` of doubles there, a real COM port on Windows, a real USB-UART at 115200 baud.
- The real PE, capture block and Hall timer (here C models of their registers; the capture RTL has its own simulation),
  `XTime` timings, and that both ARMs give Python's doubles bit for bit.
- The baud change (`XUartPs`, syntax-checked only against stand-in headers), both USB-UART bridges at those rates,
  `outbyte` for the binary data, and every transfer time.
- `board_link.py` on Windows (tests ran on macOS), and live.py with a live sensor.
