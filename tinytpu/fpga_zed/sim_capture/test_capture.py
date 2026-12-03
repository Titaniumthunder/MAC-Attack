# cocotb tests of ../ad7988_capture.v against ad7988_1_model.v. Run through run.py, which sets CAP (the build).
import os

import cocotb
from cocotb.triggers import FallingEdge, RisingEdge, Timer
from cocotb.utils import get_sim_time

CAP = os.environ["CAP"]
N = int(os.environ["CAP_N"])
CTRL, STATUS, COUNT, ID, NSAMP, FS, WINDOW = 0x0, 0x4, 0x8, 0xC, 0x10, 0x14, 0x80000
BUSY, DONE, OVERRUN, EARLY = 1, 2, 4, 8


def code_of(i):                                          # the model's code_of()
    corners = [0x0000, 0xFFFF, 0x8000, 0x7FFF, 0xAAAA, 0x5555]
    return corners[i] if i < 6 else (i * 40503 + (i >> 7) + 12345) & 0xFFFF


async def reset(dut):
    dut.aresetn.value = 0
    for _ in range(5):
        await FallingEdge(dut.clk)
    dut.aresetn.value = 1
    await FallingEdge(dut.clk)


async def write(dut, addr, data):
    await FallingEdge(dut.clk)
    dut.awaddr.value, dut.wdata.value = addr, data
    dut.awvalid.value = dut.wvalid.value = dut.bready.value = 1
    aw = w = True
    for _ in range(100):
        a, b, resp = aw and int(dut.awready.value), w and int(dut.wready.value), int(dut.bvalid.value)
        await FallingEdge(dut.clk)                       # the rising edge in between takes what was ready
        if a:
            aw, dut.awvalid.value = False, 0
        if b:
            w, dut.wvalid.value = False, 0
        if resp:
            dut.bready.value = 0
            return
    raise AssertionError("AXI write did not finish")


async def read(dut, addr):
    await FallingEdge(dut.clk)
    dut.araddr.value, dut.arvalid.value, dut.rready.value = addr, 1, 1
    pending = True
    for _ in range(100):
        taken = pending and int(dut.arready.value)
        if int(dut.rvalid.value):
            v = dut.rdata.value
            data = int(v) if v.is_resolvable else None    # unknown bits: sampled while SDO was changing
            await FallingEdge(dut.clk)
            dut.rready.value = 0
            return data
        await FallingEdge(dut.clk)
        if taken:
            pending, dut.arvalid.value = False, 0
    raise AssertionError("AXI read did not finish")


