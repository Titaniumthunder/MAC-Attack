# Vivado timing and utilization: build history (15–22 Oct 2026)

This page replaces 33 raw `.rpt` files: the main numbers from each build are below. Two builds still have their full
reports in this folder:

- **v9** (`timing_summary_v9.rpt`, `utilization_v9.rpt`): design 1 (the matrix multiplier) **meets 250 MHz**.
- **v13** (`timing_summary_v13.rpt`, `utilization_v13.rpt`): design 2 (the on-chip MLP) **meets 214 MHz**. This is the
  final build.

The other reports are in git history: `git show c8187cc:Alex/utilization.rpt`, or
`git log --oneline -- Alex/` to find the commit for any of them.

Board: ZedBoard, Zynq `xc7z020clg484-1`, Vivado 2019.1. Clock: `clk_fpga_0` (FCLK_CLK0 from the PS).

## How to read it

- **WNS** (worst negative slack, setup): above 0 means the clock target is met. Below 0 means the slowest path is
  too slow by that many ns.
- **TNS / Failing**: total negative slack and how many endpoints fail. 0 / 0 means it passes.
- **WHS** (hold): must be above 0. It was above 0 in every build.
- **Resources**: amount used and the percentage of the Zynq-7020. BRAM is counted in 36 Kb tiles.

## Every build

| Build | Date | Target clock | Setup WNS (ns) | Failing endpoints | Hold WHS (ns) | LUTs | FFs | BRAM | DSPs | Result |
|---|---|---|---|---|---|---|---|---|---|---|
| v1 | Oct 15 | 20 ns / 50 MHz | +4.664 | 0 | — | 7,563 (14.2%) | 3,573 (3.4%) | 68 (48.6%) | 0 | ✅ first build, P=8 |
| _100 | Oct 16 | 10 ns / 100 MHz | −2.263 | — | — | — | — | — | — | ❌ 16 logic levels in the address path |
| v2 | Oct 16 | 7 ns / 143 MHz | +0.456 | 0 | 0.046 | 2,062 (3.9%) | 2,252 (2.1%) | 6 (4.3%) | 128 (58.2%) | ✅ |
| v3 | Oct 16 | 6 ns / 167 MHz | +0.176 | 0 | 0.028 | 1,755 (3.3%) | 2,536 (2.4%) | 6 (4.3%) | 128 (58.2%) | ✅ |
| v4 | Oct 17 | 5 ns / 200 MHz | +0.209 | 0 | 0.015 | 2,779 (5.2%) | 4,532 (4.3%) | 6 (4.3%) | 64 (29.1%) | ✅ |
| v5 | Oct 17 | 5 ns / 200 MHz | +0.529 | 0 | 0.014 | 2,192 (4.1%) | 3,847 (3.6%) | 4.5 (3.2%) | 64 (29.1%) | ✅ |
| v6 | Oct 17 | 4 ns / 250 MHz | −0.263 | 45 | 0.037 | 1,119 (2.1%) | 2,895 (2.7%) | 4.5 (3.2%) | 64 (29.1%) | ❌ |
| v7 | Oct 18 | 5 ns / 200 MHz | +0.259 | 0 | 0.037 | 1,096 (2.1%) | 2,792 (2.6%) | 4.5 (3.2%) | 64 (29.1%) | ✅ |
| v8 | Oct 19 | 4 ns / 250 MHz | −0.081 | 6 | 0.051 | 1,170 (2.2%) | 2,997 (2.8%) | 4.5 (3.2%) | 64 (29.1%) | ❌ almost |
| **v9** | Oct 19 | 4 ns / 250 MHz | **+0.008** | 0 | 0.019 | 1,170 (2.2%) | 2,997 (2.8%) | 4.5 (3.2%) | 64 (29.1%) | ✅ **design 1 at 250 MHz** |
| v10 | Oct 22 | 4 ns / 250 MHz | −0.156 | 34 | 0.011 | 4,403 (8.3%) | 6,221 (5.9%) | 7.5 (5.4%) | 80 (36.4%) | ❌ design 2 (on-chip MLP) |
| v11 | Oct 22 | 4 ns / 250 MHz | −0.175 | 36 | 0.020 | 4,470 (8.4%) | 6,571 (6.2%) | 7.5 (5.4%) | 80 (36.4%) | ❌ |
| v12 | Oct 22 | 4 ns / 250 MHz | −0.029 | 6 | 0.037 | 4,440 (8.4%) | 7,147 (6.7%) | 7.5 (5.4%) | 80 (36.4%) | ❌ almost |
| **v13** | Oct 22 | 4.666 ns / 214 MHz | **+0.081** | 0 | 0.024 | 4,402 (8.3%) | 7,048 (6.6%) | 7.5 (5.4%) | 80 (36.4%) | ✅ **design 2 at 214 MHz (final)** |

v1's figures come from a hierarchical report: 4 RAMB36 + 128 RAMB18 = 68 tiles. Its setup slack comes from
`timing_paths.rpt`. `_100` has only path reports. There was no v1 or `_100` timing summary.

## What limited the clock (worst paths)

| Build | Slack (ns) | Worst path | Delay | Logic levels |
|---|---|---|---|---|
| v1 (50 MHz) | +4.664 | `u_core/t_reg` → `bmem` BRAM address | 14.24 ns | 14 (9 × CARRY4) |
| _100 (100 MHz) | −2.263 | `u_core/t_reg` → `amem` BRAM address | 11.46 ns | 16 (11 × CARRY4) |
| _100 (other paths) | −1.768 | `u_core/nt_reg` → `b_lanes_q` reset | 11.02 ns | 19 (12 × CARRY4) |
| v2 (143 MHz) | +0.456 | PS7 AXI → `ld_row_reg` clock enable | 6.08 ns | 5 |
| v3 (167 MHz) | +0.176 | `ld_sel_reg` → `ld_row_reg` clock enable | 5.53 ns | 5 |
| v6 (250 MHz) | −0.263 | `cmem` BRAM read → `core_rd_q_reg` | 4.16 ns | 2 (LUT6 + MUXF7) |

**What changed between builds:**
- **Before v2:** long carry chains (counters feeding BRAM addresses) set the limit. After they were fixed,
  logic depth fell from 14–19 levels to 5.
- **v2 to v5:** the AXI load/control path set the limit.
- **v6 onward:** at 250 MHz, the BRAM read → mux → register path set the limit. By v9 it met timing with
  +0.008 ns to spare.
- **Design 2 (v10 to v13):** it adds about 3,000 LUTs, about 4,000 FFs and 16 DSPs for the on-chip MLP, and could not
  close 250 MHz. It was retargeted to 214 MHz in v13. The Zynq gives FCLK0 214.286 MHz when 225 MHz is asked for.
