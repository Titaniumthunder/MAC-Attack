/* Power of the Tiny-TPU on the ZCU104, read from the board's own power monitors by the Cortex-A53 over PS I2C1.
 * Same bitstream as every other program (no Vivado rebuild): build with sdk_build.tcl, run with
 *   xsct run_on_board.tcl power_test
 *
 * What it reads (from Xilinx's ZCU104 rev C device tree, zynqmp-zcu104-revC.dts, and UG1267 pp. 83-85):
 *   PS I2C1 (MIO16/17) -> TCA9548A mux U34 at 0x74
 *     channel 2: IRPS5401 U179 at 0x43 (PMBus). Its switcher A makes VCCINT, 0.85 V, which on this board also feeds the
 *                PS cores (no separate PS rail in UG1267's list). Page 0 = switcher A is our reading of the part:
 *                the survey below prints every page's voltage so it can be checked (VCCINT is the one at ~0.85 V).
 *     channel 3: INA226 U183 at 0x40, 5 mOhm shunt (rev C boards only). UG1267 does not say which rail it measures;
 *                its bus voltage tells (0.85 V = VCCINT).
 *
 * Three activities, each PHASE_S seconds, repeated CYCLES times so slow drift (temperature) hits all three alike:
 *   IDLE  the A53 spins in a loop, the PE has nothing to do (PL clock still runs: static + clock power stay in)
 *   ARM   the A53 runs the modelV3 INT4 network alone (use_pe = 0)
 *   PE    the A53 runs it with the Tiny-TPU doing every multiply-accumulate (use_pe = 1)
 * Printed: mean power of each, dP = P(PE) - P(IDLE), dP(ARM) = P(ARM) - P(IDLE), and energy per inference
 * E = dP / (inferences per second). A difference smaller than 2 standard errors is reported as not resolved. */
#include <stdio.h>
#include <math.h>
#include "xparameters.h"
#include "xil_io.h"
#include "xtime_l.h"
#include "modelv3_int4_flow.h"
#include "power_decode.h"

#ifndef XPAR_XIICPS_NUM_INSTANCES
#error "The hardware export has no PS I2C: the ZCU104 board preset should enable I2C1 on MIO16/17 (see README, Power)."
#endif
#include "xiicps.h"

#ifndef PHASE_S
#define PHASE_S 8
#endif
#ifndef CYCLES
#define CYCLES 3
#endif
#define SAMPLE_MS 20            /* work between two monitor reads */
#define I2C1_BASE 0xFF030000u
#define MUX       0x74
#define PMIC_A    0x43          /* U179: VCCINT, VCC1V8, VCC1V2, MGTAVCC */
#define PMIC_B    0x44          /* U180: 3.3 V, 5 V, VADJ, ... */
#define INA       0x40
#define SHUNT_OHM 0.005

static XIicPs iic;

static int i2c_write(uint8_t addr, const uint8_t *b, int n)
{
    while (XIicPs_BusIsBusy(&iic)) ;
    return XIicPs_MasterSendPolled(&iic, (u8 *)b, n, addr);
}

/* write the command/register byte, repeated start, read n bytes */
static int i2c_read(uint8_t addr, uint8_t reg, uint8_t *b, int n)
{
    while (XIicPs_BusIsBusy(&iic)) ;
    XIicPs_SetOptions(&iic, XIICPS_REP_START_OPTION);
    int s = XIicPs_MasterSendPolled(&iic, &reg, 1, addr);
    XIicPs_ClearOptions(&iic, XIICPS_REP_START_OPTION);
    if (s == XST_SUCCESS) s = XIicPs_MasterRecvPolled(&iic, b, n, addr);
    return s;
}

static int mux(int ch) { uint8_t v = (uint8_t)(1u << ch); return i2c_write(MUX, &v, 1); }

/* PMBus words are little-endian */
static int pm_word(uint8_t addr, uint8_t cmd, uint16_t *w)
{
    uint8_t b[2];
    if (i2c_read(addr, cmd, b, 2) != XST_SUCCESS) return -1;
    *w = (uint16_t)(b[0] | (b[1] << 8));
    return 0;
}

