/*
 * modelv5_link.c: modelV5 on a board (ZedBoard or ZCU104), or on a PC for the tests (-DMODELV5_PC, linked with
 * ../fpga_zcu104/test/pc_tpu_model.c). The board watches one machine by itself: it turns each measurement into the
 * network's inputs (mv5_pipeline.h), the TPU computes the network, and the board decides the status. Serial, 8N1,
 * 115200 baud unless built with -DMODELV5_BAUD.
 *
 *   at boot   READY modelv5_link v1 pe=<0|1>               pe=1: the TPU answers at TPU_BASE
 *   PING      PONG
 *   I         I <crc> <inputs> <pe> <sensor>               crc: of the network's numbers (modelV5/board.py checks it)
 *   N <seq>   N <seq>                                      a new machine: forgets everything it learned
 *   M <seq> <rpm> <7 features>                             one measurement (window_features' 7 values; rpm 0: stands still)
 *             M <seq> learning <kept> <restarts>           the set-up goes on
 *             M <seq> learned                              the set-up is done with this measurement
 *             M <seq> <level> <health %> <counts> <out0..3> <us> <us_tpu>
 *                 level -1 no reading, 0 Normal, 1 Anomaly, 2 Warning, 3 Failing; counts 0: it stood still or a sensor
 *                 failed (no outputs then); us: this board's time for it; us_tpu: the TPU's part (-1 without a TPU)
 *   R <seq> <12 inputs>                                    only the network, for a PC that makes the inputs
 *             S <seq> <status> <health %> <out0..3> <us_arm> <us_tpu>
 *   W <seq>   (sensor builds) W <seq> <samples> <fs> <rpm>, the samples and a CRC-32: as ../board_link/board_link.c
 *   bad request  E <seq or -> <reason>
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <math.h>
#include "xil_io.h"
#include "xtime_l.h"
#include "modelv5_int4.h"
#define MODELV2_INT4_H                           /* modelv3_int4_flow.h's own model: not this one */
#include "modelv3_int4_flow.h"
#include "mv5_pipeline.h"
#ifdef ADC_BASE
#include "sensor_io.h"
#endif
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

#if MV4_N_IN != MV5_N_IN
#error "modelv5_int4.h is not modelV5's network"
#endif

#define LINE_SIZE 512
#define X_LIMIT 9.2106                           /* an input is at most ln(1 + 1e4) */

static void put_line(const char *s) { printf("%s\r\n", s); fflush(stdout); }

#if defined(MODELV5_BAUD) && !defined(MODELV5_PC)
#include "xparameters.h"
#include "xuartps.h"
static void set_baud(void)                       /* a window is 300 KB: faster than the BSP's 115200 */
{
    static XUartPs uart;
    for (int id = 0; id < XPAR_XUARTPS_NUM_INSTANCES; id++) {
        XUartPs_Config *cfg = XUartPs_LookupConfig((u16)id);
        if (cfg && cfg->BaseAddress == STDOUT_BASEADDRESS) {
            if (XUartPs_CfgInitialize(&uart, cfg, cfg->BaseAddress) == XST_SUCCESS) XUartPs_SetBaudRate(&uart, MODELV5_BAUD);
            return;
        }
    }
}
#endif

/* 0 = a line, 1 = too long, 2 = it holds a NUL byte, -1 = end of input (PC only) */
static int read_line(char *buf, size_t size)
{
    size_t n = 0;
    int c, bad = 0;
    while ((c = getchar()) != '\n') {
        if (c == EOF) return -1;
        if (c == '\0') bad = 2;
        if (n + 1 < size) buf[n++] = (char)c;
        else bad = 1;
    }
    if (n && buf[n - 1] == '\r') n--;
    buf[n] = '\0';
    return bad;
}

static void error_line(const char *seq, const char *reason)
{
    char s[128];
    snprintf(s, sizeof s, "E %s %s", seq, reason);
    put_line(s);
}

static double micros(XTime a, XTime b) { return (double)(b - a) * 1e6 / (double)COUNTS_PER_SECOND; }

static uint32_t crc32_add(uint32_t crc, const void *data, size_t n)
{
    static uint32_t table[256];
    const unsigned char *b = data;
    if (!table[1]) for (uint32_t i = 0; i < 256; i++) {
        uint32_t c = i;
        for (int k = 0; k < 8; k++) c = c & 1u ? 0xEDB88320u ^ (c >> 1) : c >> 1;
        table[i] = c;
    }
    crc = ~crc;
    while (n--) crc = table[(crc ^ *b++) & 255u] ^ (crc >> 8);
    return ~crc;
}

