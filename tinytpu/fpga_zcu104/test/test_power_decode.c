/* PC check of power_decode.h against hand-worked values. */
#include <stdio.h>
#include <math.h>
#include "power_decode.h"
static int bad = 0;
static void eq(const char *what, double got, double want)
{
    int ok = fabs(got - want) < 1e-9 * (1 + fabs(want));
    printf("%s %-34s got %.9g want %.9g\n", ok ? "ok:" : "FAILED:", what, got, want);
    bad |= !ok;
}
int main(void)
{
    eq("linear11 N=-4 Y=200 (12.5 A)",  pmbus_linear11((uint16_t)((0x1C << 11) | 200)), 12.5);
    eq("linear11 N=-2 Y=-4 (-1 A)",     pmbus_linear11((uint16_t)((0x1E << 11) | 0x7FC)), -1.0);
    eq("linear11 N=+1 Y=3 (6 W)",       pmbus_linear11((uint16_t)((0x01 << 11) | 3)), 6.0);
    eq("linear16 mode 0x17 (N=-9) 435", pmbus_linear16(435, 0x17), 435.0 / 512.0);
    eq("linear16 mode 0x14 (N=-12)",    pmbus_linear16(3482, 0x14), 3482.0 / 4096.0);
    eq("ina226 shunt +1000 LSB",        ina226_shunt_v(1000), 2.5e-3);
    eq("ina226 shunt -1 LSB",           ina226_shunt_v(0xFFFF), -2.5e-6);
    eq("ina226 bus 680 LSB (0.85 V)",   ina226_bus_v(680), 0.85);
    puts(bad ? "POWER DECODE TEST FAILED" : "POWER DECODE TEST PASSED");
    return bad;
}
