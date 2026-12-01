# Board test for modelV3 (the team's INT4 13-32-16-4) on Tiny-TPU Version 1, on the Tiny Tapeout demo board.
# Copy tinytpu_v1.py, tt_pins.py, model_v3.py and main_v3.py to the board, then:  import main_v3
# For each of the 64 reference rows it quantizes the 13 network inputs, runs the whole model with the chip doing
# every dot product (52 neurons, 1,096 commands), and checks against modelV3's export:
#   - the INT4 inputs and all 52 PE sums exactly, and no overflow;
#   - the status exactly, the 4 outputs to 1e-4 and health % to 0.01 points (the RP2350 computes in single
#     precision; the export is double).
import math
import time
from tt_pins import TTPins
from tinytpu_v1 import TinyTPUv1, UIO_DRIVE, infer_v3, inputs_v3, s8, s16
import model_v3 as M

PROJECT = "tt_um_titaniumthunder_tiny_tpu"
N_SUMS = sum(L[1] for L in M.LAYERS)

tpu = TinyTPUv1(TTPins(PROJECT, uio_drive=UIO_DRIVE))
tpu.reset()
print("Tiny-TPU v1: modelV3 INT4 %s, %d reference rows" % ("-".join(str(s) for s in M.SIZES), M.N_ROWS))


def ref_status(o):
    best = 0
    for j in (1, 2):
        if o[j] > o[best]:
            best = j
    return best


ok = 0
t0 = time.ticks_us()
for r in range(M.N_ROWS):
    a0 = inputs_v3(M, M.X[r])
    st, health, out, sums, ovf = infer_v3(tpu, M, a0)
    ref = M.OUT[r]
    ref_h = 100.0 / (1.0 + math.exp(-ref[3])) if ref[3] > -80.0 else 0.0
    good = (a0 == [s8(M.A0[r], i) for i in range(len(a0))]
            and sums == [s16(M.SUMS[r], i) for i in range(N_SUMS)]
            and not ovf and st == ref_status(ref)
            and all(abs(a - b) < 1e-4 for a, b in zip(out, ref)) and abs(health - ref_h) < 0.01)
    ok += good
    print("  row %2d: %-10s health %6.2f %%%s" % (r, M.STATUS_NAMES[st], health, "" if good else "  <-- differs"))
dt = time.ticks_diff(time.ticks_us(), t0)
print("%s  %d/%d rows exact (INT4 inputs, %d PE sums, status, outputs), %d us per inference"
      % ("PASS" if ok == M.N_ROWS else "FAIL", ok, M.N_ROWS, N_SUMS, dt // M.N_ROWS))