static int pm_page(uint8_t addr, int page) { uint8_t b[2] = {0x00, (uint8_t)page}; return i2c_write(addr, b, 2); }

/* VCCINT volts and amps from one PMIC page */
static int pm_vi(uint8_t addr, int page, double *v, double *i)
{
    uint8_t mode;
    uint16_t rv, ri;
    if (pm_page(addr, page) || i2c_read(addr, 0x20, &mode, 1) || pm_word(addr, 0x8B, &rv) || pm_word(addr, 0x8C, &ri))
        return -1;
    *v = pmbus_linear16(rv, mode);
    *i = pmbus_linear11(ri);
    return 0;
}

/* INA226 registers are big-endian */
static int ina_vi(double *v, double *i)
{
    uint8_t s[2], b[2];
    if (i2c_read(INA, 0x01, s, 2) || i2c_read(INA, 0x02, b, 2)) return -1;
    *i = ina226_shunt_v((uint16_t)((s[0] << 8) | s[1])) / SHUNT_OHM;
    *v = ina226_bus_v((uint16_t)((b[0] << 8) | b[1]));
    return 0;
}

static int i2c_init(void)
{
    for (int d = 0; d < XPAR_XIICPS_NUM_INSTANCES; d++) {
        XIicPs_Config *c = XIicPs_LookupConfig(d);
        if (c && c->BaseAddress == I2C1_BASE)
            return XIicPs_CfgInitialize(&iic, c, c->BaseAddress) != XST_SUCCESS || XIicPs_SetSClk(&iic, 100000) != XST_SUCCESS;
    }
    return 1;
}

static double now_s(void) { XTime t; XTime_GetTime(&t); return (double)t / COUNTS_PER_SECOND; }

enum { IDLE, ARM, PE, NPH };
static const char *PH[NPH] = {"IDLE", "ARM ", "PE  "};
enum { SRC_PMIC, SRC_INA, NSRC };
static const char *SRC[NSRC] = {"PMIC U179 page 0", "INA226 U183"};

typedef struct { double sum, sq; long n; } Acc;
static Acc acc[NSRC][NPH];
static long n_inf[NPH];
static double t_in[NPH];

static void add(Acc *a, double p) { a->sum += p; a->sq += p * p; a->n++; }
static double mean(const Acc *a) { return a->n ? a->sum / a->n : NAN; }
/* standard error of the mean, samples taken as independent (they are 20 ms apart, the monitors average less) */
static double sem(const Acc *a)
{
    if (a->n < 2) return NAN;
    double m = mean(a), var = (a->sq - a->n * m * m) / (a->n - 1);
    return sqrt(var > 0 ? var / a->n : 0);
}

static int have[NSRC];

static void sample(int ph)
{
    double v, i;
    if (have[SRC_PMIC] && !mux(2) && !pm_vi(PMIC_A, 0, &v, &i)) add(&acc[SRC_PMIC][ph], v * i);
    if (have[SRC_INA] && !mux(3) && !ina_vi(&v, &i)) add(&acc[SRC_INA][ph], v * i);
}

static volatile uint32_t spin;

static void work(int ph, double seconds)
{
    int a0[MV4_N_IN], ovf = 0, r = 0;
    int32_t ac[MV4_NEURONS];
    double o[MV4_N_OUT];
    volatile double sink = 0;
    double t0 = now_s(), end = t0 + seconds, next = t0;
    while (now_s() < end) {
        next += SAMPLE_MS * 1e-3;
        while (now_s() < next) {
            if (ph == IDLE) { for (int k = 0; k < 1000; k++) spin++; }
            else { infer(MV4_X[r], a0, ac, o, ph == PE, &ovf); sink += o[0]; n_inf[ph]++; r = (r + 1) % MV4_ROWS; }
        }
        sample(ph);
    }
    t_in[ph] += now_s() - t0;
}