/* the network's numbers: weights, then scales, biases and input scaling (little-endian, as both ARMs are) */
static uint32_t network_crc(void)
{
    uint32_t c = crc32_add(0, MV4_W, sizeof MV4_W);
    c = crc32_add(c, MV4_SA, sizeof MV4_SA);
    c = crc32_add(c, MV4_SW, sizeof MV4_SW);
    c = crc32_add(c, MV4_B, sizeof MV4_B);
    c = crc32_add(c, MV4_MU, sizeof MV4_MU);
    return crc32_add(c, MV4_SD, sizeof MV4_SD);
}

/* ---------- the network, on the TPU ---------- */

static int pe, tpu_wrong;                        /* a TPU there? did it just disagree with the ARM? */
static double us_tpu;

static void network(const double x[MV5_N_IN], double out[4])
{
    int a0[MV4_N_IN], ovf = 0;
    int32_t acc[MV4_NEURONS], acc_tpu[MV4_NEURONS];
    double out_tpu[MV4_N_OUT];
    us_tpu = -1.0;
    infer(x, a0, acc, out, 0, &ovf);             /* the ARM alone: the reference */
    if (!pe) return;
    XTime t0, t1;
    XTime_GetTime(&t0);
    infer(x, a0, acc_tpu, out_tpu, 1, &ovf);
    XTime_GetTime(&t1);
    us_tpu = micros(t0, t1);
    if (ovf || memcmp(acc, acc_tpu, sizeof acc)) tpu_wrong = 1;
    else memcpy(out, out_tpu, sizeof out_tpu);
}

#define TPU_WRONG "the TPU disagrees with the ARM (or overflowed): no result"

/* ---------- requests ---------- */

static mv5_state machine;

static char *word(char **p)                      /* the next word, or NULL */
{
    char *s = *p + strspn(*p, " ");
    if (!*s) return NULL;
    *p = s + strcspn(s, " ");
    if (**p) *(*p)++ = '\0';
    return s;
}

static const char *numbers(char **p, double *v, int n)      /* exactly n numbers to the end of the line, or why not */
{
    static char why[64];
    for (int i = 0; i < n; i++) {
        char *end, *s = word(p);
        if (!s) { snprintf(why, sizeof why, "expected %d numbers, got %d", n, i); return why; }
        v[i] = strtod(s, &end);
        if (end == s || *end) { snprintf(why, sizeof why, "number %d is not a number", i); return why; }
    }
    if (word(p)) { snprintf(why, sizeof why, "more than %d numbers", n); return why; }
    return NULL;
}

static int sequence(char **p, char seq[11])      /* 1 to 10 digits */
{
    char *s = word(p);
    size_t n = s ? strlen(s) : 0;
    strcpy(seq, "-");
    if (n < 1 || n > 10 || strspn(s, "0123456789") != n) { error_line("-", "bad sequence number"); return 0; }
    strcpy(seq, s);
    return 1;
}

static void new_request(char *p)
{
    char seq[11], s[32];
    if (!sequence(&p, seq)) return;
    mv5_new(&machine);
    snprintf(s, sizeof s, "N %s", seq);
    put_line(s);
}

static void measure_request(char *p)
{
    char seq[11], s[256];
    double v[8];
    mv5_result r;
    XTime t0, t1;
    if (!sequence(&p, seq)) return;
    const char *why = numbers(&p, v, 8);
    if (why) { error_line(seq, why); return; }
    tpu_wrong = 0;
    XTime_GetTime(&t0);
    mv5_add(&machine, v + 1, v[0], network, &r);
    XTime_GetTime(&t1);
    if (tpu_wrong) { error_line(seq, TPU_WRONG); return; }
    if (r.state == MV5_FULL) { error_line(seq, "the set-up never finished: send N to start over"); return; }
    if (r.state == MV5_LEARNING) snprintf(s, sizeof s, "M %s learning %ld %d", seq, machine.n, machine.restarts);
    else if (r.state == MV5_LEARNED) snprintf(s, sizeof s, "M %s learned", seq);
    else snprintf(s, sizeof s, "M %s %d %.17g %d %.17g %.17g %.17g %.17g %.2f %.2f", seq, r.level, r.health, r.counts,
                  r.out[0], r.out[1], r.out[2], r.out[3], micros(t0, t1), r.counts ? us_tpu : -1.0);
    put_line(s);
}

