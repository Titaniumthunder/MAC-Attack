// Behavioral AD7988-1 in "CS mode, 3-wire" (SDI tied high), from the datasheet Rev. H: Table 4 and Figure 34.
// It plays the worst case: the conversion takes the full tCONV, SDO is unknown between tHSDO and tDSDO, and every
// timing rule the host breaks is counted in `errors`. DELAY is the board's delay each way (wires, level shifters).
`timescale 1ns / 1ps

module ad7988_1_model #(
    parameter real TCONV = 9500.0,   // max
    parameter real TACQ  = 500.0,    // min
    parameter real TCYC  = 10000.0,  // min
    parameter real TCNVH = 500.0,    // min
    parameter real TSCK  = 12.0,     // min, VIO above 3 V
    parameter real TSCKL = 4.5,
    parameter real TSCKH = 4.5,
    parameter real THSDO = 3.0,      // min
    parameter real TDSDO = 11.0,     // max, VIO above 3 V
    parameter real TEN   = 10.0,     // max
    parameter real TDIS  = 20.0,     // max
    parameter real DELAY = 4.0
) (
    input  wire cnv,
    input  wire sck,
    output reg  sdo
);
  reg cnv_a, sck_a, sdo_a;
  always @(cnv)   cnv_a <= #(DELAY) cnv;
  always @(sck)   sck_a <= #(DELAY) sck;
  always @(sdo_a) sdo   <= #(DELAY) sdo_a;

  integer k = 0;          // conversions started since time 0
  integer errors = 0;
  integer nbits = 0;      // SCK falling edges in the current read
  reg     reading = 0;
  reg [15:0] code;
  real t_cnv = 0, t_up = 0, t_down = 0;

  // the "analog input" of conversion i: corner codes first, then a pattern with every bit busy
  function [15:0] code_of(input integer i);
    case (i)
      0: code_of = 16'h0000;
      1: code_of = 16'hFFFF;
      2: code_of = 16'h8000;
      3: code_of = 16'h7FFF;
      4: code_of = 16'hAAAA;
      5: code_of = 16'h5555;
      default: code_of = i * 40503 + (i >> 7) + 12345;
    endcase
  endfunction

  task violation(input [511:0] what);
    begin
      errors = errors + 1;
      if (errors <= 5) $display("AD7988-1 model: %0s at %0t ns (conversion %0d)", what, $realtime, k - 1);
    end
  endtask

  initial sdo_a = 1'bz;

  always @(posedge cnv_a) begin
    if (k > 0) begin
      if ($realtime - t_cnv < TCYC) violation("tCYC: CNV rose too soon");
      if ($realtime - t_cnv < TCONV + TACQ) violation("tACQ: not enough acquisition time");
      // still clocking bits out when the next conversion starts (a read cut off by a reset is long over by then)
      if (reading && nbits > 0 && nbits < 16 && $realtime - t_down < 1000) violation("CNV rose before all 16 bits were read");
    end
    t_cnv   = $realtime;
    code    = code_of(k);
    k       = k + 1;
    reading = 0;
    sdo_a  <= #(TDIS) 1'bz;
  end

  always @(negedge cnv_a) if (k > 0) begin
    if ($realtime - t_cnv < TCNVH) violation("tCNVH: CNV pulse too short");
    if ($realtime - t_cnv < TCONV) violation("CNV fell before the conversion ended");
    reading = 1;
    nbits   = 0;
    sdo_a  <= 1'bx;
    sdo_a  <= #(TEN) code[15];
  end

  always @(posedge sck_a) if (k > 0) begin
    if (!reading) violation("SCK pulse outside a read");
    if (nbits > 0 && $realtime - t_up < TSCK) violation("tSCK: SCK period too short");
    if (nbits > 0 && $realtime - t_down < TSCKL) violation("tSCKL: SCK low too short");
    t_up = $realtime;
  end

  always @(negedge sck_a) if (k > 0 && reading) begin
    if ($realtime - t_up < TSCKH) violation("tSCKH: SCK high too short");
    t_down = $realtime;
    nbits  = nbits + 1;
    sdo_a <= #(THSDO) 1'bx;
    if (nbits < 16) sdo_a <= #(TDSDO) code[15 - nbits];
    else begin
      sdo_a <= #(TDIS) 1'bz;
      reading = 0;
    end
  end
endmodule
