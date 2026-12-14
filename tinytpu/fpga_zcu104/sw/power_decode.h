/* Number formats of the ZCU104's power monitors (pure functions, tested on a PC by test/test_power_decode.c).
 *   PMBus LINEAR11 (READ_IOUT 0x8C, READ_POUT 0x96, READ_VIN 0x88): value = Y * 2^N, Y = bits 10:0, N = bits 15:11,
 *   both two's complement (PMBus spec part II, 7.3).
 *   PMBus LINEAR16 (READ_VOUT 0x8B): value = V * 2^N, V unsigned 16 bits, N = VOUT_MODE (0x20) bits 4:0, signed.
 *   INA226 (TI SBOS547): shunt voltage register 0x01, signed, 2.5 uV/LSB; bus voltage register 0x02, 1.25 mV/LSB. */
#ifndef POWER_DECODE_H
#define POWER_DECODE_H
#include <stdint.h>
#include <math.h>

static double pmbus_linear11(uint16_t raw)
{
    int y = raw & 0x7FF, n = raw >> 11;
    if (y & 0x400) y -= 0x800;
    if (n & 0x10) n -= 0x20;
    return ldexp((double)y, n);
}

static double pmbus_linear16(uint16_t raw, uint8_t vout_mode)
{
    int n = vout_mode & 0x1F;
    if (n & 0x10) n -= 0x20;
    return ldexp((double)raw, n);
}

static double ina226_shunt_v(uint16_t raw) { return (int16_t)raw * 2.5e-6; }
static double ina226_bus_v(uint16_t raw)   { return raw * 1.25e-3; }

#endif
