# Creates the ZedBoard SENSOR project (Vivado 2019.1): Tiny-TPU Version 1 plus the AD7988-1 capture block and the Hall
# timer. It is a separate project, tinytpu_zed_sensor_project/: the committed PE-only project (tinytpu_zed_project/) and
# its scripts stay as they are.
#
#   PS (M_AXI_GP0, FCLK_CLK0 = 100 MHz) -> AXI interconnect -> M00 tiny_tpu_axi    0x43C00000  (as in the PE-only build)
#                                                              M01 ad7988_capture  0x43D00000  (1 MB)
#                                                              M02 axi_timer       0x43C10000  (Hall: capturetrig0)
#   and the pins in zed_sensor_pmod.xdc. Then build_sensor_bitstream.tcl (it sources this file).

set here [file dirname [file normalize [info script]]]
set chip [file normalize [file join $here .. chip src]]
source [file join $here sensor_bd.tcl]

if {[string match "//*" $here] || [string match {\\\\*} $here]} {
    puts "ERROR: this folder is on a network path: $here"
    puts "Copy the repo to a local drive such as C:\\School\\MAC_Attack and run this again."
    return -code error "project folder is on a network path"
}

set FCLK_MHZ 100
set TPU_BASE 0x43C00000
set TMR_BASE 0x43C10000
set ADC_BASE 0x43D00000

create_project tinytpu_zed_sensor [file join $here tinytpu_zed_sensor_project] -part xc7z020clg484-1 -force

set bp [lindex [lsort [get_board_parts -quiet *:zed*:*]] end]
if {$bp ne ""} {
    set_property board_part $bp [current_project]
    puts "Board: $bp"
} else {
    puts "WARNING: no ZedBoard board files found. Install them (Tools > Vivado Store > Boards, search ZedBoard),"
    puts "         then run this script again. The block design needs them for the DDR settings."
}

add_files -norecurse [list [file join $chip tiny_tpu_pe.v]]
add_files -norecurse [list [file join $here tiny_tpu_axi.v]]
add_files -norecurse [list [file join $here ad7988_capture.v]]
add_files -fileset constrs_1 -norecurse [file join $here zed_sensor_pmod.xdc]
set_property top tiny_tpu_axi [get_filesets sources_1]
update_compile_order -fileset sources_1

proc build_block_design {FCLK_MHZ TPU_BASE ADC_BASE TMR_BASE} {
    create_bd_design system

    set ps [create_bd_cell -type ip -vlnv [ipv processing_system7] ps7]
    apply_bd_automation -rule xilinx.com:bd_rule:processing_system7 \
        -config {make_external "FIXED_IO, DDR" apply_board_preset "1" Master "Disable" Slave "Disable"} $ps
    set_cfg $ps 0 PCW_FPGA0_PERIPHERAL_FREQMHZ $FCLK_MHZ PCW_USE_M_AXI_GP0 1

    set tpu [create_bd_cell -type module -reference tiny_tpu_axi tpu]
    set ic  [create_bd_cell -type ip -vlnv [ipv axi_interconnect] axi_ic]
    set_cfg $ic 0 NUM_MI 3
    set rst [create_bd_cell -type ip -vlnv [ipv proc_sys_reset] rst_fclk0]

    connect_bd_intf_net [pin_if ps7/M_AXI_GP0] [get_bd_intf_pins axi_ic/S00_AXI]
    connect_bd_intf_net [get_bd_intf_pins axi_ic/M00_AXI] [slave_if tpu]
    set clk [pin ps7/FCLK_CLK0]
    foreach p {ps7/M_AXI_GP0_ACLK axi_ic/ACLK axi_ic/S00_ACLK axi_ic/M00_ACLK tpu/s_axi_aclk rst_fclk0/slowest_sync_clk} {
        connect_bd_net $clk [pin $p]
    }
    connect_bd_net [pin ps7/FCLK_RESET0_N] [pin rst_fclk0/ext_reset_in]
    connect_bd_net [pin rst_fclk0/interconnect_aresetn] [pin axi_ic/ARESETN]
    foreach p {axi_ic/S00_ARESETN axi_ic/M00_ARESETN tpu/s_axi_aresetn} {
        connect_bd_net [pin rst_fclk0/peripheral_aresetn] [pin $p]
    }
    add_sensor_blocks ps7/FCLK_CLK0 rst_fclk0/peripheral_aresetn axi_ic 1

    assign_fixed ps7/Data tpu $TPU_BASE 0x00010000 adc $ADC_BASE 0x00100000 hall_timer $TMR_BASE 0x00010000
    validate_bd_design
    save_bd_design

    make_wrapper -files [get_files system.bd] -top -import
    set_property top system_wrapper [get_filesets sources_1]
    update_compile_order -fileset sources_1
}

if {[catch {build_block_design $FCLK_MHZ $TPU_BASE $ADC_BASE $TMR_BASE} err]} {
    puts ""
    puts "NOTE: the block design step stopped: $err"
} else {
    set ::BD_OK 1
    puts ""
    puts "Block design 'system' built: Zynq -> AXI interconnect -> tiny_tpu_axi, ad7988_capture, axi_timer; PL clock $FCLK_MHZ MHz."
    foreach seg [get_bd_addr_segs -quiet -of_objects [get_bd_addr_spaces ps7/Data]] {
        puts "  [get_property NAME $seg]: offset [get_property OFFSET $seg], range [get_property RANGE $seg]"
    }
    puts "These must be: tpu $TPU_BASE, adc $ADC_BASE, hall_timer $TMR_BASE (sdk_build.tcl builds the programs with them)."
}
puts ""
