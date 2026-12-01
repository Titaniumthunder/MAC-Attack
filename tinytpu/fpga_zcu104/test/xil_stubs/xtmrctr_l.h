#ifndef XTMRCTR_L_H
#define XTMRCTR_L_H
#include <stdint.h>
#define XTC_TCSR_OFFSET 0u
#define XTC_TLR_OFFSET  4u
#define XTC_TCR_OFFSET  8u
#define XTC_CSR_CAPTURE_MODE_MASK 0x1u
#define XTC_CSR_EXT_CAPTURE_MASK  0x8u
#define XTC_CSR_AUTO_RELOAD_MASK  0x10u
#define XTC_CSR_ENABLE_TMR_MASK   0x80u
#define XTC_CSR_INT_OCCURED_MASK  0x100u
uint32_t XTmrCtr_ReadReg(uintptr_t base, unsigned n, unsigned off);
void XTmrCtr_WriteReg(uintptr_t base, unsigned n, unsigned off, uint32_t v);
#endif
