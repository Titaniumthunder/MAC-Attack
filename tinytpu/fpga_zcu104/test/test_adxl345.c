/* PC test of sw/adxl345.c against a fake ADXL345 that answers SPI byte transfers. No Xilinx libraries.
 * The fake keeps a clock (bytes take 2.56 us at 3.125 MHz, delay_us adds time), makes samples at 3,200 Hz, keeps a
 * 32-entry stream FIFO that drops the oldest when full, and corrupts a read that starts less than 5 us after the end
 * of the previous data read (counted in .gap_violations): the datasheet's FIFO rule, enforced. */
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include "adxl345.h"

typedef struct {
    uint8_t  reg[0x40];
    int16_t  fx[64], fy[64], fz[64];     /* FIFO as a queue, oldest first */
    unsigned n;
    unsigned next_id;                    /* next generated sample: x = id, y = -id, z = 256 + id */
    double   t_us, last_data_end_us, accum_us, rate_hz;
    int      measuring, fail_xfer;
    unsigned dropped, gap_violations, nwrites;
    struct { uint8_t reg, val; } writes[16];
} fake;

static void push(fake *f, int16_t x, int16_t y, int16_t z)
{
    if (f->n == ADXL345_FIFO_DEPTH) {                  /* full: the oldest goes */
        memmove(f->fx, f->fx + 1, (f->n - 1) * sizeof(int16_t)); memmove(f->fy, f->fy + 1, (f->n - 1) * sizeof(int16_t));
        memmove(f->fz, f->fz + 1, (f->n - 1) * sizeof(int16_t));
        f->n--; f->dropped++; f->reg[ADXL345_REG_INT_SOURCE] |= 1u;   /* overrun */
    }
    f->fx[f->n] = x; f->fy[f->n] = y; f->fz[f->n] = z; f->n++;
}

static void advance(fake *f, double us)
{
    f->t_us += us;
    if (!f->measuring || f->rate_hz <= 0) return;
    f->accum_us += us;
    double period = 1e6 / f->rate_hz;
    while (f->accum_us >= period) {
        f->accum_us -= period;
        push(f, (int16_t)f->next_id, (int16_t)-(int)f->next_id, (int16_t)(256 + f->next_id));
        f->next_id++;
    }
}

static uint8_t regread(fake *f, unsigned addr, unsigned k, int corrupt)
{
    if (addr >= ADXL345_REG_DATAX0 && addr <= ADXL345_REG_DATAX0 + 5u) {
        if (corrupt || f->n == 0) return 0xFF;
        unsigned b = addr - ADXL345_REG_DATAX0;
        int16_t v = (b < 2) ? f->fx[0] : (b < 4) ? f->fy[0] : f->fz[0];
        (void)k;
        return (b & 1u) ? (uint8_t)((uint16_t)v >> 8) : (uint8_t)((uint16_t)v & 0xFF);
    }
    if (addr == ADXL345_REG_FIFO_STATUS) return (uint8_t)f->n;
    return f->reg[addr];
}

static int fake_xfer(void *ctx, const uint8_t *tx, uint8_t *rx, unsigned n)
{
    fake *f = ctx;
    if (f->fail_xfer) return -1;
    int early = (f->t_us - f->last_data_end_us) < 5.0 && f->last_data_end_us > 0;
    if (early) f->gap_violations++;
    advance(f, n * 2.56);
    memset(rx, 0, n);
    unsigned addr = tx[0] & 0x3Fu;
    if (tx[0] & 0x80u) {
        int multi = (tx[0] & 0x40u) != 0, data = 0;
        for (unsigned i = 1; i < n; i++) {
            unsigned a = addr + (multi ? i - 1 : 0);
            data |= (a >= ADXL345_REG_DATAX0 && a <= ADXL345_REG_DATAX0 + 5u);
            rx[i] = regread(f, a, i, early && data);
        }
        if (data) {                                    /* the six data bytes read: that entry leaves the FIFO */
            if (f->n) { memmove(f->fx, f->fx + 1, (f->n - 1) * sizeof(int16_t)); memmove(f->fy, f->fy + 1, (f->n - 1) * sizeof(int16_t));
                        memmove(f->fz, f->fz + 1, (f->n - 1) * sizeof(int16_t)); f->n--; }
            f->last_data_end_us = f->t_us;
            f->reg[ADXL345_REG_INT_SOURCE] &= (uint8_t)~1u;
        }
    } else if (n == 2) {
        if (f->nwrites < 16) { f->writes[f->nwrites].reg = (uint8_t)addr; f->writes[f->nwrites].val = tx[1]; }
        f->nwrites++;
        f->reg[addr] = tx[1];
        if (addr == ADXL345_REG_FIFO_CTL && (tx[1] & 0xC0u) == 0) { f->n = 0; }          /* bypass empties the FIFO */
        if (addr == ADXL345_REG_POWER_CTL) f->measuring = (tx[1] & ADXL345_POWER_CTL_MEAS) != 0;
    }
    return 0;
}

