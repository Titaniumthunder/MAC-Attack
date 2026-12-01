#include "adxl345.h"
#include <string.h>

#define CMD_READ  0x80u
#define CMD_MULTI 0x40u
#define IDLE_POLL_US   100u
#define IDLE_POLL_MAX  200u     /* 20 ms without a sample: at 3,200 samples/s the sensor is not running */

/* One transaction; the 5 us FIFO gap is kept after a data read before anything else is sent */
static int xfer(adxl345 *d, const uint8_t *tx, uint8_t *rx, unsigned n)
{
    if (d->after_data) {
        d->port.delay_us(d->port.ctx, ADXL345_FIFO_GAP_US);
        d->after_data = 0;
    }
    return d->port.xfer(d->port.ctx, tx, rx, n) ? ADXL345_ERR_BUS : ADXL345_OK;
}

static int write_reg(adxl345 *d, uint8_t reg, uint8_t val)
{
    uint8_t tx[2] = { (uint8_t)(reg & 0x3Fu), val }, rx[2];
    return xfer(d, tx, rx, 2);
}

/* n = 1 .. 6 bytes from reg; more than one byte sets the multiple-byte bit so the address steps on */
static int read_regs(adxl345 *d, uint8_t reg, uint8_t *out, unsigned n)
{
    uint8_t tx[7] = { 0 }, rx[7];
    tx[0] = (uint8_t)(CMD_READ | (n > 1 ? CMD_MULTI : 0u) | (reg & 0x3Fu));
    int r = xfer(d, tx, rx, n + 1);
    if (r) return r;
    memcpy(out, rx + 1, n);
    return ADXL345_OK;
}

int adxl345_init(adxl345 *d, const adxl345_port *port)
{
    static const uint8_t cfg[][2] = {
        { ADXL345_REG_BW_RATE, ADXL345_BW_RATE_3200HZ },
        { ADXL345_REG_DATA_FORMAT, ADXL345_DATA_FORMAT_VAL },
        { ADXL345_REG_FIFO_CTL, 0x00 },                      /* bypass, then stream: switching modes empties the FIFO [datasheet?] */
        { ADXL345_REG_FIFO_CTL, ADXL345_FIFO_CTL_VAL },
        { ADXL345_REG_POWER_CTL, ADXL345_POWER_CTL_MEAS },
    };
    static const uint8_t check[][2] = {
        { ADXL345_REG_BW_RATE, ADXL345_BW_RATE_3200HZ }, { ADXL345_REG_DATA_FORMAT, ADXL345_DATA_FORMAT_VAL },
        { ADXL345_REG_FIFO_CTL, ADXL345_FIFO_CTL_VAL }, { ADXL345_REG_POWER_CTL, ADXL345_POWER_CTL_MEAS },
    };
    uint8_t v;
    int r;
    memset(d, 0, sizeof *d);
    d->port = *port;
    if ((r = read_regs(d, ADXL345_REG_DEVID, &d->devid, 1))) return r;
    if (d->devid != ADXL345_DEVID) return ADXL345_ERR_ID;     /* nothing is written to a device that is not an ADXL345 */
    for (unsigned i = 0; i < sizeof cfg / sizeof cfg[0]; i++)
        if ((r = write_reg(d, cfg[i][0], cfg[i][1]))) return r;
    for (unsigned i = 0; i < sizeof check / sizeof check[0]; i++) {
        if ((r = read_regs(d, check[i][0], &v, 1))) return r;
        if (v != check[i][1]) return ADXL345_ERR_VERIFY;
    }
    return ADXL345_OK;
}

int adxl345_fifo_entries(adxl345 *d, unsigned *entries)
{
    uint8_t v;
    int r = read_regs(d, ADXL345_REG_FIFO_STATUS, &v, 1);
    if (!r) *entries = v & 0x3Fu;
    return r;
}

int adxl345_read_sample(adxl345 *d, adxl345_sample *s)
{
    uint8_t b[6];
    int r = read_regs(d, ADXL345_REG_DATAX0, b, 6);
    d->after_data = 1;
    if (r) return r;
    s->x = (int16_t)(((uint16_t)b[1] << 8) | b[0]);          /* little-endian, two's complement */
    s->y = (int16_t)(((uint16_t)b[3] << 8) | b[2]);
    s->z = (int16_t)(((uint16_t)b[5] << 8) | b[4]);
    return ADXL345_OK;
}

int adxl345_read_window(adxl345 *d, adxl345_sample *buf, unsigned n)
{
    unsigned got = 0, idle = 0, e;
    int r;
    while (got < n) {
        if ((r = adxl345_fifo_entries(d, &e))) return r;
        if (e >= ADXL345_FIFO_DEPTH) d->lost_events++;       /* full: the next sample overwrites the oldest */
        if (e == 0) {
            if (++idle > IDLE_POLL_MAX) return ADXL345_ERR_TIMEOUT;
            d->port.delay_us(d->port.ctx, IDLE_POLL_US);
            continue;
        }
        idle = 0;
        for (; e > 0 && got < n; e--, got++)
            if ((r = adxl345_read_sample(d, &buf[got]))) return r;
    }
    return ADXL345_OK;
}

const char *adxl345_strerror(int err)
{
    switch (err) {
    case ADXL345_OK:          return "ok";
    case ADXL345_ERR_BUS:     return "SPI transfer failed";
    case ADXL345_ERR_ID:      return "DEVID is not 0xE5: no ADXL345 answering (wiring, chip select, SPI mode?)";
    case ADXL345_ERR_VERIFY:  return "a configuration register did not read back what was written";
    case ADXL345_ERR_TIMEOUT: return "no samples arrived (sensor not measuring?)";
    default:                  return "unknown error";
    }
}
