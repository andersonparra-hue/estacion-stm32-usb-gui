"""Prueba del paso 1: PING, comando invalido, linea larga, recuperacion.
Uso:  pip install pyserial
      python test_step1.py COM5        (Linux: /dev/ttyACM0)
"""
import sys
import time
import serial

port = sys.argv[1] if len(sys.argv) > 1 else "COM5"
ser = serial.Serial(port, 115200, timeout=1)   # la velocidad es ignorada por USB CDC
time.sleep(0.3)
ser.reset_input_buffer()


def cmd(text, label):
    ser.write(text.encode())
    resp = ser.readline().decode(errors="replace").strip()
    print(f"{label:<28} -> {resp!r}")
    return resp


tests = [
    ("PING\n", "PING", "OK PONG"),
    ("ping\r\n", "PING minusculas + CRLF", "OK PONG"),
    ("hola\n", "comando invalido", "ERR UNKNOWN_CMD"),
    ("PING 1\n", "argumentos de mas", "ERR BAD_ARGS"),
    ("X" * 200 + "\n", "linea demasiado larga", "ERR LINE_TOO_LONG"),
    ("PING\n", "PING tras el error", "OK PONG"),
]
fails = 0
for text, label, expected in tests:
    if cmd(text, label) != expected:
        fails += 1
        print(f"   *** FALLO: se esperaba {expected!r}")

# Latencia de ida y vuelta
t0 = time.perf_counter()
for _ in range(100):
    ser.write(b"PING\n")
    ser.readline()
print(f"100 PING: {(time.perf_counter() - t0) * 10:.2f} ms por ida y vuelta")
print("RESULTADO:", "TODO OK" if fails == 0 else f"{fails} fallo(s)")
