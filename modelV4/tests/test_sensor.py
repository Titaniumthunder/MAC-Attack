"""The live sensor input (sensor.py) and live.py's model loading. No hardware: the folder backend reads files written
here, the serial and sound-card backends get stand-in modules."""
import json, sys, types

import numpy as np
import pandas as pd
import pytest

import config as c
import pipeline as F
import sensor as S


def cfg(**kw):
    out = S.load_config(None)
    out.update(kw)
    return out


def test_volts_to_g_adxl1005_ratiometric():
    g = np.array([-50.0, 0.0, 30.0])
    v5 = 2.5 + g * 0.020                            # 20 mV/g at 5 V, 0 g at VDD/2
    assert np.allclose(S.to_g(v5, cfg()), g)
    v33 = 1.65 + g * 0.020 * 3.3 / 5                # ratiometric: 13.2 mV/g at 3.3 V
    assert np.allclose(S.to_g(v33, cfg(vdd=3.3)), g)
    assert np.allclose(S.to_g(v33, cfg(), vdd=3.3), g)          # vdd from the capture's sidecar
    counts = np.round(v5 / (5 / 65536))             # a 16-bit ADC with a 5 V reference
    assert np.allclose(S.to_g(counts, cfg(units="counts", volts_per_count=5 / 65536)), g, atol=0.01)
    assert np.allclose(S.to_g(g, cfg(units="g")), g)
    with pytest.raises(ValueError):
        S.to_g(g, cfg(units="mV"))


def test_clipping_and_sample_rates():
    assert S.clipped_fraction(np.array([0.0, 10.0, -96.0, 99.0])) == 0.5
    for fs in (42000, 44100, 48000, 64000, 96000, 128000, 192000):
        assert S.check_fs(fs) == fs
        x = np.random.default_rng(0).standard_normal(int(1.6 * fs) + 10)
        assert len(F.to_42k(x, fs)) >= c.WIN        # 1.6 s at any accepted rate gives a full window
    with pytest.raises(ValueError):
        S.check_fs(50000)


@pytest.mark.parametrize("fs", [96000, 128000])
def test_resampling_keeps_the_band_and_removes_the_resonance(fs):
    """96 kHz (the AD7988-1's rate) and 128 kHz: a 10 kHz tone passes the 15 kHz chain, the ADXL1005's ~42 kHz
    resonance does not alias into it."""
    t = np.arange(int(1.6 * fs)) / fs
    keep = F.to_42k(np.sin(2 * np.pi * 10000 * t), fs)[:c.WIN]
    drop = F.to_42k(np.sin(2 * np.pi * 42000 * t), fs)[:c.WIN]
    assert 0.65 < keep.std() < 0.75 and drop.std() < 1e-3


@pytest.mark.parametrize("fs", [44100, 48000])
def test_audio_interface_rates_keep_the_band(fs):
    """44.1 / 48 kHz (USB audio interfaces): a 1 kHz and a 10 kHz tone pass to 42 kHz unchanged. Keeping the 42 kHz
    resonance out is the interface's own anti-alias filter's job, before sampling, so it cannot be tested here."""
    t = np.arange(int(1.6 * fs)) / fs
    for f in (1000, 10000):
        y = F.to_42k(np.sin(2 * np.pi * f * t), fs)[:c.WIN]
        assert 0.65 < y.std() < 0.75 and len(y) == c.WIN


def write_capture(folder, name, x, side=None, kind="npy"):
    p = folder / f"{name}.{kind}"
    if kind == "npy":
        np.save(p, x)
    elif kind == "csv":
        pd.DataFrame({"v": x}).to_csv(p, index=False)
    else:
        from scipy.io import wavfile
        wavfile.write(p, 128000, (x * 32767).astype(np.int16))
    if side is not None:
        (folder / f"{name}.json").write_text(json.dumps(side))
    return p


def folder_cfg(tmp_path, **kw):
    out = cfg(backend="folder", **kw)
    out["folder"] = {**out["folder"], "path": str(tmp_path), "settle_s": 0.0, "stop_when_empty": True}
    return out


def test_folder_backend_reads_npy_csv_wav_with_sidecars(tmp_path):
    rng, n = np.random.default_rng(1), int(1.6 * 128000)
    g = [rng.standard_normal(n) for _ in range(3)]
    write_capture(tmp_path, "a", 2.5 + 0.02 * g[0], {"fs": 128000, "rpm": 1500, "time": "2026-11-30T10:00:00"})
    write_capture(tmp_path, "b", 2.5 + 0.02 * g[1], {"rpm": 1520, "time": "2026-11-30T10:00:18"}, kind="csv")
    conf = folder_cfg(tmp_path, rpm={"source": "sidecar"})
    meas = list(S.SensorSource(conf, log=lambda m: None).read())
    assert [m["rpm"] for m in meas] == [1500, 1520]
    assert np.allclose(meas[0]["samples"], g[0]) and np.allclose(meas[1]["samples"], g[1])
    assert all(m["clipped"] == 0 for m in meas) and np.isnan(meas[0]["temp_c"])
    # a WAV from a sound card: -1..1 full scale, AC-coupled (offset 0), volts_per_count = the input's peak volts
    wav = tmp_path / "wav"
    wav.mkdir()
    write_capture(wav, "c", 0.1 * g[2], {"rpm": 1510}, kind="wav")
    m = list(S.SensorSource(folder_cfg(wav, units="fullscale", volts_per_count=2.0, offset=0.0,
                                       rpm={"source": "sidecar"}), log=lambda m: None).read())[0]
    assert m["fs"] == 128000 and m["rpm"] == 1510   # fs from the WAV header
    assert np.allclose(m["samples"], 0.1 * g[2] * 2.0 / 0.020, atol=0.01)


