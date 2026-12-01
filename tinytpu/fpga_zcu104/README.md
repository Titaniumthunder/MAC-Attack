# Tiny-TPU Version 1 on the ZCU104, with the ADXL345 and Hall sensor interfaces

Status (30 Nov 2026): **written and tested on a PC only.** Nothing here has been run in Vivado, in the SDK, in a simulator
from Xilinx, or on a ZCU104. The checks that need those, and the ones that need the board, are listed at the bottom.

The same Tiny-TPU Version 1 as `../fpga_zed/` (one INT4 PE, `../chip/src/tiny_tpu_pe.v`, and the AXI wrapper
`../fpga_zed/tiny_tpu_axi.v`, both reused, not copied), moved from the ZedBoard's Zynq-7000 to the ZCU104's Zynq UltraScale+
(xczu7ev-ffvc1156-2-e), plus two sensors the ARM reads: an ADXL345 accelerometer over SPI and a Hall sensor on a timer's
capture input. Vivado / SDK **2019.1**, Windows, as the ZedBoard flow.

| File | What |
|---|---|
| `zcu104_map.tcl` | The address map and PL clock: TPU `0xA0000000`, SPI `0xA0010000`, timer `0xA0020000` (64 KB each, set with `create_bd_addr_seg`, the form Vivado 2019.1 writes in the ZedBoard projects' `hw_handoff/system_bd.tcl`), 100 MHz. Read by the Vivado script and by `sdk_build.tcl` |
| `create_tinytpu_zcu104_project.tcl` | Project + block design (below). Prints the address map and the real `pl_clk0` frequency |
| `zcu104_pmod.xdc` | The five pins on the PMOD headers. **Verify on the board** |
| `build_bitstream.tcl` | No-GUI: project, synthesis, a check that the XDC's ports exist, implementation, bitstream, timing check, hardware export |
| `sdk_build.tcl` | No-GUI: BSP and the three programs, with `-DTPU_BASE`, `-DHALL_TIMER_BASE`, `-DHALL_TIMER_HZ` and the SPI device-ID macro in the Makefile |
| `run_on_board.tcl` | ZynqMP JTAG flow for the A53: bitstream, `psu_init`, PS-PL isolation removal, reset config, download, run |
| `sw/adxl345.c/.h` | ADXL345 driver (SPI mode 3), behind a small `xfer` / `delay_us` port |
| `sw/hall.c/.h` | RPM from the AXI Timer's capture register, behind a small `capture` / `now` port |
| `sw/sensor_test.c` | Prints the ADXL345 ID, then once a second: sample rate, RMS per axis in g, RPM |
| `test/run_pc_tests.sh` | Every check that runs on a PC (see "What was tested") |

The two Tiny-TPU programs are the ZedBoard's, **unchanged**: `../fpga_zed/sw/tinytpu_test.c` and `modelv3_int4_test.c`
already had `#ifndef TPU_BASE` (default `0x43C00000`, the ZedBoard), so nothing in `fpga_zed/` or `chip/` was touched.
The ZCU104 build passes `-DTPU_BASE=0xA0000000u`.

## Block design

```
 PS zynq_ultra_ps_e   M_AXI_HPM0_FPD (32-bit; HPM1_FPD and HPM0_LPD off)   pl_clk0 = 100 MHz -> every block
        |  axi_interconnect (1 slave, 3 masters)        pl_resetn0 -> proc_sys_reset -> every block
        |-- M00 -> tpu         tiny_tpu_axi (module reference)    0xA0000000
        |-- M01 -> adxl_spi    AXI Quad SPI, standard, master, 1 slave select, SCK = 100 MHz / 32 = 3.125 MHz   0xA0010000
        |-- M02 -> hall_timer  AXI Timer, 32-bit; hall_in -> capturetrig0                                    0xA0020000
```

SCK is 3.125 MHz: under the ADXL345's 5 MHz limit and over the 2 MHz it needs at 3,200 samples/s (a ratio of 16 would be
6.25 MHz, too fast). The SPI FIFO stays at 16 entries: one sample read is 7 bytes.

## Wiring (by net name; pins from UG1267 Table 3-23, see `zcu104_pmod.xdc` for the source and its limits)

