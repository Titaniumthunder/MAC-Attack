# Builds the A53 test programs for Tiny-TPU Version 1 on the ZCU104 (SDK 2019.1 tools, no GUI). Run after build_bitstream.tcl.
#
# From a Command Prompt:
#   cd tinytpu\fpga_zcu104
#   C:\Xilinx\SDK\2019.1\bin\xsct.bat sdk_build.tcl
#
# Four programs, Release (-O2), 64-bit bare metal, linked with libm, each in tinytpu_zcu104_project/sw_build/<app>/<app>.elf:
#   tinytpu_test         the PE's own hardware test         (../fpga_zed/sw, unchanged: the shared source)
#   modelv3_int4_test    modelV3 INT4 on the PE             (../fpga_zed/sw, unchanged)
#   board_link           the serial link to the PC           (../board_link)
#   sensor_test          AD7988-1 capture + Hall RPM        (../fpga_zed/sw, shared with the ZedBoard sensor build)
#   power_test           VCCINT power from the board's monitors, idle vs ARM vs PE (sw/, ZCU104 only)
# The shared programs get the ZCU104 address of the PE as -DTPU_BASE (their default, 0x43C00000, is the ZedBoard's).
# Then: xsct run_on_board.tcl <app>.
#
# Same method as ../fpga_zed/sdk_build.tcl (no Eclipse: the BSP comes from hsi::generate_app and each program is built
# with the SDK's make and gcc), for the Cortex-A53 (psu_cortexa53_0, aarch64-none-elf-gcc). The flags go into the
# Makefile text, not onto a command line: Windows splits -DX=Y at the "=".

set here [file dirname [file normalize [info script]]]
source [file join $here zcu104_map.tcl]
set hdf  [file join $here tinytpu_zcu104_project tinytpu_zcu104.sdk system_wrapper.hdf]
if {![file exists $hdf]} {
    puts "SDK BUILD FAILED: $hdf not found. Run build_bitstream.tcl first."
    exit 1
}
set out [file join $here tinytpu_zcu104_project sw_build]
file delete -force $out
file mkdir $out
# make and gcc cannot handle spaces in paths: work in Windows' short (8.3) form of the same folders
if {$tcl_platform(platform) eq "windows"} {
    set out [file attributes $out -shortname]
    set hdf [file attributes $hdf -shortname]
}
# The SDK install folder: XILINX_SDK (set by xsct.bat), else up from xsct.exe until gnu/ is found
if {[info exists ::env(XILINX_SDK)] && [file isdirectory [file join $::env(XILINX_SDK) gnu]]} {
    set sdk $::env(XILINX_SDK)
} else {
    set sdk [file dirname [info nameofexecutable]]
    while {![file isdirectory [file join $sdk gnu]] && [file dirname $sdk] ne $sdk} { set sdk [file dirname $sdk] }
}
foreach d [list [file join $sdk gnu aarch64 nt aarch64-none bin] [file join $sdk gnuwin bin]] {
    if {![file isdirectory $d]} { puts "SDK BUILD FAILED: $d not found (SDK 2019.1 install?)"; exit 1 }
    set ::env(PATH) "[file nativename $d];$::env(PATH)"
}

# app -> the sources it needs: {folder file ...}, folder = shared (the ZedBoard's sw/)
set shared [file join $here .. fpga_zed sw]
set apps [list \
    tinytpu_test      [list $shared tinytpu_test.c model_data.h] \
    modelv3_int4_test [list $shared modelv3_int4_test.c modelv3_int4_flow.h modelv3_int4.h] \
    board_link        [list $shared ../../board_link/board_link.c ../../board_link/bench_window.h mg_features.h ../../../modelV4/chainsim/spec/feature_coeffs.h modelv3_int4_flow.h modelv3_int4.h sensor_io.h hall.c hall.h] \
    sensor_test       [list $shared sensor_test.c sensor_io.h hall.c hall.h] \
    modelv5_int4_test [list $shared modelv5_int4_test.c modelv3_int4_flow.h modelv3_int4.h modelv5_int4.h] \
    modelv5_link      [list $shared ../../modelv5_link/modelv5_link.c ../../modelv5_link/mv5_pipeline.h modelv3_int4_flow.h modelv3_int4.h modelv5_int4.h sensor_io.h hall.c hall.h] \
    power_test        [list $shared ../../fpga_zcu104/sw/power_test.c ../../fpga_zcu104/sw/power_decode.h modelv3_int4_flow.h modelv3_int4.h]]