async def window(dut, n=N):
    out = []
    for k in range(n // 2):
        w = await read(dut, WINDOW + 4 * k)
        out += [-1, -1] if w is None else [w & 0xFFFF, w >> 16]
    return out


async def capture(dut):
    """START, wait for done, read everything back. -> (samples, the expected samples)"""
    first = int(dut.adc.k.value)
    await write(dut, CTRL, 1)
    await RisingEdge(dut.u.done)
    assert await read(dut, STATUS) & (BUSY | DONE) == DONE
    assert await read(dut, COUNT) == N
    return await window(dut), [code_of(first + i) for i in range(N)]


def wrong(got, want):
    return [(i, g, w) for i, (g, w) in enumerate(zip(got, want)) if g != w]


@cocotb.test(skip=CAP != "real")
async def real_timing(dut):
    """The shipped parameters at 100 MHz: registers, every sample, the exact rate, no timing violation."""
    await reset(dut)
    assert await read(dut, ID) == 0x41444331
    assert await read(dut, NSAMP) == N and await read(dut, FS) == 96000
    assert await read(dut, STATUS) == 0 and int(dut.cnv.value) == 0 and int(dut.sck.value) == 0
    rises, falls = [], []

    async def watch(edge, into):
        while True:
            await edge(dut.cnv)
            into.append(get_sim_time("ns"))

    cocotb.start_soon(watch(RisingEdge, rises))
    cocotb.start_soon(watch(FallingEdge, falls))
    t0 = get_sim_time("ns")
    got, want = await capture(dut)
    assert not wrong(got, want), wrong(got, want)[:5]
    assert int(dut.adc.errors.value) == 0
    assert len(rises) == N, len(rises)
    gaps = [round((b - a) / 10) for a, b in zip(rises, rises[1:])]
    assert set(gaps) == {1041, 1042}, set(gaps)
    # 96,000 per second exactly on average: any 3 periods are 3125 clocks = 31.25 us
    assert all(sum(gaps[i:i + 3]) == 3125 for i in range(len(gaps) - 2))
    assert rises[0] - t0 >= 10000, "the first conversion must be a whole period after START"
    high = {round((f - r) / 10) for r, f in zip(rises, falls)}
    assert high == {960}, high
    dut._log.info(f"{N}/{N} samples exact; CNV periods {sorted(set(gaps))} clocks, high {high}; first after "
                  f"{(rises[0] - t0) / 1000:.2f} us")


@cocotb.test(skip=CAP != "real")
async def flags(dut):
    """START while busy is ignored and flagged; reading the window while busy is flagged; done and flags clear."""
    await reset(dut)
    first = int(dut.adc.k.value)
    await write(dut, CTRL, 1)
    await Timer(100, "us")
    assert await read(dut, STATUS) == BUSY
    mid = await read(dut, COUNT)
    assert 0 < mid < N, mid
    await write(dut, CTRL, 1)
    assert await read(dut, STATUS) == BUSY | OVERRUN
    await read(dut, WINDOW)
    assert await read(dut, STATUS) == BUSY | OVERRUN | EARLY
    await RisingEdge(dut.u.done)
    assert await read(dut, STATUS) == DONE | OVERRUN | EARLY
    assert await window(dut) == [code_of(first + i) for i in range(N)], "the ignored START must not disturb the window"
    assert await read(dut, WINDOW + 4 * (N // 2)) == 0, "past the end of the window"
    got, want = await capture(dut)                       # a new START clears done and the flags
    assert not wrong(got, want) and await read(dut, STATUS) == DONE


@cocotb.test(skip=CAP != "real")
async def reset_mid_capture(dut):
    """Reset during a conversion and during a read: the block goes idle, the next window is complete and legal."""
    await reset(dut)
    for stop_after_ns in (205_000, 52_000 + 9_700):      # inside a conversion; inside a 16-bit read
        await write(dut, CTRL, 1)
        await Timer(stop_after_ns, "ns")
        await reset(dut)
        assert await read(dut, STATUS) == 0 and await read(dut, COUNT) == 0
        assert int(dut.cnv.value) == 0 and int(dut.sck.value) == 0
        await Timer(100, "ns")
        before = int(dut.adc.errors.value)               # cutting a conversion short is itself outside the datasheet
        got, want = await capture(dut)
        assert not wrong(got, want), wrong(got, want)[:5]
        assert int(dut.adc.errors.value) == before, "violations after the reset"


@cocotb.test(skip=CAP != "full")
async def full_window(dut):
    """All 153,600 samples (a short sample period so it simulates in seconds): the RAM does not wrap or drop."""
    await reset(dut)
    got, want = await capture(dut)
    assert not wrong(got, want), wrong(got, want)[:5]
    assert int(dut.adc.errors.value) == 0
    dut._log.info(f"full window: {len(got)}/{N} samples exact")


@cocotb.test(skip=CAP != "short_cnv")
async def model_catches_early_cnv(dut):
    """Proof the checks can fail: CNV released after 9.0 us (< tCONV 9.5 us)."""
    await reset(dut)
    await write(dut, CTRL, 1)
    await RisingEdge(dut.u.done)
    assert int(dut.adc.errors.value) >= N


@cocotb.test(skip=CAP not in ("slow_board", "too_slow_board"))
async def board_delay(dut):
    """The read tolerates 12 ns of board delay each way, and 18 ns (past the 40 ns budget) corrupts it."""
    await reset(dut)
    got, want = await capture(dut)
    bad = len(wrong(got, want))
    dut._log.info(f"{CAP}: {bad}/{N} samples wrong")
    assert (bad == 0) if CAP == "slow_board" else (bad > N // 2)
