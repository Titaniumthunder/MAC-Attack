/*
 * board_link.c: runs modelV3's INT4 flow on inputs sent by the PC over the serial line, and sends back the result and
 * its timing; in a sensor build (-DADC_BASE) it also captures a window from the ADC and sends it. 8N1, 115200 baud
 * unless built with -DBOARD_LINK_BAUD. One source for the ZedBoard, the ZCU104 and the PC build (-DBOARD_LINK_PC;
 * test/ links it with ../fpga_zcu104/test/pc_tpu_model.c). The model flow is ../fpga_zed/sw/modelv3_int4_flow.h.
 *
 *   board at boot  READY board_link v1 pe=<0|1>                 pe=1: the Tiny-TPU ID register reads correctly
 *   PING           PONG
 *   R <seq> <13 inputs>
 *                  S <seq> <status> <health%> <out0> <out1> <out2> <out3> <us_arm> <us_pe>     us_pe = -1 without a PE
 *   W <seq>        W <seq> <samples> <fs> <rpm>  then the samples (uint16 little-endian) and a CRC-32 (4 bytes,
 *                  little-endian; zlib's, over the header text without its line ending and then the sample bytes)
 *   bad request    E <seq or -> <reason>                        and it keeps running
 * Lines end with \n or \r\n. The inputs are pipeline.network_inputs()' 13 values for one measurement; status and
 * health are computed as in modelv3_int4_test.
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <math.h>
#include "xil_io.h"
#include "xtime_l.h"
#include "modelv3_int4_flow.h"
#ifdef ADC_BASE
#include "sensor_io.h"
#endif

#define LINE_SIZE 512
/* the inputs are slog values, sign(v) * ln(1 + min(|v|, 1e4)): nothing the pipeline makes is outside this */
#define X_LIMIT 9.2106

#if !defined(BOARD_LINK_PC) || defined(BOARD_LINK_INBYTE)
extern void outbyte(char c);                              /* the standalone BSP's raw UART write */
#endif
#ifdef BOARD_LINK_INBYTE
/* for a BSP where stdin does not deliver the UART's bytes as they come */
extern char inbyte(void);
static int get_char(void) { return (unsigned char)inbyte(); }
static void put_line(const char *s) { while (*s) outbyte(*s++); outbyte('\r'); outbyte('\n'); }
#else
static int get_char(void) { return getchar(); }
static void put_line(const char *s) { printf("%s\r\n", s); fflush(stdout); }
#endif