static void fake_delay(void *ctx, unsigned us) { advance((fake *)ctx, us); }

static void fake_init(fake *f, uint8_t devid)
{
    memset(f, 0, sizeof *f);
    f->reg[ADXL345_REG_DEVID] = devid;
    f->rate_hz = 3200.0;
}

static int fails = 0;
static void check(int ok, const char *what)
{
    printf("%s  %s\n", ok ? "PASS" : "FAIL", what);
    if (!ok) fails++;
}

int main(void)
{
    fake f;
    adxl345 d;
    adxl345_port p = { fake_xfer, fake_delay, &f };
    int r;

    /* 1. init writes the configuration, in order, and the registers read back */
    fake_init(&f, 0xE5);
    r = adxl345_init(&d, &p);
    check(r == ADXL345_OK, "init succeeds on a good DEVID");
    check(f.nwrites == 5 && f.writes[0].reg == ADXL345_REG_BW_RATE && f.writes[0].val == 0x0F &&
          f.writes[1].reg == ADXL345_REG_DATA_FORMAT && f.writes[1].val == 0x0B &&
          f.writes[2].reg == ADXL345_REG_FIFO_CTL && f.writes[2].val == 0x00 &&
          f.writes[3].reg == ADXL345_REG_FIFO_CTL && f.writes[3].val == (0x80 | 16) &&
          f.writes[4].reg == ADXL345_REG_POWER_CTL && f.writes[4].val == 0x08,
          "init writes BW_RATE 0x0F, DATA_FORMAT 0x0B, FIFO_CTL bypass then stream/16, POWER_CTL 0x08, in that order");

    /* 2. wrong DEVID: clear error, nothing written */
    fake_init(&f, 0x00);
    r = adxl345_init(&d, &p);
    check(r == ADXL345_ERR_ID && d.devid == 0x00 && f.nwrites == 0, "wrong DEVID gives ADXL345_ERR_ID, keeps the value, writes nothing");

    /* 3. a bus error is reported as such */
    fake_init(&f, 0xE5);
    f.fail_xfer = 1;
    check(adxl345_init(&d, &p) == ADXL345_ERR_BUS, "a failed SPI transfer gives ADXL345_ERR_BUS");

    /* 4. drain a window from a live sensor: in order, no gaps, no lost samples, FIFO gap respected */
    fake_init(&f, 0xE5);
    adxl345_init(&d, &p);
    adxl345_sample s[200];
    r = adxl345_read_window(&d, s, 200);
    int ordered = (r == ADXL345_OK);
    for (int i = 1; i < 200 && ordered; i++) ordered = (s[i].x == s[i - 1].x + 1);
    check(ordered, "200 samples drained in order with no sample skipped");
    check(d.lost_events == 0, "no lost-sample event when the host keeps up");
    check(f.gap_violations == 0, "never starts a transaction less than 5 us after a data read");

    /* 5. a stalled host: the FIFO overflows, the driver notices */
    fake_init(&f, 0xE5);
    adxl345_init(&d, &p);
    advance(&f, 20000.0);                              /* 20 ms: 64 samples arrive, the FIFO holds 32 */
    r = adxl345_read_window(&d, s, 8);
    check(r == ADXL345_OK && d.lost_events >= 1 && f.dropped > 0, "FIFO full is reported as a lost-sample event");
    check(s[0].x > 8, "after the overflow the first sample is not the first one made (the old ones are gone)");

    /* 6. int16 assembly (little-endian, signed) and the scale */
    fake_init(&f, 0xE5);
    adxl345_init(&d, &p);
    f.measuring = 0;
    f.n = 0;
    push(&f, -2, 256, -256);
    adxl345_sample one;
    r = adxl345_read_sample(&d, &one);
    check(r == ADXL345_OK && one.x == -2 && one.y == 256 && one.z == -256, "int16 samples are assembled little-endian and signed");
    check(adxl345_to_g(256) > 0.998f && adxl345_to_g(256) < 1.0f && adxl345_to_g(-256) < -0.998f, "256 LSB = 0.9984 g (3.9 mg/LSB)");

    /* 7. a sensor that stops delivering ends in a timeout, not a hang */
    fake_init(&f, 0xE5);
    adxl345_init(&d, &p);
    f.rate_hz = 0;
    check(adxl345_read_window(&d, s, 4) == ADXL345_ERR_TIMEOUT, "no samples arriving gives ADXL345_ERR_TIMEOUT");

    if (fails) printf("\nFAILED: %d check(s)\n", fails);
    else printf("\nALL ADXL345 TESTS PASSED\n");
    return fails != 0;
}
