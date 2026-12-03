/* The C feature chain on files, for test_features.py (PC only).
 * usage: features_cli <baseline.txt> <rpm> <window.bin> [<rpm> <window.bin> ...]
 * baseline.txt: speed (0/1), B[0][0..6], B[1][0..6], sigma[0..6]. The windows are one sequence from the baseline start.
 * Per window: "F raw[7]", "X x[13]", "A a0[13]", "O out[4]". */
#include <stdio.h>
#include <stdlib.h>
#include "mg_features.h"
#include "modelv3_int4_flow.h"

static uint16_t codes[MG_N_ADC];
static double g[MG_N_ADC];
static double history[256][7];

static void row(const char *tag, const double *v, int n) { printf("%s", tag); for (int i = 0; i < n; i++) printf(" %.17g", v[i]); printf("\n"); }

int main(int argc, char **argv)
{
    mg_baseline b;
    FILE *f = argc > 3 ? fopen(argv[1], "r") : NULL;
    double *dst[] = { b.B[0], b.B[1], b.sigma };
    if (!f || fscanf(f, "%d", &b.speed) != 1) return 2;
    for (int a = 0; a < 3; a++) for (int j = 0; j < 7; j++) if (fscanf(f, "%lf", &dst[a][j]) != 1) return 2;
    fclose(f);
    int n = 0;
    for (int arg = 2; arg + 1 < argc && n < 256; arg += 2, n++) {
        double rpm = atof(argv[arg]), raw[7], z[7], x[13], out[4], a[13];
        unsigned char two[2];
        unsigned long k = 0;
        f = fopen(argv[arg + 1], "rb");
        while (f && k < MG_N_ADC && fread(two, 1, 2, f) == 2) codes[k++] = (uint16_t)(two[0] | (two[1] << 8));
        if (k != MG_N_ADC) { fprintf(stderr, "%s: %lu codes\n", argv[arg + 1], k); return 2; }
        fclose(f);
        for (k = 0; k < MG_N_ADC; k++) g[k] = mg_code_to_g(codes[k]);
        mg_features(g, raw);
        mg_z(raw, rpm, &b, z);
        mg_inputs(z, history, n, rpm, x);
        for (int j = 0; j < 7; j++) history[n][j] = z[j];
        int a0[13], ovf = 0;
        int32_t acc[MV4_NEURONS];
        infer(x, a0, acc, out, 0, &ovf);
        for (int i = 0; i < 13; i++) a[i] = a0[i];
        (void)status_of;
        row("F", raw, 7); row("X", x, 13); row("A", a, 13); row("O", out, 4);
    }
    return 0;
}