/* 0 = a line, 1 = too long, 2 = it holds a NUL byte, -1 = end of input (PC only). The rest of a bad line is eaten. */
static int read_line(char *buf, size_t size)
{
    size_t n = 0;
    int c, bad = 0;
    while ((c = get_char()) != '\n') {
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

#if defined(BOARD_LINK_BAUD) && !defined(BOARD_LINK_PC)
#include "xparameters.h"
#include "xuartps.h"
/* the window is 300 KB: move the console UART from the 115200 the BSP sets up to a rate that sends it in time */
static void set_baud(void)
{
    static XUartPs uart;
    for (int id = 0; id < XPAR_XUARTPS_NUM_INSTANCES; id++) {
        XUartPs_Config *cfg = XUartPs_LookupConfig((u16)id);
        if (cfg && cfg->BaseAddress == STDOUT_BASEADDRESS) {
            if (XUartPs_CfgInitialize(&uart, cfg, cfg->BaseAddress) == XST_SUCCESS) XUartPs_SetBaudRate(&uart, BOARD_LINK_BAUD);
            return;
        }
    }
}
#endif

/* the sequence number of "R <seq> ..." or "W <seq>" if it is 1 to 10 digits, else "-" */
static void seq_of(const char *line, char seq[11])
{
    size_t n = 0;
    strcpy(seq, "-");
    if ((line[0] != 'R' && line[0] != 'W') || line[1] != ' ') return;
    const char *p = line + 2;
    while (p[n] >= '0' && p[n] <= '9') n++;
    if (n >= 1 && n <= 10 && (p[n] == ' ' || p[n] == '\0')) { memcpy(seq, p, n); seq[n] = '\0'; }
}

static double micros(XTime a, XTime b) { return (double)(b - a) * 1e6 / (double)COUNTS_PER_SECOND; }

static void run_request(char *line, int pe)
{
    char seq[11], reply[256], us_pe[32] = "-1", why[64];
    seq_of(line, seq);
    if (seq[0] == '-') { error_line("-", "bad sequence number"); return; }

    double x[MV4_N_IN];
    int count = 0;
    strtok(line, " ");                                   /* "R" */
    strtok(NULL, " ");                                   /* seq */
    for (char *t = strtok(NULL, " "); t; t = strtok(NULL, " "), count++) {
        if (count >= MV4_N_IN) continue;
        char *end;
        x[count] = strtod(t, &end);
        if (end == t || *end) { snprintf(why, sizeof why, "input %d is not a number", count); error_line(seq, why); return; }
        if (!(fabs(x[count]) <= X_LIMIT)) { snprintf(why, sizeof why, "input %d out of range", count); error_line(seq, why); return; }
    }
    if (count != MV4_N_IN) { snprintf(why, sizeof why, "expected %d inputs, got %d", MV4_N_IN, count); error_line(seq, why); return; }

    int a0[MV4_N_IN], ovf = 0;
    int32_t acc[MV4_NEURONS], acc_pe[MV4_NEURONS];
    double out[MV4_N_OUT], out_pe[MV4_N_OUT];
    XTime t0, t1, t2;
    XTime_GetTime(&t0);
    infer(x, a0, acc, out, 0, &ovf);
    XTime_GetTime(&t1);
    if (pe) {
        infer(x, a0, acc_pe, out_pe, 1, &ovf);
        XTime_GetTime(&t2);
        /* a PE that disagrees with the ARM is a hardware fault: never report it as a result */
        if (ovf) { error_line(seq, "PE overflow flag set"); return; }
        if (memcmp(acc, acc_pe, sizeof acc)) { error_line(seq, "PE sums differ from the ARM's"); return; }
        snprintf(us_pe, sizeof us_pe, "%.2f", micros(t1, t2));
    }
    snprintf(reply, sizeof reply, "S %s %s %.17g %.17g %.17g %.17g %.17g %.2f %s", seq, MV4_STATUS_NAMES[status_of(out)],
             100.0 / (1.0 + exp(-out[3])), out[0], out[1], out[2], out[3], micros(t0, t1), us_pe);
    put_line(reply);
}

#ifdef ADC_BASE
static uint16_t window[ADC_N];

static void put_bytes(const unsigned char *b, size_t n)
{
#ifdef BOARD_LINK_PC
    fwrite(b, 1, n, stdout);
    fflush(stdout);
#else
    while (n--) outbyte((char)*b++);                      /* not through stdio: the BSP adds a CR before every LF */
#endif
}

static uint32_t crc32_add(uint32_t crc, const unsigned char *b, size_t n)
{
    static uint32_t table[256];
    if (!table[1]) for (uint32_t i = 0; i < 256; i++) {
        uint32_t c = i;
        for (int k = 0; k < 8; k++) c = c & 1u ? 0xEDB88320u ^ (c >> 1) : c >> 1;
        table[i] = c;
    }
    crc = ~crc;
    while (n--) crc = table[(crc ^ *b++) & 255u] ^ (crc >> 8);
    return ~crc;
}
#endif

static void window_request(const char *line)
{
    char seq[11];
    seq_of(line, seq);
    if (seq[0] == '-') { error_line("-", "bad sequence number"); return; }
    if (line[2 + strlen(seq)]) { error_line(seq, "W takes a sequence number only"); return; }
#ifndef ADC_BASE
    error_line(seq, "this build has no capture block (use a sensor build)");
#else
    uint32_t rpm;
    const char *why = sensor_capture(window, &rpm);
    if (why) { error_line(seq, why); return; }
    char head[64];
    snprintf(head, sizeof head, "W %s %u %u %u", seq, ADC_N, ADC_FS, (unsigned)rpm);
    /* both ARMs and the PC are little-endian: the array is already the bytes to send */
    uint32_t crc = crc32_add(crc32_add(0, (const unsigned char *)head, strlen(head)), (const unsigned char *)window, sizeof window);
    unsigned char tail[4] = { (unsigned char)crc, (unsigned char)(crc >> 8), (unsigned char)(crc >> 16), (unsigned char)(crc >> 24) };
    put_line(head);
    put_bytes((const unsigned char *)window, sizeof window);
    put_bytes(tail, sizeof tail);
#endif
}

int main(void)
{
    char line[LINE_SIZE], seq[11];
#if defined(BOARD_LINK_BAUD) && !defined(BOARD_LINK_PC)
    set_baud();
#endif
    /* reading the PE's address without its bitstream loaded hangs the bus: load the bitstream first */
    int pe = Xil_In32(TPU_BASE + REG_ID) == TPU_ID;
    put_line(pe ? "READY board_link v1 pe=1" : "READY board_link v1 pe=0");
    for (;;) {
        int r = read_line(line, sizeof line);
        if (r < 0) return 0;
        if (r) { seq_of(line, seq); error_line(seq, r == 1 ? "line too long" : "NUL byte in line"); }
        else if (!strcmp(line, "PING")) put_line("PONG");
        else if (!strncmp(line, "R ", 2) || !strcmp(line, "R")) run_request(line, pe);
        else if (!strncmp(line, "W ", 2) || !strcmp(line, "W")) window_request(line);
        else if (line[0]) error_line("-", "unknown command");
    }
}
