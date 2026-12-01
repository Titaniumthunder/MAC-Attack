/*
 * adxl345.h: ADXL345 accelerometer over 4-wire SPI (mode 3), for the ZCU104 sensor test.
 *
 * The driver does not know the SPI controller: it calls the port's xfer(), one call = one chip-select-low transaction
 * of n bytes (n tx bytes out, n rx bytes back). sensor_test.c fills the port with the Xilinx XSpi driver; the PC tests
 * (test/test_adxl345.c) fill it with a fake ADXL345. Written from the datasheet as remembered: the Analog Devices PDF
 * could not be fetched when this was written, so the values marked [datasheet?] below should be checked against it.
 */
#ifndef ADXL345_H
#define ADXL345_H
#include <stdint.h>

/* registers */
#define ADXL345_REG_DEVID       0x00u
#define ADXL345_REG_BW_RATE     0x2Cu
#define ADXL345_REG_POWER_CTL   0x2Du
#define ADXL345_REG_INT_SOURCE  0x30u
#define ADXL345_REG_DATA_FORMAT 0x31u
#define ADXL345_REG_DATAX0      0x32u   /* DATAX0 .. DATAZ1 = 0x32 .. 0x37 */
#define ADXL345_REG_FIFO_CTL    0x38u
#define ADXL345_REG_FIFO_STATUS 0x39u

#define ADXL345_DEVID           0xE5u
#define ADXL345_BW_RATE_3200HZ  0x0Fu   /* output data rate 3,200 Hz, normal power [datasheet?] */
#define ADXL345_DATA_FORMAT_VAL 0x0Bu   /* 4-wire SPI, full resolution (3.9 mg/LSB), +/-16 g [datasheet?] */
#define ADXL345_FIFO_WATERMARK  16u
#define ADXL345_FIFO_CTL_VAL    (0x80u | ADXL345_FIFO_WATERMARK)   /* stream mode, 16 samples */
#define ADXL345_POWER_CTL_MEAS  0x08u
#define ADXL345_FIFO_DEPTH      32u
#define ADXL345_ODR_HZ          3200u
#define ADXL345_G_PER_LSB       0.0039f /* full resolution: 3.9 mg/LSB */

/* The FIFO needs time to move the next entry into the data registers: at least this long between the end of one
 * data read and the start of the next transaction. 5 us [datasheet?]. */
#ifndef ADXL345_FIFO_GAP_US
#define ADXL345_FIFO_GAP_US     5u
#endif

enum { ADXL345_OK = 0, ADXL345_ERR_BUS = -1, ADXL345_ERR_ID = -2, ADXL345_ERR_VERIFY = -3, ADXL345_ERR_TIMEOUT = -4 };

typedef struct {
    int  (*xfer)(void *ctx, const uint8_t *tx, uint8_t *rx, unsigned n);   /* 0 = ok, else a bus error */
    void (*delay_us)(void *ctx, unsigned us);
    void *ctx;
} adxl345_port;

typedef struct {
    adxl345_port port;
    uint8_t  devid;          /* what DEVID read, kept for the error message */
    int      after_data;     /* the last transaction was a data read: the next one waits ADXL345_FIFO_GAP_US */
    uint32_t lost_events;    /* times the FIFO was found full: samples were (probably) overwritten */
} adxl345;

typedef struct { int16_t x, y, z; } adxl345_sample;

/* Checks DEVID, writes the configuration, reads it back. On ADXL345_ERR_ID, d->devid is what was read. */
int adxl345_init(adxl345 *d, const adxl345_port *port);
/* Number of samples waiting in the FIFO (0 .. 32). */
int adxl345_fifo_entries(adxl345 *d, unsigned *entries);
/* Reads the oldest FIFO entry. */
int adxl345_read_sample(adxl345 *d, adxl345_sample *s);
/* Fills buf with n samples in order by draining the FIFO; waits for samples that have not arrived yet. Counts a lost
 * event whenever it finds the FIFO full. ADXL345_ERR_TIMEOUT if the sensor stops delivering. */
int adxl345_read_window(adxl345 *d, adxl345_sample *buf, unsigned n);

static inline float adxl345_to_g(int16_t raw) { return (float)raw * ADXL345_G_PER_LSB; }
const char *adxl345_strerror(int err);

#endif
