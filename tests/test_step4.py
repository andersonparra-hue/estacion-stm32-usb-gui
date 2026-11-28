"""Prueba del paso 4: ADC (RD, STREAM, BLOCK) y validacion de la frecuencia.

Uso:   py -3.12 test_step4.py COM14

Montaje para la validacion con senal conocida (secciones 3 y 4):
    PA8 (PWM canal 1)  --->  PA2 (ADC canal 2)      [un cable]
    (si el potenciometro de PA2 esta conectado puedes dejarlo: el pin PWM
     impone la senal; la corriente por el potenciometro es < 1 mA)

Requiere:  py -3.12 -m pip install pyserial numpy
"""
import sys
import time

import numpy as np
import serial

port = sys.argv[1] if len(sys.argv) > 1 else "COM14"
ser = serial.Serial(port, 115200, timeout=3)
time.sleep(0.3)
ser.reset_input_buffer()
fails = 0


def readline(timeout=None):
    if timeout is not None and timeout != ser.timeout:
        ser.timeout = timeout
    line = ser.readline().decode(errors="replace").strip()
    if ser.timeout != 3:
        ser.timeout = 3
    return line


def cmd(text, timeout=None):
    ser.reset_input_buffer()
    ser.write((text + "\n").encode())
    return readline(timeout)


def drain(quiet=0.3):
    """Descarta todo lo que llegue hasta que el puerto quede en silencio."""
    t0 = time.time()
    while time.time() - t0 < quiet:
        if ser.in_waiting:
            ser.read(ser.in_waiting)
            t0 = time.time()
        else:
            time.sleep(0.02)


def check(text, want):
    global fails
    got = cmd(text)
    ok = got == want
    fails += 0 if ok else 1
    print(f"{'ok  ' if ok else 'FALLA'} {text:<28} -> {got!r}" + ("" if ok else f"   (esperado {want!r})"))


def expect(cond, msg):
    global fails
    fails += 0 if cond else 1
    print(f"{'ok  ' if cond else 'FALLA'} {msg}")


# ------------------------------------------------------------ 1. RD y errores
print("--- 1. ADC RD ---")
for ch in (1, 2):
    r = cmd(f"ADC RD {ch}").split()
    good = len(r) == 6 and r[:4] == ["OK", "ADC", "RD", str(ch)]
    if good:
        raw, volts = int(r[4]), float(r[5])
        good = 0 <= raw <= 4095 and abs(volts - raw * 3.3 / 4095) <= 0.001
    expect(good, f"ADC RD {ch} -> {' '.join(r)}   (raw y voltios coherentes)")
check("ADC RD 3", "ERR BAD_CHANNEL")
check("ADC RD", "ERR BAD_ARGS")
check("ADC FOO", "ERR BAD_SUBCMD")
check("ADC STREAM 1 0", "ERR BAD_PERIOD")
check("ADC BLOCK 1 100 1000", "ERR BAD_N")
check("ADC BLOCK 1 64 0", "ERR BAD_FS")
check("ADC STOP", "OK ADC STOP")

# ------------------------------------------------------------ 2. STREAM
print("\n--- 2. STREAM canal 1, periodo 10 ms, 1.5 s ---")
print("(mueve el potenciometro del canal 1 durante la prueba)")
ser.reset_input_buffer()
ser.write(b"ADC STREAM 1 10\n")
# Lectura en bloque: cambiar ser.timeout en cada linea es lento en Windows y
# hacia perder el ritmo del flujo (el script, no el firmware).
buf = b""
t0 = time.time()
while time.time() - t0 < 1.5:
    n = ser.in_waiting
    if n:
        buf += ser.read(n)
    else:
        time.sleep(0.005)
ser.write(b"ADC STOP\n")
drain(0.4)
lines = buf.decode(errors="replace").split("\n")
lines = [l.strip() for l in lines if l.strip()]
expect(lines and lines[0] == "OK ADC STREAM 1 10", f"respuesta: {lines[0] if lines else None!r}")
samples = [l.split() for l in lines if l.startswith("STREAM ")]
expect(all(len(s) == 4 and s[1] == "1" for s in samples), f"{len(samples)} lineas 'STREAM 1 <t_ms> <raw>' bien formadas")
expect(130 <= len(samples) <= 160, f"muestras en 1.5 s: {len(samples)} (esperado ~150)")
if len(samples) > 2:
    ts = np.array([int(s[2]) for s in samples])
    dt = np.diff(ts)
    expect(np.all(dt >= 1) and abs(np.median(dt) - 10) <= 1, f"periodo mediano {np.median(dt):.1f} ms (esperado 10)")
    gaps = int(np.sum(dt > 12))
    expect(gaps == 0, f"muestras perdidas (huecos > 12 ms entre marcas de tiempo): {gaps}")
    raws = np.array([int(s[3]) for s in samples])
    print(f"     raw min/max durante la prueba: {raws.min()} / {raws.max()}")