int main(void)
{
    printf("\r\n==================================================================\r\n");
    printf(" Tiny-TPU power on the ZCU104: board monitors over PS I2C1\r\n");
    printf("==================================================================\r\n");
    if (Xil_In32(TPU_BASE + REG_ID) != TPU_ID) { printf("PE not found at 0x%08lx. Wrong bitstream?\r\n", (unsigned long)TPU_BASE); return 1; }
    if (i2c_init()) { printf("POWER TEST FAILED: PS I2C1 (0x%08lx) not in this BSP or did not start.\r\n", (unsigned long)I2C1_BASE); return 1; }

    /* survey: every PMIC page and the INA226, so the rail can be checked by its voltage */
    printf("Survey (VCCINT should be the ~0.85 V line of U179):\r\n");
    if (mux(2)) printf("  mux 0x74 does not answer (I2C wiring / MUX reset?)\r\n");
    const uint8_t pm[2] = {PMIC_A, PMIC_B};
    for (int d = 0; d < 2; d++)
        for (int p = 0; p < 5; p++) {
            double v, i;
            mux(2);
            if (pm_vi(pm[d], p, &v, &i)) { printf("  PMIC 0x%02x page %d: no answer\r\n", pm[d], p); continue; }
            printf("  PMIC 0x%02x page %d: %6.3f V %7.3f A %7.3f W\r\n", pm[d], p, v, i, v * i);
            if (d == 0 && p == 0) have[SRC_PMIC] = v > 0.75 && v < 0.95;
        }
    {
        double v, i;
        mux(3);
        if (ina_vi(&v, &i)) printf("  INA226 0x40 (ch 3): no answer (rev A/B board?)\r\n");
        else {
            /* average 16 conversions of 1.1 ms each, continuous shunt + bus (TI SBOS547, config register 0x00) */
            uint8_t cfg[3] = {0x00, 0x45, 0x27};
            i2c_write(INA, cfg, 3);
            printf("  INA226 0x40 (ch 3): %6.3f V %7.3f A %7.3f W  %s\r\n", v, i, v * i,
                   v > 0.75 && v < 0.95 ? "<- 0.85 V: this is VCCINT" : "<- not 0.85 V: NOT VCCINT, used as a 2nd reading");
            have[SRC_INA] = 1;
        }
    }
    if (!have[SRC_PMIC])
        printf("  U179 page 0 is not ~0.85 V: PMIC numbers below are skipped. Look at the survey for the 0.85 V page.\r\n");
    if (!have[SRC_PMIC] && !have[SRC_INA]) { printf("POWER TEST FAILED: no monitor to read.\r\n"); return 1; }

    printf("Measuring: %d cycles of IDLE, ARM, PE, %d s each (%d s total) ...\r\n", CYCLES, PHASE_S, 3 * CYCLES * PHASE_S);
    for (int c = 0; c < CYCLES; c++)
        for (int ph = 0; ph < NPH; ph++) {
            work(ph, PHASE_S);
            printf("  cycle %d %s done\r\n", c + 1, PH[ph]);
        }

    for (int s = 0; s < NSRC; s++) {
        if (!have[s]) continue;
        printf("\r\n%s (mean of %ld / %ld / %ld samples):\r\n", SRC[s], acc[s][IDLE].n, acc[s][ARM].n, acc[s][PE].n);
        for (int ph = 0; ph < NPH; ph++)
            printf("  P(%s) = %9.2f mW  +- %.2f mW\r\n", PH[ph], 1e3 * mean(&acc[s][ph]), 1e3 * sem(&acc[s][ph]));
        for (int ph = ARM; ph < NPH; ph++) {
            double d = mean(&acc[s][ph]) - mean(&acc[s][IDLE]);
            double e = hypot(sem(&acc[s][ph]), sem(&acc[s][IDLE]));
            double rate = n_inf[ph] / t_in[ph];
            printf("  dP(%s) = P(%s) - P(IDLE) = %+8.2f mW +- %.2f mW  %s\r\n", PH[ph], PH[ph], 1e3 * d, 1e3 * e,
                   fabs(d) > 2 * e ? "(resolved)" : "(NOT resolved: below this monitor's noise)");
            printf("      %.0f inferences/s -> E = dP / rate = %.1f nJ per inference\r\n", rate, 1e9 * d / rate);
        }
    }
    printf("\r\nPOWER TEST DONE\r\n");
    return 0;
}
