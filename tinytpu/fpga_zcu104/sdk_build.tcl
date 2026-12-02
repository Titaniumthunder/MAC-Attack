# Builds the A53 test programs for Tiny-TPU Version 1 on the ZCU104 (SDK 2019.1 tools, no GUI). Run after build_bitstream.tcl.
#
# From a Command Prompt:
#   cd tinytpu\fpga_zcu104
#   C:\Xilinx\SDK\2019.1\bin\xsct.bat sdk_build.tcl
#
# Three programs, Release (-O2), 64-bit bare metal, linked with libm, each in tinytpu_zcu104_project/sw_build/<app>/<app>.elf:
#   tinytpu_test         the PE's own hardware test         (../fpga_zed/sw, unchanged: the shared source)
#   modelv3_int4_test    modelV3 INT4 on the PE             (../fpga_zed/sw, unchanged)
#   sensor_test          ADXL345 over SPI + Hall RPM        (sw/)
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

# app -> the sources it needs: {folder file ...}, folder = shared (the ZedBoard's sw/) or here
set shared [file join $here .. fpga_zed sw]
set mine   [file join $here sw]
set apps [list \
    tinytpu_test      [list $shared tinytpu_test.c model_data.h] \
    modelv3_int4_test [list $shared modelv3_int4_test.c modelv3_int4_flow.h modelv3_int4.h] \
    board_link        [list $shared ../../board_link/board_link.c modelv3_int4_flow.h modelv3_int4.h] \
    sensor_test       [list $mine sensor_test.c adxl345.c adxl345.h hall.c hall.h]]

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

# The SPI driver's device ID is a macro named after the block design's instance (adxl_spi). The BSP's xparameters.h
# has other SPI-looking ones (the PS's own QSPI, the canonical XPAR_SPI_0_... alias), so the exact name is required, and
# the others are listed when it is missing.
set spi_id XPAR_ADXL_SPI_DEVICE_ID
set xpar [lindex [glob -nocomplain -directory $base -types f */*/include/xparameters.h */*/*/include/xparameters.h] 0]
if {$xpar eq ""} { puts "SDK BUILD FAILED: no xparameters.h under $base"; exit 1 }
set f [open $xpar r]; set xtext [read $f]; close $f
if {![regexp "#define\\s+$spi_id\\s" $xtext]} {
    set others [lsort -unique [regexp -all -inline {XPAR_[A-Z0-9_]*SPI[A-Z0-9_]*_DEVICE_ID} $xtext]]
    puts "SDK BUILD FAILED: $xpar has no $spi_id (the AXI Quad SPI instance in the block design must be named adxl_spi)."
    puts "  SPI device-ID macros it does have: $others"
    exit 1
}

# Release flags, the board's addresses, and libm (the hardware test uses rint() and fabs()).
# -ffp-contract=off: the Cortex-A53 has fused multiply-add and gcc's default is to use it (the ZedBoard's Cortex-A9 has
# none), which would round z = s * SA * SW + B differently from Python and fail modelv3_int4_test's exact comparison.
# (Seen as a PREDICTION for the A53: on the Mac's compiler, which fuses by default, 55 of the 64 rows match, 64 with it off.)
set hz [expr {int($PL_CLK_MHZ * 1000000)}]
set defs "-DTPU_BASE=${TPU_BASE}u -DHALL_TIMER_BASE=${TMR_BASE}u -DHALL_TIMER_HZ=${hz}u -DADXL_SPI_DEVICE_ID=$spi_id"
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
    foreach f {Makefile lscript.ld Xilinx.spec empty_application_bsp} { file copy -force [file join $base $f] $d }
    foreach f [lrange $spec 1 end] { file copy -force [file join [lindex $spec 0] $f] $d }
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
puts "SDK BUILD OK (TPU_BASE ${TPU_BASE}, SPI device ID $spi_id): next, xsct run_on_board.tcl <app>, e.g. xsct run_on_board.tcl tinytpu_test"
