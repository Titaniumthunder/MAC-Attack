/* Stand-in for the Xilinx I/O calls, for running the shared ARM test programs (tinytpu/fpga_zed/sw, the .c files) on the PC: the
 * Tiny-TPU PE and its AXI registers as a small C model (tiny_tpu_pe.v: 16-bit accumulator, sticky overflow; tiny_tpu_axi.v:
 * CMD / RESULT / STATUS / ID). The PE answers only at PC_TPU_BASE: a program built with another TPU_BASE finds nothing there,
 * which is how the test shows the -DTPU_BASE override really reaches the program.
 * This is NOT the RTL (the xsim co-simulation is); it checks the C programs and the address, not the Verilog. */
#define _POSIX_C_SOURCE 199309L                   /* clock_gettime under -std=c99 on Linux (macOS shows it anyway) */
#include <stdint.h>
#include <stdio.h>
#include <time.h>
#include "xil_io.h"
#include "xtime_l.h"

#ifndef PC_TPU_BASE
#error "PC_TPU_BASE"
#endif
#ifdef PC_SENSOR                               /* pc_sensor_model.c answers the sensor build's addresses */
int pc_sensor_read(uintptr_t addr, uint32_t *v);
int pc_sensor_write(uintptr_t addr, uint32_t d);
#endif

static int16_t acc, result;
static int ovf;
static uint32_t cmd_word;

static int sext4(uint32_t v) { v &= 15u; return v >= 8 ? (int)v - 16 : (int)v; }

void Xil_Out32(uintptr_t addr, uint32_t d)
{
#ifdef PC_SENSOR
    if (pc_sensor_write(addr, d)) return;
#endif
    if (addr != (uintptr_t)PC_TPU_BASE) return;               /* only the CMD register is writable */
    cmd_word = d;
    switch ((d >> 8) & 3u) {
    case 1: acc = 0; ovf = 0; break;
    case 2: { int s = acc + sext4(d) * sext4(d >> 4); if (s > 32767 || s < -32768) ovf = 1; acc = (int16_t)s; break; }
    case 3: result = acc; break;
    default: break;
    }
}

uint32_t Xil_In32(uintptr_t addr)
{
#ifdef PC_SENSOR
    { uint32_t v; if (pc_sensor_read(addr, &v)) return v; }
#endif
    if (addr < (uintptr_t)PC_TPU_BASE || addr >= (uintptr_t)PC_TPU_BASE + 0x10u) return 0xFFFFFFFFu;   /* nothing there */
    switch ((addr - PC_TPU_BASE) >> 2) {
    case 0: return cmd_word;
    case 1: return (uint32_t)(int32_t)result;
    case 2: return (uint32_t)ovf;
    default: return 0x54505534u;
    }
}

void XTime_GetTime(XTime *t)
{
    struct timespec ts;
#ifdef CLOCK_MONOTONIC_RAW                        /* macOS's CLOCK_MONOTONIC only counts whole microseconds */
    clock_gettime(CLOCK_MONOTONIC_RAW, &ts);
#else
    clock_gettime(CLOCK_MONOTONIC, &ts);
#endif
    *t = ((XTime)ts.tv_sec * 1000000000ull + (XTime)ts.tv_nsec) / 10ull;     /* 100 MHz counts */
}
