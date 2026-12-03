/*
 * pc_sensor_model.c: the capture block's registers and the Hall timer as a small C model, for running the board
 * programs on a PC (linked with pc_tpu_model.c, built with -DPC_SENSOR). It is NOT the RTL (fpga_zed/sim_capture
 * simulates that); it lets the C code and the PC side be tested end to end. Environment:
 *   FAKE_WINDOW     files of 153,600 uint16 little-endian codes, ':' separated; each capture takes the next one
 *   FAKE_RPM        shaft speed of the Hall pulses (default 1800; 0 = no pulses)
 *   FAKE_CAPTURE_MS how long a capture takes (default 1600)
 *   FAKE_NO_ADC     set: nothing answers at the capture block's address
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "xtime_l.h"

#if !defined(PC_ADC_BASE) || !defined(PC_TMR_BASE)
#error "PC_ADC_BASE and PC_TMR_BASE"
#endif
#define N 153600u

static uint16_t window[N];
static unsigned captures;
static XTime started, hall_seen;
static int running;

static double env(const char *name, double fallback) { const char *v = getenv(name); return v ? atof(v) : fallback; }

static void load_next(void)
{
    const char *list = getenv("FAKE_WINDOW");
    char path[1024];
    if (!list) { fprintf(stderr, "pc_sensor_model: set FAKE_WINDOW\n"); exit(2); }
    unsigned files = 1;
    for (const char *p = list; *p; p++) files += *p == ':';
    const char *p = list;
    for (unsigned k = captures % files; k; k--) p = strchr(p, ':') + 1;
    snprintf(path, sizeof path, "%.*s", (int)strcspn(p, ":"), p);
    FILE *f = fopen(path, "rb");
    unsigned char b[2];
    unsigned n = 0;
    while (f && n < N && fread(b, 1, 2, f) == 2) window[n++] = (uint16_t)(b[0] | (b[1] << 8));
    if (n != N) { fprintf(stderr, "pc_sensor_model: %s does not hold %u codes\n", path, N); exit(2); }
    fclose(f);
    captures++;
}

static int done(void)
{
    XTime t;
    XTime_GetTime(&t);
    return (double)(t - started) >= env("FAKE_CAPTURE_MS", 1600) * (COUNTS_PER_SECOND / 1000.0);
}

/* pulses at whole multiples of the period of the 100 MHz count, so every capture value is exact */
static XTime last_pulse(void)
{
    double rpm = env("FAKE_RPM", 1800);
    XTime t;
    XTime_GetTime(&t);
    if (rpm <= 0) return 0;
    XTime period = (XTime)(60.0 * COUNTS_PER_SECOND / rpm + 0.5);
    return t - t % period;
}

int pc_sensor_read(uintptr_t addr, uint32_t *v)
{
    if (addr >= PC_ADC_BASE && addr < PC_ADC_BASE + 0x100000u) {
        uint32_t off = (uint32_t)(addr - PC_ADC_BASE);
        if (getenv("FAKE_NO_ADC")) *v = 0xFFFFFFFFu;
        else if (off >= 0x80000u) { uint32_t k = (off - 0x80000u) / 4u; *v = k < N / 2u ? window[2 * k] | ((uint32_t)window[2 * k + 1] << 16) : 0; }
        else if (off == 0x04u) *v = !running ? 0u : done() ? 2u : 1u;
        else if (off == 0x08u) *v = running && done() ? N : 0u;
        else if (off == 0x0Cu) *v = 0x41444331u;
        else if (off == 0x10u) *v = N;
        else if (off == 0x14u) *v = 96000u;
        else *v = 0;
        return 1;
    }
    if (addr >= PC_TMR_BASE && addr < PC_TMR_BASE + 0x20u) {
        uint32_t off = (uint32_t)(addr - PC_TMR_BASE);
        XTime t;
        XTime_GetTime(&t);
        if (off == 0x0u) *v = 0x99u | (last_pulse() != hall_seen ? 0x100u : 0u);
        else if (off == 0x4u) *v = (uint32_t)last_pulse();
        else *v = (uint32_t)t;
        return 1;
    }
    return 0;
}

int pc_sensor_write(uintptr_t addr, uint32_t d)
{
    if (addr == PC_ADC_BASE) {
        if (d & 1u) { load_next(); XTime_GetTime(&started); running = 1; }
        return 1;
    }
    if (addr == PC_TMR_BASE) {
        if (d & 0x100u) hall_seen = last_pulse();
        return 1;
    }
    return 0;
}
