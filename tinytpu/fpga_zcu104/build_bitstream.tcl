# Builds Tiny-TPU Version 1 + the sensors for the ZCU104 from nothing to an exported hardware file (Vivado 2019.1).
#
# From a Command Prompt (no GUI):
#   cd tinytpu\fpga_zcu104
#   C:\Xilinx\Vivado\2019.1\bin\vivado.bat -mode batch -source build_bitstream.tcl
# or in the Vivado GUI: Tools > Run Tcl Script... and pick this file.
#
# Steps: create_tinytpu_zcu104_project.tcl (project + block design), synthesis, a check that every port in
# zcu104_pmod.xdc exists, implementation, bitstream, timing check, then the hardware export the SDK needs:
#   tinytpu_zcu104_project/tinytpu_zcu104.sdk/system_wrapper.hdf   (with the bitstream inside)
#   .../system_wrapper.bit and .../hw/psu_init.tcl                  (what run_on_board.tcl uses)
# Then run sdk_build.tcl. Ends with BUILD OK, or BUILD FAILED and the reason.

set here [file dirname [file normalize [info script]]]
source [file join $here create_tinytpu_zcu104_project.tcl]

if {![info exists ::BD_OK]} {
    puts "BUILD FAILED: the block design was not completed (see the NOTE above)."
    return -code error "no block design"
}

reset_run synth_1
launch_runs synth_1 -jobs 4
wait_on_run synth_1
if {[get_property PROGRESS [get_runs synth_1]] ne "100%"} {
    puts "BUILD FAILED: synthesis stopped ([get_property STATUS [get_runs synth_1]])."
    return -code error "synth failed"
}

# A pin constraint on a port the wrapper does not have is only a warning; the bitstream step then stops on unplaced
# I/O. Say it here, with the real port names.
open_run synth_1 -name synth_1
set xdc_ports {adc_cnv adc_sck adc_sdo hall_in}
set bad {}
foreach p $xdc_ports { if {[llength [get_ports -quiet $p]] == 0} { lappend bad $p } }
if {[llength $bad]} {
    puts "BUILD FAILED: zcu104_pmod.xdc names ports the design does not have: $bad"
    puts "  The design's ports are: [get_ports *]"
    puts "  Rename them in zcu104_pmod.xdc (and in its wiring table) and run this again."
    return -code error "xdc ports"
}
close_design

launch_runs impl_1 -to_step write_bitstream -jobs 4
wait_on_run impl_1
if {[get_property PROGRESS [get_runs impl_1]] ne "100%"} {
    puts "BUILD FAILED: implementation stopped ([get_property STATUS [get_runs impl_1]])."
    return -code error "impl failed"
}

open_run impl_1
set rpt [file join $here tinytpu_zcu104_project timing_summary.rpt]
report_timing_summary -file $rpt
set wns [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -setup]]
set whs [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -hold]]
report_utilization -file [file join $here tinytpu_zcu104_project utilization.rpt]
set bram [regexp -inline -line {^.*Block RAM Tile.*$} [report_utilization -return_string]]

# Hardware export, what File > Export > Export Hardware (include bitstream) writes in 2019.1: system_wrapper.hdf, a zip
# that holds the bitstream and psu_init.tcl. The run writes it as system_wrapper.sysdef; if it did not, make it the way
# the GUI does.
set impl [get_property DIRECTORY [get_runs impl_1]]
set sdk  [file join $here tinytpu_zcu104_project tinytpu_zcu104.sdk]
file mkdir $sdk
set bit [file join $impl system_wrapper.bit]
if {[file exists [file join $impl system_wrapper.sysdef]]} {
    file copy -force [file join $impl system_wrapper.sysdef] [file join $sdk system_wrapper.hdf]
} else {
    write_hwdef -force -file [file join $impl system_wrapper.hwdef]
    write_sysdef -force -hwdef [file join $impl system_wrapper.hwdef] -bitfile $bit -file [file join $sdk system_wrapper.hdf]
}
file copy -force $bit [file join $sdk system_wrapper.bit]
# psu_init.tcl (the PS setup run_on_board.tcl sources) is inside the .hdf: Windows 10's tar.exe unpacks zip files
file mkdir [file join $sdk hw]
if {[catch {exec tar -xf [file join $sdk system_wrapper.hdf] -C [file join $sdk hw]} msg]} {
    puts "WARNING: could not unpack the .hdf ($msg). Unzip it into [file join $sdk hw] by hand: run_on_board.tcl needs hw/psu_init.tcl."
}

puts ""
puts "Bitstream: $bit"
puts "Hardware:  [file join $sdk system_wrapper.hdf]"
puts "Timing:    WNS $wns ns, WHS $whs ns (report: $rpt)"
puts "Block RAM: [lindex $bram 0]  (the capture window is about 75 RAMB36)"
if {$wns < 0 || $whs < 0} {
    puts "BUILD FAILED: timing not met. Look at the failing path in the report. PL_CLK_MHZ in zcu104_map.tcl can be lowered,"
    puts "  but not below 85: the ADC read would no longer fit in a sample period (ad7988_capture then refuses to build)."
} else {
    puts "BUILD OK: next, sdk_build.tcl (or the SDK by hand, README.md)."
}
