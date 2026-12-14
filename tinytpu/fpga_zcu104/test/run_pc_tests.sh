#!/bin/sh
# Everything about the ZCU104 folder and the sensor software both boards share that can be tested on a PC (no Vivado, no
# Xilinx libraries). From anywhere:   sh tinytpu/fpga_zcu104/test/run_pc_tests.sh
# 1. unit tests of the Hall driver against fake captures, and of deliberately broken copies (each must FAIL)
# 2. the capture driver (fpga_zed/sw/sensor_io.h) and sensor_test.c against a C model of the registers
# 3. the shared ZedBoard programs, compiled with the default TPU_BASE and with the ZCU104's, run against a C model of
#    the PE (host gcc: not the ARM build and not the RTL)
# 4. the Tcl scripts of both boards under tclsh with the Vivado / SDK commands stubbed
# The capture block's RTL has its own simulation: fpga_zed/sim_capture/run.py.
set -u
here=$(cd "$(dirname "$0")" && pwd)
shared="$here/../../fpga_zed/sw"
inc="$here/../../fpga_zed/sim/xsim_cosim/include"
map="$here/../zcu104_map.tcl"
vectors="$here/../../../modelV4/chainsim/spec/testvectors"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cc="cc -std=c99 -O1 -Wall -Wextra -Werror"
# -ffp-contract=off as in sdk_build.tcl: without it the exact double-precision comparison in modelv3_int4_test fails here too
ccs="cc -std=c99 -O1 -w -ffp-contract=off"   # the shared programs and headers are not ours: no warnings from them
bad=0
step() { printf '\n== %s\n' "$1"; }
must_pass() { "$@" || { echo "FAILED: $*"; bad=1; }; }

step "Hall driver (1 and 2 pulses per revolution)"
$cc -I"$shared" "$here/test_hall.c" "$shared/hall.c" -o "$work/hall1" && must_pass "$work/hall1"
$cc -I"$shared" -DHALL_PULSES_PER_REV=2u "$here/test_hall.c" "$shared/hall.c" -o "$work/hall2" && must_pass "$work/hall2"

step "mutants: each broken driver must fail its test"
cp "$shared/hall.h" "$work"
mutant() {   # label, test source, driver source, compiler flags...: a driver with one thing wrong must fail its test
    label=$1; t=$2; d=$3; shift 3
    if $cc -I"$work" "$@" "$t" "$d" -o "$work/mut" 2> "$work/mut.err"; then
        if "$work/mut" > /dev/null 2>&1; then echo "FAILED: mutant '$label' still passes its test"; bad=1
        else echo "ok: mutant '$label' fails its test, as it must"; fi
    else echo "FAILED: mutant '$label' does not compile"; cat "$work/mut.err"; bad=1; fi
}
mutate() {   # name, driver file, sed expression -> $work/<name>_<file>; the sed must change the file
    sed -e "$3" "$shared/$2" > "$work/$1_$2"
    cmp -s "$shared/$2" "$work/$1_$2" && { echo "FAILED: mutant $1 did not change $2 (the test script is out of date)"; bad=1; return 1; }
    return 0
}
mutate noto hall.c 's/> h->timeout/> 0xFFFFFFFFu/' &&
    mutant "Hall timeout removed" "$here/test_hall.c" "$work/noto_hall.c"
mutate noppr hall.c 's/ \* HALL_PULSES_PER_REV//' &&
    mutant "pulses per revolution ignored" "$here/test_hall.c" "$work/noppr_hall.c" -DHALL_PULSES_PER_REV=2u

step "capture driver and sensor_test.c against the register model (a chainsim window as the ADC's codes)"
model="-DPC_SENSOR -DPC_TPU_BASE=0x43C00000u -DPC_ADC_BASE=0x43D00000u -DPC_TMR_BASE=0x43C10000u"
use="-DADC_BASE=0x43D00000u -DHALL_TIMER_BASE=0x43C10000u -DHALL_TIMER_HZ=100000000u"
pc="cc -std=c99 -D_DEFAULT_SOURCE -D_DARWIN_C_SOURCE -O1 -Wall -Wextra -Werror -I$inc -I$shared $model $use"
srcs="$shared/hall.c $here/pc_tpu_model.c $here/pc_sensor_model.c"
$pc "$here/test_sensor_io.c" $srcs -lm -o "$work/sio" && must_pass "$work/sio" "$vectors/healthy_0.adc.bin"
if $pc -DSENSOR_TEST_ROUNDS=2 "$shared/sensor_test.c" $srcs -lm -o "$work/st"; then
    out=$(FAKE_WINDOW="$vectors/healthy_0.adc.bin:$vectors/late_0.adc.bin" FAKE_CAPTURE_MS=300 "$work/st")
    echo "$out"
    echo "$out" | grep -q "window 2: .* rpm 1800" && echo "ok: sensor_test prints two windows and the speed" || { echo "FAILED: sensor_test"; bad=1; }
else echo "FAILED: sensor_test.c does not compile"; bad=1; fi
$cc -I"$inc" -I"$shared" -fsyntax-only "$shared/sensor_test.c" > /dev/null 2>&1 &&
    { echo "FAILED: sensor_test.c compiled without the addresses sdk_build.tcl gives it"; bad=1; } || echo "ok: without the build flags sensor_test.c stops with its #error, as it must"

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

step "power_test: the monitor number formats, then the program against a model of the board's I2C bus"
$cc -I"$here/../sw" "$here/test_power_decode.c" -lm -o "$work/pd" && must_pass "$work/pd"
for v in "" -DPC_NO_INA; do
    if $ccs -I"$here/pc_iic" -I"$inc" -I"$shared" -I"$here/../sw" -DPHASE_S=1 -DCYCLES=1 -DTPU_BASE=${zcu}u -DPC_TPU_BASE=${zcu}u $v \
        "$here/../sw/power_test.c" "$here/pc_iic_model.c" "$here/pc_tpu_model.c" -lm -o "$work/pt"; then
        out=$("$work/pt")
        echo "$out" | grep -q "POWER TEST DONE" && echo "$out" | grep -q "dP(PE  )" && echo "ok: power_test ${v:-with INA226}" ||
            { echo "FAILED: power_test $v"; echo "$out" | tail -8; bad=1; }
    else echo "FAILED: power_test.c does not compile"; bad=1; fi
done

step "Tcl scripts of both boards under tclsh with the tool commands stubbed"
must_pass tclsh "$here/tcl_dryrun.tcl" "$here/.."

printf '\n'
[ $bad = 0 ] && echo "ALL PC TESTS PASSED" || echo "PC TESTS FAILED"
exit $bad
