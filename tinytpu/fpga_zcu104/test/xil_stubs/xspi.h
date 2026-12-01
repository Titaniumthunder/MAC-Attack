#ifndef XSPI_H
#define XSPI_H
#include <stdint.h>
#include "xstatus.h"
typedef struct { uint16_t DeviceId; uintptr_t BaseAddress; } XSpi_Config;
typedef struct { int dummy; } XSpi;
#define XSP_MASTER_OPTION        0x1u
#define XSP_CLK_ACTIVE_LOW_OPTION 0x2u
#define XSP_CLK_PHASE_1_OPTION   0x4u
#define XSP_MANUAL_SSELECT_OPTION 0x10u
XSpi_Config *XSpi_LookupConfig(uint16_t DeviceId);
int XSpi_CfgInitialize(XSpi *InstancePtr, XSpi_Config *Config, uintptr_t EffectiveAddr);
int XSpi_SetOptions(XSpi *InstancePtr, uint32_t Options);
int XSpi_SetSlaveSelect(XSpi *InstancePtr, uint32_t SlaveMask);
int XSpi_Start(XSpi *InstancePtr);
void XSpi_IntrGlobalDisable(XSpi *InstancePtr);
int XSpi_Transfer(XSpi *InstancePtr, uint8_t *SendBufPtr, uint8_t *RecvBufPtr, unsigned int ByteCount);
#endif