# The BSP (standalone, psu_cortexa53_0) and an empty application, once
hsi::open_hw_design $hdf
set base [file join $out base]
hsi::generate_app -hw [hsi::current_hw_design] -os standalone -proc psu_cortexa53_0 -app empty_application \
                  -sw tinytpu_bsp -dir $base

puts "Building the BSP ..."
if {[catch {exec make -C $base empty_application_bsp/psu_cortexa53_0/lib/libxil.a 2>@1} msg]} {
    puts $msg
    puts "SDK BUILD FAILED: the BSP did not build."
    exit 1
}

# Release flags, the board's addresses, and libm (the hardware test uses rint() and fabs()).
# -ffp-contract=off: the Cortex-A53 has fused multiply-add and gcc's default is to use it (the ZedBoard's Cortex-A9 has
# none), which would round z = s * SA * SW + B differently from Python and fail modelv3_int4_test's exact comparison.
# (Seen as a PREDICTION for the A53: on the Mac's compiler, which fuses by default, 55 of the 64 rows match, 64 with it off.)
set hz [expr {int($PL_CLK_MHZ * 1000000)}]
set defs "-DTPU_BASE=${TPU_BASE}u -DADC_BASE=${ADC_BASE}u -DHALL_TIMER_BASE=${TMR_BASE}u -DHALL_TIMER_HZ=${hz}u"
set mk [file join $base Makefile]
set f [open $mk r]; set text [read $f]; close $f
set text [string map [list "CFLAGS := " "CFLAGS := -O2 -Wall -ffp-contract=off $defs " "-lxil,-lgcc,-lc," "-lxil,-lgcc,-lc,-lm,"] $text]
if {[string first "-DTPU_BASE" $text] < 0 || [string first "-lc,-lm" $text] < 0 || [string first "-ffp-contract=off" $text] < 0} {
    puts "SDK BUILD FAILED: the generated Makefile has no 'CFLAGS := ' or no '-lxil,-lgcc,-lc,' to extend ($mk)."
    puts "  Without them the programs would build with the ZedBoard's TPU_BASE. Look at the Makefile and adjust the map in sdk_build.tcl."
    exit 1
}
set f [open $mk w]; puts -nonewline $f $text; close $f

set missing 0
dict for {app spec} $apps {
    set d [file join $out $app]
    file mkdir $d
    # Xilinx.spec: the A9 template has one, the A53's (2019.1) does not, and the Makefile does not use it
    foreach f {Makefile lscript.ld Xilinx.spec empty_application_bsp} {
        if {[file exists [file join $base $f]]} { file copy -force [file join $base $f] $d }
    }
    foreach f [lrange $spec 1 end] { file copy -force [file join [lindex $spec 0] $f] $d }
    if {$app in {board_link modelv5_link}} {
        # a window is 300 KB: the links talk faster than the other programs' 115200
        set f [open [file join $d Makefile] r]; set text [read $f]; close $f
        set f [open [file join $d Makefile] w]; puts -nonewline $f [string map [list "CFLAGS := " "CFLAGS := -DBOARD_LINK_BAUD=$BOARD_LINK_BAUD -DMODELV5_BAUD=$BOARD_LINK_BAUD "] $text]; close $f
    }
    puts "Building $app ..."
    if {[catch {exec make -C $d 2>@1} msg]} { puts $msg }
    set elf [file join $d executable.elf]
    if {[file exists $elf]} {
        file rename -force $elf [file join $d $app.elf]
        puts "  built: [file join $d $app.elf]"
    } else {
        puts "  MISSING: $app (see the compiler output above)"
        incr missing
    }
}
if {$missing} {
    puts "SDK BUILD FAILED: $missing program(s) did not build."
    exit 1
}
puts "SDK BUILD OK (TPU_BASE ${TPU_BASE}, ADC_BASE ${ADC_BASE}): next, xsct run_on_board.tcl <app>, e.g. xsct run_on_board.tcl tinytpu_test"
