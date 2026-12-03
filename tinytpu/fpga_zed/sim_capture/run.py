# Simulates ../ad7988_capture.v against a behavioral AD7988-1 (cocotb + Icarus Verilog).
# Usage (from anywhere):  python run.py        needs cocotb and iverilog
import os
import subprocess
import sys
from pathlib import Path

from cocotb_tools.runner import get_results, get_runner

here = Path(__file__).resolve().parent
sources = [here.parent / "ad7988_capture.v", here / "ad7988_1_model.v", here / "tb.v"]
BUILDS = {
    "real": dict(N_SAMPLES=64),                          # the shipped timing at 100 MHz
    # every address of the real window: 48 clocks per sample and an ADC model scaled to match
    "full": dict(N_SAMPLES=153600, CLK_HZ=4608000, CNV_CYC=4, LEAD=2, SCK_HALF=1,
                 TCONV=30, TCNVH=30, TCYC=400, TACQ=100, DELAY=1),
    "short_cnv": dict(N_SAMPLES=16, CNV_CYC=900),
    "slow_board": dict(N_SAMPLES=64, DELAY=12),
    "too_slow_board": dict(N_SAMPLES=64, DELAY=18),
}

failed = 0
# a clock too slow for the read must not build (80 MHz: the 16 bits would run into the next conversion)
slow = subprocess.run(["iverilog", "-g2005", "-o", os.devnull, "-Pad7988_capture.CLK_HZ=80000000", str(sources[0])],
                      capture_output=True, text=True)
refused = slow.returncode != 0 and "does_not_fit" in slow.stderr
print(f"capture block, 80 MHz clock: {'refused at elaboration, as it must be' if refused else 'FAILED: it built'}", flush=True)
failed += not refused
for name, params in BUILDS.items():
    build = here / "sim_build" / name
    runner = get_runner("icarus")
    runner.build(sources=sources, hdl_toplevel="tb", build_dir=build, parameters=params,
                 timescale=("1ns", "1ps"), always=True)
    results = runner.test(hdl_toplevel="tb", test_module="test_capture", test_dir=here, build_dir=build,
                          extra_env={"CAP": name, "CAP_N": str(params["N_SAMPLES"])},
                          results_xml=str(build / "results.xml"))
    tests, bad = get_results(results)
    print(f"capture block, {name}: {tests - bad} passed or skipped, {bad} failed", flush=True)
    failed += bad
print("ALL CAPTURE BLOCK TESTS PASSED" if not failed else f"CAPTURE BLOCK TESTS FAILED: {failed}")
sys.exit(failed != 0)
