"""Prueba del paso 3: PWM (2 canales).

Uso:   py -3.12 test_step3.py COM14

Canal 1 = PA8 (TIM1_CH1), canal 2 = PA6 (TIM3_CH1).
Conecta un LED con resistencia (ej. 330 ohm a GND) en PA8 y otro en PA6.

Requiere:  py -3.12 -m pip install pyserial
"""
import sys
import time
import serial

port = sys.argv[1] if len(sys.argv) > 1 else "COM14"
ser = serial.Serial(port, 115200, timeout=3)
time.sleep(0.3)
ser.reset_input_buffer()
fails = 0


def cmd(text):
    ser.reset_input_buffer()
    ser.write((text + "\n").encode())
    return ser.readline().decode(errors="replace").strip()


def check(text, want):
    global fails
    got = cmd(text)
    ok = got == want
    fails += 0 if ok else 1
    print(f"{'ok  ' if ok else 'FALLA'} {text:<30} -> {got!r}" + ("" if ok else f"   (esperado {want!r})"))


print("--- Protocolo PWM ---")
check("PWM 1 STATE", "OK PWM 1 FREQ 1000 DUTY 0")
check("PWM 1 FREQ 1000 DUTY 50", "OK PWM 1 FREQ 1000 DUTY 50")
check("pwm 2 duty 25 freq 20000", "OK PWM 2 FREQ 20000 DUTY 25")
check("PWM 1 DUTY 75", "OK PWM 1 FREQ 1000 DUTY 75")
check("PWM 1 FREQ 50", "OK PWM 1 FREQ 50 DUTY 75")
check("PWM 1 FREQ 50 DUTY 7.5", "OK PWM 1 FREQ 50 DUTY 7.5")
check("PWM 2 FREQ 1 DUTY 50", "OK PWM 2 FREQ 1 DUTY 50")
check("PWM 2 FREQ 100000 DUTY 50", "OK PWM 2 FREQ 100000 DUTY 50")
check("PWM 3 FREQ 100", "ERR BAD_CHANNEL")
check("PWM 1", "ERR BAD_ARGS")
check("PWM 1 FREQ 0", "ERR BAD_FREQ")
check("PWM 1 FREQ 100001", "ERR BAD_FREQ")
check("PWM 1 DUTY 101", "ERR BAD_DUTY")
check("PWM 1 DUTY 50.123", "ERR BAD_DUTY")
check("PWM 1 SPEED 5", "ERR BAD_PARAM")
# un error no debe cambiar el estado
check("PWM 1 FREQ 1000 DUTY 40", "OK PWM 1 FREQ 1000 DUTY 40")
check("PWM 1 FREQ 2000 DUTY 999", "ERR BAD_DUTY")
check("PWM 1 STATE", "OK PWM 1 FREQ 1000 DUTY 40")

print("\n--- Visual (mira los LED) ---")
print("Canal 1: parpadeo a 2 Hz, 50 % durante 4 s")
cmd("PWM 1 FREQ 2 DUTY 50")
time.sleep(4)

print("Canal 1: brillo a 1 kHz: 5 % -> 25 % -> 50 % -> 100 % (2 s cada uno)")
for d in (5, 25, 50, 100):
    cmd(f"PWM 1 FREQ 1000 DUTY {d}")
    time.sleep(2)

print("Canal 2: rampa de brillo 0 -> 100 % en 3 s")
cmd("PWM 2 FREQ 1000 DUTY 0")
for d in range(0, 101, 2):
    cmd(f"PWM 2 DUTY {d}")
    time.sleep(0.06)

print("Los dos canales a la vez: canal 1 a 1 Hz, canal 2 a 4 Hz (4 s)")
cmd("PWM 1 FREQ 1 DUTY 50")
cmd("PWM 2 FREQ 4 DUTY 50")
time.sleep(4)

cmd("PWM 1 DUTY 0")
cmd("PWM 2 DUTY 0")
print("\nRESULTADO:", "TODO OK" if fails == 0 else f"{fails} FALLA(S)")
