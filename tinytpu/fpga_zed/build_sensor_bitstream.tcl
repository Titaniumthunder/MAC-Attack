# Builds the ZedBoard sensor project from nothing to an exported hardware file (Vivado 2019.1). The PE-only build is
# build_bitstream.tcl, unchanged; this one writes only into tinytpu_zed_sensor_project/.
#   cd tinytpu\fpga_zed
#   C:\Xilinx\Vivado\2019.1\bin\vivado.bat -mode batch -source build_sensor_bitstream.tcl
# Then: xsct sdk_build.tcl sensor, and xsct run_on_board.tcl <app> sensor. Ends with BUILD OK, or BUILD FAILED and why.

set here [file dirname [file normalize [info script]]]
source [file join $here create_tinytpu_zed_sensor_project.tcl]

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
open_run synth_1 -name synth_1
set bad {}
foreach p {adc_cnv adc_sck adc_sdo hall_in} { if {[llength [get_ports -quiet $p]] == 0} { lappend bad $p } }
if {[llength $bad]} {
    puts "BUILD FAILED: zed_sensor_pmod.xdc names ports the design does not have: $bad"
    puts "  The design's ports are: [get_ports *]"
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
set proj [file join $here tinytpu_zed_sensor_project]
set rpt [file join $proj timing_summary.rpt]
report_timing_summary -file $rpt
set wns [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -setup]]
set whs [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -hold]]
report_utilization -file [file join $proj utilization.rpt]
set bram [regexp -inline -line {^.*Block RAM Tile.*$} [report_utilization -return_string]]

set impl [get_property DIRECTORY [get_runs impl_1]]
set sdk  [file join $proj tinytpu_zed_sensor.sdk]
file mkdir $sdk
file copy -force [file join $impl system_wrapper.sysdef] [file join $sdk system_wrapper.hdf]

puts ""
puts "Hardware:  [file join $sdk system_wrapper.hdf]"
puts "Timing:    WNS $wns ns, WHS $whs ns (report: $rpt)"
puts "Block RAM: [lindex $bram 0]  (the capture window is about 75 RAMB36 of the XC7Z020's 140)"
if {$wns < 0 || $whs < 0} {
    puts "BUILD FAILED: timing not met."
} else {
    puts "BUILD OK: next, xsct sdk_build.tcl sensor"
}
