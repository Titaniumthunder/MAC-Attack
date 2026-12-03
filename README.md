# MAC Attack

**Machine Guardian:** a small model that tells the health of a machine bearing from its vibration, running on a tiny
chip we designed (**Tiny-TPU**, one INT4 multiply-accumulate unit, SKY130 / Tiny Tapeout) and on FPGA boards.

```
accelerometer -> ADC, Hall RPM  ->  board (ZedBoard / ZCU104): captures a window
                                ->  serial link (tinytpu/board_link)
                                ->  PC: modelV4/live.py (features -> 13 model inputs -> status and health %)
                                ->  the same 13 inputs back to the board: ARM + Tiny-TPU, compared with the PC
```

As of 2 Dec 2026 this chain is not live yet: the sensors have not arrived. The board side (ADC capture, serial link) is
written and runs only against models on a laptop. A board captures the ADC for the PC, which has no SPI: `tinytpu/board_link/README.md`.

## Folder map

```
.
├── modelV4/                 The model on a live accelerometer: live.py, the pipeline, the INT4 flow
│   ├── base/                Earlier model work (was model/): Ottawa and Paderborn code, results, the on-chip MLP RTL (accel/)
│   ├── v3/                  modelV3, the trained model modelV4 runs: data, runs, INT4 export
│   ├── chainsim/            Our sensor chain (ADXL1005 + AD7988-1 ADC) simulated; FEATURE_SPEC.md for the C features
│   └── tests/
├── tinytpu/                 The chip and its boards (see tinytpu/README.md)
│   ├── chip/                Tiny-TPU Version 1: RTL, cocotb test, Tiny Tapeout files
│   ├── model/               The professor's INT4 starter kit
│   ├── mac_mlp/             Exports the starter kit's model to the ZedBoard C header
│   ├── rp2350/              MicroPython host drivers for the Tiny Tapeout demo board
│   ├── fpga_zed/            ZedBoard: AXI wrapper, the committed Vivado project, ARM test programs
│   ├── fpga_zcu104/         ZCU104: Vivado / SDK scripts, with the ADC and Hall sensor (not built yet, not run on the board)
│   ├── board_link/          PC <-> board serial link (not run on a board yet)
│   └── check_signoff.py     Prints a layout run's timing and electrical checks
├── docs/                    log.md (the project log), Model/ (numbered model documents), guides/, tinytapeout-review/
├── Alex/                    Vivado report history, notes
├── James/                   Python golden model of the matrix multiplier, notes
└── Marco/                   OpenLane results, notes
```

Where to start reading: `docs/log.md` (what happened and when), `docs/Model/README.md` (the model, document by
document), `tinytpu/README.md` (the chip).

**Removed on 1 Dec 2026** (commit `f8d6c87d`): the 8x8 accelerator designs (`mac_attack_accel/`,
`mac_attack_accel_MLP/`), `model/`, `modelV2/`, `modelV3/`, `archive/` and Tiny-TPU Version 2. They are in git history,
for example `git show f8d6c87d^:mac_attack_accel/README.md`. Older documents still use those names.

## Setup and running

Python (once per computer, from the repo root; `pandas` and `pytest` are not in the requirements file):

```
python3 -m venv .venv
.venv/bin/pip install -r modelV4/base/requirements.txt pandas pytest
```

On Windows: `py -m venv .venv`, then `.venv\Scripts\pip ...`.

Live model on a sensor (copy `modelV4/sensor_example.json` to `modelV4/sensor.json` and edit it; see
`modelV4/README.md`):

```
python modelV4/live.py --model modelV4/v3/export/20261118-230616_A_int4_int4/seed0 --sensor modelV4/sensor.json
```

Board programs: `tinytpu/fpga_zed/README.md` (ZedBoard), `tinytpu/fpga_zcu104/README.md` (ZCU104),
`tinytpu/board_link/README.md` (serial link). Vivado / SDK walkthrough: `docs/guides/TinyTPU_Vivado_SDK_guide.pdf`.

## Check that it works (no board needed)

Everything at once (see the script's header for what it needs): `sh tinytpu/run_all_tests.sh`. One by one:

| What | Command (from the repo root) | Needs | On a Mac, 2 Dec |
|---|---|---|---|
| Model rules and sensor code | `python -m pytest -q -p no:cacheprovider modelV4/tests` | the setup above | 22 pass, 1 fails (a sensor test, with pandas 3.1) |
| Serial link | `sh tinytpu/board_link/run_tests.sh` | C compiler, pyserial | pass |
| ZCU104 scripts and drivers | `sh tinytpu/fpga_zcu104/test/run_pc_tests.sh` | C compiler, tclsh | pass |
| Tiny-TPU V1 RTL | `cd tinytpu/chip/test && make -B` | cocotb, Icarus Verilog | 2/2 |
| RP2350 drivers against the RTL | `cd tinytpu/rp2350/sim && python run.py` | cocotb, Icarus Verilog | 2/2 |

## Who owns what

| Person | Areas |
|--------|-------|
| Alex   | RTL / architecture, board bring-up (ZedBoard, ZCU104), chip interface spec, board results |
| James  | Verification (Python golden model), ML track (motor-fault data, training, INT8/INT4 quantization), equation proofs |
| Marco  | Physical design (OpenLane / SKY130), fabrication research, power measurement |

## Rules

1. **Pull before you start, push when you finish.**
2. **The ZedBoard Vivado project is tracked with its results** (`tinytpu/fpga_zed/tinytpu_zed_project/`), so a teammate
   can program the board without rebuilding: open `tinytpu_zed.xpr`. `build_bitstream.tcl` recreates the project and
   overwrites it, so run that only on purpose. A new file inside the project stays ignored until `git add -f`
   (`tinytpu/fpga_zed/.gitignore` lists what is tracked). Push only builds that met timing and passed on the board.
3. **Clone to a short path with no spaces or non-ASCII characters** (e.g. `C:\work\mac_attack`).
   Vivado 2019.1 rejects non-ASCII paths, and a space breaks File > Launch SDK.
4. **Large files go to Google Drive, not git.** Raw bearing recordings go in `modelV4/rawdata/` (ignored by git);
   the locked test bearings stay unread until a model is frozen.

## Working together

**One branch per change.** Never edit main directly.
1. In GitHub Desktop: switch to `main`, **Fetch/Pull**, then **Current branch > New branch**,
   named `name/topic` (e.g. `alex/zcu104-build`).
2. Commit as you go, then **Publish branch** and **Create Pull Request**.
3. The other person reviews the diff on GitHub, then merge into `main` and delete the branch.

**Two different ideas?** Make two branches and two pull requests. Compare them, merge the one you
pick, close the other (the closed branch stays on GitHub for reference).

**Architecture changes go in text files** (the `.v` / `.sv` sources and the `.tcl` build scripts), so they can be
reviewed and merged. If you try something in the Vivado GUI, copy the Tcl commands Vivado logged into the script and
rerun it to check.
