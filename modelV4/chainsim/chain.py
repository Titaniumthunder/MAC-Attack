"""The measurement chain we will build, simulated on recorded data:

  true acceleration (g)
    -> ADXL1005 mechanical response      2nd-order resonance, F0_ADXL = 42 kHz, Q_ADXL     (datasheet: 42 kHz typ.)
    -> + sensor noise                    white, NOISE_UG = 75 ug/rtHz                     (datasheet, 5 V supply)
    -> EVAL-ADXL1005Z output RC          1st-order low-pass, FC_RC = 20 kHz                (product page: ~20 kHz)
    -> clipping at +/-RANGE_G = 100 g    the sensor's full scale; the output saturates
    -> ADC: BITS across +/-100 g         round to the nearest code, codes clipped to the converter's range
  sampled at FS_ADC = 128 kHz (the rate modelV4/sensor.py recommends), then pipeline.to_42k() as in training.

Where the recording is the "true acceleration": the Paderborn files were measured with a PCB 603C01 (resonance 25 kHz,
flat 0.5-10 kHz within 3 dB). Its resonance is divided out first (UNDO_PCB, F0_PCB, Q_PCB), so the ADXL1005 response
replaces it instead of stacking on it. Recordings below 128 kHz (Paderborn B11, B12 at 64 kHz; Ottawa at 42 kHz) are
first resampled to 128 kHz, so every chain variant digitizes at the same rate and the quantization noise is spread
over the same 64 kHz as it will be on our ADC. Content above the recording's own Nyquist does not exist in the data,
so the 42 kHz resonance is only excited by what the recording holds (see README, limits).

Q values are not in the datasheets; they are assumptions. Below 15 kHz (the only band the features use) they change
the gain by less than 1 %, so the conclusions do not depend on them.

Everything is deterministic: the noise generator is seeded by (recording, measurement, channel).
"""
import numpy as np
from scipy import signal
from scipy.fft import irfft, next_fast_len, rfft, rfftfreq

FS_ADC = 128000
F0_ADXL, Q_ADXL = 42000.0, 8.0
F0_PCB, Q_PCB = 25000.0, 20.0
UNDO_PCB = True
NOISE_UG = 75.0                                     # ug/sqrt(Hz)
FC_RC = 20000.0
RANGE_G = 100.0
PAD = 8192                                          # reflected samples each side, so the FFT filter does not wrap
UP = {128000: None, 64000: (2, 1), 42000: (64, 21)}  # resample_poly(up, down) to FS_ADC


def resonance(f, f0, q):
    s, w0 = 2j * np.pi * f, 2 * np.pi * f0
    return w0 ** 2 / (s ** 2 + s * w0 / q + w0 ** 2)


def gain_db(f):
    """The chain's net gain against the recording, in dB, at frequency f (Hz): ADXL1005 / PCB 603C01 x RC."""
    h = resonance(f, F0_ADXL, Q_ADXL) * (1 / resonance(f, F0_PCB, Q_PCB) if UNDO_PCB else 1) / (1 + 1j * f / FC_RC)
    return 20 * np.log10(np.abs(h))


def to_fs_adc(x, fs):
    return x if UP[fs] is None else signal.resample_poly(x, *UP[fs])


def analog(x, fs, seed, noise=True, response=True, pcb=None, noise_ug=None):
    """x: one capture in g at its own rate fs. Returns (the sensor + eval-board output in g at FS_ADC, clipped fraction).
    pcb: undo the PCB 603C01 resonance (default UNDO_PCB; False for a recording that was not made with it)."""
    x = to_fs_adc(np.asarray(x, float) - np.mean(x), fs)
    n = len(x)
    xp = np.pad(x, PAD, mode="reflect")
    m = next_fast_len(len(xp), real=True)
    f = rfftfreq(m, 1 / FS_ADC)
    Hs = np.ones(len(f), complex)
    if response:
        Hs = resonance(f, F0_ADXL, Q_ADXL)
        if UNDO_PCB if pcb is None else pcb:
            Hs = Hs / resonance(f, F0_PCB, Q_PCB)
    Y = rfft(xp, m) * Hs
    if noise:
        rng = np.random.default_rng(seed)
        Y = Y + rfft(rng.normal(0, (noise_ug or NOISE_UG) * 1e-6 * np.sqrt(FS_ADC / 2), len(xp)), m)
    if response:
        Y = Y / (1 + 1j * f / FC_RC)
    y = irfft(Y, m)[PAD:PAD + n]
    clipped = float(np.mean(np.abs(y) >= RANGE_G))
    return np.clip(y, -RANGE_G, RANGE_G), clipped


def sample(y, fs_out):
    """The ADC's sampling of the analog output y (at FS_ADC), with NO anti-alias filter beyond the eval board's RC:
    content between fs_out/2 and 64 kHz folds back, as on the real converter. y is interpolated band-limited to
    64 kHz (its full band) and read at fs_out. Content above 64 kHz does not exist in the data (README, limits)."""
    if fs_out == FS_ADC:
        return y
    g = np.gcd(FS_ADC, fs_out)
    up, down = fs_out // g, FS_ADC // g
    h = signal.firwin(2 * 10 * max(up, down) + 1, 1.0 / up, window=("kaiser", 5.0))   # cutoff at 64 kHz, not fs_out/2
    return signal.resample_poly(y, up, down, window=h)


class AD7988:
    """The BOM's EVAL-AD7988-1-PMDZ: 16-bit, 0 V .. VREF (pseudo-differential to ground), straight binary codes
    0 .. 65535, at most 100 kSPS. The ADXL1005 output: VDD/2 at 0 g, 20 mV/g x VDD / 5 (ratiometric).
    code = clip(floor(v / VREF * 65536), 0, 65535) (the datasheet's transfer function: LSB = VREF / 65536, first
    transition at 1 LSB; floor, not round, as a SAR converter does)."""
    BITS, MAX_SPS = 16, 100000

    def __init__(self, vref=5.0, vdd_sensor=5.0):
        self.vref, self.vdd = vref, vdd_sensor
        self.sens = 0.020 * vdd_sensor / 5          # V/g
        self.lsb_v = vref / 2 ** self.BITS
        self.range_g = (-self.vdd / 2 / self.sens, (vref - self.vdd / 2) / self.sens)   # what the codes can hold

    def codes(self, g):
        v = self.vdd / 2 + np.asarray(g) * self.sens
        return np.clip(np.floor(v / self.lsb_v), 0, 2 ** self.BITS - 1).astype(np.uint16)

    def to_g(self, code):
        """The host's conversion (FEATURE_SPEC.md section 1); +0.5 LSB puts each code at the middle of its step."""
        return ((code.astype(float) + 0.5) * self.lsb_v - self.vdd / 2) / self.sens


def adc(y, bits):
    """Ideal N-bit converter across +/-RANGE_G: LSB = 2 RANGE_G / 2^N, round to nearest, codes -2^(N-1) .. 2^(N-1)-1.
    Returns the codes (int) and their value in g."""
    lsb = 2 * RANGE_G / 2 ** bits
    code = np.clip(np.rint(y / lsb), -2 ** (bits - 1), 2 ** (bits - 1) - 1).astype(np.int32)
    return code, code * lsb