| Signal | Net | FPGA pin | IOSTANDARD | Goes to |
|---|---|---|---|---|
| `spi_ss_io[0]` | PMOD0_0 | G8 | LVCMOS33 | ADXL345 CS |
| `spi_io0_io` (MOSI) | PMOD0_1 | H8 | LVCMOS33 | ADXL345 SDI |
| `spi_io1_io` (MISO) | PMOD0_2 | G7 | LVCMOS33 | ADXL345 SDO |
| `spi_sck_io` | PMOD0_3 | H7 | LVCMOS33 | ADXL345 SCL |
| `hall_in` | PMOD1_0 | J9 | LVCMOS33, internal pull-up | Hall sensor output |

The ADXL345 module's 3.3 V and GND come from the PMOD header's power pins. Which connector pin each net is on (J55, J87) is
**not** confirmed: check the schematic or UG1267 before plugging anything in.

## Steps

1. **Create + build** (about 10 minutes). Command Prompt:
   ```
   cd tinytpu\fpga_zcu104
   C:\Xilinx\Vivado\2019.1\bin\vivado.bat -mode batch -source build_bitstream.tcl
   ```
   Ends with `BUILD OK` (WNS and WHS >= 0) or `BUILD FAILED` and the reason. It prints the address map: each line must equal
   `zcu104_map.tcl`. In the Vivado GUI instead: Tools > Run Tcl Script > `create_tinytpu_zcu104_project.tcl`, Generate
   Bitstream, File > Export > Export Hardware (include bitstream), and unpack the `.hdf` into `...sdk\hw`.
   If Vivado stops the block-design step with "has no CONFIG.<name>", the IP property names were written without a Vivado
   at hand: the message lists the names it has; fix the name in the script.
2. **Build the programs.**
   ```
   C:\Xilinx\SDK\2019.1\bin\xsct.bat sdk_build.tcl
   ```
   Builds `tinytpu_test`, `modelv3_int4_test`, `sensor_test` into `tinytpu_zcu104_project\sw_build\<app>\<app>.elf`.
   It finds the SPI device-ID macro in the BSP's `xparameters.h` (expected `XPAR_ADXL_SPI_DEVICE_ID`) and stops with the
   candidates if it is not exactly one. Builds with `-ffp-contract=off`: see "Found while testing".
3. **Board.** Boot mode to JTAG: SW6 [4:1] all ON (mode pins 0000; UG1267 Table 2-4, read from a text copy whose table was
   scrambled, so check it against the printed table or the board's silkscreen). Micro-USB from the PC to J164 (the single
   USB-JTAG/UART connector, FT4232HL U151: channel A is JTAG, B is PS UART0 on MIO18/19, C is PS UART1, D is a PL UART).
   Power on. A serial terminal on the PS UART0 port, 115200 8N1: the lowest-numbered COM port the bridge adds, or the one
   that prints. The sensors wired as above.
4. **Run.**
   ```
   C:\Xilinx\SDK\2019.1\bin\xsct.bat run_on_board.tcl tinytpu_test
   ```
   then `modelv3_int4_test`, then `sensor_test`. Expected last lines: `ALL TINY-TPU TESTS PASSED (5/5)`,
   `ALL MODELV3 INT4 TESTS PASSED (4/4)`, and for `sensor_test` `PASS ADXL345 DEVID 0xE5` and a line per second.
   `run_on_board.tcl` has the steps of the ZedBoard script (`rst -system`, `loadhw`, `force-mem-access` around the download)
   in the ZynqMP's order: the PL is programmed **before** `psu_init`, then isolation removal, then the PL reset routing,
   as Xilinx's own SDK launch scripts do (remembered, not checked) and not in the order "psu_init, isolation removal,
   program the PL": the reset then ends released into a configured PL, and programming the PL after the isolation is
   removed would reset the PS-PL interface during the load. It checks that `psu_init.tcl` has each procedure before
   calling it.

