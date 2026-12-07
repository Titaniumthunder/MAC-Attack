/*
 * mv5_pipeline.h: modelV5's host pipeline in C, one measurement at a time: what modelV5/pipeline.py (commission, baseline,
 * rise, running, quietest, louder, network_inputs, status, monitor) gives for all of a machine's measurements so far.
 * Doubles, like NumPy. One source for the ZedBoard, the ZCU104 and the PC tests.
 *
 *   mv5_state m;  mv5_new(&m);                              a new machine: nothing learned yet
 *   mv5_add(&m, features, rpm, network, &r);                one measurement; r tells what it means
 *
 * features: the 7 of one 1.6 s window (mg_features.h / pipeline.window_features: rms, peak, kurtosis, crest, 10-1000 Hz,
 * 1-5 kHz, 5-15 kHz); rpm: 0 or less when it stands still. network: the 12 inputs of config.INPUTS -> its 4 outputs (on the
 * TPU). First the set-up: it keeps the measurements until there are MV5_REF_N of the running machine without a step in them.
 * The larger arrays are static: the boards' programs have a stack of 8 KB. One machine at a time, so nothing overlaps.
 */
#ifndef MV5_PIPELINE_H
#define MV5_PIPELINE_H
#include <math.h>
#include <stdlib.h>
#include <string.h>

/* modelV5/config.py (modelV5/tests/test_board.py checks that they are the same) */
#define MV5_REF_N      100
#define MV5_STEP_D     3.0
#define MV5_RUN_IN     200
#define MV5_QUIET_N    100
#define MV5_QUIET_X    0.7071067811865476
#define MV5_SILENT_X   0.3333333333333333
#define MV5_SLOW_X     0.9
#define MV5_RISE_UNIT  0.1
#define MV5_WARN_K     6
#define MV5_WARN_W     8
#define MV5_WARN_CLEAR 60
#define MV5_FAIL_N     3
#define MV5_HEALTH_MED 9
#define MV5_N_SPANS    3
static const int MV5_SPANS[MV5_N_SPANS] = { 1, 4, 32 };
#define MV5_N_RISE     4                          /* RISE_FEATURES: rms, 10-1000 Hz, 1-5 kHz, 5-15 kHz */
static const int MV5_RISE[MV5_N_RISE] = { 0, 4, 5, 6 };                      /* of the 7 features */
static const int MV5_STEP[2] = { 0, 2 };          /* the rises that a step is looked for in: rms, 1-5 kHz */
#define MV5_N_IN       (MV5_N_SPANS * MV5_N_RISE)

#ifndef MV5_ROWS
#define MV5_ROWS       50000                      /* measurements it keeps during the set-up (10 days at one every 18 s) */
#endif

typedef struct { double rms, ln_speed, ln[MV5_N_RISE]; } mv5_row;

typedef struct {
    /* the set-up: the measurements since it (last) started, oldest first */
    int ready, restarts;
    long n;
    mv5_row row[MV5_ROWS];
    /* the healthy level: ln(feature) = b0 + b1 ln(rpm), without b1 if the speed did not vary */
    int speed;
    double b0[MV5_N_RISE], b1[MV5_N_RISE], slowest;
    /* the measurements that count (pipeline.running): their rise, the last MV5_QUIET_N, number k at k % MV5_QUIET_N */
    long count;
    double rise[MV5_QUIET_N][MV5_N_RISE];
    double m0[MV5_N_RISE], quiet[MV5_N_RISE];     /* quietest(): the set-up's median, the lowest change since (ln) */
    /* status() */
    double health[MV5_HEALTH_MED], shown;
    int n_health, recent[MV5_WARN_W], n_recent, quiet_run, fault_run, warn, fail;
} mv5_state;

enum { MV5_LEARNING, MV5_LEARNED, MV5_STATUS, MV5_FULL };    /* set-up going on; done with this one; a status; too many */

typedef struct {
    int state, counts, level;                     /* level: -1 no reading, 0 Normal, 1 Anomaly, 2 Warning, 3 Failing */
    double health, x[MV5_N_IN], out[4];           /* health shown; of a measurement that counts: the network's inputs, outputs */
} mv5_result;

typedef void (*mv5_network)(const double x[MV5_N_IN], double out[4]);

static void mv5_new(mv5_state *m) { memset(m, 0, sizeof *m); }

static int mv5_cmp(const void *a, const void *b)
{
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}

static double mv5_median(const double *v, int n)  /* of the numbers among them (pandas skips NaN) */
{
    static double t[MV5_REF_N > MV5_QUIET_N ? MV5_REF_N : MV5_QUIET_N];
    int k = 0;
    for (int i = 0; i < n; i++) if (!isnan(v[i])) t[k++] = v[i];
    if (!k) return NAN;
    qsort(t, (size_t)k, sizeof *t, mv5_cmp);
    return k % 2 ? t[k / 2] : (t[k / 2 - 1] + t[k / 2]) / 2.0;
}

