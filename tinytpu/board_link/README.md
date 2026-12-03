# board_link: the same model on the PC, the ZedBoard's ARM and the ZCU104's ARM, over a serial line

The sensors are on the PC (`modelV4/live.py`). For each measurement the PC sends the model's 13 inputs to a board; the
board runs the INT4 model (modelV3's, `../fpga_zed/sw/modelv3_int4.h`: the same numbers as `quant4.json` in
`modelV4/v3/export/20261118-230616_A_int4_int4/seed0`, checked) and answers with the result and its timing.

**Status (2 Dec 2026): built and tested on a laptop only. Nothing has run on a board.**

| File | What |
|---|---|
| `board_link.c` | The board program. One source for the ZedBoard, the ZCU104 and the PC build. The model flow is `../fpga_zed/sw/modelv3_int4_flow.h`, shared with `modelv3_int4_test.c` |
| `pc/board_link.py` | PC side (pyserial): `BoardLink(port).run(inputs)`, the `compare()` hook for live.py, `--golden` |
| `pc/timing.py` | Times feature extraction and the model on the PC |
| `run_tests.sh`, `test/` | Every test that runs without a board |

## Protocol (115200 8N1, lines end in `\n` or `\r\n`)

| Direction | Line |
|---|---|
| board, at boot | `READY board_link v1 pe=<0\|1>` (pe=1: the Tiny-TPU ID register reads correctly) |
| PC / board | `PING` / `PONG` |
| PC | `R <seq> <13 inputs>` (`pipeline.network_inputs()` of one measurement) |
| board | `S <seq> <status> <health%> <out0> <out1> <out2> <out3> <us_arm> <us_pe>` (`us_pe` = -1 without a PE) |
| board | `E <seq or -> <reason>` for anything malformed; it keeps running |

`status` is the network's class (healthy / developing / faulty, the largest of out0..2) and `health%` is
`100 * sigmoid(out3)`, as `modelv3_int4_test` prints them. It is **not** live.py's Normal/Anomaly/Warning/Failing level,
which the PC makes from several measurements. With a PE the board runs the model twice (ARM alone, then with the PE)
and answers `E` instead of a result if the PE's sums differ from the ARM's or it flags an overflow. Lines that do not
start with `S`, `E`, `PONG` or `READY` are ignored by the PC.

## Run all tests (macOS / Linux, or WSL on Windows)

```bash
sh tinytpu/board_link/run_tests.sh
```

It needs a C compiler and pyserial (`python3 -m venv tinytpu/board_link/.venv && tinytpu/board_link/.venv/bin/pip install pyserial`).
It covers: all 64 golden rows through the PC build, ARM alone and with the PE (a C model of the registers); a virtual
serial pair (Python `pty`) with `board_link.py --golden` on the other end; 16 kinds of bad input; and the PC against a
board that is silent, frozen, dying mid-stream, slow to answer, or sending junk.

## Thursday: on the real boards (Windows, Vivado / SDK 2019.1)

**PC once:** `git pull`, then in a Command Prompt at the repo root:
```
py -m venv tinytpu\board_link\.venv
tinytpu\board_link\.venv\Scripts\pip install pyserial
```

**ZedBoard** (use the committed project: `build_bitstream.tcl` would overwrite it)
1. Open `tinytpu\fpga_zed\tinytpu_zed_project\tinytpu_zed.xpr`; File > Export > Export Hardware (include bitstream,
   Local to Project); File > Launch SDK.
2. BSP `model_v2_test_bsp` (standalone, `ps7_cortexa9_0`) as in `../fpga_zed/README.md`. File > New > Application
   Project `board_link`, Empty Application; copy into its `src`: `board_link\board_link.c`,
   `fpga_zed\sw\modelv3_int4_flow.h`, `fpga_zed\sw\modelv3_int4.h`. Release; add library `m`.
3. Board: J17 (JTAG) and J14 (UART), boot jumpers on JTAG. Run As > Run Configurations: Reset entire system, Program
   FPGA, ps7_init, ps7_post_config.
4. COM port: the one the J14 cable adds (Device Manager > Ports).

**ZCU104** (never built yet: see `../fpga_zcu104/README.md` first)
1. `cd tinytpu\fpga_zcu104`, `vivado.bat -mode batch -source build_bitstream.tcl`, `xsct.bat sdk_build.tcl` (builds
   `board_link` too), `xsct.bat run_on_board.tcl board_link`.
2. COM port: PS UART0 on the J164 cable, the bridge's channel B: normally the lowest-numbered COM port it adds
   (unverified; it is the one that answers).
3. Building in the SDK GUI instead: add the compiler flag `-ffp-contract=off` and the symbol `TPU_BASE=0xA0000000u`.

**Both:** close PuTTY (Windows gives a port to one program), then
```
tinytpu\board_link\.venv\Scripts\python tinytpu\board_link\pc\board_link.py --port COM5 --golden
```
It must end with `golden: 64/64 rows identical ... PE used on 64 rows` and print the board's median times: those are
the presentation's ARM numbers. (`READY` sent before the port was opened is lost; the client then uses `PING`.)

- No answer at all: wrong COM port, or the program is not running.
- `READY` shows in a terminal but `PING` gets no `PONG`: the BSP's stdin is not delivering the UART; add the symbol
  `BOARD_LINK_INBYTE` and rebuild.
- The program hangs before `READY`: the bitstream with the Tiny-TPU is not loaded (reading its address then hangs the bus).

## Hook into live.py (James: three lines)

Use the INT4 export above (`quant4.json`); with an INT8 export the board's results differ, as they should.

After the `import paderborn as pb` line:
```python
import sys; sys.path.insert(0, str(c.REPO / "tinytpu" / "board_link" / "pc")); import board_link
```
Before the `for k, meas in enumerate(source.read()):` loop (same indentation):
```python
    board = board_link.from_env()
```
Right after the line `out = network(F.network_inputs(...))` (same indentation):
```python
        board_link.compare(board, F.network_inputs(Z, s, d.speed_rpm, F.history(Z), np.full(len(d), hist))[-1], out[-1])
```
Then run live.py with the port in the environment (`set BOARD_PORT=COM5`); without it nothing changes. Each
measurement prints `board: same result (ARM .. us, PE .. us)` or what differs. live.py's Python needs pyserial too.
A board that stops answering is reported and live.py carries on (each measurement then waits about 4 s).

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
- The real PE (here a C model of its registers), `XTime` timings, and that both ARMs give Python's doubles bit for bit
  (the ZCU104 build relies on `-ffp-contract=off`).
- `board_link.py` on Windows (tests ran on macOS), and live.py with a live sensor.
