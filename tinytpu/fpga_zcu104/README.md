# Tiny-TPU Version 1 on the ZCU104, with the ADC and Hall sensor

Status (2 Dec 2026): **written and tested on a PC only.** Nothing here has been run in Vivado, in the SDK, in a simulator
from Xilinx, or on a ZCU104.

The same Tiny-TPU Version 1 as `../fpga_zed/` (one INT4 PE, `../chip/src/tiny_tpu_pe.v`, and the AXI wrapper
`../fpga_zed/tiny_tpu_axi.v`, both reused, not copied) on the ZCU104's Zynq UltraScale+ (xczu7ev-ffvc1156-2-e), plus the
same two sensor interfaces as the ZedBoard sensor build, also reused from `../fpga_zed/`: the AD7988-1 capture block
(`ad7988_capture.v`) and a Hall sensor on an AXI Timer's capture input. Vivado / SDK **2019.1**, Windows. The ADXL345
and its SPI code were removed on 2 Dec (the sensor is now the analog ADXL1005 behind the AD7988-1).

**Read `../fpga_zed/README.md`, "Sensor build"**, for the capture block, **the ADC board's own +7.5 V / -2.5 V
supplies**, what is not confirmed about it, and the Hall sensor's 3.3 V limit.

| File | What |
|---|---|
| `zcu104_map.tcl` | The address map and PL clock: TPU `0xA0000000`, timer `0xA0020000` (64 KB each), capture block `0xA0100000` (1 MB), 100 MHz. Read by the Vivado script and by `sdk_build.tcl` |
| `create_tinytpu_zcu104_project.tcl` | Project + block design (below). Prints the address map and the real `pl_clk0` frequency |
| `zcu104_pmod.xdc` | The four pins on the PMOD headers |
| `build_bitstream.tcl` | No-GUI: project, synthesis, a check that the XDC's ports exist, implementation, bitstream, timing check, block RAM line, hardware export |
| `sdk_build.tcl` | No-GUI: BSP and the four programs, with the addresses as `-D` flags and `-ffp-contract=off` |
| `run_on_board.tcl` | ZynqMP JTAG flow for the A53: bitstream, `psu_init`, PS-PL isolation removal, reset config, download, run |
| `test/run_pc_tests.sh` | Every check of this folder and of the shared sensor software that runs on a PC |

Programs: `tinytpu_test`, `modelv3_int4_test`, `sensor_test` (all in `../fpga_zed/sw/`, shared with the ZedBoard) and
`board_link` (`../board_link/`).

## Block design

```
 PS zynq_ultra_ps_e   M_AXI_HPM0_FPD (32-bit; HPM1_FPD and HPM0_LPD off)   pl_clk0 = 100 MHz -> every block
        |  axi_interconnect (1 slave, 3 masters)        pl_resetn0 -> proc_sys_reset -> every block
        |-- M00 -> tpu         tiny_tpu_axi (module reference)                    0xA0000000
        |-- M01 -> adc         ad7988_capture (module reference), CLK_HZ = the real pl_clk0   0xA0100000
        |-- M02 -> hall_timer  AXI Timer, 32-bit; hall_in -> capturetrig0          0xA0020000
```

## Pins (ZCU104)

