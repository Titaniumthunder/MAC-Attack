/*
 * Copyright (c) 2026 MAC Attack (Alex Salamati, James Manikyan, Marco Flores)
 * SPDX-License-Identifier: Apache-2.0
 *
 * ad7988_capture: reads an AD7988-1 ADC (EVAL-AD7988-1-PMDZ) at 96,000 samples/s into block RAM, one window
 * (153,600 samples = 1.6 s) per START. Shared by the ZedBoard and the ZCU104 builds, like tiny_tpu_axi.v.
 *
 * ADC interface: AD7988-1 datasheet Rev. H, "CS mode, 3-wire" (Figure 34; SDI is tied high on the board).
 *   CNV rises (conversion starts) -> CNV stays high 9.6 us (tCONV max 9.5 us) -> CNV falls, SDO shows D15 ->
 *   16 SCK pulses at CLK_HZ / (2 * SCK_HALF) = 25 MHz, each falling edge brings the next bit (tDSDO max 11 ns).
 *   A bit is sampled on the clock edge that drives the NEXT falling edge: a full SCK period (40 ns) after the
 *   edge that launched it.
 * Rate: a fractional divider, so the average is exactly FS_HZ for the CLK_HZ given. At 100 MHz the CNV periods
 *   are 1042, 1042, 1041 clocks (1041.67 on average): each edge is within 7 ns of the ideal one.
 *
 * Registers (32-bit; byte offsets in a 1 MB space):
 *   0x00000 CTRL    write bit 0 = 1: start a window (ignored while busy, and flagged)
 *   0x00004 STATUS  [0] busy  [1] done  [2] overrun: START written while busy  [3] window read while busy
 *                   (bits 2 and 3 are cleared by the next accepted START)
 *   0x00008 COUNT   samples stored so far
 *   0x0000C ID      0x41444331 ("ADC1")
 *   0x00010 NSAMP   samples per window
 *   0x00014 FS      samples per second
 *   0x80000 +4k     window: sample 2k in [15:0], sample 2k+1 in [31:16] (raw ADC codes)
 */

