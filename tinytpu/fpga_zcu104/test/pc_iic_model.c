/* The ZCU104's PS I2C1 bus as power_test.c sees it: mux 0x74, IRPS5401 0x43/0x44 on channel 2, INA226 0x40 on channel 3.
 * U179 page 0 = VCCINT 0.8496 V; current = 2 A plus a small wobble, so the means and standard errors have something to do.
 * PC_NO_INA leaves the INA226 out (a rev A/B board). */
#include <string.h>
#include "xiicps.h"
static XIicPs_Config cfg = {0, 0xFF030000u, 100000000u};
static int ch = -1, page[0x80], reg_ptr, ina_reg;
static unsigned tick;
XIicPs_Config *XIicPs_LookupConfig(u16 id) { return id == 0 ? &cfg : 0; }
s32 XIicPs_CfgInitialize(XIicPs *i, XIicPs_Config *c, u32 b) { (void)b; i->Config = *c; i->Options = 0; return 0; }
s32 XIicPs_SetSClk(XIicPs *i, u32 hz) { (void)i; (void)hz; return 0; }
s32 XIicPs_SetOptions(XIicPs *i, u32 o) { i->Options |= o; return 0; }
s32 XIicPs_ClearOptions(XIicPs *i, u32 o) { i->Options &= ~o; return 0; }
s32 XIicPs_BusIsBusy(XIicPs *i) { (void)i; return 0; }
static int here(u16 a)
{
    if (a == 0x74) return 1;
    if (ch == 2 && (a == 0x43 || a == 0x44)) return 1;
#ifndef PC_NO_INA
    if (ch == 3 && a == 0x40) return 1;
#endif
    return 0;
}
s32 XIicPs_MasterSendPolled(XIicPs *i, u8 *b, s32 n, u16 a)
{
    (void)i;
    if (!here(a) || n < 1) return XST_FAILURE;
    if (a == 0x74) { ch = b[0] == 4 ? 2 : b[0] == 8 ? 3 : b[0] == 1 ? 0 : -1; return 0; }
    if (a == 0x40) { ina_reg = b[0]; return 0; }
    if (b[0] == 0x00 && n == 2) { page[a] = b[1]; return 0; }
    reg_ptr = b[0];
    return 0;
}
s32 XIicPs_MasterRecvPolled(XIicPs *i, u8 *b, s32 n, u16 a)
{
    (void)i;
    if (!here(a) || a == 0x74) return XST_FAILURE;
    tick++;
    if (a == 0x40) {      /* big-endian; shunt 400 LSB = 1 mV = 0.2 A, bus 680 LSB = 0.85 V */
        unsigned v = ina_reg == 1 ? 400 + (tick & 3) : ina_reg == 2 ? 680 : 0;
        b[0] = (u8)(v >> 8); if (n > 1) b[1] = (u8)v;
        return 0;
    }
    unsigned v = 0;
    int p = page[a];
    if (reg_ptr == 0x20) v = 0x17;                                         /* VOUT_MODE: 2^-9 */
    else if (reg_ptr == 0x8B) v = a == 0x43 && p == 0 ? 435 : 512 + 100 * p; /* VCCINT 0.8496 V, others made up */
    else if (reg_ptr == 0x8C) v = (0x1Cu << 11) | (32 + (tick & 1));      /* 2 A (+1/16 A wobble), 2^-4 */
    b[0] = (u8)v; if (n > 1) b[1] = (u8)(v >> 8);
    return 0;
}
