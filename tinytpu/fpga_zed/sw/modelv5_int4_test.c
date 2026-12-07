/*
 * modelv5_int4_test.c: modelV5's network (12-16-8-4, bearing status + health) in INT4 on Tiny-TPU Version 1. The test of
 * modelv3_int4_test.c, for modelV5: the ARM is the host, sends every multiply-add to the PE over AXI4-Lite (CLEAR, one MAC
 * per input, READ: 408 commands per inference) and does the rest itself in double precision (modelv3_int4_flow.h, the same
 * code for both networks). The network and its test rows: modelv5_int4.h, written by modelV5/hardware_int4.py.
 *
 * Tests, in order:
 *   1. ID register.
 *   2. The host flow on the PE for the header's test rows: every INT4 input, every PE sum (1,792 for 64 rows) and
 *      every output must equal Python's integer flow (forward_int) exactly; status and health printed per row.
 *   3. No overflow: the sticky flag stays 0 (|sum| <= 49 * 16 by construction).
 *   4. The ARM alone computes the same outputs (the integer flow without the PE).
 *   5. Timing: one inference with the PE vs the ARM alone.
 *
 * Build and run: sdk_build.tcl, run_on_board.tcl modelv5_int4_test. Output: USB-UART, 115200 8N1. Simulation without the
 * board: sim/xsim_cosim/run_xsim_cosim.bat modelv5_int4_test.
 */
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <math.h>
#include "xil_io.h"
#include "xtime_l.h"
#include "modelv5_int4.h"
#define MODELV2_INT4_H               /* modelv3_int4_flow.h's own model: not this one */
#include "modelv3_int4_flow.h"

#ifndef ROUNDS
#define ROUNDS 20                   /* timing rounds over the test rows (the simulation sets fewer) */
#endif

static int tests_run = 0, tests_passed = 0;

/* ------------------------------------------------------------------ tests */

static void result(const char *name, int ok, const char *detail)
{
    tests_run++;
    tests_passed += ok;
    printf("%s  %-44s %s\r\n", ok ? "PASS" : "FAIL", name, detail);
}

static unsigned long us(XTime t) { return (unsigned long)((t * 1000000ull) / COUNTS_PER_SECOND); }

int main(void)
{
    char buf[160];
    printf("\r\n==================================================================\r\n");
    printf(" modelV5 INT4 %d-%d-%d-%d on Tiny-TPU Version 1 (one INT4 PE)\r\n", MV4_SIZES[0], MV4_SIZES[1],
           MV4_SIZES[2], MV4_SIZES[3]);
    printf("==================================================================\r\n");

    /* 1. ID */
    uint32_t id = Xil_In32(TPU_BASE + REG_ID);
    if (id != TPU_ID) {
        printf("PE not found at 0x%08lx (ID read 0x%08lx). Check TPU_BASE against Vivado's Address Editor.\r\n",
               (unsigned long)TPU_BASE, (unsigned long)id);
        return 1;
    }
    result("ID register", 1, "0x54505534 \"TPU4\"");

    /* 2-4. The test rows on the PE, then on the ARM alone */
    int in_ok = 0, acc_ok = 0, out_ok = 0, rows_ok = 0, arm_ok = 0, ovf_seen = 0;
    int count[3] = {0, 0, 0};
    for (int r = 0; r < MV4_ROWS; r++) {
        int a0[MV4_N_IN], a0b[MV4_N_IN];
        int32_t acc[MV4_NEURONS], accb[MV4_NEURONS];
        double o[MV4_N_OUT], ob[MV4_N_OUT];
        infer(MV4_X[r], a0, acc, o, 1, &ovf_seen);
        int ri = 1, ra = 1, ro = 1;
        for (int i = 0; i < MV4_N_IN; i++) ri &= a0[i] == MV4_A0[r][i];
        for (int j = 0; j < MV4_NEURONS; j++) { ra &= acc[j] == MV4_ACC[r][j]; acc_ok += acc[j] == MV4_ACC[r][j]; }
        for (int j = 0; j < MV4_N_OUT; j++) ro &= o[j] == MV4_OUT[r][j];      /* the same double operations: exact */
        in_ok += ri;
        out_ok += ro;
        rows_ok += ri && ra && ro;
        int st = status_of(o);
        count[st]++;
        if (r < 8 || !(ri && ra && ro))
            printf("      row %2d: %-10s health %5.1f %%%s\r\n", r, MV4_STATUS_NAMES[st], 100.0 / (1.0 + exp(-o[3])),
                   ri && ra && ro ? "" : "  <-- differs from Python");
        infer(MV4_X[r], a0b, accb, ob, 0, &ovf_seen);
        int same = 1;
        for (int j = 0; j < MV4_N_OUT; j++) same &= ob[j] == o[j];
        arm_ok += same;
    }
    printf("      ... status over all %d rows: %d healthy, %d developing, %d faulty\r\n", MV4_ROWS, count[0],
           count[1], count[2]);
    snprintf(buf, sizeof buf, "%d/%d rows; inputs %d, sums %d/%d, outputs %d", rows_ok, MV4_ROWS, in_ok, acc_ok,
             MV4_ROWS * MV4_NEURONS, out_ok);
    result("host flow on the PE = Python, exactly", rows_ok == MV4_ROWS, buf);
    result("no 16-bit overflow", !ovf_seen, ovf_seen ? "overflow flag seen" : "flag stayed 0");
    snprintf(buf, sizeof buf, "%d/%d rows", arm_ok, MV4_ROWS);
    result("ARM alone = PE", arm_ok == MV4_ROWS, buf);

    /* 5. Timing */
    XTime t0, t1, t2;
    int a0[MV4_N_IN], dummy = 0;
    int32_t acc[MV4_NEURONS];
    double o[MV4_N_OUT];
    volatile double sink = 0.0;
    XTime_GetTime(&t0);
    for (int k = 0; k < ROUNDS; k++)
        for (int r = 0; r < MV4_ROWS; r++) { infer(MV4_X[r], a0, acc, o, 1, &dummy); sink += o[0]; }
    XTime_GetTime(&t1);
    for (int k = 0; k < ROUNDS; k++)
        for (int r = 0; r < MV4_ROWS; r++) { infer(MV4_X[r], a0, acc, o, 0, &dummy); sink += o[0]; }
    XTime_GetTime(&t2);
    unsigned long n = (unsigned long)ROUNDS * MV4_ROWS;
    printf("\r\n Time per inference: with the PE %lu us, ARM alone %lu us (%d PE commands per inference)\r\n",
           us(t1 - t0) / n, us(t2 - t1) / n, MV4_COMMANDS);

    printf("\r\n==================================================================\r\n");
    if (tests_passed == tests_run) printf(" ALL MODELV5 INT4 TESTS PASSED (%d/%d)\r\n", tests_passed, tests_run);
    else                           printf(" FAILED: %d of %d tests passed\r\n", tests_passed, tests_run);
    printf("==================================================================\r\n");
    return tests_passed == tests_run ? 0 : 1;
}
