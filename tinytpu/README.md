# Tiny-TPU: MAC Attack's Tiny Tapeout chip (SKY130)

The 8x8 FPGA design does not fit Tiny Tapeout (16 tiles at most), so the professor's plan (12 Nov 2026, "RSCL
Tiny-TPU" starter kit) is a small chip that a host microcontroller drives: the **RP2350** on the Tiny Tapeout demo
board (bought with the chip, not built) keeps the model and loops through it, and the chip does the multiply-adds.
(The TT04-TT08 demo boards had an RP2040; boards for TT09 and later, including SKY26e, have the RP2350.)

The team's design is **Version 1** (`chip/`): the professor's single INT4 processing element, 16-bit sum, 1 tile at
50 MHz. The host does the scale, bias and ReLU between layers.

On 1 Dec 2026 the 8x8 FPGA design, `modelV2/` and our Version 2 of this chip (`chip_v2/`, `fpga_zed_v2/`) were removed
from the repo (git history, commit `f8d6c87d`, for example `git show f8d6c87d^:tinytpu/README.md`), and the old root
`model/` folder moved to `modelV4/base/`.

```
 PC (PyTorch)             RP2350 (host, on the demo board)                       Tiny-TPU chip
 train -> INT4 export ->  holds every weight + scale, runs the layers,       ->  multiply-adds
                          does bias / rescale / ReLU                         <-  sums
```

| Folder | What |
|---|---|
| `model/` | The professor's kit, unchanged: features, PyTorch MLP 8-4-2, INT4 export, golden vectors (`model/README.md`) |
| `chip/` | **Version 1** RTL (`src/tiny_tpu_pe.v`, `src/project.v`), Tiny Tapeout files, cocotb test |
| `fpga_zed/` | Version 1 on the ZedBoard: AXI wrapper around the same `tiny_tpu_pe.v`, Vivado script, ARM test program |
| `check_signoff.py` | Prints a layout run's electrical / timing / physical checks from its `metrics.csv` |
| `rp2350/` | The host side: MicroPython drivers for the demo board's RP2350, model files, cocotb tests that run the same drivers against the RTL (`rp2350/README.md`) |
| `run_all_tests.sh` | Every test that runs without a board |
| `fpga_zcu104/` | Version 1 on the ZCU104, with the AD7988-1 ADC and Hall sensor: Vivado / SDK scripts (`fpga_zcu104/README.md`) |
| `board_link/` | PC <-> board serial link (`board_link/README.md`) |
| `mac_mlp/` | Writes the professor's model to the ZedBoard header (`mac_mlp/README.md`) |

The RTL is the `.v` files; everything else is tests, scripts and docs. Plain Verilog on purpose: Yosys (Tiny
Tapeout) reads only part of SystemVerilog, and Vivado 2019.1 block designs need a Verilog top for a module reference.

## Version 1 (`chip/`)

- `src/tiny_tpu_pe.v`: signed INT4 x INT4, signed 16-bit accumulator, CLEAR / MAC / READ / NOP, sticky overflow flag.
  Platform-independent: `fpga_zed/` uses the same file.
- `src/project.v`: top `tt_um_titaniumthunder_tiny_tpu`, STROBE/ACK handshake (pins in the file header, `docs/info.md`).
- Test (`make -B` in `chip/test`, 2/2 pass): all 12 of the professor's golden inferences (624 commands, every READ
  exact), all 256 INT4 products, overflow at 668 x 49 + 1, CLEAR, NOP, slow host. A planted sign bug is caught.
- Tiny Tapeout: the GitHub build passed in `RTL_3D_view` (13 Nov), but its metrics had 33 max-slew violations
  (a green run is not electrical signoff). With the physical settings now in `src/config.json` (slow/fast-corner
  repair, repair after global routing; no RTL change) the team's local LibreLane 3.0.14 run is clean: 0 slew /
  cap / fanout violations, 50 MHz, 1 tile (16 Nov, `docs/tinytapeout-review`). Rerun the GitHub build to confirm.

### Run a test

```
cd tinytpu/chip/test
pip install -r requirements.txt      # cocotb; also needs Icarus Verilog
make -B                              # must end with TESTS=2 PASS=2 FAIL=0
```

### Build the layout and 3D view (free, no submission)

Repo from https://github.com/TinyTapeout/ttsky-verilog-template (Public), Settings -> Pages -> Source: GitHub
Actions, upload the **contents** of `chip/` (info.yaml, src/, test/, docs/) to the repo root. The gds
run gives the layout, a gate-level rerun of the test, and the 3D viewer at `https://<owner>.github.io/<repo>/`.
`src/` includes `config.json`, `pnr.sdc` and `signoff.sdc` (the physical settings); copy them too.

A green gds run does **not** show the electrical checks. Download the run's `GDS_logs` artifact and run
`python check_signoff.py runs/wokwi/final/metrics.csv`: it must end with `CLEAN` (0 slew / cap / fanout
violations, setup and hold met, DRC / LVS / antenna clean). For a local run, point it at the project folder.

## Talking to the chip (`rp2350/`)

The RP2350 is wired to all 24 project pins plus clock and reset. It first selects our design in the chip's
multiplexer, then drives `ui_in` and `uio_in`, reads `uo_out`, and makes the clock itself:

- The STROBE/ACK handshake from `chip/src/project.v` (`rp2350/tinytpu_v1.py`); the chip drives `uio[5:4]`
  (ACK, OVF), so the RP2350 drives only `uio[3:0]`. Pin table: `rp2350/README.md`.
- The driver runs unchanged in cocotb against the RTL (`python rp2350/sim/run.py`): all 12 golden inputs exact (sums,
  logits, class).
- It also runs modelV3 (`rp2350/main_v3.py`, `infer_v3`): 1,096 commands per inference. Checked against the RTL in
  cocotb (`rp2350/sim/test_v3_driver.py`, 29 Nov): all 64 rows exact (INT4 inputs, 3,328 PE sums, status, outputs). Not yet
  run on hardware.

## Shuttle

TTSKY26e (and TTSKY26d, same shuttle CI-2612) closes **30 Nov 2026**; chips are expected about 25 May 2027 and
should ship about 25 June 2027 (https://www.tinytapeout.com/runs, checked 17 Nov 2026). Tiles are bought at
app.tinytapeout.com/prepurchase. The chip will most likely arrive after the capstone ends, so the demo is the
ZedBoard plus simulation.

## Train the model (`model/`)

See `model/README.md`. `chip/test/golden_vectors.json` and `int4_package.json` come from the professor's synthetic
demo run; after a real training run copy the new pair into `chip/test/`, rerun the tests, and
regenerate `fpga_zed/sw/model_data.h` (`python fpga_zed/sw/make_model_header.py`). The demo's 12 golden vectors are
all **healthy** inputs, so the next export should pick test windows from both classes.

## Open items

- Rerun the official Tiny Tapeout GitHub build with the new `chip/src/config.json` and check it with
  `check_signoff.py` (the 13 Nov GitHub build had 33 slew violations; the local run with these settings is clean).
- The short model test ran on the ZedBoard (16 Nov, 2/2). Still to run: the full test program
  `fpga_zed/sw/tinytpu_test.c` (5/5).
- Decide on submitting to TTSKY26e (1 tile) before 30 Nov 2026.
- Train on real data with the professor's kit (`model/`); the demo's golden vectors are all healthy inputs.
