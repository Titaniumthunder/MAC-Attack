/* See xparameters.h beside this file: declarations only, from memory of the XUartPs driver. */
typedef struct { uintptr_t BaseAddress; } XUartPs_Config;
typedef struct { int IsReady; } XUartPs;
XUartPs_Config *XUartPs_LookupConfig(u16 id);
int XUartPs_CfgInitialize(XUartPs *u, XUartPs_Config *c, uintptr_t base);
int XUartPs_SetBaudRate(XUartPs *u, unsigned rate);