Simulation without the board: `../fpga_zed/sim/xsim_cosim/run_xsim_cosim.bat <program>` (Vivado's xsim, DPI-C). The RTL is
the same file as the ZedBoard's, so it is unchanged; it uses `TPU_BASE_SIM` (its own address), not the ZCU104's.

## What was tested (on a Mac, no Xilinx tools): `sh test/run_pc_tests.sh`

- ADXL345 driver against a fake sensor that answers SPI byte transfers and enforces the 5 us FIFO gap: the init writes in
  order, a wrong DEVID (nothing is written to it), bus errors, FIFO drain in order with no gaps, int16 assembly and the
  3.9 mg/LSB scale, lost-sample detection after a stalled host, timeout when the sensor does not deliver.
- Hall driver against fake timer captures, with 1 and 2 pulses per revolution: period to RPM, counter wrap, a repeated
  capture, the timeout (0 RPM), recovery.
- Six broken copies of the drivers (no FIFO gap, big-endian samples, any DEVID accepted, FIFO-full not counted, no Hall
  timeout, pulses per revolution ignored): each must fail its test. They do.
- The two shared programs, compiled with the default base and with the ZCU104's, against a C model of the PE: both pass at
  both bases, and a program left at the ZedBoard base finds no PE on ZCU104 addresses ("PE not found"). This is the host
  compiler, not the ARM build, and a model of the PE, not the RTL.
- `sensor_test.c` compiles (syntax and types only) against stub Xilinx headers.
- The four Tcl scripts run under `tclsh` with every Vivado / SDK command faked: syntax, the property check (an unknown name,
  a wrong read-back and a missing pin each stop the script and say why), the address assignment, the order of the board
  steps, the Makefile edits.

## Found while testing

`modelv3_int4_test.c` compares double-precision outputs exactly with Python's. On this Mac, whose compiler (Apple clang,
arm64) fuses multiply-add by default, 55 of the 64 rows match; with `-ffp-contract=off` all 64 do. That is what was
**observed**. For the ZCU104 it is a **prediction**: the Cortex-A53 has fused multiply-add and gcc's default is to use it
(the ZedBoard's Cortex-A9 has none), so the A53 build would round `s * SA * SW + B` differently too. `sdk_build.tcl`
therefore builds with `-ffp-contract=off`; if the board run shows the outputs equal without it, the flag is harmless.

## What still needs a tool or the board

Needs Vivado / SDK 2019.1 (not run):
- the project builds, `validate_bd_design` is clean, synthesis, implementation, bitstream, **WNS >= 0**, the hardware export
  (including that `write_sysdef` / the `tar` unpack of the `.hdf` give `psu_init.tcl`);
- every IP property name (`PSU__USE__M_AXI_GP0 ... PSU__MAXIGP0__DATA_WIDTH`, `C_SPI_MODE`, `C_SCK_RATIO`, `C_NUM_SS_BITS`,
  `C_NUM_TRANSFER_BITS`, `C_SPI_SLAVE_ONLY`, `enable_timer2`), the pin names (`maxihpm0_fpd_aclk`, `ext_spi_clk`,
  `capturetrig0`, the SPI interface's `SPI_0`), the wrapper's port names (`spi_io0_io` ...), the segment handling;
  `PSU__...` names and the PG153 names could not be checked in any document; PG079 (timer) confirms capture mode, TLR
  overwrite with ARHT = 1, TINT set on a capture whatever ENIT is, TINT cleared by writing 1, and the defaults used;
- `sdk_build.tcl` against a real 2019.1 SDK (the toolchain folder `gnu\aarch64\nt\aarch64-none\bin`, the Makefile text it
  edits, `xparameters.h`), and a real compile of `sensor_test.c` against the BSP's `XSpi` / `XTmrCtr` API;
- the xsim co-simulation with `modelv3_int4_test` (same RTL, expected to pass; not run). The cocotb test
  `../fpga_zed/sim/run.py` was not run either: `cocotbext-axi` is not installed here (installing it was not asked for).

Needs the board:
- **Pin check:** the five package pins, and which PMOD connector pin each net is (J55 / J87).
- **JTAG boot:** the SW6 positions, the JTAG target names `run_on_board.tcl` selects, the `mask_write`, `rst -system`
  without PMU firmware, the programming order, that `pl_resetn0` ends released.
- **SPI behaviour:** that chip select stays low for all 7 bytes of a sample read and rises between samples (scope or logic
  analyser), SCK = 3.125 MHz, mode 3, the 5 us FIFO gap and the stream/watermark configuration against the datasheet (the
  Analog Devices PDF could not be fetched: its register values and timing are marked `[datasheet?]` in `adxl345.h`),
  3,200 samples/s and no lost samples in `sensor_test`.
- **Sensor wiring:** the ADXL345 breakout's logic levels and power pins.
- **Hall pull-up:** depends on the exact Hall part (open-collector or push-pull, supply, level). The FPGA pin has an internal
  pull-up. UG1267's sentence about what lies between the FPGA and the PMOD connectors was cut off in the copy read (the
  readable text only says the 3.3 V PMOD nets are wired to bank 87, which suggests no level shifter, but that is not
  stated): if one is there, the internal pull-up does not reach the sensor and an external one is needed. Also `HALL_PULSES_PER_REV` (default 1) and the
  capture edge (capture is on the active-high edge; the period is the same on either edge).

Not here by request: the feature computation and the replay/demo loop (they wait for James's modelV4 feature spec).