static int mv5_numbers(const double v[MV5_N_RISE])
{
    for (int j = 0; j < MV5_N_RISE; j++) if (!isfinite(v[j])) return 0;
    return 1;
}

/* pipeline.rise(): ln(reading / healthy level at this speed) */
static void mv5_rise(const mv5_state *m, const mv5_row *w, double R[MV5_N_RISE])
{
    double x = w->ln_speed, low = log(MV5_SLOW_X) + m->slowest;
    if (!(x > low)) x = low;
    for (int j = 0; j < MV5_N_RISE; j++) R[j] = w->ln[j] - (m->b0[j] + (m->speed ? m->b1[j] * x : 0.0));
}

/* pipeline.baseline() on the set-up's measurements ref[0..MV5_REF_N-1] */
static void mv5_fit(mv5_state *m, const long ref[MV5_REF_N])
{
    static double x[MV5_REF_N];
    double mx = 0.0, sxx = 0.0;
    m->slowest = INFINITY;
    for (int i = 0; i < MV5_REF_N; i++) {
        x[i] = m->row[ref[i]].ln_speed;
        mx += x[i];
        if (x[i] < m->slowest) m->slowest = x[i];
    }
    mx /= MV5_REF_N;
    for (int i = 0; i < MV5_REF_N; i++) sxx += (x[i] - mx) * (x[i] - mx);
    m->speed = sqrt(sxx / (MV5_REF_N - 1)) > 0.02;
    for (int j = 0; j < MV5_N_RISE; j++) {
        double my = 0.0, sxy = 0.0;
        for (int i = 0; i < MV5_REF_N; i++) my += m->row[ref[i]].ln[j];
        my /= MV5_REF_N;
        for (int i = 0; i < MV5_REF_N; i++) sxy += (x[i] - mx) * (m->row[ref[i]].ln[j] - my);
        m->b1[j] = m->speed ? sxy / sxx : 0.0;
        m->b0[j] = my - m->b1[j] * mx;
    }
}

/* commission()'s step test: the largest mean shift (in within-sigmas) of the rms or 1-5 kHz rise inside the set-up, and where */
static double mv5_step(const mv5_state *m, const long ref[MV5_REF_N], int *at)
{
    double best = -1.0;
    for (int w = 0; w < 2; w++) {
        static double r[MV5_REF_N];
        double R[MV5_N_RISE];
        for (int i = 0; i < MV5_REF_N; i++) { mv5_rise(m, &m->row[ref[i]], R); r[i] = R[MV5_STEP[w]]; }
        for (int k = 20; k <= 80; k++) {
            double a = 0.0, b = 0.0, v = 0.0;
            for (int i = 0; i < MV5_REF_N; i++) { if (i < k) a += r[i]; else b += r[i]; }
            a /= k; b /= MV5_REF_N - k;
            for (int i = 0; i < MV5_REF_N; i++) { double d = r[i] - (i < k ? a : b); v += d * d; }
            double D = fabs(b - a) / sqrt(v / MV5_REF_N);
            if (D > best) { best = D; *at = k; }
        }
    }
    return best;
}

/* pipeline.status() for one more measurement, and the health % shown */
static void mv5_status(mv5_state *m, const double out[4], mv5_result *r)
{
    int call = 0, bad, sum = 0;
    for (int j = 1; j < 3; j++) if (out[j] > out[call]) call = j;
    bad = call != 0;
    if (m->n_recent < MV5_WARN_W) m->recent[m->n_recent++] = bad;
    else { memmove(m->recent, m->recent + 1, sizeof(int) * (MV5_WARN_W - 1)); m->recent[MV5_WARN_W - 1] = bad; }
    for (int i = 0; i < m->n_recent; i++) sum += m->recent[i];
    m->quiet_run = bad ? 0 : m->quiet_run + 1;
    m->warn = sum >= MV5_WARN_K || (m->warn && m->quiet_run < MV5_WARN_CLEAR);
    m->fault_run = call == 2 ? m->fault_run + 1 : 0;
    m->fail = m->fail || m->fault_run >= MV5_FAIL_N;
    r->level = m->fail ? 3 : m->warn ? 2 : bad ? 1 : 0;

    double h = 100.0 / (1.0 + exp(-out[3])), med;
    if (m->n_health < MV5_HEALTH_MED) m->health[m->n_health++] = h;
    else { memmove(m->health, m->health + 1, sizeof(double) * (MV5_HEALTH_MED - 1)); m->health[MV5_HEALTH_MED - 1] = h; }
    med = mv5_median(m->health, m->n_health);
    m->shown = fmin(m->shown, med);               /* infinite until the first one */
}

