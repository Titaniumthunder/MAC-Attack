/* PC stand-in for the SDK's xiicps.h: only what power_test.c calls. test/pc_iic_model.c answers like the ZCU104's bus. */
#ifndef XIICPS_H
#define XIICPS_H
#include <stdint.h>
typedef uint8_t u8; typedef uint16_t u16; typedef int32_t s32; typedef uint32_t u32;
#define XST_SUCCESS 0
#define XST_FAILURE 1
#define XIICPS_REP_START_OPTION 0x08
typedef struct { u16 DeviceId; u32 BaseAddress; u32 InputClockHz; } XIicPs_Config;
typedef struct { XIicPs_Config Config; u32 Options; } XIicPs;
XIicPs_Config *XIicPs_LookupConfig(u16 id);
s32 XIicPs_CfgInitialize(XIicPs *i, XIicPs_Config *c, u32 base);
s32 XIicPs_SetSClk(XIicPs *i, u32 hz);
s32 XIicPs_SetOptions(XIicPs *i, u32 o);
s32 XIicPs_ClearOptions(XIicPs *i, u32 o);
s32 XIicPs_BusIsBusy(XIicPs *i);
s32 XIicPs_MasterSendPolled(XIicPs *i, u8 *b, s32 n, u16 a);
s32 XIicPs_MasterRecvPolled(XIicPs *i, u8 *b, s32 n, u16 a);
#endif
