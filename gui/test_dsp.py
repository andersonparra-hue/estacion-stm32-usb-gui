"""Pruebas de dsp.py y protocol.py con senales sinteticas conocidas.  py test_dsp.py"""
import numpy as np

import dsp
import protocol

# 1) Seno coherente: 1000 Hz, fs = 25600, N = 1024 (bin exacto 40), amplitud 1.2 V, DC 1.65 V
fs, n = 25600, 1024
t = np.arange(n) / fs
x = 1.65 + 1.2 * np.sin(2 * np.pi * 1000 * t)
for win in dsp.WINDOWS:
    sp = dsp.spectrum(x, fs, win)
    assert abs(sp["f_dom"] - 1000) < 1e-9, (win, sp["f_dom"])
    assert abs(sp["a_dom"] - 1.2) < 1e-6, (win, sp["a_dom"])
    assert abs(sp["dc"] - 1.65) < 1e-9
    assert abs(sp["df"] - 25.0) < 1e-12 and abs(sp["nyq"] - 12800) < 1e-9
print("ok  seno coherente: f=1000 Hz, A=1.2 V para Hann/Hamming/Rectangular; df=25 Hz, fs/2=12800 Hz")

# 2) Seno NO coherente: 1010 Hz (entre bins): el pico cae a un bin vecino; la interpolacion lo corrige
x = 1.0 + 0.8 * np.sin(2 * np.pi * 1010 * t)
sp = dsp.spectrum(x, fs, "Hann")
assert abs(sp["f_dom"] - 1010) <= sp["df"]
assert abs(sp["f_interp"] - 1010) < 1.0 and abs(sp["a_interp"] - 0.8) < 0.03 and abs(sp["a_interp"] - 0.8) < abs(sp["a_dom"] - 0.8), (sp["f_interp"], sp["a_interp"], sp["a_dom"])
print("ok  seno a 1010 Hz: pico en bin %.1f Hz; interpolado %.2f Hz, %.3f V (real 1010 Hz, 0.8 V)"
      % (sp["f_dom"], sp["f_interp"], sp["a_interp"]))

# 3) La componente DC no domina aunque sea enorme
x = 3.0 + 0.01 * np.sin(2 * np.pi * 2000 * t)
sp = dsp.spectrum(x, fs, "Hann")
assert abs(sp["f_dom"] - 2000) < 1e-9
print("ok  DC eliminada: con 3.0 V de DC el pico sigue en 2000 Hz")

# 4) N no potencia de 2 -> error
try:
    dsp.spectrum(np.zeros(1000), 1000, "Hann")
    raise SystemExit("FALLA: debia rechazar N=1000")
except ValueError:
    print("ok  N=1000 rechazado (no es potencia de 2)")

# 5) Conversion y estadisticas
assert abs(dsp.counts_to_volts(4095, 3.3) - 3.3) < 1e-12 and dsp.counts_to_volts(0) == 0
assert dsp.stats([1, 2, 3]) == (1.0, 3.0, 2.0)
print("ok  counts_to_volts / stats")

# 6) Protocolo
P = protocol.parse
assert P("OK PONG").kind == "pong"
assert P("OK OUT 2 ON").data == {"ch": 2, "on": True}
assert P("OK PCF RD 0x20 0xF7").data == {"addr": 0x20, "value": 0xF7}
assert P("OK PCF WR 0x22 0xFE").kind == "pcf_wr"
assert P("OK I2C SCAN 2 0x20 0x22").data == {"count": 2, "addrs": [0x20, 0x22]}
assert P("OK I2C SCAN 0").data == {"count": 0, "addrs": []}
assert P("OK PWM 1 FREQ 50 DUTY 7.5").data == {"ch": 1, "freq": 50, "duty": 7.5}
assert P("OK ADC RD 1 2418 1.949").data == {"ch": 1, "raw": 2418, "volts": 1.949}
assert P("OK ADC STREAM 1 10").kind == "adc_stream"
assert P("OK ADC STOP").kind == "adc_stop"
assert P("OK ADC BLOCK 2 1024 25600.000").data == {"ch": 2, "n": 1024, "fs": 25600.0}
assert P("STREAM 1 12345 2418").data == {"ch": 1, "t_ms": 12345, "raw": 2418}
d = P("DATA 4 1000.000 1 2 3 4")
assert d.kind == "data" and list(d.data["raw"]) == [1, 2, 3, 4]
assert P("DATA 4 1000.000 1 2 3").kind == "data_bad"
assert P("ERR I2C_NACK").data == {"reason": "I2C_NACK"}
assert P("basura").kind == "unknown" and P("OK PWM x").kind == "unknown" and P("").kind == "empty"
print("ok  protocol.parse: todos los tipos de respuesta, DATA incompleta y basura")
print("TODO OK")
