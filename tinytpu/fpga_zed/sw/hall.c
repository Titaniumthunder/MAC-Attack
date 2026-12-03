#include "hall.h"

void hall_init(hall *h, const hall_port *port)
{
    h->port = *port;
    h->have_last = h->have_period = 0;
    h->last_cap = h->period = h->last_event = 0;
    /* a 32-bit counter: elapsed ticks are compared as uint32, so the timeout must stay far below 2^32 ticks */
    uint64_t t = (uint64_t)HALL_TIMEOUT_S * port->timer_hz;
    h->timeout = t > 0x7FFFFFFFu ? 0x7FFFFFFFu : (uint32_t)t;
}

void hall_poll(hall *h)
{
    uint32_t v;
    if (!h->port.capture(h->port.ctx, &v)) return;
    if (h->have_last && v != h->last_cap) {          /* the same value twice is one pulse read twice */
        h->period = v - h->last_cap;                 /* modulo 2^32: the counter may wrap between pulses */
        h->have_period = 1;
    }
    h->last_cap = v;
    h->have_last = 1;
    h->last_event = h->port.now(h->port.ctx);
}

uint32_t hall_rpm(hall *h)
{
    hall_poll(h);
    if (!h->have_period) return 0;
    if ((uint32_t)(h->port.now(h->port.ctx) - h->last_event) > h->timeout) return 0;
    uint64_t ticks = (uint64_t)h->period * HALL_PULSES_PER_REV;       /* ticks per revolution */
    return (uint32_t)((60ull * h->port.timer_hz + ticks / 2) / ticks);
}
