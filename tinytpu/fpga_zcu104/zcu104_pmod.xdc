# ZCU104 pin constraints for the ADXL345 (SPI) and the Hall sensor. *** VERIFY ON THE BOARD before connecting anything. ***
#
# Where the facts came from (no Vivado or board files were available when this was written):
#  - PACKAGE_PIN and IOSTANDARD: UG1267 (ZCU104 Evaluation Board User Guide) Table 3-23 "XCZU7EV U1 to PMOD Connections",
#    read on 30 Nov 2026 from the copy at https://www.manualslib.com/manual/1475689/Xilinx-Zcu104.html?page=63 :
#    PMOD0_0 G8, PMOD0_1 H8, PMOD0_2 G7, PMOD0_3 H7 (and PMOD0_4..7 G6 H6 J6 J7), PMOD1_0 J9 (and PMOD1_1..7 K9 K8 L8
#    L10 M10 M8 M9), all LVCMOS33. UG1267 says "the 3.3V PMOD nets are wired to the XCZU7EV device U1 bank 87".
#    The net-to-pin part is what the table lists. Which connector pin (J55 / J87, 1..12) each net lands on was
#    inferred from the text's column order and one entry was misprinted, so check it against the board schematic
#    or with a multimeter before plugging a sensor in.
#  - The sentence in UG1267 about what lies between the FPGA and the PMOD connectors was cut off in the copy that was
#    read; the readable text only says "the 3.3V PMOD nets are wired to the XCZU7EV device U1 bank 87". If there is a
#    level shifter, the FPGA's internal pull-up below does not reach the Hall sensor's pin: then the sensor needs its
#    own external pull-up (to 3.3 V, 4.7-10 kOhm) on the connector.
#  - The port names (spi_io0_io ...) are what Vivado's wrapper gives the external SPI interface named "spi" (inout ports
#    with tri-state buffers). build_bitstream.tcl checks after synthesis that every port below exists and prints the
#    real names if not.
#
# Wiring, by net (the ADXL345 breakout's 3.3 V and GND go to the PMOD header's power pins; check them on the board):
#   PMOD0_0  G8  spi_ss_io[0]   -> ADXL345 CS
#   PMOD0_1  H8  spi_io0_io     -> ADXL345 SDI / SDA  (MOSI, io0 of the AXI Quad SPI)
#   PMOD0_2  G7  spi_io1_io     <- ADXL345 SDO / SDA_ALT (MISO, io1)
#   PMOD0_3  H7  spi_sck_io     -> ADXL345 SCL / SCLK
#   PMOD1_0  J9  hall_in        <- Hall sensor output (one pulse per revolution unless HALL_PULSES_PER_REV says otherwise)

set_property PACKAGE_PIN G8 [get_ports {spi_ss_io[0]}]
set_property PACKAGE_PIN H8 [get_ports spi_io0_io]
set_property PACKAGE_PIN G7 [get_ports spi_io1_io]
set_property PACKAGE_PIN H7 [get_ports spi_sck_io]
set_property PACKAGE_PIN J9 [get_ports hall_in]
set_property IOSTANDARD LVCMOS33 [get_ports {spi_ss_io[0] spi_io0_io spi_io1_io spi_sck_io hall_in}]

# Hall sensors are usually open-collector: the output only pulls low, so the pin needs a pull-up. The FPGA's internal
# pull-up (tens of kOhm) is weak and, behind a level shifter, may not be there at all: see the note above.
set_property PULLUP true [get_ports hall_in]
