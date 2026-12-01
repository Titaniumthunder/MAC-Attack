# Machine Guardian feature spec for the C port (ZCU104 ARM)

Everything the host does between the ADC and the network outputs, in the order it does it. It is exactly what
modelV4's pipeline computes (`pipeline.py`, `model/anomaly_baseline.py`, `int4.py`). `reference.py` in this folder is
the same steps written loop-by-loop in Python. It matches the pipeline: the resampling and filter to 4e-15, the
features to 7e-16 relative, and the z-scores, network inputs, INT4 inputs and outputs exactly (`python reference.py`
prints the differences). Constants the C code needs are generated into `spec/feature_coeffs.h` (and
`spec/coeffs.json`); never retype them.

Use `double` everywhere except where this spec says `float`. The test vectors are in `spec/testvectors/` (last section).

```
AD7988-1 codes (96 kSPS, 1.6 s = 153,600 samples)
 -> g                                   1
 -> remove mean, resample to 42 kHz     2   67,200 samples
 -> 15 kHz zero-phase low-pass          3
 -> 7 features                          4   rms, peak, kurt, crest, 3 band RMS
 -> 7 model values (logs)               5
 -> z-scores against the baseline       6-7 baseline fitted once on 100 healthy measurements (commissioning)
 -> score s, g_score, history, rpm      7-9
 -> 13 inputs, slog, float32            10
 -> INT4 inputs -> network -> 4 outputs 11
 -> status ladder, health %             12
```

## 1. Capture and units (the BOM parts)

- Hardware (equipment list of 11 Nov 2026): EVAL-ADXL1005Z (ADXL1005, ~20 kHz RC on its output) into the
  EVAL-AD7988-1-PMDZ (AD7988-1, 16-bit SAR, SPI, 0 V to VREF, at most 100 kSPS) on the ZCU104.
