# cocotb: the RP2350 driver for Version 1 (../tinytpu_v1.py, unchanged) running modelV3 from the model file the
# board loads (../model_v3.py), against the chip's RTL (../../chip/src) through the same pins.
import sys
from pathlib import Path

import cocotb
from cocotb.task import bridge

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import model_v3 as M                                            # noqa: E402
from sim_pins import SimPins, start                             # noqa: E402
from tinytpu_v1 import TinyTPUv1, infer_v3, inputs_v3, s8, s16  # noqa: E402

N_SUMS = sum(L[1] for L in M.LAYERS)


def check(r, a0, st, out, sums, ovf):
    ref = M.OUT[r]
    ref_st = max(range(3), key=lambda j: ref[j])
    return (a0 == [s8(M.A0[r], i) for i in range(len(a0))]
            and sums == [s16(M.SUMS[r], i) for i in range(N_SUMS)]
            and not ovf and st == ref_st
            and all(abs(a - b) < 1e-9 for a, b in zip(out, ref)))


def run(dut, rows):
    tpu = TinyTPUv1(SimPins(dut))
    tpu.reset()
    good, host_good, clocks = 0, 0, []
    for r in rows:
        a0 = inputs_v3(M, M.X[r])
        c0 = tpu.clocks
        st, health, out, sums, ovf = infer_v3(tpu, M, a0)
        clocks.append(tpu.clocks - c0)
        good += check(r, a0, st, out, sums, ovf)
        host_good += check(r, a0, *[v for i, v in enumerate(infer_v3(None, M, a0)) if i != 1])
    return good, host_good, max(clocks)


@cocotb.test()
async def driver_runs_modelv3(dut):
    await start(dut)
    rows = range(M.N_ROWS)
    good, host_good, clocks = await bridge(run)(dut, rows)
    dut._log.info(f"modelV3 through the V1 driver: {good}/{len(rows)} rows exact on the chip "
                  f"({N_SUMS} PE sums each, INT4 inputs, status, outputs), {host_good}/{len(rows)} host-only; "
                  f"{clocks} clocks per inference")
    assert good == len(rows) and host_good == len(rows)