static void network_request(char *p)
{
    char seq[11], s[256];
    double x[MV4_N_IN], out[MV4_N_OUT], ref[MV4_N_OUT];
    int a0[MV4_N_IN], ovf = 0;
    int32_t acc[MV4_NEURONS];
    if (!sequence(&p, seq)) return;
    const char *why = numbers(&p, x, MV4_N_IN);
    for (int i = 0; !why && i < MV4_N_IN; i++) if (!(fabs(x[i]) <= X_LIMIT)) why = "an input is out of range";
    if (why) { error_line(seq, why); return; }
    XTime t0, t1;
    XTime_GetTime(&t0);
    infer(x, a0, acc, ref, 0, &ovf);
    XTime_GetTime(&t1);
    tpu_wrong = 0;
    network(x, out);
    if (tpu_wrong) { error_line(seq, TPU_WRONG); return; }
    snprintf(s, sizeof s, "S %s %s %.17g %.17g %.17g %.17g %.17g %.2f %.2f", seq, MV4_STATUS_NAMES[status_of(out)],
             100.0 / (1.0 + exp(-out[3])), out[0], out[1], out[2], out[3], micros(t0, t1), us_tpu);
    put_line(s);
}

#ifdef ADC_BASE
#define SENSOR 1

static void put_bytes(const unsigned char *b, size_t n)
{
#ifdef MODELV5_PC
    fwrite(b, 1, n, stdout);
    fflush(stdout);
#else
    extern void outbyte(char c);                 /* not through stdio: the BSP adds a CR before every LF */
    while (n--) outbyte((char)*b++);
#endif
}

static void window_request(char *p)
{
    static uint16_t window[ADC_N];
    char seq[11], head[64];
    uint32_t rpm;
    if (!sequence(&p, seq)) return;
    const char *why = word(&p) ? "W takes a sequence number only" : sensor_capture(window, &rpm);
    if (why) { error_line(seq, why); return; }
    snprintf(head, sizeof head, "W %s %u %u %u", seq, ADC_N, ADC_FS, (unsigned)rpm);
    uint32_t crc = crc32_add(crc32_add(0, head, strlen(head)), window, sizeof window);
    unsigned char tail[4] = { (unsigned char)crc, (unsigned char)(crc >> 8), (unsigned char)(crc >> 16), (unsigned char)(crc >> 24) };
    put_line(head);
    put_bytes((const unsigned char *)window, sizeof window);
    put_bytes(tail, sizeof tail);
}
#else
#define SENSOR 0

static void window_request(char *p)
{
    char seq[11];
    if (sequence(&p, seq)) error_line(seq, "this build has no sensor (use a sensor build)");
}
#endif

static void identity_request(void)
{
    char s[64];
    snprintf(s, sizeof s, "I %08lx %d %d %d", (unsigned long)network_crc(), MV4_N_IN, pe, SENSOR);
    put_line(s);
}

int main(void)
{
    static char line[LINE_SIZE];
#ifdef _WIN32
    _setmode(_fileno(stdout), _O_BINARY);        /* the PC build: the same bytes as a board sends */
#endif
#if defined(MODELV5_BAUD) && !defined(MODELV5_PC)
    set_baud();
#endif
    /* reading the TPU's address without its bitstream loaded hangs the bus: load the bitstream first */
    pe = Xil_In32(TPU_BASE + REG_ID) == TPU_ID;
    mv5_new(&machine);
    put_line(pe ? "READY modelv5_link v1 pe=1" : "READY modelv5_link v1 pe=0");
    for (;;) {
        int r = read_line(line, sizeof line);
        char *rest = line + 1;
        if (r < 0) return 0;
        if (r) error_line("-", r == 1 ? "line too long" : "NUL byte in line");
        else if (!line[0]) continue;
        else if (!strcmp(line, "PING")) put_line("PONG");
        else if (!strcmp(line, "I")) identity_request();
        else if (line[1] && line[1] != ' ') error_line("-", "unknown command");
        else if (line[0] == 'N') new_request(rest);
        else if (line[0] == 'M') measure_request(rest);
        else if (line[0] == 'R') network_request(rest);
        else if (line[0] == 'W') window_request(rest);
        else error_line("-", "unknown command");
    }
}
