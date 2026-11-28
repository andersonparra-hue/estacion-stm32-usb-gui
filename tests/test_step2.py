"""Prueba del paso 2: salidas digitales OUT, I2C SCAN y PCF8574.

Uso:   py -3.12 test_step2.py COM14 [dir1 dir2 ...]
       (direcciones de 7 bits; por defecto 0x20 y 0x22)

Con UN solo PCF8574 fisico, los jumpers A2 A1 A0 determinan la direccion:
corre el script una vez con 000 (0x20) y otra con 010 (0x22).
Las direcciones que no estan presentes deben responder ERR I2C_NACK.

Requiere:  py -3.12 -m pip install pyserial
"""
import sys
import time
import serial

port = sys.argv[1] if len(sys.argv) > 1 else "COM14"
addrs = [int(a, 0) for a in sys.argv[2:]] or [0x20, 0x22]

ser = serial.Serial(port, 115200, timeout=3)   # la velocidad la ignora USB CDC
time.sleep(0.3)
ser.reset_input_buffer()

fails = 0


def cmd(text):
    ser.reset_input_buffer()          # descartar respuestas viejas: evita desfases
    ser.write((text + "\n").encode())
    return ser.readline().decode(errors="replace").strip()


def check(text, want):
    """Envia un comando y compara la respuesta exacta."""
    global fails
    got = cmd(text)
    ok = got == want
    fails += 0 if ok else 1
    print(f"{'ok  ' if ok else 'FALLA'} {text:<22} -> {got!r}" + ("" if ok else f"   (esperado {want!r})"))
    return got


# ------------------------------------------------------------------ OUT
print("--- Salidas digitales ---")
check("OUT 1 STATE", "OK OUT 1 OFF")
check("OUT 1 ON", "OK OUT 1 ON")
check("OUT 1 TOGGLE", "OK OUT 1 OFF")
check("out 2 on", "OK OUT 2 ON")
check("OUT 2 STATE", "OK OUT 2 ON")
check("OUT 2 TOGGLE", "OK OUT 2 OFF")
check("OUT 3 ON", "ERR BAD_CHANNEL")
check("OUT 1 BLINK", "ERR BAD_ACTION")
check("OUT 1", "ERR BAD_ARGS")
print("(mira el LED de la placa: debe encender con OUT 1 ON)")
for _ in range(3):
    cmd("OUT 1 ON"); time.sleep(0.25)
    cmd("OUT 1 OFF"); time.sleep(0.25)

# ------------------------------------------------------------------ I2C SCAN
print("\n--- I2C SCAN ---")
scan = cmd("I2C SCAN")
print(scan)
bus_ok = scan.startswith("OK I2C SCAN")
found = []
if bus_ok:
    found = [int(x, 0) for x in scan.split()[4:]]
else:
    fails += 1
    print("FALLA: el bus I2C no responde (ERR I2C_BUSY / sin respuesta).")
    print("       Revisa: SDA en PB7, SCL en PB6, GND comun, el PCF8574 alimentado")
    print("       a 3,3 V y una resistencia de 4,7 kOhm a 3,3 V en SDA y en SCL.")
check("I2C FOO", "ERR BAD_SUBCMD")

# ------------------------------------------------------------------ PCF8574
print("\n--- PCF8574 ---")
if not bus_ok:
    print("(se omiten las pruebas con el bus: no hay bus I2C operativo)")
for a in (addrs if bus_ok else []):
    s = f"0x{a:02X}"
    print(f"\nDireccion {s}:")
    if a not in found:
        print(f"  (no aparece en el scan: se espera ERR I2C_NACK)")
        check(f"PCF RD {s}", "ERR I2C_NACK")
        check(f"PCF WR {s} 0xF0", "ERR I2C_NACK")
        continue

    # LED activos en 0: 0xFF = todos apagados, 0xF0 = los cuatro encendidos.
    check(f"PCF WR {s} 0xF0", f"OK PCF WR {s} 0xF0")     # 4 LED encendidos
    rd = cmd(f"PCF RD {s}")
    print(f"     PCF RD {s} -> {rd!r}")
    try:
        val = int(rd.split()[-1], 0)
    except ValueError:
        fails += 1
        print("FALLA: no se pudo leer el expansor")
        continue
    if val & 0x0F:
        fails += 1
        print(f"FALLA: con 0xF0 escrito, P0..P3 deben leerse en 0 y se leyo 0x{val & 0x0F:X}.")
        print("       Un pin de P0..P3 esta forzado a nivel alto desde afuera: revisa que ese")
        print("       pin no este unido a 3V3 ni a otro pin (cortos o cables mal puestos).")
    check(f"PCF WR {s} 0xFF", f"OK PCF WR {s} 0xFF")     # todos apagados
    time.sleep(0.4)

    print("  LED en P0..P3, uno por uno (activos en 0):")
    for bit in range(4):
        v = 0xF0 | (0x0F & ~(1 << bit))
        got = cmd(f"PCF WR {s} 0x{v:02X}")
        print(f"     P{bit} encendido  {got}")
        if not got.startswith("OK"):
            fails += 1
        time.sleep(0.35)
    cmd(f"PCF WR {s} 0xFF")                              # LED apagados, botones en 1

    print("  Lectura de pulsadores P4..P7 (presionado = 0). Presiona botones 6 s...")
    last = None
    t0 = time.time()
    while time.time() - t0 < 6:
        rd = cmd(f"PCF RD {s}")
        if rd != last:
            print(f"     {rd}")
            last = rd
        time.sleep(0.05)

print("\n--- Validacion de argumentos (no usa el bus) ---")
check(f"PCF WR 0x30 0x00", "ERR BAD_ADDR")
check(f"PCF WR 0x20 256", "ERR BAD_VALUE")
check(f"PCF RD", "ERR BAD_ARGS")
check("PING", "OK PONG")

print("\nRESULTADO:", "TODO OK" if fails == 0 else f"{fails} FALLA(S)")
