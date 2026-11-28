"""Procesamiento de senal: conversion a voltios, estadisticas y espectro (FFT)."""
import numpy as np

ADC_MAX = 4095.0
WINDOWS = ("Hann", "Hamming", "Rectangular")


def counts_to_volts(raw, vref=3.3):
    """Cuentas del ADC de 12 bits -> voltios (V = raw * Vref / 4095)."""
    return np.asarray(raw, dtype=float) * float(vref) / ADC_MAX


def stats(volts):
    """(minimo, maximo, media) de una senal en voltios."""
    v = np.asarray(volts, dtype=float)
    return float(v.min()), float(v.max()), float(v.mean())


def make_window(name, n):
    """Ventanas periodicas (las apropiadas para analisis espectral)."""
    k = np.arange(n)
    if name == "Hann":
        return 0.5 - 0.5 * np.cos(2 * np.pi * k / n)
    if name == "Hamming":
        return 0.54 - 0.46 * np.cos(2 * np.pi * k / n)
    if name == "Rectangular":
        return np.ones(n)
    raise ValueError("ventana desconocida: %s" % name)


def spectrum(volts, fs, window="Hann"):
    """Espectro de amplitud de una senal muestreada a fs [Hz] constante.

    Pasos: 1) quitar la componente DC (restar la media), 2) aplicar la ventana,
    3) FFT real, 4) escalar para que la amplitud sea el valor PICO en voltios
    de cada componente senoidal: A = 2*|X| / sum(w).

    Devuelve un dict con: freqs, amp, dc, df (= fs/N), nyq (= fs/2),
    f_dom y a_dom (maximo del espectro sin contar el bin 0), f_interp y
    a_interp (estimacion con interpolacion parabolica del log-espectro, corrige el error
    de "scalloping" cuando el tono no cae justo en un bin), n, fs, window.
    """
    x = np.asarray(volts, dtype=float)
    n = len(x)
    if n < 4 or (n & (n - 1)) != 0:
        raise ValueError("N debe ser potencia de 2 (>= 4); recibido %d" % n)
    if fs <= 0:
        raise ValueError("fs debe ser > 0")

    dc = float(x.mean())
    w = make_window(window, n)
    spec = np.fft.rfft((x - dc) * w)
    amp = 2.0 * np.abs(spec) / w.sum()
    freqs = np.arange(n // 2 + 1) * (fs / n)

    k = int(np.argmax(amp[1:])) + 1
    f_dom, a_dom = float(freqs[k]), float(amp[k])

    f_int, a_int = f_dom, a_dom
    if 1 < k < len(amp) - 1 and amp[k - 1] > 0 and amp[k + 1] > 0:
        # interpolacion parabolica sobre el logaritmo de la amplitud (exacta
        # para una ventana gaussiana y muy buena para Hann/Hamming)
        l0, l1, l2 = np.log(amp[k - 1]), np.log(amp[k]), np.log(amp[k + 1])
        den = l0 - 2 * l1 + l2
        if den != 0:
            delta = 0.5 * (l0 - l2) / den
            f_int = float((k + delta) * fs / n)
            a_int = float(np.exp(l1 - 0.25 * (l0 - l2) * delta))

    return {"freqs": freqs, "amp": amp, "dc": dc, "df": fs / n, "nyq": fs / 2.0,
            "f_dom": f_dom, "a_dom": a_dom, "f_interp": f_int, "a_interp": a_int,
            "n": n, "fs": float(fs), "window": window}
