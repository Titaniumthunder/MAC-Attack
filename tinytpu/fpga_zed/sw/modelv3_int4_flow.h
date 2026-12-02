/*
 * modelv3_int4_flow.h: the INT4 host flow of modelv3_int4_test.c, moved here unchanged so that the board link
 * (tinytpu/board_link) runs the same code. Static functions in a header, so the one-C-file builds (SDK, xsim) stay as
 * they are: include it from one .c file per program.
 */
#ifndef MODELV3_INT4_FLOW_H
#define MODELV3_INT4_FLOW_H
#include <stdint.h>
#include <string.h>
#include <math.h>
#include "xil_io.h"
#include "modelv3_int4.h"

#ifndef TPU_BASE
#define TPU_BASE 0x43C00000u
#endif

#define REG_CMD    0x00u
#define REG_RESULT 0x04u
#define REG_STATUS 0x08u
#define REG_ID     0x0Cu
#define TPU_ID     0x54505534u      /* "TPU4" */

enum { NOP = 0, CLEAR = 1, MAC = 2, READ = 3 };

/* ------------------------------------------------------------------ the PE over AXI */

static void tpu_cmd(int cmd, int a, int w)
{
    Xil_Out32(TPU_BASE + REG_CMD, ((uint32_t)(cmd & 3) << 8) | ((uint32_t)(w & 15) << 4) | (uint32_t)(a & 15));
}

static int32_t neuron(const int *a, const signed char *w, int n, int use_pe, int *ovf_seen)
{
    int32_t s = 0;
    if (!use_pe) {
        for (int k = 0; k < n; k++) s += a[k] * w[k];
        return s;
    }
    tpu_cmd(CLEAR, 0, 0);
    for (int k = 0; k < n; k++) tpu_cmd(MAC, a[k], w[k]);
    tpu_cmd(READ, 0, 0);
    s = (int32_t)Xil_In32(TPU_BASE + REG_RESULT);
    if (Xil_In32(TPU_BASE + REG_STATUS) & 1u) *ovf_seen = 1;
    return s;
}

/* ------------------------------------------------------------------ host math (= int4.py forward_int) */

/* rint() rounds halves to even like numpy's rint; round() would differ on exact .5 values */
static int q4(double v)
{
    double q = rint(v);
    if (q > 7.0) q = 7.0;
    if (q < -7.0) q = -7.0;
    return (int)q;
}

/* A hidden activation (>= 0) as the PE operand: steps 0..MV4_HMAX, sent minus MV4_HSHIFT (the header's MV4_CORR
 * adds HSHIFT * sum(w) back to each sum). 8 levels: 0..7 as they are; 16 levels: 0..15 sent as -8..7. */
static int hq(double v)
{
    double q = rint(v);
    if (q > (double)MV4_HMAX) q = (double)MV4_HMAX;
    return (int)q - MV4_HSHIFT;
}

/* One inference. a0: the INT4 inputs; acc: every PE sum, layer by layer (MV4_NEURONS); out: the MV4_N_OUT outputs */
static void infer(const double *x, int *a0, int32_t *acc, double *out, int use_pe, int *ovf_seen)
{
    int a[MV4_WIDTH], next[MV4_WIDTH];
    const signed char *w = MV4_W;
    int nb = 0;                                                 /* first neuron of the layer, in MV4_SW / MV4_B */
    for (int i = 0; i < MV4_N_IN; i++) a[i] = a0[i] = q4(((x[i] - MV4_MU[i]) / MV4_SD[i]) / MV4_SA[0]);
    for (int l = 0; l < MV4_LAYERS; l++) {
        int k = MV4_SIZES[l], n = MV4_SIZES[l + 1], last = l == MV4_LAYERS - 1;
        for (int j = 0; j < n; j++) {
            int32_t s = neuron(a, w + j * k, k, use_pe, ovf_seen);
            double z = (double)(s + MV4_CORR[nb + j]) * MV4_SA[l] * MV4_SW[nb + j] + MV4_B[nb + j];
            acc[nb + j] = s;
            if (last) out[j] = z;
            else      next[j] = hq((z > 0.0 ? z : 0.0) / MV4_SA[l + 1]);     /* ReLU, then INT4 for the next layer */
        }
        memcpy(a, next, sizeof(int) * (size_t)n);
        w += n * k;
        nb += n;
    }
}

static int status_of(const double *o)
{
    int best = 0;
    for (int j = 1; j < 3; j++)
        if (o[j] > o[best]) best = j;
    return best;
}

#endif
