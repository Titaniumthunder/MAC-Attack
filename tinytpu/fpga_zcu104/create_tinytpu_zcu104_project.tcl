# Creates the ZCU104 project for Tiny-TPU Version 1 plus the two sensors (Vivado 2019.1).
#
# In Vivado: Tools > Run Tcl Script..., pick this file (tinytpu\fpga_zcu104\create_tinytpu_zcu104_project.tcl).
#
# What it builds:
#   1. A project for the ZCU104 (xczu7ev-ffvc1156-2-e) with the Version 1 wrapper ..\fpga_zed\tiny_tpu_axi.v and the
#      chip's own PE file ..\chip\src\tiny_tpu_pe.v (the same RTL as the ZedBoard build and the Tiny Tapeout chip).
#   2. A block design "system": Zynq UltraScale+ PS (M_AXI_HPM0_FPD, 32-bit, pl_clk0 = 100 MHz) -> AXI interconnect ->
#        M00 tiny_tpu_axi   the Tiny-TPU PE
#        M01 ad7988_capture the AD7988-1 ADC behind the ADXL1005: 96,000 samples/s into block RAM
#        M02 axi_timer      the Hall sensor: hall_in on capturetrig0, so the hardware latches the time of each pulse
#      and the pins in zcu104_pmod.xdc.
# Then: build_bitstream.tcl (or Generate Bitstream), export the hardware, sdk_build.tcl (README.md).
#
# Written for 2019.1 without a Vivado at hand: the IP property names come from the product guides and from memory, so
# set_cfg below stops with a clear message, and the names Vivado does have, if one is wrong.

set here [file dirname [file normalize [info script]]]
set chip [file normalize [file join $here .. chip src]]
set zed  [file normalize [file join $here .. fpga_zed]]
source [file join $here zcu104_map.tcl]
source [file join $zed sensor_bd.tcl]

if {[string match "//*" $here] || [string match {\\\\*} $here]} {
    puts "ERROR: this folder is on a network path: $here"
    puts "Copy the repo to a local drive such as C:\\School\\MAC_Attack and run this again."
    return -code error "project folder is on a network path"
}

create_project tinytpu_zcu104 [file join $here tinytpu_zcu104_project] -part xczu7ev-ffvc1156-2-e -force

set bp [lindex [lsort [get_board_parts -quiet *:zcu104:*]] end]
if {$bp ne ""} {
    set_property board_part $bp [current_project]
    puts "Board: $bp"
} else {
    puts "WARNING: no ZCU104 board files found. Install them (Tools > Vivado Store > Boards, search ZCU104),"
    puts "         then run this script again. The PS needs them for the DDR and MIO settings."
}

# The PE exactly as the chip and the ZedBoard build use it, and the same AXI wrapper as the ZedBoard (reused, not copied)
add_files -norecurse [list [file join $chip tiny_tpu_pe.v]]
add_files -norecurse [list [file join $zed tiny_tpu_axi.v]]
add_files -norecurse [list [file join $zed ad7988_capture.v]]
add_files -fileset constrs_1 -norecurse [file join $here zcu104_pmod.xdc]
set_property top tiny_tpu_axi [get_filesets sources_1]
update_compile_order -fileset sources_1

proc build_block_design {PL_CLK_MHZ TPU_BASE ADC_BASE TMR_BASE AXI_RANGE ADC_RANGE} {
    create_bd_design system

    set ps [create_bd_cell -type ip -vlnv [ipv zynq_ultra_ps_e] ps]
    apply_bd_automation -rule xilinx.com:bd_rule:zynq_ultra_ps_e -config {apply_board_preset "1"} $ps
    # Only HPM0_FPD is used. 32-bit data, so the PS side needs no width converter. A preset may switch the others on.
    set_cfg $ps 0 PSU__USE__M_AXI_GP0 1 PSU__USE__M_AXI_GP1 0 PSU__USE__M_AXI_GP2 0 PSU__MAXIGP0__DATA_WIDTH 32 \
                  PSU__CRL_APB__PL0_REF_CTRL__FREQMHZ $PL_CLK_MHZ

    set tpu [create_bd_cell -type module -reference tiny_tpu_axi tpu]
    set ic  [create_bd_cell -type ip -vlnv [ipv axi_interconnect] axi_ic]
    set_cfg $ic 0 NUM_MI 3
    set rst [create_bd_cell -type ip -vlnv [ipv proc_sys_reset] rst_pl]

    connect_bd_intf_net [pin_if ps/M_AXI_HPM0_FPD] [get_bd_intf_pins axi_ic/S00_AXI]
    connect_bd_intf_net [get_bd_intf_pins axi_ic/M00_AXI] [slave_if tpu]
    set clk [pin ps/pl_clk0]
    foreach p {ps/maxihpm0_fpd_aclk axi_ic/ACLK axi_ic/S00_ACLK axi_ic/M00_ACLK tpu/s_axi_aclk rst_pl/slowest_sync_clk} {
        connect_bd_net $clk [pin $p]
    }
    connect_bd_net [pin ps/pl_resetn0] [pin rst_pl/ext_reset_in]
    connect_bd_net [pin rst_pl/interconnect_aresetn] [pin axi_ic/ARESETN]
    foreach p {axi_ic/S00_ARESETN axi_ic/M00_ARESETN tpu/s_axi_aresetn} {
        connect_bd_net [pin rst_pl/peripheral_aresetn] [pin $p]
    }
    add_sensor_blocks ps/pl_clk0 rst_pl/peripheral_aresetn axi_ic 1

    assign_fixed ps/Data tpu $TPU_BASE $AXI_RANGE adc $ADC_BASE $ADC_RANGE hall_timer $TMR_BASE $AXI_RANGE
    validate_bd_design
    save_bd_design

    make_wrapper -files [get_files system.bd] -top -import
    set_property top system_wrapper [get_filesets sources_1]
    update_compile_order -fileset sources_1
}

if {[catch {build_block_design $PL_CLK_MHZ $TPU_BASE $ADC_BASE $TMR_BASE $AXI_RANGE $ADC_RANGE} err]} {
    puts ""
    puts "NOTE: the block design step stopped: $err"
    puts "The project is ready. Build the block design in the GUI (README.md, 'Block design by hand')."
} else {
    set ::BD_OK 1      ;# build_bitstream.tcl goes on only with this: system.bd exists as soon as the design is created
    puts ""
    puts "Block design 'system' built: PS (M_AXI_HPM0_FPD, 32-bit) -> AXI interconnect -> tiny_tpu_axi, ad7988_capture, axi_timer."
    puts "pl_clk0 asked for $PL_CLK_MHZ MHz, the tool gives [expr {[get_property CONFIG.FREQ_HZ [get_bd_pins ps/pl_clk0]] / 1e6}] MHz"
    puts "  (HALL_TIMER_HZ in sdk_build.tcl assumes exactly $PL_CLK_MHZ)."
    foreach seg [get_bd_addr_segs -quiet -of_objects [get_bd_addr_spaces ps/Data]] {
        puts "  [get_property NAME $seg]: offset [get_property OFFSET $seg], range [get_property RANGE $seg]"
    }
    puts "These must equal zcu104_map.tcl: tpu $TPU_BASE (TPU_BASE), adc $ADC_BASE, hall_timer $TMR_BASE."
}
puts ""
puts "Next: Generate Bitstream (or build_bitstream.tcl), export the hardware with the bitstream, then sdk_build.tcl."
