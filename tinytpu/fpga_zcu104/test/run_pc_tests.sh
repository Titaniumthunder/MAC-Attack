#!/bin/sh
# Everything about this folder that can be tested on a PC (no Vivado, no Xilinx libraries). From anywhere:
#   sh tinytpu/fpga_zcu104/test/run_pc_tests.sh
# 1. unit tests of the ADXL345 and Hall drivers against fakes, and the same tests against deliberately broken copies of
#    the drivers (each must FAIL: a test that cannot fail proves nothing)
# 2. the shared ZedBoard programs, compiled with the default TPU_BASE and with the ZCU104's, run against a C model of
#    the PE (host gcc: not the ARM build and not the RTL)
# 3. the Tcl scripts under tclsh with the Vivado / SDK commands stubbed
set -u
here=$(cd "$(dirname "$0")" && pwd)
sw="$here/../sw"
shared="$here/../../fpga_zed/sw"
inc="$here/../../fpga_zed/sim/xsim_cosim/include"
map="$here/../zcu104_map.tcl"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cc="cc -std=c99 -O1 -Wall -Wextra -Werror"
# -ffp-contract=off as in sdk_build.tcl: without it the exact double-precision comparison in modelv3_int4_test fails here too
ccs="cc -std=c99 -O1 -w -ffp-contract=off"   # the shared programs and headers are not ours: no warnings from them
bad=0
step() { printf '\n== %s\n' "$1"; }
must_pass() { "$@" || { echo "FAILED: $*"; bad=1; }; }

step "ADXL345 driver"
$cc -I"$sw" "$here/test_adxl345.c" "$sw/adxl345.c" -o "$work/adxl" && must_pass "$work/adxl"
step "Hall driver (1 and 2 pulses per revolution)"
$cc -I"$sw" "$here/test_hall.c" "$sw/hall.c" -o "$work/hall1" && must_pass "$work/hall1"
$cc -I"$sw" -DHALL_PULSES_PER_REV=2u "$here/test_hall.c" "$sw/hall.c" -o "$work/hall2" && must_pass "$work/hall2"

step "mutants: each broken driver must fail its test"
cp "$sw"/*.h "$work"
mutant() {   # label, test source, driver source, compiler flags...: a driver with one thing wrong must fail its test
    label=$1; t=$2; d=$3; shift 3
    if $cc -I"$work" "$@" "$t" "$d" -o "$work/mut" 2> "$work/mut.err"; then
        if "$work/mut" > /dev/null 2>&1; then echo "FAILED: mutant '$label' still passes its test"; bad=1
        else echo "ok: mutant '$label' fails its test, as it must"; fi
    else echo "FAILED: mutant '$label' does not compile"; cat "$work/mut.err"; bad=1; fi
}
mutate() {   # name, driver file, sed expression -> $work/<name>_<file>; the sed must change the file
    sed -e "$3" "$sw/$2" > "$work/$1_$2"
    cmp -s "$sw/$2" "$work/$1_$2" && { echo "FAILED: mutant $1 did not change $2 (the test script is out of date)"; bad=1; return 1; }
    return 0
}
mutant "no 5 us gap after a FIFO read" "$here/test_adxl345.c" "$sw/adxl345.c" -DADXL345_FIFO_GAP_US=0u
mutate swap adxl345.c 's/((uint16_t)b\[1\] << 8) | b\[0\]/((uint16_t)b[0] << 8) | b[1]/' &&
    mutant "samples assembled big-endian" "$here/test_adxl345.c" "$work/swap_adxl345.c"
mutate anyid adxl345.c 's/d->devid != ADXL345_DEVID/0/' &&
    mutant "wrong DEVID accepted" "$here/test_adxl345.c" "$work/anyid_adxl345.c"
mutate nolost adxl345.c 's/d->lost_events++/(void)0/' &&
    mutant "FIFO full not counted" "$here/test_adxl345.c" "$work/nolost_adxl345.c"
mutate noto hall.c 's/> h->timeout/> 0xFFFFFFFFu/' &&
    mutant "Hall timeout removed" "$here/test_hall.c" "$work/noto_hall.c"
mutate noppr hall.c 's/ \* HALL_PULSES_PER_REV//' &&
    mutant "pulses per revolution ignored" "$here/test_hall.c" "$work/noppr_hall.c" -DHALL_PULSES_PER_REV=2u

step "shared ARM programs on the PC: default TPU_BASE (ZedBoard) and the ZCU104's"
zcu=$(sed -n 's/^set TPU_BASE *\(0x[0-9A-Fa-f]*\).*/\1/p' "$map")
[ -n "$zcu" ] || { echo "FAILED: TPU_BASE not found in zcu104_map.tcl"; exit 1; }
run_shared() {   # label, program source, header, passing text, base flag, PC_TPU_BASE, expect pass|fail
    $ccs -I"$inc" -I"$shared" -DROUNDS=1 $5 -DPC_TPU_BASE=$6 "$shared/$2" "$here/pc_tpu_model.c" -lm -o "$work/prog" || { echo "FAILED to compile $2 ($1)"; bad=1; return; }
    out=$("$work/prog" 2>&1)
    if [ "$7" = pass ]; then
        echo "$out" | grep -q "$4" && echo "ok: $2, $1: $4" || { echo "FAILED: $2, $1:"; echo "$out" | tail -5; bad=1; }
    else
        echo "$out" | grep -q "PE not found" && echo "ok: $2, $1: 'PE not found' (as it must)" || { echo "FAILED: $2, $1 should not find the PE"; bad=1; }
    fi
}
for prog in "tinytpu_test.c|ALL TINY-TPU TESTS PASSED (5/5)" "modelv3_int4_test.c|ALL MODELV3 INT4 TESTS PASSED (4/4)"; do
    src=${prog%%|*}; text=${prog#*|}
    run_shared "ZedBoard, default base"   "$src" x "$text" ""                          0x43C00000u pass
    run_shared "ZCU104, -DTPU_BASE=$zcu"  "$src" x "$text" "-DTPU_BASE=${zcu}u"        ${zcu}u     pass
    run_shared "ZCU104 hardware, program left at the ZedBoard base" "$src" x "$text" "" ${zcu}u     fail
done

step "sensor_test.c: syntax and types against stub Xilinx headers (declarations from memory: not a link, not the BSP)"
$cc -fsyntax-only -I"$here/xil_stubs" -I"$inc" -I"$sw" -DHALL_TIMER_BASE=0xA0020000u -DHALL_TIMER_HZ=100000000u \
    -DADXL_SPI_DEVICE_ID=XPAR_ADXL_SPI_DEVICE_ID "$sw/sensor_test.c" && echo "ok: sensor_test.c compiles against the stubs"
[ $? = 0 ] || { echo "FAILED: sensor_test.c"; bad=1; }
$cc -fsyntax-only -I"$here/xil_stubs" -I"$inc" -I"$sw" "$sw/sensor_test.c" > /dev/null 2>&1 &&
    { echo "FAILED: sensor_test.c compiled without the flags sdk_build.tcl gives it"; bad=1; } || echo "ok: without the build flags sensor_test.c stops with its #error, as it must"

step "Tcl scripts under tclsh with the tool commands stubbed"
must_pass tclsh "$here/tcl_dryrun.tcl" "$here/.."

printf '\n'
[ $bad = 0 ] && echo "ALL PC TESTS PASSED" || echo "PC TESTS FAILED"
exit $bad
