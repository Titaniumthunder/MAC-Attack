#!/bin/sh
# Every test of the board link on this laptop (macOS / Linux / WSL; needs cc and Python with pyserial).
#   sh tinytpu/board_link/run_tests.sh
set -eu
here=$(cd "$(dirname "$0")" && pwd)
t="$here/.."
py=${PYTHON:-"$here/.venv/bin/python"}
[ -x "$py" ] || py=python3
"$py" -c 'import serial' 2>/dev/null || { echo "pyserial is missing:  python3 -m venv $here/.venv && $here/.venv/bin/pip install pyserial"; exit 1; }
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
# -ffp-contract=off as in the board builds: the outputs are compared with Python's doubles
cc="cc -std=c99 -O2 -Wall -Wextra -Werror -Wno-missing-braces -ffp-contract=off -I$t/fpga_zed/sim/xsim_cosim/include -I$t/fpga_zed/sw"
model="$t/fpga_zcu104/test/pc_tpu_model.c"
$cc -DPC_TPU_BASE=0x43C00000u "$here/board_link.c" "$model" -lm -o "$work/board_pe"
# the PE model sits at another address: the program finds no PE and runs on the ARM alone
$cc -DPC_TPU_BASE=0xA0000000u "$here/board_link.c" "$model" -lm -o "$work/board_nope"
$cc -DBOARD_LINK_INBYTE -c "$here/board_link.c" -o "$work/inbyte.o"
# the test program that now shares the host flow
$cc -w -DROUNDS=1 -DPC_TPU_BASE=0x43C00000u "$t/fpga_zed/sw/modelv3_int4_test.c" "$model" -lm -o "$work/v3test"
"$work/v3test" | grep -q "ALL MODELV3 INT4 TESTS PASSED (4/4)" && echo "PASS  modelv3_int4_test (host flow now shared): 4/4"
"$py" "$here/test/test_board_link.py" "$work"
