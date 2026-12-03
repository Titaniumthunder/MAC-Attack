// ad7988_capture wired to the AD7988-1 model. The clock is made here (10 ns); cocotb drives the AXI signals.
`timescale 1ns / 1ps

module tb #(
    parameter integer CLK_HZ = 100000000,
    parameter integer N_SAMPLES = 64,
    parameter integer CNV_CYC = 0,
    parameter integer LEAD = 4,
    parameter integer SCK_HALF = 2,
    parameter integer TCONV = 9500,
    parameter integer TACQ = 500,
    parameter integer TCYC = 10000,
    parameter integer TCNVH = 500,
    parameter integer DELAY = 4
) ();
  reg clk = 0;
  always #5 clk = ~clk;

  reg         aresetn = 0;
  reg  [19:0] awaddr = 0, araddr = 0;
  reg         awvalid = 0, wvalid = 0, bready = 0, arvalid = 0, rready = 0;
  reg  [31:0] wdata = 0;
  wire        awready, wready, bvalid, arready, rvalid;
  wire [31:0] rdata;
  wire [1:0]  bresp, rresp;
  wire        cnv, sck, sdo;

  ad7988_capture #(.CLK_HZ(CLK_HZ), .N_SAMPLES(N_SAMPLES), .CNV_CYC(CNV_CYC), .LEAD(LEAD), .SCK_HALF(SCK_HALF)) u (
      .s_axi_aclk(clk), .s_axi_aresetn(aresetn),
      .s_axi_awaddr(awaddr), .s_axi_awprot(3'b000), .s_axi_awvalid(awvalid), .s_axi_awready(awready),
      .s_axi_wdata(wdata), .s_axi_wstrb(4'hF), .s_axi_wvalid(wvalid), .s_axi_wready(wready),
      .s_axi_bresp(bresp), .s_axi_bvalid(bvalid), .s_axi_bready(bready),
      .s_axi_araddr(araddr), .s_axi_arprot(3'b000), .s_axi_arvalid(arvalid), .s_axi_arready(arready),
      .s_axi_rdata(rdata), .s_axi_rresp(rresp), .s_axi_rvalid(rvalid), .s_axi_rready(rready),
      .adc_cnv(cnv), .adc_sck(sck), .adc_sdo(sdo));

  ad7988_1_model #(.TCONV(TCONV), .TACQ(TACQ), .TCYC(TCYC), .TCNVH(TCNVH), .DELAY(DELAY)) adc (.cnv(cnv), .sck(sck), .sdo(sdo));
endmodule
