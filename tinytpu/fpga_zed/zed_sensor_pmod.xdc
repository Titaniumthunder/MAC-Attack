# ZedBoard pins for the sensor build: the AD7988-1 Pmod (EVAL-AD7988-1-PMDZ) on JA, the Hall sensor on JB.
# *** CHECK ON THE BOARD (README.md, "Check before plugging in") before connecting anything. ***
# Sources: Avnet ZedBoard Hardware User's Guide v2.2, section 2.9.2, Figure 12 and Table 16 (Pmod pin -> Zynq pin,
# bank 13 at 3.3 V, pins 5/11 GND, 6/12 3.3 V, data lines only ESD-protected: no level translator), read from
# https://files.digilent.com/resources/programmable-logic/zedboard/ZedBoard_HW_UG_v2_2.pdf on 2 Dec 2026; Digilent's
# Zedboard-Master.xdc gives the same pins. ADC Pmod pinout from ADI's pmod_pinout.png (README.md).
#
#   ADC Pmod pin 1  CNV        JA1  Y11   adc_cnv
#   ADC Pmod pin 3  SDO (MISO) JA3  Y10   adc_sdo
#   ADC Pmod pin 4  SCK        JA4  AA9   adc_sck
#   Hall sensor output         JB1  W12   hall_in

set_property PACKAGE_PIN Y11 [get_ports adc_cnv]
set_property PACKAGE_PIN Y10 [get_ports adc_sdo]
set_property PACKAGE_PIN AA9 [get_ports adc_sck]
set_property PACKAGE_PIN W12 [get_ports hall_in]
set_property IOSTANDARD LVCMOS33 [get_ports {adc_cnv adc_sdo adc_sck hall_in}]
set_property IOB TRUE [get_ports {adc_cnv adc_sck}]

# no ADC plugged in: SDO reads 0 (every code 0, which sensor_test says); a wire from SDO to 3V3 makes every code 65535
set_property PULLDOWN true [get_ports adc_sdo]
# Hall sensors are usually open-collector: the output only pulls low. This internal pull-up is weak: fit 4.7-10 kOhm to 3V3.
set_property PULLUP true [get_ports hall_in]
