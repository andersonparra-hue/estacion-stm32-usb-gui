"""Terminal de comandos por USB CDC: escribe un comando, ves la respuesta.

Uso:   py -3.12 term.py COM14
Salir: linea vacia o Ctrl+C.   Ejemplos:  PING   I2C SCAN   PCF WR 0x20 0xFF
"""
import sys
import serial

ser = serial.Serial(sys.argv[1] if len(sys.argv) > 1 else "COM14", 115200, timeout=2)
ser.reset_input_buffer()
try:
    while True:
        text = input("> ").strip()
        if not text:
            break
        ser.reset_input_buffer()
        ser.write((text + "\n").encode())
        print(ser.readline().decode(errors="replace").strip())
except (KeyboardInterrupt, EOFError):
    pass
ser.close()
