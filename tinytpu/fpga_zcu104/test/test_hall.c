/* PC test of sw/hall.c against a fake timer: a list of capture events and a clock. No Xilinx libraries.
 * Built twice by run_pc_tests.sh: with HALL_PULSES_PER_REV 1 and with 2. */
#include <stdio.h>
#include <stdint.h>
#include "hall.h"

#define HZ 100000000u

typedef struct { uint32_t now; int pending; uint32_t value; } fake;

static int fcapture(void *c, uint32_t *v) { fake *f = c; if (!f->pending) return 0; f->pending = 0; *v = f->value; return 1; }
static uint32_t fnow(void *c) { return ((fake *)c)->now; }
static void pulse(fake *f, uint32_t at) { f->now = at; f->pending = 1; f->value = at; }

static int fails = 0;
static void check(int ok, const char *what) { printf("%s  %s\n", ok ? "PASS" : "FAIL", what); if (!ok) fails++; }
static int near(uint32_t a, uint32_t b) { return (a > b ? a - b : b - a) <= 1; }

int main(void)
{
    fake f = { 0, 0, 0 };
    hall_port p = { fcapture, fnow, &f, HZ };
    hall h;
    uint32_t per_rev = HALL_PULSES_PER_REV;

    hall_init(&h, &p);
    check(hall_rpm(&h) == 0, "no pulse yet: 0 RPM");
    pulse(&f, 1000);
    check(hall_rpm(&h) == 0, "one pulse is not a period yet: 0 RPM");

    /* 30 Hz pulses = 3,333,333 ticks apart at 100 MHz = 1,800 pulses/min */
    pulse(&f, 1000 + 3333333u);
    check(near(hall_rpm(&h), 1800 / per_rev), "3,333,333 ticks between pulses = 1,800 pulses/min (RPM = that / pulses per revolution)");

    /* the counter wraps between two pulses */
    pulse(&f, 0xFFFFF000u);
    hall_rpm(&h);
    pulse(&f, 0xFFFFF000u + 5000000u);              /* wraps past 2^32 */
    check(near(hall_rpm(&h), 1200 / per_rev), "a counter wrap between pulses still gives the right period (5,000,000 ticks = 1,200/min)");

    /* the same capture value read twice is one pulse */
    f.pending = 1;                                   /* same value again */
    check(near(hall_rpm(&h), 1200 / per_rev), "a repeated capture value does not turn the period into 0");

    /* stopped: no pulse for longer than the timeout */
    f.now += HALL_TIMEOUT_S * HZ + 10;
    check(hall_rpm(&h) == 0, "no pulse for longer than HALL_TIMEOUT_S gives 0 RPM");
    /* and it recovers when pulses come back */
    pulse(&f, f.now + 10);
    hall_poll(&h);
    pulse(&f, f.now + 5000000u);
    check(near(hall_rpm(&h), 1200 / per_rev), "RPM comes back with the next pulses");

    if (fails) printf("\nFAILED: %d check(s)\n", fails);
    else printf("\nALL HALL TESTS PASSED (pulses per revolution %u)\n", (unsigned)per_rev);
    return fails != 0;
}
