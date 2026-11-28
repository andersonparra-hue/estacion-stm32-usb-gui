"""Enlace serie (USB CDC) con hilo lector. Funciona con puertos COM y con URLs
de pyserial (p. ej. socket://127.0.0.1:5555 para el simulador)."""
import threading

import serial
import serial.tools.list_ports
from PySide6.QtCore import QObject, Signal

STM32_VID = 0x0483


def list_ports():
    """Lista de (dispositivo, descripcion) de los puertos serie del sistema."""
    out = []
    for p in sorted(serial.tools.list_ports.comports(), key=lambda p: p.device):
        desc = p.description or ""
        if p.vid == STM32_VID:
            desc += "  [STM32]"
        out.append((p.device, desc))
    return out


class SerialLink(QObject):
    lines_received = Signal(list)     # lista de str (sin \r\n)
    line_sent = Signal(str)
    connected_changed = Signal(bool)
    error = Signal(str)

    def __init__(self):
        super().__init__()
        self._ser = None
        self._thread = None
        self._stop = threading.Event()
        self._lock = threading.Lock()

    @property
    def is_open(self):
        return self._ser is not None

    def open(self, port):
        if self._ser is not None:
            return
        try:
            ser = serial.serial_for_url(port, baudrate=115200, timeout=0.02, write_timeout=1.0)
        except (serial.SerialException, ValueError, OSError) as e:
            self.error.emit("No se pudo abrir %s: %s" % (port, e))
            return
        self._ser = ser
        self._stop.clear()
        self._thread = threading.Thread(target=self._reader, daemon=True)
        self._thread.start()
        self.connected_changed.emit(True)

    def close(self):
        if self._ser is None:
            return
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
        with self._lock:
            try:
                self._ser.close()
            except Exception:
                pass
            self._ser = None
        self._thread = None
        self.connected_changed.emit(False)

    def send(self, text):
        """Envia un comando (se le anade '\\n'). Devuelve True si se envio."""
        with self._lock:
            if self._ser is None:
                return False
            try:
                self._ser.write((text + "\n").encode("ascii"))
            except (serial.SerialException, OSError) as e:
                self.error.emit("Error de escritura: %s" % e)
                return False
        self.line_sent.emit(text)
        return True

    def _reader(self):
        buf = b""
        ser = self._ser
        while not self._stop.is_set():
            try:
                chunk = ser.read(ser.in_waiting or 1)
            except (serial.SerialException, OSError) as e:
                if not self._stop.is_set():
                    self.error.emit("Conexion perdida: %s" % e)
                    self._stop.set()
                    # cerrar desde el hilo de la GUI via señal: lo hace la ventana
                    self.connected_changed.emit(False)
                break
            if not chunk:
                continue
            buf += chunk
            if b"\n" in buf:
                *lines, buf = buf.split(b"\n")
                decoded = [l.decode("ascii", errors="replace").strip() for l in lines]
                decoded = [l for l in decoded if l]
                if decoded:
                    self.lines_received.emit(decoded)
