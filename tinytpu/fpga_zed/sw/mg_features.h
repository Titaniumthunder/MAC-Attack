/*
 * mg_features.h: modelV4's feature chain in C, in double like NumPy: pipeline.to_42k + window_features for a 96 kHz
 * capture, then the 13 network inputs from a fitted baseline (modelV4/chainsim/FEATURE_SPEC.md sections 1 to 10).
 * One source for the ZedBoard, the ZCU104 and the PC. The filter constants, scipy's own resample_poly taps among them,
 * are the generated modelV4/chainsim/spec/feature_coeffs.h. All buffers are static (about 3 MB): not re-entrant.
 */
#ifndef MG_FEATURES_H
#define MG_FEATURES_H
#include <math.h>
#include <stdint.h>
#include "feature_coeffs.h"

#define MG_M (MG_N / 2)                          /* the real FFT of 67,200 points runs as a complex one of 33,600 */
#define MG_EXT (MG_N + 2 * MG_PADLEN)
#define MG_PI 3.14159265358979323846

/* AD7988-1 code -> g, as modelV4/sensor.py does it with sensor_board_example.json (VREF = sensor supply = 5 V) */
static double mg_code_to_g(uint16_t code) { return ((double)code * (5.0 / 65536.0) - 2.5) / 0.020; }

/* ---------- 2. mean off, 96 -> 42 kHz: y[j] = sum_n x[n] h[down j + half - up n] ---------- */
static void mg_resample(const double *x, double mean, double *y)
{
    for (long j = 0; j < MG_N; j++) {
        long c = MG_DOWN * j + MG_FIR_HALF;
        long lo = MG_DOWN * j - MG_FIR_HALF;
        lo = lo > 0 ? (lo + MG_UP - 1) / MG_UP : 0;
        long hi = c / MG_UP;
        if (hi > MG_N_ADC - 1) hi = MG_N_ADC - 1;
        double sum = 0.0;
        for (long n = lo; n <= hi; n++) sum += (x[n] - mean) * MG_FIR[c - MG_UP * n];
        y[j] = sum;
    }
}

/* ---------- 3. scipy's sosfiltfilt: odd extension, forward, backward ---------- */
static void mg_sos(double *v, long n, int backwards)
{
    double z[MG_NSEC][2];
    double first = backwards ? v[n - 1] : v[0];
    for (int s = 0; s < MG_NSEC; s++) { z[s][0] = MG_SOS_ZI[s][0] * first; z[s][1] = MG_SOS_ZI[s][1] * first; }
    for (long k = 0; k < n; k++) {
        long i = backwards ? n - 1 - k : k;
        double in = v[i];
        for (int s = 0; s < MG_NSEC; s++) {      /* direct form II transposed, as sosfilt */
            const double *c = MG_SOS[s];
            double out = c[0] * in + z[s][0];
            z[s][0] = c[1] * in - c[4] * out + z[s][1];
            z[s][1] = c[2] * in - c[5] * out;
            in = out;
        }
        v[i] = in;
    }
}

static void mg_lowpass(const double *y, double *ext)       /* the result is ext[MG_PADLEN .. MG_PADLEN + MG_N - 1] */
{
    for (int i = 0; i < MG_PADLEN; i++) {
        ext[i] = 2.0 * y[0] - y[MG_PADLEN - i];
        ext[MG_PADLEN + MG_N + i] = 2.0 * y[MG_N - 1] - y[MG_N - 2 - i];
    }
    for (long i = 0; i < MG_N; i++) ext[MG_PADLEN + i] = y[i];
    mg_sos(ext, MG_EXT, 0);
    mg_sos(ext, MG_EXT, 1);
}

/* ---------- the FFT: mixed radix (33,600 = 2^6 3 5^2 7), decimation in time ---------- */
typedef struct { double re, im; } mg_c;
static mg_c mg_w[MG_N];                          /* e^(-2 pi i k / MG_N) */
static int mg_w_ready;

static void mg_fft(const mg_c *in, mg_c *out, int n, int stride)
{
    if (n == 1) { *out = *in; return; }
    int p = n % 2 == 0 ? 2 : n % 3 == 0 ? 3 : n % 5 == 0 ? 5 : 7;
    int m = n / p;
    for (int q = 0; q < p; q++) mg_fft(in + q * stride, out + q * m, m, stride * p);
    long step = (long)(MG_N / n);                /* e^(-2 pi i / n) = mg_w[step] */
    for (int k = 0; k < m; k++) {
        mg_c t[7];
        t[0] = out[k];
        for (int q = 1; q < p; q++) {
            mg_c a = out[q * m + k], w = mg_w[(long)q * k * step];
            t[q].re = a.re * w.re - a.im * w.im;
            t[q].im = a.re * w.im + a.im * w.re;
        }
        if (p == 2) {
            out[k].re = t[0].re + t[1].re;     out[k].im = t[0].im + t[1].im;
            out[m + k].re = t[0].re - t[1].re; out[m + k].im = t[0].im - t[1].im;
            continue;
        }
        for (int r = 0; r < p; r++) {
            mg_c s = t[0];
            for (int q = 1; q < p; q++) {
                mg_c w = mg_w[(long)(q * r % p) * (MG_N / p)];
                s.re += t[q].re * w.re - t[q].im * w.im;
                s.im += t[q].re * w.im + t[q].im * w.re;
            }
            out[r * m + k] = s;
        }
    }
}

