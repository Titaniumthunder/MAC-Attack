/*
 * sensor_test.c: bare-metal check of the sensor build, the same program for the ZedBoard and the ZCU104. Captures one
 * 1.6 s window again and again and prints what came from the AD7988-1 and the Hall sensor. Output: the board's
 * USB-UART, 115200 8N1.
 */
#include <stdio.h>
#include <math.h>
#include "sensor_io.h"

/* for the printed volts and g only (the model compares with its own baseline): measure both and correct them */
#ifndef ADC_VREF
#define ADC_VREF 5.0
#endif
#ifndef SENSOR_VDD
#define SENSOR_VDD 5.0
#endif
#ifndef SENSOR_TEST_ROUNDS
#define SENSOR_TEST_ROUNDS 0            /* 0 = for ever */
#endif

static uint16_t w[ADC_N];

int main(void)
{
    printf("\r\n=== sensor test: AD7988-1 at %u samples/s, %u samples a window; Hall RPM ===\r\n", ADC_FS, ADC_N);
    for (unsigned k = 1; !SENSOR_TEST_ROUNDS || k <= SENSOR_TEST_ROUNDS; k++) {
        uint32_t rpm;
        XTime t0, t1;
        XTime_GetTime(&t0);
        const char *why = sensor_capture(w, &rpm);
        XTime_GetTime(&t1);
        if (why) { printf("FAIL  %s\r\n", why); return 1; }
        unsigned lo = 0xFFFFu, hi = 0;
        double sum = 0, sq = 0;
        for (unsigned i = 0; i < ADC_N; i++) {
            if (w[i] < lo) lo = w[i];
            if (w[i] > hi) hi = w[i];
            sum += w[i];
        }
        double mean = sum / ADC_N;
        for (unsigned i = 0; i < ADC_N; i++) sq += (w[i] - mean) * (w[i] - mean);
        double volts = (mean + 0.5) * ADC_VREF / 65536.0;
        double rms_g = sqrt(sq / ADC_N) * ADC_VREF / 65536.0 / (0.020 * SENSOR_VDD / 5.0);
        printf("window %u: %.2f s  codes %u..%u  mean %.0f = %.3f V  rms %.3f g  rpm %u\r\n", k,
               (double)(t1 - t0) / COUNTS_PER_SECOND, lo, hi, mean, volts, rms_g, (unsigned)rpm);
        if (lo == hi) printf("      every code is %u: SDO never changes (ADC unpowered, unplugged or wired wrong)\r\n", lo);
    }
    return 0;
}