/* pipeline.monitor() for one more measurement after the set-up */
static void mv5_measure(mv5_state *m, const mv5_row *w, mv5_network network, mv5_result *r)
{
    static double v[MV5_QUIET_N];
    double R[MV5_N_RISE];
    mv5_rise(m, w, R);
    int ok = R[0] > log(MV5_SILENT_X) && w->ln_speed > log(MV5_SILENT_X) + m->slowest && mv5_numbers(R);    /* running() */
    r->state = MV5_STATUS;
    r->counts = ok;
    if (!ok) {
        r->level = m->fail ? 3 : -1;              /* switching a failing machine off must not hide it */
        r->health = m->shown < INFINITY ? m->shown : 100.0;
        return;
    }
    long k = m->count++;                          /* its number among those that count */
    memcpy(m->rise[k % MV5_QUIET_N], R, sizeof R);
    if (k >= MV5_REF_N && k < MV5_REF_N + MV5_RUN_IN)                     /* quietest(): running in */
        for (int j = 0; j < MV5_N_RISE; j++) {
            for (int i = 0; i < MV5_QUIET_N; i++) v[i] = m->rise[i][j];
            double change = mv5_median(v, MV5_QUIET_N) - m->m0[j];
            if (change < m->quiet[j]) m->quiet[j] = change;
        }
    for (int p = 0; p < MV5_N_SPANS; p++)         /* louder(), network_inputs() */
        for (int j = 0; j < MV5_N_RISE; j++) {
            double sum = 0.0, q = m->quiet[j], L;
            for (int i = 0; i < MV5_SPANS[p]; i++) sum += m->rise[(k - i) % MV5_QUIET_N][j];
            if (q < log(MV5_QUIET_X)) q = log(MV5_QUIET_X);
            L = (sum / MV5_SPANS[p] - q) / MV5_RISE_UNIT;
            double a = fabs(L) < 1e4 ? fabs(L) : 1e4;
            r->x[p * MV5_N_RISE + j] = (double)(float)(L > 0.0 ? log1p(a) : L < 0.0 ? -log1p(a) : 0.0);
        }
    network(r->x, r->out);
    mv5_status(m, r->out, r);
    r->health = m->shown;
}

/* commission(): 1 when the set-up is done, with its last measurement's row in *last */
static int mv5_learn(mv5_state *m, long *last)
{
    static double rms[MV5_REF_N], speed[MV5_REF_N], v[MV5_REF_N];
    static long ref[MV5_REF_N];
    for (;;) {
        double R[MV5_N_RISE];
        int n = 0, at = 0;
        if (m->n < MV5_REF_N) return 0;
        for (int i = 0; i < MV5_REF_N; i++) { rms[i] = m->row[i].rms; speed[i] = m->row[i].ln_speed; }
        double rms_ok = MV5_SILENT_X * mv5_median(rms, MV5_REF_N), speed_ok = log(MV5_SILENT_X) + mv5_median(speed, MV5_REF_N);
        for (long i = 0; i < m->n && n < MV5_REF_N; i++)
            if (m->row[i].rms > rms_ok && m->row[i].ln_speed > speed_ok && mv5_numbers(m->row[i].ln)) ref[n++] = i;
        if (n < MV5_REF_N) return 0;
        mv5_fit(m, ref);
        if (mv5_step(m, ref, &at) <= MV5_STEP_D) {
            m->ready = 1;
            m->count = 0;
            for (int i = 0; i < MV5_REF_N; i++) {        /* the set-up's measurements are the first that count */
                mv5_rise(m, &m->row[ref[i]], R);
                memcpy(m->rise[m->count++ % MV5_QUIET_N], R, sizeof R);
            }
            for (int j = 0; j < MV5_N_RISE; j++) {
                for (int i = 0; i < MV5_REF_N; i++) v[i] = m->rise[i][j];
                m->m0[j] = mv5_median(v, MV5_REF_N);
                m->quiet[j] = 0.0;
            }
            m->shown = INFINITY;
            *last = ref[MV5_REF_N - 1];
            return 1;
        }
        long from = ref[at];                             /* its sound changed there: a new set-up from there on */
        memmove(m->row, m->row + from, sizeof(mv5_row) * (size_t)(m->n - from));
        m->n -= from;
        m->restarts++;
    }
}

static void mv5_add(mv5_state *m, const double features[7], double rpm, mv5_network network, mv5_result *r)
{
    mv5_row w;
    w.rms = features[0];
    w.ln_speed = rpm > 0.0 ? log(rpm) : -INFINITY;
    for (int j = 0; j < MV5_N_RISE; j++) w.ln[j] = log(features[MV5_RISE[j]]);
    memset(r, 0, sizeof *r);
    r->health = 100.0;
    if (m->ready) { mv5_measure(m, &w, network, r); return; }
    r->state = MV5_FULL;
    if (m->n >= MV5_ROWS) return;
    m->row[m->n++] = w;
    r->state = MV5_LEARNING;
    long last;
    if (!mv5_learn(m, &last)) return;
    r->state = MV5_LEARNED;
    for (long i = last + 1; i < m->n; i++) mv5_measure(m, &m->row[i], network, r);   /* (only after a restarted set-up) */
}

#endif