- **Sample rate: 96 kSPS** (`MG_FS_ADC`). It is the fastest rate the pipeline takes that the AD7988-1 can run.
  **Do not use 42 kSPS** (the equipment list's note): the eval board's single 20 kHz RC is the only anti-alias
  filter, and everything between 21 and 63 kHz, the sensor's 42 kHz resonance included, would fold straight into
  the model's 0-15 kHz bands. At 96 kSPS only content above 81 kHz can fold below 15 kHz. There the RC and the
  sensor's roll-off above resonance have already taken it down more than 20 dB.
- One measurement = one capture of 1.6 s = 153,600 samples, one every ~18 s (training rows were 12-23 s apart; the
  history inputs and the ladder's counts assume that pace).
- **Codes to g.** The AD7988-1 gives straight binary, 0 at 0 V and 65535 at VREF - 1 LSB. The ADXL1005 sits at
  VDD/2 at 0 g with 20 mV/g x VDD / 5 (ratiometric):
  ```
  v = (code + 0.5) * VREF / 65536            middle of the code's step
  g = (v - VDD/2) / (0.020 * VDD / 5)
  ```
  With VDD = VREF = 5 V the codes span +/-125 g (the sensor clips at +/-100 g) and 1 code = 3.8 mg. The VREF of the
  Pmod board is not confirmed (the AD7988-1 accepts 2.5 to 5 V). Measure it, because it decides the setup:
  - VREF 5 V: run the ADXL1005 at 5 V (as simulated in `bom96_5v`).
  - VREF 2.5 V: the sensor must not run at 5 V (its 0 g level, 2.5 V, would sit at the top of the ADC's range and
    every positive half wave would be lost). Run it at 3.3 V: 13.2 mV/g, 0 g at 1.65 V. The codes then hold
    -125 g to +64 g, enough for this data (`bom96_3v3_ref2v5`).
  A constant gain error does not change any decision (every feature is compared with the sensor's own baseline),
  but it does change the printed levels.
- Other rates the resampler supports: 64 kSPS (`up`/`down` = 21/32 in `coeffs.json`; `reference.fir(21, 32)`), and
  128 or 192 kSPS with a faster ADC.

## 2. Remove the mean, resample to 42 kHz

```
x[n] -= mean(x)                                       mean over the whole capture
y[j]  = sum_n x[n] * h[16*j + 160 - 7*n]              j = 0 .. 67199
        over the n with 0 <= 16*j + 160 - 7*n <= 320 (x is 0 outside 0 .. 153599)
```
`h` = `MG_FIR` (321 taps): `firwin(321, 1/16, window=('kaiser', 5.0)) * 7`, i.e. scipy's `resample_poly(x, 7, 16)`
with zero padding. Each output uses 45 or 46 taps (about 3.1 M multiply-adds per capture). Output length:
`ceil(153600 * 7 / 16)` = 67,200 exactly. The general form for any rate is
`y[j] = sum_n x[n] h[down*j + H - up*n]`, H = 10 max(up, down).

## 3. Zero-phase low-pass at 15 kHz

`MG_SOS` = `butter(8, 15000, fs=42000, output='sos')`: 4 biquads, rows `b0 b1 b2 a0 a1 a2` (a0 = 1). This is
scipy's `sosfiltfilt` with its defaults:

1. Odd extension by PADLEN = 27 at each end (length 67,254):
   `ext[i] = 2*y[0] - y[27 - i]` for i = 0..26; then y; then `2*y[N-1] - y[N-2-i]` for i = 0..26.
2. Forward pass over `ext`, sections in order, each section's state started at `MG_SOS_ZI[s] * ext[0]`.
3. Reverse the result; backward pass the same way, states started at `MG_SOS_ZI[s] * (first sample of the reversed
   signal)`; reverse again.
4. Drop 27 samples at each end: 67,200 samples remain.

Each section is direct form II transposed (as `sosfilt`):
```
out = b0*in + z1;   z1 = b1*in - a1*out + z2;   z2 = b2*in - a2*out
```

## 4. Window features (N = 67,200 samples x of step 3)

```
d[n]  = x[n] - mean(x)
rms   = sqrt(mean(d^2))
peak  = max |d[n]|
kurt  = mean(d^4) / rms^4                (not excess kurtosis: a Gaussian gives 3)
crest = peak / rms
X[k]  = sum_n d[n] e^{-2 pi i k n / N},  k = 0 .. N/2     one real FFT of size N = 67,200, no window, no scaling
band(lo..hi) = sqrt(2 * sum_{k=lo}^{hi} |X[k]|^2) / N     bin k is k * 0.625 Hz
  band_10_1k   bins    16 ..  1599   (10 Hz <= f < 1 kHz)
  band_1k_5k   bins  1600 ..  7999
  band_5k_15k  bins  8000 .. 23999
```
- FFT size: 67,200 = 2^7 x 3 x 5^2 x 7 (not a power of two). Any mixed-radix FFT does it exactly (FFTW, pocketfft,
  KissFFT, Ne10 with radix 3/5/7). Do **not** zero-pad to 131,072. That changes the bin width and the band edges,
  and the band values then no longer match training.
- If no FFT library is used, the same three numbers can come from any exact method (Parseval holds), but the bin
  ranges above are what defines them.

## 5. Model values

Natural log of rms, peak, band_10_1k, band_1k_5k, band_5k_15k; kurt and crest unchanged. Order everywhere:
`F = [ln rms, ln peak, kurt, crest, ln band_10_1k, ln band_1k_5k, ln band_5k_15k]`.

## 6. Commissioning: the healthy baseline (once per sensor and motor)

1. Collect REF_N = 100 measurements in a row with the motor healthy and running normally. That is about 30 min at
   18 s per measurement. Cover its usual speeds if the speed varies.
2. **Step check** (`pipeline.commission`). Fit a baseline on the 100 rows (as below, without the sigma floor). For
   each of z_rms and z_band_1k_5k, and each split k = 20..80:
   `D_k = |mean(z[k:]) - mean(z[:k])| / sqrt((var(z[:k])*k + var(z[k:])*(100-k)) / 100)`, with population variances.
   If max D > 3.0, restart the reference at the k of that max and wait until 100 new rows are in. Repeat.
3. **Fit** on the accepted 100 rows:
   - speed term only if `std(ln rpm) > 0.02` (sample std, divide by 99): regressors `[1, ln rpm]`, else `[1]`;
   - least squares per feature: `F = Xr * B` (B is 2x7 or 1x7). With `[1]` this is the mean.
   - `sigma_j = std(F_j - Xr*B_j)` (population, ddof 0); if < 1e-12 use 1; then `sigma_j = max(sigma_j, MG_SIGMA_FLOOR[j])`;
   - `tau = 99th percentile of the 100 reference scores s` (step 7), linear interpolation:
     sorted s, position p = 0.99 * 99 = 98.01, `tau = s[98] + 0.01 * (s[99] - s[98])`.
   Store B, sigma, tau and the speed flag. They do not change afterwards.

## 7. z-scores, score, g_score

```
z_j     = (F_j - Xr*B_j) / sigma_j                   Xr = [1, ln rpm] or [1], as fitted
s       = sqrt(mean_j z_j^2)                         over the 7 features
g_score = 3 * ln(max(s, 1e-6))
```
s > tau is "above threshold" for the status ladder.

## 8. History (HIST = 4)

`m4_f` = mean of z_f over this row and the 3 rows before it, for f in (rms, band_1k_5k, band_5k_15k, kurt). Fewer
rows exist at the very start of the baseline: use the ones that exist. The rows counted start at the accepted
reference start, not at power-on.

## 9. Speed

`rpm_in = 4 * ln(rpm / 2000)`, rpm = shaft speed during the capture. Training covered 748 to 3,001 rpm. A speed
outside that range gets a warning, not a refusal.

## 10. The 13 inputs

```
v = [z_rms, z_peak, z_kurt, z_crest, z_band_10_1k, z_band_1k_5k, z_band_5k_15k,
     g_score, m4_rms, m4_band_1k_5k, m4_band_5k_15k, m4_kurt, rpm_in]
x_i = (float) ( sign(v_i) * log1p(min(|v_i|, 1e4)) )        slog, computed in double, then rounded to float
```
The rounding to `float` matters. The pipeline stores inputs as float32, and the INT4 step below starts from those
values. Convert back to double for step 11.

## 11. INT4 inputs and the network (Tiny-TPU Version 1 contract, `int4.py`)

From the export's `quant4.json` (or its C header): `mu[13]`, `sd[13]`, `s_a[3]`, and per layer `W` (INT4), `s_w`,
`b`, `corr`, plus `hmax`, `hshift`.
```
a0_i = clip(rint(((x_i - mu_i) / sd_i) / s_a[0]), -7, 7)      rint = round half to even (C rint, default mode)
layer l:  acc_j = sum_i a_i * W[l][j][i]                        on the PE, exact 16-bit
          z_j   = (acc_j + corr[l][j]) * s_a[l] * s_w[l][j] + b[l][j]     double, in this order
          hidden: a_j = clip(rint(max(z_j, 0) / s_a[l+1]), 0, hmax) - hshift
          last:   out[0..3] = z    (status logits healthy, developing, faulty; health logit)
```

## 12. Host status (`pipeline.status`)

Per measurement, after the baseline: `above = s > tau`; `cls = argmax(out[0..2])`; health = `100 / (1 + exp(-out[3]))`.
- run = consecutive rows above tau, quiet = consecutive rows not above; Warning on when run >= 3, off when quiet >= 20;
- fault = consecutive rows with cls == 2 (faulty); Failing latches on when fault >= 3;
- level = Failing (3) if latched, else Warning (2), else Anomaly (1) if above, else Normal (0);
- health shown = running minimum of the median of the last 4 health values (it never rises).

## 13. Cost on the ARM

About 3.1 M multiply-adds to resample, 1.1 M for the two filter passes, one 67,200-point real FFT, and the baseline
arithmetic. That is tens of milliseconds per capture on one Cortex-A53, so a capture every 18 s leaves plenty of room.
Keep 153,600 + 67,200 doubles (about 1.8 MB) of buffers.

## 14. Test vectors

See `spec/testvectors/README.md` (written by `testvectors.py`).
