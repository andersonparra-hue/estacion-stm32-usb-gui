"""Analisis de las lineas que envia el STM32 (protocolo ASCII, ver README).

parse(linea) -> Msg(kind, data, raw)

kinds: pong, out, pcf_wr, pcf_rd, scan, pwm, adc_rd, adc_stream, adc_stop,
       adc_block, stream, data, data_bad, err, unknown, empty
"""
from dataclasses import dataclass, field

import numpy as np


@dataclass
class Msg:
    kind: str
    data: dict = field(default_factory=dict)
    raw: str = ""


def parse(line: str) -> Msg:
    t = line.split()
    if not t:
        return Msg("empty", {}, line)
    try:
        return _parse(t, line)
    except (ValueError, IndexError):
        return Msg("unknown", {}, line)


def _parse(t, line) -> Msg:
    head = t[0]

    if head == "ERR":
        return Msg("err", {"reason": " ".join(t[1:])}, line)

    if head == "STREAM" and len(t) == 4:
        return Msg("stream", {"ch": int(t[1]), "t_ms": int(t[2]), "raw": int(t[3])}, line)

    if head == "DATA" and len(t) >= 3:
        n, fs = int(t[1]), float(t[2])
        raw = np.array([int(v) for v in t[3:]], dtype=np.int32)
        kind = "data" if len(raw) == n else "data_bad"
        return Msg(kind, {"n": n, "fs": fs, "raw": raw}, "DATA %d %s ..." % (n, t[2]))

    if head != "OK" or len(t) < 2:
        return Msg("unknown", {}, line)

    k = t[1]
    if k == "PONG":
        return Msg("pong", {}, line)
    if k == "OUT" and len(t) == 4:
        return Msg("out", {"ch": int(t[2]), "on": t[3] == "ON"}, line)
    if k == "PCF" and len(t) == 5 and t[2] in ("WR", "RD"):
        return Msg("pcf_wr" if t[2] == "WR" else "pcf_rd",
                   {"addr": int(t[3], 0), "value": int(t[4], 0)}, line)
    if k == "I2C" and len(t) >= 4 and t[2] == "SCAN":
        count = int(t[3])
        addrs = [int(a, 0) for a in t[4:]]
        return Msg("scan", {"count": count, "addrs": addrs}, line)
    if k == "PWM" and len(t) == 7 and t[3] == "FREQ" and t[5] == "DUTY":
        return Msg("pwm", {"ch": int(t[2]), "freq": int(t[4]), "duty": float(t[6])}, line)
    if k == "ADC" and len(t) >= 3:
        s = t[2]
        if s == "RD" and len(t) == 6:
            return Msg("adc_rd", {"ch": int(t[3]), "raw": int(t[4]), "volts": float(t[5])}, line)
        if s == "STREAM" and len(t) == 5:
            return Msg("adc_stream", {"ch": int(t[3]), "ms": int(t[4])}, line)
        if s == "STOP":
            return Msg("adc_stop", {}, line)
        if s == "BLOCK" and len(t) == 6:
            return Msg("adc_block", {"ch": int(t[3]), "n": int(t[4]), "fs": float(t[5])}, line)
    return Msg("unknown", {}, line)
