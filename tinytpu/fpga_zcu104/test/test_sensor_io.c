/* PC test of fpga_zed/sw/sensor_io.h (the driver both boards use) against pc_sensor_model.c. argv: the window file the
 * model serves. Run by run_pc_tests.sh. */
#include <stdio.h>
#include <stdlib.h>
#include "sensor_io.h"

static uint16_t w[ADC_N], want[ADC_N];
static int fails = 0;
static void check(int ok, const char *what) { printf("%s  %s\n", ok ? "PASS" : "FAIL", what); if (!ok) fails++; }

int main(int argc, char **argv)
{
    FILE *f = argc > 1 ? fopen(argv[1], "rb") : NULL;
    unsigned char b[2];
    unsigned n = 0, same = 0;
    while (f && n < ADC_N && fread(b, 1, 2, f) == 2) want[n++] = (uint16_t)(b[0] | (b[1] << 8));
    check(n == ADC_N, "the window file holds 153,600 codes");

    uint32_t rpm = 0;
    setenv("FAKE_WINDOW", argc > 1 ? argv[1] : "", 1);
    setenv("FAKE_CAPTURE_MS", "200", 1);
    setenv("FAKE_RPM", "1800", 1);
    const char *why = sensor_capture(w, &rpm);
    for (unsigned i = 0; i < ADC_N; i++) same += w[i] == want[i];
    check(!why && same == ADC_N, why ? why : "capture: all 153,600 samples in order");
    check(rpm >= 1799 && rpm <= 1801, "Hall: 1800 rpm during the capture");
    setenv("FAKE_RPM", "0", 1);
    check(!sensor_capture(w, &rpm) && rpm == 0, "no Hall pulses: 0 rpm (not the speed of the capture before)");
    setenv("FAKE_CAPTURE_MS", "100000", 1);
    why = sensor_capture(w, &rpm);
    check(why != NULL, "a capture that never finishes is reported");
    setenv("FAKE_NO_ADC", "1", 1);
    why = sensor_capture(w, &rpm);
    check(why != NULL, "no capture block at the address is reported");
    return fails != 0;
}
