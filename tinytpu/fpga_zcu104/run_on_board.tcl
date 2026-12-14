# Programs the ZCU104 and starts one Tiny-TPU Version 1 / sensor test program on the Cortex-A53 over JTAG (SDK 2019.1,
# no GUI). Run after build_bitstream.tcl and sdk_build.tcl. NOT yet run on a board; what follows is from UG1267 (read as
# a text copy, tables scrambled) and from Xilinx's ZynqMP launch scripts as remembered, so each "(unverified)" is a thing
# to check on the first run.
#
#   1. Board: boot mode JTAG = SW6 [4:1] all ON (mode pins 0000; UG1267 Table 2-4, unverified: the table was scrambled in
#      the copy read), micro-USB from the PC to J164 (the board's single USB-JTAG/UART connector, FT4232HL U151), power on.
#   2. Open a serial terminal on the bridge's UART0 port: of the FT4232HL's channels A is JTAG, B is PS UART0
#      (MIO18/19), C is PS UART1, D is a PL UART (UG1267), so it is the lowest-numbered COM port the bridge adds, or the
#      one that prints (unverified): 115200 baud, 8N1.
#   3. From a Command Prompt:
#        cd tinytpu\fpga_zcu104
#        C:\Xilinx\SDK\2019.1\bin\xsct.bat run_on_board.tcl tinytpu_test
#   4. The terminal shows the test and its last line:
#        tinytpu_test         ALL TINY-TPU TESTS PASSED (5/5)
#        modelv3_int4_test    ALL MODELV3 INT4 TESTS PASSED (4/4)
#        modelv5_int4_test    ALL MODELV5 INT4 TESTS PASSED (4/4)
#        sensor_test          one line per 1.6 s window: codes, volts, rms g, rpm
#   Run it again with another program name for the next test (it resets the board and reloads everything).
#
# The steps of ../fpga_zed/run_on_board.tcl (rst -system, the hardware definition loaded, force-mem-access around the
# download) in the ZynqMP's order. The PS-PL isolation removal is the one place the order differs from a "psu_init, isolation
# removal, program the PL" reading: the PL is programmed BEFORE psu_init, as Xilinx's own SDK launch scripts do, and the PL
# reset routing comes last, so pl_resetn0 is released into a configured PL (programming the PL after the isolation is
# removed would reset the PS-PL interface while the bitstream loads) (unverified). No PMU firmware is loaded: if
# rst -system or psu_init complains about the PMU on the first run, load the PMU firmware first, as the SDK launch does.

set apps {tinytpu_test modelv3_int4_test board_link sensor_test modelv5_int4_test modelv5_link power_test}
set app [lindex $argv 0]
if {$app eq ""} { set app tinytpu_test }
if {[lsearch -exact $apps $app] < 0} {
    puts "Unknown program '$app'. One of: $apps"
    exit 1
}

set here [file dirname [file normalize [info script]]]
set sdk  [file join $here tinytpu_zcu104_project tinytpu_zcu104.sdk]
set hdf  [file join $sdk system_wrapper.hdf]
set bit  [file join $sdk system_wrapper.bit]
set init [file join $sdk hw psu_init.tcl]
set elf  [file join $here tinytpu_zcu104_project sw_build $app $app.elf]
foreach f [list $hdf $bit $init $elf] {
    if {![file exists $f]} { puts "RUN FAILED: missing $f. Run build_bitstream.tcl and sdk_build.tcl first."; exit 1 }
}
# the JTAG tools are safer without spaces in paths: Windows' short (8.3) form of the same files
if {$tcl_platform(platform) eq "windows"} {
    foreach v {hdf bit init elf} { set $v [file attributes [set $v] -shortname] }
}

# The first target pattern that matches (JTAG target names differ a little between tool versions), on this board's
# cable only once it is known: a ZedBoard on the same PC also has a target named "APU"
set cable ""
proc select_target {patterns} {
    global cable
    set on [expr {$cable eq "" ? "" : " && jtag_cable_name == \"$cable\""}]
    foreach p $patterns {
        if {![catch {targets -set -nocase -filter "name =~ \"$p\"$on"}]} { return $p }
    }
    error "no JTAG target matches any of: $patterns (targets: [targets])"
}

puts "Programming the ZCU104 and starting $app ..."
connect
select_target {*PSU*}
set cable [dict get [lindex [targets -target-properties -filter {name =~ "*PSU*"}] 0] jtag_cable_name]
puts "JTAG cable: $cable"
mask_write 0xFFCA0038 0x1C0 0x1C0      ;# as the SDK's launch scripts do: lets the PS's DAP see the A53s
select_target {APU*}
rst -system
after 3000
# "PS TAP" is the target fpga programs through; from "PL", fpga searches every cable and stops if it finds two FPGAs
select_target {{PS TAP} PL xczu7* *xczu7*}
fpga -file $bit
select_target {APU*}
loadhw -hw $hdf -mem-ranges [list {0x80000000 0xbfffffff} {0x400000000 0x5ffffffff} {0x1000000000 0x7fffffffff}]
configparams force-mem-access 1
source $init
foreach proc_name {psu_init psu_ps_pl_isolation_removal psu_ps_pl_reset_config} {
    if {[info commands $proc_name] eq ""} { puts "RUN FAILED: $init has no $proc_name. Procs it has: [info commands psu_*]"; exit 1 }
}
psu_init
after 1000
psu_ps_pl_isolation_removal
after 1000
psu_ps_pl_reset_config
select_target {*A53*#0}
rst -processor
dow $elf
configparams force-mem-access 0
con
puts "$app started: watch the UART terminal (115200 8N1)."
