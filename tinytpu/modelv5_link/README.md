# modelv5_link: modelV5 on the ZedBoard or the ZCU104

The board watches one machine by itself. The PC sends each measurement over the serial line; the board turns it into the
network's 12 inputs, its TPU computes the network, and the board answers with the status. `modelV5/live.py --board` and
the dashboard (`modelV5/dashboard/`) use it. The PC computes the same thing and says so if the two ever differ.

| File | What |
|---|---|
| `modelv5_link.c` | The board's program. Its requests and answers are listed at the top |
| `mv5_pipeline.h` | modelV5's set-up, inputs and status rules in C: what `modelV5/pipeline.py` does |
| `../fpga_zed/sw/modelv5_int4.h` | The network's numbers, written by `modelV5/hardware_int4.py --to-zed` |
| `../fpga_zed/sw/modelv5_int4_test.c` | A test of the network alone, for the board or the Vivado simulator |
| `../../modelV5/tests/test_board.py` | The tests that need no board: this program, built with gcc, against Python |

modelV3's programs (`board_link`, `modelv3_int4_test`) are not changed and still work: which one runs is decided by which
one you load.

## On the ZedBoard

1. Cables: J17 (programming) and J14 (serial) to the PC, boot jumpers on JTAG, power on.
2. Build the programs (about 2 minutes), then load the network's test. In a Windows Command Prompt in `tinytpu\fpga_zed`:
```
C:\Xilinx\SDK\2019.1\bin\xsct.bat sdk_build.tcl
C:\Xilinx\SDK\2019.1\bin\xsct.bat run_on_board.tcl modelv5_int4_test
```
   A terminal on J14's COM port (115200 8N1) shows `ALL MODELV5 INT4 TESTS PASSED (4/4)`. Close the terminal.
3. Load modelV5 and run it, here with a recorded bearing:
```
C:\Xilinx\SDK\2019.1\bin\xsct.bat run_on_board.tcl modelv5_link
python ..\..\modelV5\live.py --replay B16 --board COM5
```

The ZCU104 works the same from `tinytpu\fpga_zcu104`, but its Vivado project has to be built first (see its README).
Sensor builds also answer `W`, so a sensor on the board (`modelV4/sensor_board_example.json`) works over the same cable.

## Speed

The TPU does not make this faster: on 2 December modelV3's larger network took the ZedBoard's ARM alone 20 us and the ARM
with the TPU 225 us, because each multiplication goes over the bus. A measurement comes every 18 s, so either is plenty.