`default_nettype none

module ad7988_capture #(
    parameter integer CLK_HZ    = 100000000,  // the real frequency of s_axi_aclk
    parameter integer FS_HZ     = 96000,
    parameter integer N_SAMPLES = 153600,     // even
    parameter integer CNV_CYC   = 0,          // clocks CNV is high; 0 = 9.6 us worth (simulation overrides it)
    parameter integer LEAD      = 4,          // clocks from CNV falling to the first SCK rising edge
    parameter integer SCK_HALF  = 2           // clocks per SCK half period
) (
    (* X_INTERFACE_INFO = "xilinx.com:signal:clock:1.0 s_axi_aclk CLK" *)
    (* X_INTERFACE_PARAMETER = "ASSOCIATED_BUSIF s_axi, ASSOCIATED_RESET s_axi_aresetn" *)
    input  wire        s_axi_aclk,
    (* X_INTERFACE_INFO = "xilinx.com:signal:reset:1.0 s_axi_aresetn RST" *)
    (* X_INTERFACE_PARAMETER = "POLARITY ACTIVE_LOW" *)
    input  wire        s_axi_aresetn,

    input  wire [19:0] s_axi_awaddr,
    input  wire [2:0]  s_axi_awprot,
    input  wire        s_axi_awvalid,
    output reg         s_axi_awready,
    input  wire [31:0] s_axi_wdata,
    input  wire [3:0]  s_axi_wstrb,
    input  wire        s_axi_wvalid,
    output reg         s_axi_wready,
    output wire [1:0]  s_axi_bresp,
    output reg         s_axi_bvalid,
    input  wire        s_axi_bready,

    input  wire [19:0] s_axi_araddr,
    input  wire [2:0]  s_axi_arprot,
    input  wire        s_axi_arvalid,
    output reg         s_axi_arready,
    output reg  [31:0] s_axi_rdata,
    output wire [1:0]  s_axi_rresp,
    output reg         s_axi_rvalid,
    input  wire        s_axi_rready,

    output reg         adc_cnv,
    output reg         adc_sck,
    input  wire        adc_sdo
);

  localparam [31:0] ID = 32'h4144_4331;    // "ADC1"
  localparam integer CNV    = (CNV_CYC != 0) ? CNV_CYC : ((CLK_HZ / 1000) * 96 + 9999) / 10000;
  localparam integer WORDS  = N_SAMPLES / 2;
  localparam integer AW     = $clog2(WORDS);
  localparam integer CW     = $clog2(N_SAMPLES + 1);

  wire clk = s_axi_aclk;
  wire rst = ~s_axi_aresetn;

  // CNV high, then the 16-bit read, must end before the next CNV: at the shipped values CLK_HZ must be about 85 MHz
  // or more. A slower clock stops the build here, on a module that does not exist and whose name says why.
  generate
    if (CNV + LEAD + 32 * SCK_HALF > CLK_HZ / FS_HZ) begin : g_clock_too_slow
      ERROR_ad7988_capture_the_read_does_not_fit_in_the_sample_period u_error ();
    end
  endgenerate

  assign s_axi_bresp = 2'b00;
  assign s_axi_rresp = 2'b00;

  // ---------------------------------------------------------------- AXI write channel (CTRL only)
  reg        aw_have, w_have;
  reg [19:0] aw_addr;
  reg        w_bit0;

  wire aw_take = s_axi_awvalid & s_axi_awready;
  wire w_take  = s_axi_wvalid & s_axi_wready;
  wire aw_now  = aw_have | aw_take;
  wire w_now   = w_have | w_take;
  wire [19:0] waddr_now = aw_have ? aw_addr : s_axi_awaddr;
  wire        wbit_now  = w_have ? w_bit0 : s_axi_wdata[0];
  wire do_write  = aw_now & w_now & ~s_axi_bvalid;
  wire start_cmd = do_write & (waddr_now[19:2] == 18'd0) & wbit_now;

  always @(posedge clk) begin
    if (rst) begin
      aw_have <= 1'b0; w_have <= 1'b0; aw_addr <= 20'd0; w_bit0 <= 1'b0;
      s_axi_awready <= 1'b0; s_axi_wready <= 1'b0; s_axi_bvalid <= 1'b0;
    end else begin
      s_axi_awready <= ~aw_now & ~s_axi_bvalid & ~do_write;
      s_axi_wready  <= ~w_now & ~s_axi_bvalid & ~do_write;
      if (aw_take) aw_addr <= s_axi_awaddr;
      if (w_take)  w_bit0  <= s_axi_wdata[0];
      if (do_write) begin
        aw_have <= 1'b0; w_have <= 1'b0; s_axi_bvalid <= 1'b1;
      end else begin
        if (aw_take) aw_have <= 1'b1;
        if (w_take)  w_have  <= 1'b1;
        if (s_axi_bvalid & s_axi_bready) s_axi_bvalid <= 1'b0;
      end
    end
  end

  // ---------------------------------------------------------------- capture
  reg          busy, done, overrun, early;
  reg [27:0]   acc;                 // fractional divider
  reg [15:0]   t;                   // clocks since CNV rose (stays at all ones when no conversion has started)
  reg [CW-1:0] started, count;      // conversions started, samples stored
  reg [4:0]    falls;               // SCK falling edges still to come
  reg [3:0]    hcnt;
  reg          fell;                // SCK fell on the last edge: sdo_q holds the bit sampled on that edge
  reg [15:0]   shift, even_half;

  (* IOB = "TRUE" *) reg sdo_q;
  always @(posedge clk) sdo_q <= adc_sdo;

  wire [28:0] acc_sum = {1'b0, acc} + FS_HZ;
  wire        tick    = busy & (acc_sum >= CLK_HZ);
  wire [15:0] sample  = {shift[14:0], sdo_q};
  wire        sample_done = busy & fell & (falls == 5'd0);

  always @(posedge clk) begin
    if (rst) begin
      busy <= 1'b0; done <= 1'b0; overrun <= 1'b0; acc <= 28'd0; t <= 16'hFFFF;
      started <= {CW{1'b0}}; count <= {CW{1'b0}}; falls <= 5'd0; hcnt <= 4'd0; fell <= 1'b0;
      shift <= 16'd0; even_half <= 16'd0; adc_cnv <= 1'b0; adc_sck <= 1'b0;
    end else begin
      fell <= 1'b0;
      if (start_cmd & ~busy) begin
        // the first CNV comes a whole period later (> 10 us): a reset may have left the ADC converting
        busy <= 1'b1; done <= 1'b0; overrun <= 1'b0; acc <= 28'd0; t <= 16'hFFFF;
        started <= {CW{1'b0}}; count <= {CW{1'b0}}; falls <= 5'd0;
      end else if (busy) begin
        if (start_cmd) overrun <= 1'b1;
        acc <= tick ? acc_sum - CLK_HZ : acc_sum[27:0];
        if (tick & (started != N_SAMPLES)) begin
          adc_cnv <= 1'b1;
          t       <= 16'd0;
          started <= started + 1'b1;
        end else begin
          if (t != 16'hFFFF) t <= t + 1'b1;
          if (t == CNV - 1) adc_cnv <= 1'b0;
        end

        if (t == CNV + LEAD - 1) begin
          adc_sck <= 1'b1; hcnt <= 4'd0; falls <= 5'd16;
        end else if (falls != 5'd0) begin
          if (hcnt != SCK_HALF - 1) hcnt <= hcnt + 1'b1;
          else begin
            hcnt    <= 4'd0;
            adc_sck <= ~adc_sck;
            if (adc_sck) begin fell <= 1'b1; falls <= falls - 1'b1; end
          end
        end

        if (fell) shift <= sample;
        if (sample_done) begin
          if (~count[0]) even_half <= sample;
          count <= count + 1'b1;
          if (count == N_SAMPLES - 1) begin busy <= 1'b0; done <= 1'b1; end
        end
      end
    end
  end

  // ---------------------------------------------------------------- window RAM: one write port, one read port, no reset
  (* ram_style = "block" *) reg [31:0] mem [0:WORDS-1];
  reg [31:0] mem_q, mem_r;

  wire ar_take = s_axi_arvalid & s_axi_arready;

  always @(posedge clk) if (sample_done & count[0]) mem[count[AW:1]] <= {sample, even_half};
  always @(posedge clk) if (ar_take) mem_q <= mem[s_axi_araddr[AW+1:2]];
  always @(posedge clk) mem_r <= mem_q;      // a second stage for the way out of the RAM

  // ---------------------------------------------------------------- AXI read channel
  reg        rd_pending, rd_ready, rd_window, rd_inside;
  reg [4:0]  rd_reg;

  always @(posedge clk) begin
    if (rst) begin
      s_axi_arready <= 1'b0; s_axi_rvalid <= 1'b0; s_axi_rdata <= 32'd0;
      rd_pending <= 1'b0; rd_ready <= 1'b0; rd_window <= 1'b0; rd_inside <= 1'b0; rd_reg <= 5'd0; early <= 1'b0;
    end else begin
      s_axi_arready <= s_axi_arvalid & ~s_axi_arready & ~s_axi_rvalid & ~rd_pending & ~rd_ready;
      rd_ready      <= rd_pending;
      if (start_cmd & ~busy) early <= 1'b0;
      if (ar_take) begin
        rd_pending <= 1'b1;
        rd_window  <= s_axi_araddr[19];
        rd_inside  <= s_axi_araddr[19] ? (s_axi_araddr[18:2] < WORDS) : (s_axi_araddr[18:7] == 12'd0);
        rd_reg     <= s_axi_araddr[6:2];
        if (s_axi_araddr[19] & busy) early <= 1'b1;
      end
      if (rd_pending) rd_pending <= 1'b0;
      if (rd_ready) begin
        s_axi_rvalid <= 1'b1;
        if (~rd_inside)     s_axi_rdata <= 32'd0;
        else if (rd_window) s_axi_rdata <= mem_r;
        else case (rd_reg)
          5'd1:    s_axi_rdata <= {28'd0, early, overrun, done, busy};
          5'd2:    s_axi_rdata <= count;
          5'd3:    s_axi_rdata <= ID;
          5'd4:    s_axi_rdata <= N_SAMPLES;
          5'd5:    s_axi_rdata <= FS_HZ;
          default: s_axi_rdata <= 32'd0;
        endcase
      end else if (s_axi_rvalid & s_axi_rready) begin
        s_axi_rvalid <= 1'b0;
      end
    end
  end

  wire _unused = &{s_axi_awprot, s_axi_arprot, s_axi_wstrb, s_axi_wdata[31:1], waddr_now[1:0],
                   s_axi_araddr[1:0], 1'b0};

endmodule

`default_nettype wire
