/*
 * sensor_io.h: the two sensors as the ARM reads them, the same on the ZedBoard and the ZCU104: the AD7988-1 capture
 * block (../ad7988_capture.v) and the Hall sensor on an AXI Timer's capture input (hall.c). The sensor builds'
 * sdk scripts pass -DADC_BASE, -DHALL_TIMER_BASE and -DHALL_TIMER_HZ. Reading an address that the loaded bitstream
 * does not have stops the program, so only a program built for a sensor bitstream may include this.
 */
#ifndef SENSOR_IO_H
#define SENSOR_IO_H
#include <stddef.h>
#include <stdint.h>
#include "xil_io.h"
#include "xtime_l.h"
#include "hall.h"

#if !defined(ADC_BASE) || !defined(HALL_TIMER_BASE) || !defined(HALL_TIMER_HZ)
#error "ADC_BASE, HALL_TIMER_BASE and HALL_TIMER_HZ come from the sensor build's sdk script"
#endif

#define ADC_CTRL    0x00000u
#define ADC_STATUS  0x00004u
#define ADC_COUNT   0x00008u
#define ADC_ID      0x0000Cu
#define ADC_NSAMP   0x00010u
#define ADC_FSREG   0x00014u
#define ADC_WINDOW  0x80000u
#define ADC_ID_VALUE 0x41444331u
#define ADC_DONE    2u
#define ADC_N       153600u             /* samples per window: 1.6 s */
#define ADC_FS      96000u

/* AXI Timer, timer 0 (PG079) */
#define TMR_TCSR    0x0u
#define TMR_TLR     0x4u
#define TMR_TCR     0x8u
#define TCSR_RUN    (0x01u /* capture mode */ | 0x08u /* external capture */ | 0x10u /* overwrite TLR */ | 0x80u /* enable */)
#define TCSR_TINT   0x100u              /* a capture happened; write 1 to clear */

static int sensor_hall_capture(void *ctx, uint32_t *v)
{
    (void)ctx;
    uint32_t csr = Xil_In32(HALL_TIMER_BASE + TMR_TCSR);
    if (!(csr & TCSR_TINT)) return 0;
    Xil_Out32(HALL_TIMER_BASE + TMR_TCSR, csr);          /* cleared first: a pulse in between reads the same value again */
    *v = Xil_In32(HALL_TIMER_BASE + TMR_TLR);
    return 1;
}

static uint32_t sensor_hall_now(void *ctx)
{
    (void)ctx;
    return Xil_In32(HALL_TIMER_BASE + TMR_TCR);
}

/* One window and the shaft speed during it (0 = fewer than two Hall pulses). NULL, or why it failed. */
static const char *sensor_capture(uint16_t w[ADC_N], uint32_t *rpm)
{
    if (Xil_In32(ADC_BASE + ADC_ID) != ADC_ID_VALUE) return "no capture block at ADC_BASE (wrong bitstream?)";
    if (Xil_In32(ADC_BASE + ADC_NSAMP) != ADC_N || Xil_In32(ADC_BASE + ADC_FSREG) != ADC_FS) return "capture block built with another window or rate";

    /* the Hall state starts fresh each time: whatever the timer latched while nobody polled it is stale */
    hall h;
    hall_port p = { sensor_hall_capture, sensor_hall_now, NULL, HALL_TIMER_HZ };
    Xil_Out32(HALL_TIMER_BASE + TMR_TCSR, TCSR_RUN | TCSR_TINT);
    hall_init(&h, &p);

    XTime t0, t;
    XTime_GetTime(&t0);
    Xil_Out32(ADC_BASE + ADC_CTRL, 1u);
    while (!(Xil_In32(ADC_BASE + ADC_STATUS) & ADC_DONE)) {
        hall_poll(&h);
        XTime_GetTime(&t);
        if (t - t0 > 3ull * COUNTS_PER_SECOND) return "capture did not finish in 3 s";
    }
    *rpm = hall_rpm(&h);
    if (Xil_In32(ADC_BASE + ADC_COUNT) != ADC_N) return "capture block reports a short window";
    for (uint32_t k = 0; k < ADC_N / 2u; k++) {
        uint32_t v = Xil_In32(ADC_BASE + ADC_WINDOW + 4u * k);
        w[2 * k] = (uint16_t)v;
        w[2 * k + 1] = (uint16_t)(v >> 16);
    }
    return NULL;
}

#endif
