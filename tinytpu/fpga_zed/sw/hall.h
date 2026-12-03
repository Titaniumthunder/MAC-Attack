/*
 * hall.h: motor speed from a Hall sensor, using the capture register of the AXI Timer.
 *
 * In the hardware the Hall pulse is the timer's capturetrig0: on each pulse the timer latches its free-running counter
 * into TLR0. The CPU only has to notice new captures and subtract: the time between pulses is exact whatever the
 * CPU was doing. hall_poll() must run more often than the pulses come (the capture register is overwritten by the next
 * pulse: a missed pulse doubles one period). At 1 pulse per revolution that is 100 polls/s for 6,000 RPM with
 * margin; sensor_io.h polls in a tight loop during a capture.
 *
 * The timer sits behind the port (sensor_io.h: the registers; ../../fpga_zcu104/test/test_hall.c: a fake).
 */
#ifndef HALL_H
#define HALL_H
#include <stdint.h>

#ifndef HALL_PULSES_PER_REV
#define HALL_PULSES_PER_REV 1u          /* pulses the sensor gives per shaft revolution (magnets / teeth) */
#endif
#ifndef HALL_TIMEOUT_S
#define HALL_TIMEOUT_S 2u               /* no pulse for this long: the shaft is stopped, report 0 RPM (below 30 RPM at 1 pulse/rev) */
#endif

typedef struct {
    int      (*capture)(void *ctx, uint32_t *value);   /* 1 and the latched counter value if a new capture happened since the last call */
    uint32_t (*now)(void *ctx);                        /* the free-running counter */
    void *ctx;
    uint32_t timer_hz;                                 /* counter clock */
} hall_port;

typedef struct {
    hall_port port;
    uint32_t  last_cap, period, last_event, timeout;
    int       have_last, have_period;
} hall;

void     hall_init(hall *h, const hall_port *port);
void     hall_poll(hall *h);        /* take any new capture */
uint32_t hall_rpm(hall *h);         /* 0 when stopped, or before the second pulse */

#endif
