# The PS-to-PL address map and the PL clock, in one place: create_tinytpu_zcu104_project.tcl assigns them in the block
# design, sdk_build.tcl passes them to the C code as -D flags (TPU_BASE, ADC_BASE, HALL_TIMER_BASE, HALL_TIMER_HZ).
# M_AXI_HPM0_FPD decodes 0xA0000000 - 0xAFFFFFFF on the Zynq UltraScale+ (the ZedBoard's 0x43C00000 does not exist here).
set PL_CLK_MHZ 100
set TPU_BASE   0xA0000000
set TMR_BASE   0xA0020000
set ADC_BASE   0xA0100000
set AXI_RANGE  0x00010000   ;# 64 KB
set ADC_RANGE  0x00100000   ;# 1 MB: the capture block's registers and its 300 KB window
set BOARD_LINK_BAUD 921600       ;# board_link's UART rate: a 300 KB window takes 3.3 s (FT4232HL bridge)
