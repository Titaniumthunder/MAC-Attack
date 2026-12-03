# ZCU104 pins for the AD7988-1 Pmod (EVAL-AD7988-1-PMDZ, on J55) and the Hall sensor (on J87).
# *** CHECK ON THE BOARD (README.md, "Check before plugging in") before connecting anything. ***
# Sources: UG1267 v1.1 Table 3-23 (net, package pin, LVCMOS33, connector pin) and Figure 3-20 (J55 / J87, pins 9-10 GND,
# 11-12 3V3, "bank 87"), read from https://www.manualslib.com/manual/1475689/Xilinx-Zcu104.html?page=62 and ?page=63 on
# 2 Dec 2026; ADC Pmod pinout from ADI's pmod_pinout.png (README.md). J55 numbers its pins in a zig-zag, so Pmod pin k
# of the top row (1-6) is J55 pin 2k-1.
#
#   Pmod pin  ADC board   J55 pin  net      FPGA pin
#      1      CNV          J55.1   PMOD0_0  G8   adc_cnv
#      2      not used     J55.3   PMOD0_1  H8
#      3      SDO (MISO)   J55.5   PMOD0_2  G7   adc_sdo
#      4      SCK          J55.7   PMOD0_3  H7   adc_sck
#      5      GND          J55.9
#      6      3V3          J55.11
#   Hall sensor output     J87.1   PMOD1_0  J9   hall_in

set_property PACKAGE_PIN G8 [get_ports adc_cnv]
set_property PACKAGE_PIN G7 [get_ports adc_sdo]
set_property PACKAGE_PIN H7 [get_ports adc_sck]
set_property PACKAGE_PIN J9 [get_ports hall_in]
set_property IOSTANDARD LVCMOS33 [get_ports {adc_cnv adc_sdo adc_sck hall_in}]
set_property IOB TRUE [get_ports {adc_cnv adc_sck}]

# no ADC plugged in: SDO reads 0 (every code 0, which sensor_test says); a wire from SDO to 3V3 makes every code 65535
set_property PULLDOWN true [get_ports adc_sdo]
# Hall sensors are usually open-collector: the output only pulls low. This internal pull-up is weak: fit 4.7-10 kOhm to 3V3.
set_property PULLUP true [get_ports hall_in]
