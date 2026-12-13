# Tiny-TPU V1 layout: local signoff results (16 Nov 2026)

Source files for the chip numbers on Marco's capstone slides ("RTL to layout", "Physical design",
"Tapeout decision"). These are **local** LibreLane 3.0.14 results (SKY130A PDK `8afc8346`), not a GitHub
Actions run. The official Tiny Tapeout GitHub rerun is still an open item in `tinytpu/README.md`.

## Same RTL as today's chip

The run used `tinytpu/chip/src/project.v` and `tiny_tpu_pe.v` byte for byte. SHA-256 hashes in
`exact-rtl-verification.json` match the files on `main` (checked 13 Dec 2026, commit `ef77c19`):

| File | SHA-256 |
|---|---|
| `project.v` | `36b0410a…c197c3` |
| `tiny_tpu_pe.v` | `93508430…c4f50e` |

The physical settings used are the ones now in `tinytpu/chip/src/config.json` (slow/fast-corner repair,
repair after global routing). The RTL test suite was rerun on `main` on 13 Dec 2026: `TESTS=2 PASS=2 FAIL=0`.

## V1 (`v1/`): 1 tile, 50 MHz, clean

| Slide claim | Value in the files | File |
|---|---|---|
| 395 logic cells before layout | `synthesis_cells: 395` | `v1/physical.json` |
| 700 non-fill cells | `physical_nonfill_cells: 700` | `v1/physical.json` |
| 4,780 µm² non-fill cell area | `4779.58` | `v1/physical.json` |
| Setup slack +5.06 ns | `5.0551` | `v1/physical.json`, `v1/metrics.csv` |
| Hold slack +0.109 ns | `0.1088` | `v1/physical.json`, `v1/metrics.csv` |
| 0 DRC / LVS / antenna / slew / cap / fanout violations | all 0 | `v1/physical.json`, `v1/metrics.csv` |
| 15/15 prechecks | 15 checks, all pass | `v1/precheck.md` |
| 2/2 routed gate tests | `TESTS=2 PASS=2 FAIL=0` | `v1/gate-tests.log` |
| Layout image | KLayout render of the GDS | `v1/layout.png`, `v1/tt_um_titaniumthunder_tiny_tpu.gds` |

Check it yourself:

```
python tinytpu/check_signoff.py Marco/tinytpu_v1_layout_20261116/v1/metrics.csv   # ends with CLEAN
```

## V2 (`v2/`): historical, removed from the repo on 1 Dec

16 tiles at 25 MHz (50 MHz failed setup). 15/15 prechecks and setup/hold met, but **32 transition and
2 fanout violations** remain (worst transition 0.887 ns vs 0.750 ns limit): `v2/physical.json`,
`v2/remaining-electrical.txt`. This is why V1 was kept.

## History

- `CORRECTION.md`: why the 14 Nov layouts in `docs/tinytapeout-review/` (10 MHz, 849 cells, 6,601 µm²) are a
  **different, derived circuit** and must not be quoted for `tinytpu/chip/`; and how V1 went from 33 slew
  violations (13 Nov GitHub build) to 0 with settings only, no RTL change.
- `COMPARISON.md`: the 16 Nov V1 vs V2 write-up. Its links point to the `tinytapeout-review-20261115` branch,
  which no longer exists; the files it describes are the ones in this folder.
