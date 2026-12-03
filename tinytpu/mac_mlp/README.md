# Tiny-TPU RSCL model -> ZedBoard header

`export_mac_mlp.py` reads the professor's `int4_package.json` and `golden_vectors.json` (by default from
`tinytpu/chip/test/`) and writes the model and 64 test rows to `tinytpu/fpga_zed/sw/tinytpu_model.h`, the header of
the ARM program `tinytpu_model_test.c`.

The script first re-runs the professor's contract and stops if a sum, logit or class differs from
`golden_vectors.json`. It also stops if the on-chip integer path differs from the contract on a golden row.
See `../fpga_zed/README.md` for how to test.

```
python tinytpu/mac_mlp/export_mac_mlp.py
```

Its outputs for the MAC Attack accelerator were dropped when that design was removed (1 Dec 2026, commit `f8d6c87d`).
