/*
 * sensor_test.c: bare-metal test of the two sensor interfaces of the ZCU104 build (Cortex-A53, standalone BSP).
 *
 * Prints the ADXL345's DEVID (0xE5), then once a second: the measured sample rate, the RMS of each axis in g and the
 * Hall sensor's RPM. The RMS includes the constant part (gravity on the axis that points up), it is not a vibration
 * level until the mean is taken off: that comes with the feature computation, later.
 *
 * SPI: the AXI Quad SPI (XSpi, polled, SPI mode 3, manual slave select = chip select held low for the whole transfer).
 * Hall: the AXI Timer in capture mode, read straight from its registers (xtmrctr_l.h).
 * The flags come from sdk_build.tcl: HALL_TIMER_BASE, HALL_TIMER_HZ, ADXL_SPI_DEVICE_ID (and TPU_BASE for the others).
 * Output: the board's USB-UART, 115200 8N1.
 */
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <math.h>
#include "xparameters.h"
#include "xspi.h"
#include "xtmrctr_l.h"
#include "xtime_l.h"
#include "adxl345.h"
#include "hall.h"

#ifndef HALL_TIMER_BASE
#error "HALL_TIMER_BASE is not defined: build with sdk_build.tcl (it takes the address from zcu104_map.tcl)"
#endif
#ifndef HALL_TIMER_HZ
#error "HALL_TIMER_HZ is not defined: build with sdk_build.tcl"
#endif
#ifndef ADXL_SPI_DEVICE_ID
#error "ADXL_SPI_DEVICE_ID is not defined: build with sdk_build.tcl (it finds the XPAR_..._DEVICE_ID macro)"
#endif

#define WINDOW 8u           /* samples per drain: 2.5 ms at 3,200 Hz, so the Hall capture is polled well before the next pulse */

static XSpi spi;

static void us_wait(void *ctx, unsigned us)
{
    (void)ctx;
    XTime t0, t;
    XTime_GetTime(&t0);
    do XTime_GetTime(&t); while ((t - t0) * 1000000ull < (XTime)us * COUNTS_PER_SECOND);
}

static int spi_xfer(void *ctx, const uint8_t *tx, uint8_t *rx, unsigned n)
{
    (void)ctx;
    uint8_t t[16];                           /* XSpi_Transfer wants a writable tx buffer */
    if (n > sizeof t) return -1;
    memcpy(t, tx, n);
    return XSpi_Transfer(&spi, t, rx, n) == XST_SUCCESS ? 0 : -1;
}

static int hall_capture(void *ctx, uint32_t *v)
{
    (void)ctx;
    uint32_t csr = XTmrCtr_ReadReg(HALL_TIMER_BASE, 0, XTC_TCSR_OFFSET);
    if (!(csr & XTC_CSR_INT_OCCURED_MASK)) return 0;            /* TINT: a capture happened */
    XTmrCtr_WriteReg(HALL_TIMER_BASE, 0, XTC_TCSR_OFFSET, csr);  /* write 1 to TINT clears it; the other bits are written back as they were */
    *v = XTmrCtr_ReadReg(HALL_TIMER_BASE, 0, XTC_TLR_OFFSET);    /* cleared first: a pulse between the two just reads the same value again */
    return 1;
}

static uint32_t hall_now(void *ctx)
{
    (void)ctx;
    return XTmrCtr_ReadReg(HALL_TIMER_BASE, 0, XTC_TCR_OFFSET);
}

int main(void)
{
    printf("\r\n==================================================================\r\n");
    printf(" ZCU104 sensor test: ADXL345 (SPI) and Hall sensor (AXI Timer capture)\r\n");
    printf("==================================================================\r\n");

    /* Hall timer: capture mode, external capture on, auto reload/hold = 1 (every pulse overwrites TLR), counter on */
    XTmrCtr_WriteReg(HALL_TIMER_BASE, 0, XTC_TCSR_OFFSET,
                     XTC_CSR_CAPTURE_MODE_MASK | XTC_CSR_EXT_CAPTURE_MASK | XTC_CSR_AUTO_RELOAD_MASK | XTC_CSR_ENABLE_TMR_MASK);
    hall_port hp = { hall_capture, hall_now, NULL, HALL_TIMER_HZ };
    hall hl;
    hall_init(&hl, &hp);

    /* SPI: master, mode 3 (clock idle high, data on the second edge), manual slave select, polled */
    XSpi_Config *cfg = XSpi_LookupConfig(ADXL_SPI_DEVICE_ID);
    if (cfg == NULL || XSpi_CfgInitialize(&spi, cfg, cfg->BaseAddress) != XST_SUCCESS) {
        printf("FAIL  SPI controller not found (device ID %d): check ADXL_SPI_DEVICE_ID against xparameters.h\r\n", (int)ADXL_SPI_DEVICE_ID);
        return 1;
    }
    XSpi_SetOptions(&spi, XSP_MASTER_OPTION | XSP_MANUAL_SSELECT_OPTION | XSP_CLK_ACTIVE_LOW_OPTION | XSP_CLK_PHASE_1_OPTION);
    XSpi_SetSlaveSelect(&spi, 0x01);
    XSpi_Start(&spi);
    XSpi_IntrGlobalDisable(&spi);

    adxl345 dev;
    adxl345_port ap = { spi_xfer, us_wait, NULL };
    int r = adxl345_init(&dev, &ap);
    if (r == ADXL345_ERR_ID) {
        printf("FAIL  ADXL345 DEVID read 0x%02X, expected 0xE5: %s\r\n", dev.devid, adxl345_strerror(r));
        return 1;
    }
    if (r) { printf("FAIL  ADXL345 init: %s\r\n", adxl345_strerror(r)); return 1; }
    printf("PASS  ADXL345 DEVID 0x%02X, configured 3,200 Hz, +/-16 g full resolution, FIFO stream mode\r\n", dev.devid);
    printf(" (SCK is set by the block design: 100 MHz / 32 = 3.125 MHz)\r\n\r\n");

    for (unsigned sec = 1;; sec++) {
        double sq[3] = { 0, 0, 0 };
        unsigned long n = 0;
        uint32_t lost0 = dev.lost_events;
        XTime t0, t;
        XTime_GetTime(&t0);
        do {
            adxl345_sample s[WINDOW];
            r = adxl345_read_window(&dev, s, WINDOW);
            if (r) { printf("FAIL  ADXL345 read: %s\r\n", adxl345_strerror(r)); return 1; }
            for (unsigned i = 0; i < WINDOW; i++) {
                double g[3] = { adxl345_to_g(s[i].x), adxl345_to_g(s[i].y), adxl345_to_g(s[i].z) };
                for (int a = 0; a < 3; a++) sq[a] += g[a] * g[a];
            }
            n += WINDOW;
            hall_poll(&hl);
            XTime_GetTime(&t);
        } while ((t - t0) < COUNTS_PER_SECOND);
        double secs = (double)(t - t0) / COUNTS_PER_SECOND;
        printf("t=%3u s  rate %5.0f Hz  rms g: x %6.3f y %6.3f z %6.3f  rpm %5lu  fifo-full events %lu\r\n", sec,
               n / secs, sqrt(sq[0] / n), sqrt(sq[1] / n), sqrt(sq[2] / n), (unsigned long)hall_rpm(&hl),
               (unsigned long)(dev.lost_events - lost0));
    }
}