Sources: UG1267 v1.1, Table 3-23 and Figure 3-20, read on 2 Dec 2026 from the copy at
[ManualsLib p. 62](https://www.manualslib.com/manual/1475689/Xilinx-Zcu104.html?page=62) and
[p. 63](https://www.manualslib.com/manual/1475689/Xilinx-Zcu104.html?page=63); ADC board pinout from ADI's
[pmod_pinout.png](https://media.githubusercontent.com/media/analogdevicesinc/system-level/main/docs/solutions/reference-designs/pulsar_adc/images/pmod_pinout.png).

| Net | FPGA pin | IOSTANDARD | Bank | UG net | Connector pin | Goes to |
|---|---|---|---|---|---|---|
| `adc_cnv` | G8 | LVCMOS33 | 87, 3.3 V | PMOD0_0 | J55.1 | ADC Pmod pin 1, CNV |
| `adc_sdo` | G7 | LVCMOS33, pull-down | 87, 3.3 V | PMOD0_2 | J55.5 | ADC Pmod pin 3, MISO |
| `adc_sck` | H7 | LVCMOS33 | 87, 3.3 V | PMOD0_3 | J55.7 | ADC Pmod pin 4, SCLK |
| (ground) | | | | GND | J55.9, J55.10 | ADC Pmod pins 5, 11 |
| (3.3 V) | | | | UTIL_3V3 | J55.11, J55.12 | ADC Pmod pins 6, 12 |
| `hall_in` | J9 | LVCMOS33, pull-up | 87, 3.3 V | PMOD1_0 | J87.1 | Hall sensor output |

- J55 numbers its pins in a zig-zag: ADC Pmod pin k (1 to 6) is J55 pin 2k-1, and pins 7 to 12 are J55 pins 2, 4, ..., 12.
  J55 is the right-angle female header; check the board's pin 1 mark against the ADC board's before plugging in.
- Level translator: UG1267's figure and table show the PMOD nets going to bank 87 and no translator, but do not say
  there is none. **Check the schematic.** The read tolerates 29 ns of extra round-trip delay at 25 MHz SCK
  (simulated: 12 ns each way passes); an auto-direction translator would also have to give clean edges at that rate.
- Table 3-23 as printed lists PMOD1_7 on "J77.8" (J87.8 by Figure 3-20); that pin is not used.

**Check before plugging in:** the five steps in `../fpga_zed/README.md`, with the J55 / J87 pins of this table (ground is
J55.9, 3.3 V is J55.11).

## Steps

1. **Create + build** (about 10 minutes). Command Prompt:
   ```
   cd tinytpu\fpga_zcu104
   C:\Xilinx\Vivado\2019.1\bin\vivado.bat -mode batch -source build_bitstream.tcl
   ```
   Ends with `BUILD OK` (WNS and WHS >= 0) or `BUILD FAILED` and the reason. It prints the address map (each line must
   equal `zcu104_map.tcl`) and the block RAM line (about 75 of the XCZU7EV's 312 RAMB36).
   In the Vivado GUI instead: Tools > Run Tcl Script > `create_tinytpu_zcu104_project.tcl`, Generate Bitstream,
   File > Export > Export Hardware (include bitstream), and unpack the `.hdf` into `...sdk\hw`.
   If Vivado stops the block-design step with "has no CONFIG.<name>", the IP property names were written without a Vivado
   at hand: the message lists the names it has; fix the name in the script.
2. **Build the programs.** `C:\Xilinx\SDK\2019.1\bin\xsct.bat sdk_build.tcl`
3. **Board.** Boot mode to JTAG: SW6 [4:1] all ON (mode pins 0000; UG1267 Table 2-4, read from a text copy whose table was
   scrambled, so check it against the printed table or the board's silkscreen). Micro-USB from the PC to J164 (the single
   USB-JTAG/UART connector, FT4232HL U151: channel A is JTAG, B is PS UART0 on MIO18/19, C is PS UART1, D is a PL UART).
   Power on. A serial terminal on the PS UART0 port, 115200 8N1: the lowest-numbered COM port the bridge adds, or the one
   that prints.
4. **Run.** `C:\Xilinx\SDK\2019.1\bin\xsct.bat run_on_board.tcl tinytpu_test`, then `modelv3_int4_test`, then
   `sensor_test`. Expected last lines: `ALL TINY-TPU TESTS PASSED (5/5)`, `ALL MODELV3 INT4 TESTS PASSED (4/4)`, and for
   `sensor_test` one line per 1.6 s window (codes, volts, rms g, rpm).
   `run_on_board.tcl` has the steps of the ZedBoard script in the ZynqMP's order: the PL is programmed **before**
   `psu_init`, then isolation removal, then the PL reset routing, as Xilinx's own SDK launch scripts do (remembered, not
   checked). It checks that `psu_init.tcl` has each procedure before calling it.

Simulation without the board: `../fpga_zed/sim/xsim_cosim/run_xsim_cosim.bat <program>` (Vivado's xsim, DPI-C) for the
PE; `../fpga_zed/sim_capture/run.py` (cocotb + Icarus) for the capture block.

## What was tested (on a Mac, no Xilinx tools): `sh test/run_pc_tests.sh`

- Hall driver against fake timer captures, with 1 and 2 pulses per revolution; two broken copies must fail.
- The capture driver (`sensor_io.h`) and `sensor_test.c` against a C model of the registers fed with chainsim windows:
  every sample, the speed, no pulses, a capture that never ends, no capture block.
- The shared PE programs, compiled with the default base and with the ZCU104's, against a C model of the PE.
- The Tcl scripts of both boards under `tclsh` with every Vivado / SDK command faked.

## Found while testing

`modelv3_int4_test.c` compares double-precision outputs exactly with Python's. On this Mac, whose compiler (Apple clang,
arm64) fuses multiply-add by default, 55 of the 64 rows match; with `-ffp-contract=off` all 64 do. For the ZCU104 it is a
**prediction**: the Cortex-A53 has fused multiply-add and gcc's default is to use it, so `sdk_build.tcl` builds with
`-ffp-contract=off`.

## What still needs a tool or the board

Needs Vivado / SDK 2019.1 (not run):
- the project builds, `validate_bd_design` is clean, synthesis (the window RAM inferred as block RAM), implementation,
  bitstream, **WNS >= 0**, the hardware export;
- every IP property name (`PSU__...`, `enable_timer2`), the pin names (`maxihpm0_fpd_aclk`, `capturetrig0`), the module
  reference `ad7988_capture` with its `CLK_HZ` and its 1 MB address segment;
- `sdk_build.tcl` against a real 2019.1 SDK and a real compile of the programs.

Needs the board:
- **Pins:** the table above against the board and its schematic (level translator, pin 1 orientation).
- **JTAG boot:** the SW6 positions, the JTAG target names `run_on_board.tcl` selects, the `mask_write`, `rst -system`
  without PMU firmware, the programming order, that `pl_resetn0` ends released.
- **The ADC:** supplies, VREF, the input circuit, samples that look like the signal; SCK and CNV on a scope.
- **Hall:** the part, its levels, `HALL_PULSES_PER_REV` (default 1).