def test_folder_backend_waits_for_complete_captures(tmp_path):
    write_capture(tmp_path, "a", np.zeros(int(1.6 * 128000)))
    conf = folder_cfg(tmp_path)
    conf["folder"]["sidecar_required"] = True
    assert list(S.SensorSource(conf, log=lambda m: None).read()) == []          # no sidecar yet
    conf["folder"]["sidecar_required"], conf["folder"]["settle_s"] = False, 3600.0
    assert list(S.SensorSource(conf, log=lambda m: None).read()) == []          # still being written


def test_warnings_short_captures_speed_clipping_and_pace(tmp_path):
    n = int(1.6 * 128000)
    write_capture(tmp_path, "a", np.zeros(n // 2), {"rpm": 1500, "time": "2026-11-30T10:00:00"})       # too short
    x = np.zeros(n)
    x[:10] = 2.5 + 0.02 * 99                        # 10 samples at the range
    write_capture(tmp_path, "b", x + 2.5 * (x == 0), {"rpm": 4000, "time": "2026-11-30T10:00:00"})
    write_capture(tmp_path, "c", np.full(n, 2.5), {"rpm": 1500, "time": "2026-11-30T10:00:01"})
    log = []
    meas = list(S.SensorSource(folder_cfg(tmp_path, rpm={"source": "sidecar"}), log=log.append).read())
    text = "\n".join(log)
    assert len(meas) == 2 and "capture skipped" in text and "outside the training range" in text
    assert "at the sensor's" in text and "since the last capture" in text


def test_rpm_is_required_and_serial_reads_the_last_number(monkeypatch):
    with pytest.raises(ValueError):
        S.Reading({"source": "none"}, "rpm")
    lines = iter([b"\r\n", b"tach rpm=1785.5\r\n"])

    class Port:
        def __init__(self, *a, **k):
            pass

        def reset_input_buffer(self):
            pass

        def readline(self):
            return next(lines)

    monkeypatch.setitem(sys.modules, "serial", types.SimpleNamespace(Serial=Port))
    assert S.Reading({"source": "serial", "port": "COM9"}, "rpm").get({}) == 1785.5


def test_soundcard_backend(monkeypatch):
    calls = []

    def rec(n, samplerate, channels, dtype, device, blocking):
        calls.append((n, samplerate, channels))
        return np.full((n, channels), 0.25, np.float32)

    monkeypatch.setitem(sys.modules, "sounddevice", types.SimpleNamespace(rec=rec))
    conf = cfg(backend="soundcard", fs=192000, units="fullscale", volts_per_count=2.0, offset=0.0, interval_s=0.0)
    conf["soundcard"] = {"device": None, "channel": 1, "channels": 2}
    src = S.SensorSource(conf, log=lambda m: None).read()
    m = next(src)
    assert calls == [(int(np.ceil(1.6 * 192000)), 192000, 2)]
    assert m["fs"] == 192000 and np.allclose(m["samples"], 0.25 * 2.0 / 0.020)


def test_save_raw_replays_identically(tmp_path):
    rng = np.random.default_rng(2)
    meas = {"samples": rng.standard_normal(int(1.6 * 64000)), "fs": 64000, "rpm": 1500.0, "temp_c": float("nan"),
            "time": pd.Timestamp("2026-11-30T10:00:00")}
    S.save_raw(tmp_path, 0, meas)
    conf = folder_cfg(tmp_path, units="g", rpm={"source": "sidecar"})
    back = list(S.SensorSource(conf, log=lambda m: None).read())
    assert len(back) == 1 and back[0]["fs"] == 64000 and back[0]["rpm"] == 1500.0 and back[0]["time"] == meas["time"]
    assert np.allclose(back[0]["samples"], meas["samples"], atol=1e-6)


def test_modelv3_is_read_only():
    with pytest.raises(RuntimeError):
        c.writable(c.V3 / "live_status.html")


def test_live_runs_the_int4_export_exactly():
    """live.load_model on modelV3's INT4 export gives the export's own reference outputs."""
    import live
    folder = c.V3 / "export/20261118-230616_A_int4_int4/seed0"
    name, hist, floor, network = live.load_model(folder)
    q = json.loads((folder / "quant4.json").read_text())
    assert hist == q["history"] and np.allclose(floor, list(json.loads(
        (c.V3 / "data/summary.json").read_text())["sigma_floor"].values()))
    assert np.abs(network(np.array(q["test_rows"]["x"])) - np.array(q["test_rows"]["outputs"])).max() < 1e-9
