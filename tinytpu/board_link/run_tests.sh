#!/bin/sh
# Every test of the board link on this laptop (macOS / Linux / WSL; needs cc and Python with pyserial).
#   sh tinytpu/board_link/run_tests.sh
# With modelV4's packages and node in that Python (the repo's .venv has the packages), the live.py end-to-end test runs too.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
t="$here/.."
repo=$(cd "$here/../.." && pwd)
py=${PYTHON:-"$repo/.venv/bin/python"}
[ -x "$py" ] || py="$here/.venv/bin/python"
[ -x "$py" ] || py=python3
"$py" -c 'import serial' 2>/dev/null || { echo "pyserial is missing:  python3 -m venv $here/.venv && $here/.venv/bin/pip install pyserial"; exit 1; }
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
# -ffp-contract=off as in the board builds: the outputs are compared with Python's doubles
repo=$(cd "$here/../.." && pwd)
cc="cc -std=c99 -O2 -Wall -Wextra -Werror -Wno-missing-braces -ffp-contract=off -DBOARD_LINK_PC -D_DEFAULT_SOURCE -D_DARWIN_C_SOURCE -I$t/fpga_zed/sim/xsim_cosim/include -I$t/fpga_zed/sw -I$repo/modelV4/chainsim/spec"
model="$t/fpga_zcu104/test/pc_tpu_model.c"
$cc -DPC_TPU_BASE=0x43C00000u "$here/board_link.c" "$model" -lm -o "$work/board_pe"
# the PE model sits at another address: the program finds no PE and runs on the ARM alone
$cc -DPC_TPU_BASE=0xA0000000u "$here/board_link.c" "$model" -lm -o "$work/board_nope"
$cc -DBOARD_LINK_INBYTE -c "$here/board_link.c" -o "$work/inbyte.o"
# the sensor build: the capture block and Hall timer are the register model
$cc -DPC_SENSOR -DPC_TPU_BASE=0x43C00000u -DPC_ADC_BASE=0x43D00000u -DPC_TMR_BASE=0x43C10000u \
    -DADC_BASE=0x43D00000u -DHALL_TIMER_BASE=0x43C10000u -DHALL_TIMER_HZ=100000000u \
    "$here/board_link.c" "$t/fpga_zed/sw/hall.c" "$model" "$t/fpga_zcu104/test/pc_sensor_model.c" -lm -o "$work/board_sensor"
# the baud setup only the board compiles: syntax and types against stand-in headers (not the BSP)
$cc -UBOARD_LINK_PC -DBOARD_LINK_BAUD=921600 -fsyntax-only -I"$here/test/bsp_stubs" "$here/board_link.c"
# the test program that now shares the host flow
$cc -w -DROUNDS=1 -DPC_TPU_BASE=0x43C00000u "$t/fpga_zed/sw/modelv3_int4_test.c" "$model" -lm -o "$work/v3test"
"$work/v3test" | grep -q "ALL MODELV3 INT4 TESTS PASSED (4/4)" && echo "PASS  modelv3_int4_test (host flow now shared): 4/4"
# fused multiply-add: the same model test built with it allowed. Where the compiler fuses (ARM64), some outputs round
# differently in the last bit; the INT4 inputs and the PE sums must not. -ffp-contract=off (above) is Python exactly.
$cc -w -ffp-contract=fast -DROUNDS=1 -DPC_TPU_BASE=0x43C00000u "$t/fpga_zed/sw/modelv3_int4_test.c" "$model" -lm -o "$work/v3fast"
fast=$("$work/v3fast" | grep "host flow on the PE = Python" || true)
echo "$fast" | grep -q "inputs 64, sums 3328/3328" || { echo "FAIL  with -ffp-contract=fast the INT4 inputs or PE sums differ: $fast"; exit 1; }
echo "PASS  -ffp-contract=fast: INT4 inputs and PE sums identical; $(echo "$fast" | sed 's/.*exactly *//' | cut -d';' -f1) with bit-equal outputs"
"$py" "$here/test/test_board_link.py" "$work"
"$py" "$here/test/test_window.py" "$work"
"$py" "$here/test/test_bench.py" "$work"
feat="cc -std=c99 -D_DEFAULT_SOURCE -D_DARWIN_C_SOURCE -O2 -Wall -Wextra -Werror -Wno-missing-braces -DPC_TPU_BASE=0x43C00000u
      -I$t/fpga_zed/sim/xsim_cosim/include -I$t/fpga_zed/sw -I$repo/modelV4/chainsim/spec $here/test/features_cli.c $model -lm"
if "$py" -c 'import numpy, pandas, scipy, sklearn, matplotlib' 2>/dev/null && command -v node >/dev/null; then
    $feat -ffp-contract=off -o "$work/features_off"
    $feat -ffp-contract=fast -o "$work/features_fast"
    # both against Python, and against each other; set RECORDINGS_DIR for the motor recordings too
    "$py" "$here/test/test_features.py" "$work/features_off" "$work/features_fast"
    "$py" "$here/test/test_live_board.py" "$work"
else
    echo "SKIPPED: the C feature comparison and the live.py end-to-end test need modelV4's packages (see ../../README.md) and node"
fi