/* ---------- 4. the 7 raw features of one 96 kHz capture: rms, peak, kurt, crest, 3 band RMS (g) ---------- */
static void mg_features(const double *g /* MG_N_ADC values */, double raw[7])
{
    static double y[MG_N], ext[MG_EXT];
    static mg_c z[MG_M], Z[MG_M];
    if (!mg_w_ready) {
        for (long k = 0; k < MG_N; k++) { mg_w[k].re = cos(2.0 * MG_PI * (double)k / MG_N); mg_w[k].im = -sin(2.0 * MG_PI * (double)k / MG_N); }
        mg_w_ready = 1;
    }
    double mean = 0.0;
    for (long i = 0; i < MG_N_ADC; i++) mean += g[i];
    mean /= MG_N_ADC;
    mg_resample(g, mean, y);
    mg_lowpass(y, ext);

    const double *x = ext + MG_PADLEN;
    double *d = y;                               /* y is free again */
    mean = 0.0;
    for (long i = 0; i < MG_N; i++) mean += x[i];
    mean /= MG_N;
    double s2 = 0.0, s4 = 0.0, peak = 0.0;
    for (long i = 0; i < MG_N; i++) {
        d[i] = x[i] - mean;
        double q = d[i] * d[i];
        s2 += q;
        s4 += q * q;
        if (fabs(d[i]) > peak) peak = fabs(d[i]);
    }
    double rms = sqrt(s2 / MG_N);
    raw[0] = rms;
    raw[1] = peak;
    raw[2] = (s4 / MG_N) / (rms * rms * rms * rms);
    raw[3] = peak / rms;

    /* real FFT: even samples as the real part, odd ones as the imaginary part, then split */
    for (long i = 0; i < MG_M; i++) { z[i].re = d[2 * i]; z[i].im = d[2 * i + 1]; }
    mg_fft(z, Z, MG_M, 1);
    static const long lo[3] = { MG_BAND_10_1K_LO, MG_BAND_1K_5K_LO, MG_BAND_5K_15K_LO };
    static const long hi[3] = { MG_BAND_10_1K_HI, MG_BAND_1K_5K_HI, MG_BAND_5K_15K_HI };
    for (int b = 0; b < 3; b++) {
        double power = 0.0;
        for (long k = lo[b]; k <= hi[b]; k++) {  /* every band lies below MG_M */
            mg_c a = Z[k], c = Z[MG_M - k], w = mg_w[k];
            double er = 0.5 * (a.re + c.re), ei = 0.5 * (a.im - c.im);       /* even half: (Z[k] + conj Z[M-k]) / 2 */
            double orr = 0.5 * (a.im + c.im), oi = -0.5 * (a.re - c.re);     /* odd half:  (Z[k] - conj Z[M-k]) / 2i */
            double re = er + w.re * orr - w.im * oi, im = ei + w.re * oi + w.im * orr;
            power += re * re + im * im;
        }
        raw[4 + b] = sqrt(2.0 * power) / MG_N;
    }
}

/* ---------- 5, 7-10. logs, z-scores, score, history, speed -> the 13 network inputs ---------- */
typedef struct {
    int speed;                                   /* 1: the baseline has the ln-rpm term */
    double B[2][7];                              /* intercept, ln-rpm slope */
    double sigma[7];
} mg_baseline;

static void mg_z(const double raw[7], double rpm, const mg_baseline *b, double z[7])
{
    static const int take_log[7] = { 1, 1, 0, 0, 1, 1, 1 };
    for (int j = 0; j < 7; j++) {
        double f = take_log[j] ? log(raw[j]) : raw[j];
        double fit = b->B[0][j] + (b->speed ? b->B[1][j] * log(rpm) : 0.0);
        z[j] = (f - fit) / b->sigma[j];
    }
}

/* z_prev: the z of the rows before this one since the baseline start, oldest first (n_prev of them, at most 3 used).
 * x: the 13 inputs, slog'ed and rounded to float as the pipeline stores them. Returns the detector score s. */
static double mg_inputs(const double z[7], double z_prev[][7], int n_prev, double rpm, double x[13])
{
    static const int hist[4] = { 0, 5, 6, 2 };   /* rms, band_1k_5k, band_5k_15k, kurt */
    int first = n_prev > MG_HIST - 1 ? n_prev - (MG_HIST - 1) : 0;
    double s = 0.0, v[13];
    for (int j = 0; j < 7; j++) { v[j] = z[j]; s += z[j] * z[j]; }
    s = sqrt(s / 7.0);
    v[7] = 3.0 * log(s > 1e-6 ? s : 1e-6);
    for (int h = 0; h < 4; h++) {
        double sum = z[hist[h]];
        for (int r = first; r < n_prev; r++) sum += z_prev[r][hist[h]];
        v[8 + h] = sum / (n_prev - first + 1);
    }
    v[12] = 4.0 * log(rpm / 2000.0);
    for (int i = 0; i < 13; i++) {
        double a = fabs(v[i]) < 1e4 ? fabs(v[i]) : 1e4;
        x[i] = (double)(float)(v[i] > 0 ? log1p(a) : v[i] < 0 ? -log1p(a) : 0.0);
    }
    return s;
}

#endif
