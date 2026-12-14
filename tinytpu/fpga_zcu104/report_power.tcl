# Vivado's power ESTIMATE for the built ZCU104 design: opens the finished implementation, changes nothing, rebuilds
# nothing. Run after build_bitstream.tcl (the 2 Dec build is fine):
#   cd tinytpu\fpga_zcu104
#   C:\Xilinx\Vivado\2019.1\bin\vivado.bat -mode batch -source report_power.tcl
# Writes tinytpu_zcu104_project/power_vivado.rpt and prints the totals and the PE's own line.
# This is a model, not a measurement: Vivado assumes a default switching activity (vectorless, 12.5 % toggle on the
# inputs) and 25 C ambient, so it is the number to label "Vivado estimate" next to power_test's measured one.
set here [file dirname [file normalize [info script]]]
set xpr [file join $here tinytpu_zcu104_project tinytpu_zcu104.xpr]
if {![file exists $xpr]} { puts "POWER REPORT FAILED: $xpr not found. Run build_bitstream.tcl first."; exit 1 }
open_project $xpr
if {[get_property PROGRESS [get_runs impl_1]] ne "100%"} { puts "POWER REPORT FAILED: impl_1 is not complete."; exit 1 }
open_run impl_1
set rpt [file join $here tinytpu_zcu104_project power_vivado.rpt]
report_power -hierarchical_depth 6 -file $rpt
puts "\nVivado power ESTIMATE (vectorless), full report: $rpt"
set f [open $rpt r]; set text [read $f]; close $f
foreach line [split $text \n] {
    if {[regexp {Total On-Chip Power|Dynamic \(W\)|Device Static|Junction Temperature|Confidence Level} $line] ||
        [regexp {^\|\s+(system_i|ps|tpu|adc|hall_timer)\s} [string trim $line " "]] || [regexp {\|\s+tpu\s+\|} $line]} {
        puts $line
    }
}
puts "POWER REPORT OK: the 'tpu' line is the PE + its AXI registers; 'ps' is the ARM side."
close_project
