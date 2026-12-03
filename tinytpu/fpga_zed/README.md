# Tiny-TPU on the ZedBoard

The FPGA prototype of the Tiny-TPU chip. The ARM plays the host (the RP2350's job on the Tiny Tapeout board)
over AXI4-Lite. The processing element is **the same file as the chip**, `../chip/src/tiny_tpu_pe.v`; only
`tiny_tpu_axi.v` is FPGA-specific.

Removed from the repo on 1 Dec 2026 (git history, commit `f8d6c87d`): Version 2 (`fpga_zed_v2`), the MAC Attack
accelerator and its `MAC_model_*` apps, and the `modelV2/` and `modelV3/` code. modelV3's export is in `modelV4/v3/`.

| File | What |
|---|---|
| `tiny_tpu_axi.v` | AXI4-Lite wrapper: one write to CMD = one command, executed before the write response |
| `create_tinytpu_zed_project.tcl` | Vivado 2019.1 project + block design (Zynq -> interconnect -> tiny_tpu_axi, 100 MHz) |
| `sw/tinytpu_test.c` | ARM test program (SDK, standalone) |
| `sw/model_data.h` | The INT4 model and test vectors for the program (generated) |
| `sw/make_model_header.py` | Writes `model_data.h` from `../chip/test/int4_package.json` + `golden_vectors.json` |
| `sim/test_axi.py`, `sim/run.py` | cocotb simulation of the wrapper over AXI (`python run.py`; needs cocotb, cocotbext-axi, Icarus) |
| `sw/tinytpu_model_test.c` | ARM test program (16 Nov): the professor's model on 64 rows, in host mode |
| `sw/modelv2_int4_test.c` | ARM test program (18 Nov): modelV2 13-32-16-4 in INT4 (bearing status + health), 1,096 PE commands per inference. Every INT4 input, PE sum and output must equal Python (modelV2's `int4.py`) |
| `sw/modelv2_int4.h` | Its model and 64 test rows, written by modelV2's `hardware_int4.py --to-zed`. This is the demo export (see `../../modelV4/v3/README_modelV2.md`) |
| `sw/modelv3_int4_test.c`, `sw/modelv3_int4_flow.h`, `sw/modelv3_int4.h` | The same program for modelV3's INT4 model (export in `../../modelV4/v3/export/`), ends with `ALL MODELV3 INT4 TESTS PASSED (4/4)`; passed in the simulation on 18 Nov |
| `sw/tinytpu_model.h` | Its model and rows, written by `../mac_mlp/export_mac_mlp.py` |
| `sim/xsim_cosim/` | Runs either ARM program against the RTL in **Vivado's simulator** (DPI-C; only Vivado needed): `run_xsim_cosim.bat <program>` |
| `build_bitstream.tcl`, `sdk_build.tcl`, `run_on_board.tcl` | No-GUI build and board run (16 Nov) |
| `ad7988_capture.v`, `sensor_bd.tcl`, `sw/sensor_io.h`, `sw/hall.c`, `sw/sensor_test.c` | The sensors, shared with the ZCU104: capture block, block-design steps, ARM driver, Hall driver, board check (2 Dec) |
| `create_tinytpu_zed_sensor_project.tcl`, `build_sensor_bitstream.tcl`, `zed_sensor_pmod.xdc` | The ZedBoard sensor build, a separate project: "Sensor build" below |
| `sim_capture/` | cocotb simulation of the capture block against a model of the AD7988-1 (`python run.py`; needs cocotb, Icarus) |

## Open the committed project and run it (no rebuild)

Since 16 Nov 2026 the Vivado project `tinytpu_zed_project/` is in git with its results, like the MAC Attack project
(`.gitignore` lists exactly what is tracked): the project, the block design, the bitstream and reports, and the SDK
applications `model_v2_test` (despite its name, the Tiny-TPU model test: modelV2 cannot run on Version 1) and `tinytpu_test` (sources and project files). Not in git: the exported `.hdf`, the hardware platform and the
BSP. Every application expects a BSP named **`model_v2_test_bsp`**.

1. Open `tinytpu_zed_project\tinytpu_zed.xpr` in Vivado 2019.1. If it says the runs are out of date, do not rebuild.
2. **File > Export > Export Hardware**, tick *Include bitstream*, `<Local to Project>`. Then **File > Launch SDK**
   (both locations `<Local to Project>`).
3. In the SDK: **File > New > Board Support Package**, name `model_v2_test_bsp`, standalone, `ps7_cortexa9_0`.
4. **File > Import > General > Existing Projects into Workspace**, root directory the `.sdk` folder, select the
   applications, leave "Copy projects into workspace" unticked. Build each one (Release).
5. Board on (J17 JTAG, J14 UART at 115200 8N1, jumpers on JTAG): right-click an application > Run As > Run
   Configurations > Target Setup: tick Reset entire system, Program FPGA, Run ps7_init and Run ps7_post_config,
   then Run. Expected last lines: `model_v2_test` ALL TINY-TPU MODEL TESTS PASSED (2/2), `tinytpu_test` ALL TINY-TPU TESTS PASSED (5/5).

Full walkthrough: `docs/guides/TinyTPU_Vivado_SDK_guide.pdf`. Board results of 16 Nov:
`docs/Model/16_TinyTPU_V1_V2_ZedBoard_run.pdf`.

## Registers (base 0x43C00000 unless Vivado assigns another)

| Offset | Name | |
|---|---|---|
| 0x00 | CMD | write: `[3:0]` a, `[7:4]` w (signed INT4), `[9:8]` command: 0 NOP, 1 CLEAR, 2 MAC, 3 READ |
| 0x04 | RESULT | read: 16-bit result of the last READ, sign-extended |
| 0x08 | STATUS | read: `[0]` OVF (sticky overflow, cleared by CLEAR) |
| 0x0C | ID | read: `0x54505534` ("TPU4") |

## Steps

1. Vivado 2019.1: **Tools > Run Tcl Script...** -> `create_tinytpu_zed_project.tcl`. Check the printed tpu
   address (0x43C00000; otherwise change `TPU_BASE` in `sw/tinytpu_test.c`).
2. **Generate Bitstream**, then **File > Export > Export Hardware** (include bitstream), then **Launch SDK**.
3. In the SDK: new Application Project for ps7_cortexa9_0, Hello World template. Replace `helloworld.c` with
   `sw/tinytpu_test.c` and add `sw/model_data.h`. Use the **Release** build (-O2). If the linker can't
   find `rint`, add the math library (`m`) under C/C++ Build Settings > Linker > Libraries.
4. Program the FPGA, run, and watch the USB-UART (J14) at 115200 8N1. It must end with
   `ALL TINY-TPU TESTS PASSED (5/5)`.

What the program checks: the ID; the 12 golden inferences command by command (72 READs); the real host flow
(the ARM computes its own INT4 operands, logits and class, which must equal the Python reference); all 256 INT4
products; the overflow flag; then it times one inference with the PE against the ARM alone.

**Expect the ARM alone to be faster.** Every multiply-add is one bus write, and an 8x8-bit multiply is one
instruction on the ARM. This PE proves the arithmetic in hardware; it is not a speedup on its own.

## Without the GUI, and the model test (16 Nov 2026)

From a Command Prompt in this folder (board: J17 JTAG, J14 UART, terminal at 115200 8N1, boot jumpers on JTAG):
```
C:\Xilinx\Vivado\2019.1\bin\vivado.bat -mode batch -source build_bitstream.tcl    (ends with BUILD OK)
C:\Xilinx\SDK\2019.1\bin\xsct.bat sdk_build.tcl                                     (ends with SDK BUILD OK)
C:\Xilinx\SDK\2019.1\bin\xsct.bat run_on_board.tcl tinytpu_model_test               (ALL TINY-TPU MODEL TESTS PASSED (2/2))
C:\Xilinx\SDK\2019.1\bin\xsct.bat run_on_board.tcl tinytpu_test                     (ALL TINY-TPU TESTS PASSED (5/5))
```
`tinytpu_model_test` runs the professor's model on 64 rows (12 golden + 52 random INT4 rows): ARM alone, then host
mode, every multiply-add on the PE (52 commands per row), the float step on the ARM. Version 1 has no on-chip
step, so there is no on-chip mode.

The INT8 modelV2 cannot run here, because the PE takes INT4. Its INT4 version can: `modelv2_int4_test`
(`run_xsim_cosim.bat modelv2_int4_test`, or `xsct run_on_board.tcl modelv2_int4_test`). It ends with
`ALL MODELV2 INT4 TESTS PASSED (4/4)`. It passed in the simulation on 18 Nov and has not run on the board yet.

Vivado co-simulation (`sim\xsim_cosim\run_xsim_cosim.bat <program>`, 16 Nov): `tinytpu_model_test` 2/2 (256/256/128
sums, 256 hidden values, 64/64 classes, golden logits equal to the expected ones); `tinytpu_test` 5/5.

## After training a real model

Copy the new `int4_package.json` and `golden_vectors.json` into `../chip/test/`, run
`python sw/make_model_header.py`, rerun the chip test (`../chip/test`, `make -B`), and rebuild the SDK app.

## Block design by hand (if the script's block-design step fails)

Create Block Design `system` -> add ZYNQ7 Processing System, Run Block Automation (board preset) -> in the Zynq,
enable M_AXI_GP0 and set FCLK_CLK0 to 100 MHz -> drag `tiny_tpu_axi` from Sources into the diagram ->
Run Connection Automation (connects AXI, clock and reset) -> Address Editor: assign -> Validate -> Create HDL
Wrapper (let Vivado manage) -> set it as top.

## Sensor build: AD7988-1 ADC and Hall sensor (2 Dec 2026)

**Not built in Vivado, not run on a board.** Tested on a Mac: the RTL in Icarus against a model of the ADC, the C
driver against a model of the registers, the Tcl scripts with the tool commands faked. The PE-only project above, its
scripts' default behaviour and its programs are unchanged.

```
 ADXL1005 (EVAL-ADXL1005Z, 5 V) -> AD7988-1 (EVAL-AD7988-1-PMDZ) -> Pmod -> ad7988_capture -> block RAM -> ARM
 Hall sensor -> Pmod pin -> AXI Timer capture -> ARM
```

| Address (ZedBoard) | Block |
|---|---|
| `0x43C00000` | tiny_tpu_axi (as in the PE-only build) |
| `0x43C10000` | AXI Timer: Hall pulses on capturetrig0 |
| `0x43D00000` (1 MB) | ad7988_capture: registers, and the window from `+0x80000` (its header lists them) |

**The capture block** reads the ADC in the datasheet's "CS mode, 3-wire" (AD7988-1 Rev. H, Table 4 and Figure 34):
CNV high 9.6 us (a conversion takes up to 9.5 us), then 16 bits at SCK = 25 MHz (minimum period allowed: 12 ns) in the
0.8 us that are left. Each bit is sampled 40 ns after the SCK edge that launches it; the ADC needs up to 11 ns (tDSDO),
so 29 ns remain for the FPGA's own delays and the round trip on the board. In simulation 12 ns of delay each way still
reads every sample and 18 ns corrupts them. The rate is a fractional divider of the PL clock: exactly 96,000 per second
on average; at 100 MHz the periods are 1042, 1042, 1041 clocks, each CNV edge within 7 ns of the ideal one.

**Block RAM:** the 153,600-sample window is 76,800 x 32 bits = 75 RAMB36 by arithmetic, 54 % of the XC7Z020's 140.
`build_sensor_bitstream.tcl` prints Vivado's own figure.

Build and run (Command Prompt, in this folder):
```
C:\Xilinx\Vivado\2019.1\bin\vivado.bat -mode batch -source build_sensor_bitstream.tcl    (ends with BUILD OK)
C:\Xilinx\SDK\2019.1\bin\xsct.bat sdk_build.tcl sensor
C:\Xilinx\SDK\2019.1\bin\xsct.bat run_on_board.tcl sensor_test sensor
```

### Pins (ZedBoard)

Sources: [ZedBoard Hardware User's Guide v2.2](https://files.digilent.com/resources/programmable-logic/zedboard/ZedBoard_HW_UG_v2_2.pdf)
section 2.9.2 (Figure 12, Table 16); [Digilent's Zedboard-Master.xdc](https://raw.githubusercontent.com/Digilent/digilent-xdc/master/Zedboard-Master.xdc)
(same pins); ADC board pinout from ADI's [pmod_pinout.png](https://media.githubusercontent.com/media/analogdevicesinc/system-level/main/docs/solutions/reference-designs/pulsar_adc/images/pmod_pinout.png).

| Net | FPGA pin | IOSTANDARD | Bank | Connector, pin | Goes to |
|---|---|---|---|---|---|
| `adc_cnv` | Y11 | LVCMOS33 | 13, 3.3 V | JA, 1 | ADC board CNV |
| `adc_sdo` | Y10 | LVCMOS33, pull-down | 13, 3.3 V | JA, 3 | ADC board MISO (SDO) |
| `adc_sck` | AA9 | LVCMOS33 | 13, 3.3 V | JA, 4 | ADC board SCLK |
| (ground) | | | | JA, 5 and 11 | ADC board GND |
| (3.3 V) | | | | JA, 6 and 12 | ADC board VCC |
| `hall_in` | W12 | LVCMOS33, pull-up | 13, 3.3 V | JB, 1 | Hall sensor output |

JA pin 2 is not connected on the ADC board. Between the FPGA and the Pmod pins the guide names only ESD arrays
(TE SESD1004Q4UG), no level translator; that they pass 25 MHz is expected, not stated.

### The ADC board (both FPGA boards)

- **It needs its own supplies: +7.5 V and -2.5 V on its screw terminal** (ADI's
  [photo](https://media.githubusercontent.com/media/analogdevicesinc/system-level/main/docs/solutions/reference-designs/pulsar_adc/images/pmod_power_supplies.png)
  and [text](https://raw.githubusercontent.com/analogdevicesinc/system-level/main/docs/solutions/reference-designs/pulsar_adc/pulsar-adc-pmods.rst)),
  with their ground joined to the FPGA board's. The Pmod's 3.3 V alone is not enough. Connect them switched off.
- **Not confirmed (no schematic could be read):** VREF (assumed 5 V), that its logic runs at the Pmod's 3.3 V (an ADI
  change note says VIO is tied to VCC, without naming the revision), and the input circuit between the SMB connector and
  the ADC: if it divides or biases the signal, the ADXL1005 may need a buffer and `volts_per_count` changes.
- **Hall sensor: part unknown.** Its output must never exceed 3.3 V at the FPGA pin: open-collector with a 4.7-10 kOhm
  pull-up to **3.3 V** (never 5 V); a push-pull output from a 5 V supply needs a divider or level shifter.

### Check before plugging in

1. Board off, nothing on the Pmod: with a multimeter, Pmod pins 5 and 11 have continuity to ground. Power on: pins 6
   and 12 read 3.3 V.
2. Run `sensor_test` with the ADC board **not** plugged in. Every window must say `every code is 0`. Join pin 3 to pin 6
   through about 1 kOhm: `every code is 65535`. That proves the SDO pin.
3. While it runs, DC volts on pin 1 (CNV) read about 3.0 V (high 92 % of the time) and on pin 4 (SCK) about 0.1 V.
   With a scope: CNV 96 kHz, 9.6 us high; SCK in bursts of 16 at 25 MHz.
4. Hall output, **before** it touches the FPGA: power the sensor, turn the magnet past it, and measure its output with
   the pull-up fitted: it must stay between 0 and 3.3 V.
5. ADC board: supplies off, wire +7.5 V / GND / -2.5 V, check polarity at the terminal with the meter, plug into the
   Pmod, then switch on. Sensor at rest into VIN+ (VIN- to ground): `sensor_test` should show a mean near **2.500 V**.
   Anything else (1.25 V, for example) means the input circuit is not what is assumed: stop and check it. Measure VREF
   if you can reach it and set `ADC_VREF` / `volts_per_count`.

