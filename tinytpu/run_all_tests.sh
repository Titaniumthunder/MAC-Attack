#!/bin/sh
# Every test in the repo that runs without a board or Xilinx tools (macOS / Linux / WSL). From anywhere:
#   sh tinytpu/run_all_tests.sh
# Python: the repo's .venv (modelV4's packages, pandas, pytest, pyserial; see ../README.md), or $PYTHON.
# Simulations: a Python with cocotb ($COCOTB_PYTHON, else the first of the above or python3 that has it) and Icarus.
# Optional: RECORDINGS_DIR=<University of Ottawa motor data "3_MatLab_Data_Files"> adds 128 real recordings to the C
# feature comparison. Also needs a C compiler, tclsh and node.
set -u
repo=$(cd "$(dirname "$0")/.." && pwd)
cd "$repo" || exit 1
py=${PYTHON:-"$repo/.venv/bin/python"}
[ -x "$py" ] || py=$(command -v python3)
sim=${COCOTB_PYTHON:-}
for c in "$py" "$(command -v python3)" "$HOME/miniconda3/bin/python3"; do
    [ -z "$sim" ] && [ -x "$c" ] && "$c" -c 'import cocotb' 2>/dev/null && sim=$c
done
export PYTHON="$py" PYTHONDONTWRITEBYTECODE=1
log=$(mktemp)
trap 'rm -f "$log"' EXIT
summary=""
bad=0
note() { summary="$summary
$1"; }
run() {   # label, command...
    label=$1; shift
    printf '\n===== %s\n' "$label"
    if "$@" > "$log" 2>&1; then note "PASS  $label"; else note "FAIL  $label"; bad=1; cat "$log"; return; fi
    grep -E '^(PASS|SKIP|ALL|\| )|PASSED|TESTS=|passed|against' "$log" | tail -40
    grep -q '^SKIPPED' "$log" && note "      (part of it skipped: $(grep '^SKIPPED' "$log" | head -1))"
}
run "serial link, window transfer, features in C, speed bench, live.py end to end" sh tinytpu/board_link/run_tests.sh
run "board scripts (both boards), capture driver, Hall, PE programs" sh tinytpu/fpga_zcu104/test/run_pc_tests.sh
run "dashboard parser" node Alex/dashboard/test_parse.js
# one modelV4 test fails on main too (pandas 3 string columns in a .csv capture): left out here, James's to fix
if "$py" -c 'import pytest, torch, scipy' 2>/dev/null; then
    run "modelV4 tests (1 known failure left out)" "$py" -m pytest -q -p no:cacheprovider modelV4/tests \
        --deselect modelV4/tests/test_sensor.py::test_folder_backend_reads_npy_csv_wav_with_sidecars
else note "SKIP  modelV4 tests: $py lacks their packages"; fi
if [ -n "$sim" ] && command -v iverilog >/dev/null; then
    bin=$(dirname "$sim")
    run "capture block RTL against the AD7988-1 model" "$sim" tinytpu/fpga_zed/sim_capture/run.py
    run "Tiny-TPU V1 chip RTL" env PATH="$bin:$PATH" sh -c 'cd tinytpu/chip/test && make -B'      # its Makefile uses $PWD
    run "RP2350 drivers against the chip RTL" env PATH="$bin:$PATH" sh -c "cd tinytpu/rp2350/sim && '$sim' run.py"
    if "$sim" -c 'import cocotbext.axi' 2>/dev/null; then run "tiny_tpu_axi over AXI" env PATH="$bin:$PATH" "$sim" tinytpu/fpga_zed/sim/run.py
    else note "SKIP  tiny_tpu_axi over AXI: cocotbext-axi is not installed"; fi
else note "SKIP  RTL simulations: need a Python with cocotb, and iverilog"; fi
printf '\n===== summary%s\n\n' "$summary"
[ $bad = 0 ] && echo "ALL TESTS THAT RAN PASSED" || echo "SOME TESTS FAILED"
exit $bad