r = cmd("ADC RD 1")
expect(r.startswith("OK ADC RD 1"), f"tras STOP el flujo esta detenido y RD responde: {r!r}")

# ------------------------------------------------------------ 3. BLOCK + FFT
def block(ch, n, fs):
    ser.reset_input_buffer()
    ser.write(f"ADC BLOCK {ch} {n} {fs}\n".encode())
    ack = readline(3)
    data = readline(n / fs + 5).split()
    return ack, data


def analyze(raw, fs_real):
    n = len(raw)
    x = np.asarray(raw, float) * 3.3 / 4095
    mean = x.mean()
    x = x - mean                                  # quitar DC
    w = np.hanning(n)
    spec = np.abs(np.fft.rfft(x * w)) * 2 / w.sum()
    freqs = np.arange(n // 2 + 1) * fs_real / n
    k = int(np.argmax(spec[1:])) + 1
    return mean, freqs[k], spec[k], fs_real / n


print("\n--- 3. BLOCK: formato ---")
check("PWM 1 FREQ 1000 DUTY 50", "OK PWM 1 FREQ 1000 DUTY 50")
time.sleep(0.2)
FS, N = 25600, 1024        # 96e6/25600 = 3750 exacto; 1000 Hz = bin 40 exacto
ack, data = block(2, N, FS)
expect(ack == f"OK ADC BLOCK 2 {N} 25600.000", f"ack: {ack!r}")
ok_fmt = len(data) == 3 + N and data[0] == "DATA" and int(data[1]) == N and abs(float(data[2]) - FS) < 1e-6
expect(ok_fmt, f"linea DATA con N={N} muestras (llegaron {max(len(data) - 3, 0)})")

print("\n--- 4. FFT con senal conocida (PWM 1 kHz, 50 %, en PA8 -> PA2) ---")
if ok_fmt:
    raw = np.array([int(v) for v in data[3:]])
    expect(raw.min() >= 0 and raw.max() <= 4095, f"valores dentro de 0..4095 (min {raw.min()}, max {raw.max()})")
    mean, f0, a0, df = analyze(raw, float(data[2]))
    print(f"     DC = {mean:.3f} V, delta_f = fs/N = {df:.3f} Hz, Nyquist = {FS / 2:.0f} Hz")
    print(f"     pico dominante: {f0:.2f} Hz, amplitud {a0:.3f} V")
    expect(abs(f0 - 1000) <= df, "frecuencia dominante = 1000 Hz (+-1 bin)")
    expect(abs(mean - 1.65) <= 0.15, "componente DC ~ 1.65 V (cuadrada 0-3.3 V al 50 %)")
    expect(1.8 <= a0 <= 2.4, "amplitud de la fundamental ~ 2.1 V = (4/pi)*1.65")
    if abs(f0 - 1000) > df:
        print("     (revisa el cable PA8 -> PA2 y que PWM 1 este a 1000 Hz)")

for f_pwm in (3000, 500):
    cmd(f"PWM 1 FREQ {f_pwm} DUTY 50")
    time.sleep(0.2)
    ack, data = block(2, 2048, 48000)
    if len(data) == 3 + 2048:
        raw = np.array([int(v) for v in data[3:]])
        mean, f0, a0, df = analyze(raw, float(data[2]))
        expect(abs(f0 - f_pwm) <= df, f"PWM {f_pwm} Hz, fs=48000, N=2048 -> pico en {f0:.1f} Hz (delta_f {df:.2f})")
    else:
        expect(False, f"BLOCK a 48 kHz: llegaron {max(len(data) - 3, 0)} de 2048 muestras ({ack!r})")

print("\n--- 5. BLOCK: estado y STOP ---")
ser.reset_input_buffer()
ser.write(b"ADC BLOCK 1 4096 1000\n")      # tarda 4.1 s
readline(2)
time.sleep(0.2)
check("ADC RD 1", "ERR BUSY")
check("ADC STOP", "OK ADC STOP")
time.sleep(0.2)
r = cmd("ADC RD 1")
expect(r.startswith("OK ADC RD 1"), f"tras STOP del BLOCK el ADC vuelve a responder: {r!r}")

cmd("PWM 1 DUTY 0")
print("\nRESULTADO:", "TODO OK" if fails == 0 else f"{fails} FALLA(S)")
