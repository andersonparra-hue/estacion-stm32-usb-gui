"""Simulador del firmware (mismo protocolo ASCII) para probar la GUI sin hardware.

Uso:   py -3.12 fake_device.py [puerto_tcp]        (por defecto 5555)
Luego, en la GUI, escribir en el selector de puerto:  socket://127.0.0.1:5555

Simula: PING, OUT 1/2, PCF8574 en 0x20 y 0x22 (con 4 pulsadores), I2C SCAN,
PWM 1/2 (con la misma cuantizacion del temporizador que el firmware) y ADC
(RD, STREAM, BLOCK, STOP). Canal 1 = senal lenta (como un potenciometro movido);
canal 2 = la onda cuadrada del PWM 1 (como el puente PA8 -> PA2 de la prueba).
"""
import math
import random
import socket
import sys
import threading
import time

TIMCLK = 96_000_000
FS_MIN, FS_MAX = 1, 100_000


class FakeSTM32:
    def __init__(self, pcf_addrs=(0x20, 0x22)):
        self.out = [False, False]
        self.pwm = [self._timing(1000, 0.0), self._timing(1000, 0.0)]
        self.pcf = {a: 0xFF for a in pcf_addrs}
        self.buttons = 0x00            # bit0..3 = botones en P4..P7 (1 = presionado)
        self.t0 = time.monotonic()
        self.stream = None             # (ch, ms)
        self.busy_block = False
        self.sock_lock = threading.Lock()
        self.pending = []              # comandos recibidos durante el envio de DATA
        self.send = lambda s: None

    # -------- PWM como el firmware: PSC/ARR de 16 bits, duty en centesimas
    @staticmethod
    def _timing(freq, duty_x100):
        total = TIMCLK // freq
        psc = (total - 1) // 65535
        arr = total // (psc + 1) - 1
        return {"psc": psc, "arr": arr, "duty": duty_x100}

    def pwm_real_freq(self, i):
        p = self.pwm[i]
        return TIMCLK / ((p["psc"] + 1) * (p["arr"] + 1))

    # -------- senales analogicas
    def analog(self, ch, t):
        if ch == 1:
            v = 1.65 + 1.2 * math.sin(2 * math.pi * 0.3 * t) + random.gauss(0, 0.004)
        else:
            f = self.pwm_real_freq(0)
            d = self.pwm[0]["duty"] / 10000.0
            v = 3.3 if (t * f) % 1.0 < d else 0.0
            v += random.gauss(0, 0.003)
        return max(0, min(4095, round(v / 3.3 * 4095)))

    # -------- procesamiento de una linea
    def handle(self, line):
        t = line.upper().split()
        if not t:
            return
        fn = {"PING": self.c_ping, "OUT": self.c_out, "PCF": self.c_pcf, "I2C": self.c_i2c,
              "PWM": self.c_pwm, "ADC": self.c_adc}.get(t[0])
        if fn is None:
            self.send("ERR UNKNOWN_CMD\n")
        else:
            fn(t)

    def c_ping(self, t):
        self.send("OK PONG\n" if len(t) == 1 else "ERR BAD_ARGS\n")

    def c_out(self, t):
        if len(t) != 3:
            return self.send("ERR BAD_ARGS\n")
        if t[1] not in ("1", "2"):
            return self.send("ERR BAD_CHANNEL\n")
        i = int(t[1]) - 1
        if t[2] == "ON":
            self.out[i] = True
        elif t[2] == "OFF":
            self.out[i] = False
        elif t[2] == "TOGGLE":
            self.out[i] = not self.out[i]
        elif t[2] != "STATE":
            return self.send("ERR BAD_ACTION\n")
        self.send("OK OUT %d %s\n" % (i + 1, "ON" if self.out[i] else "OFF"))

    @staticmethod
    def _num(s, lo, hi):
        try:
            v = int(s, 0)
        except ValueError:
            return None
        return v if lo <= v <= hi else None

    def c_pcf(self, t):
        if len(t) < 2 or t[1] not in ("WR", "RD") or len(t) != (4 if t[1] == "WR" else 3):
            return self.send("ERR BAD_ARGS\n")
        a = self._num(t[2], 0, 0xFFFF)
        if a is None or not (0x20 <= a <= 0x27 or 0x38 <= a <= 0x3F):
            return self.send("ERR BAD_ADDR\n")
        if a not in self.pcf:
            return self.send("ERR I2C_NACK\n")
        if t[1] == "WR":
            v = self._num(t[3], 0, 255)
            if v is None:
                return self.send("ERR BAD_VALUE\n")
            self.pcf[a] = v
            self.send("OK PCF WR 0x%02X 0x%02X\n" % (a, v))
        else:
            v = self.pcf[a] & (0xFF ^ ((self.buttons & 0x0F) << 4))
            self.send("OK PCF RD 0x%02X 0x%02X\n" % (a, v))

    def c_i2c(self, t):
        if len(t) != 2 or t[1] != "SCAN":
            return self.send("ERR BAD_SUBCMD\n")
        addrs = sorted(self.pcf)
        self.send("OK I2C SCAN %d%s\n" % (len(addrs), "".join(" 0x%02X" % a for a in addrs)))

    @staticmethod
    def _duty(s):
        try:
            if not s or not (s[0].isdigit()) or s[-1] == ".":
                return None
            whole, _, frac = s.partition(".")
            if not whole.isdigit() or (frac and (not frac.isdigit() or len(frac) > 2)):
                return None
            v = int(whole) * 100 + int((frac + "00")[:2])
            return v if v <= 10000 else None
        except ValueError:
            return None

    def c_pwm(self, t):
        if len(t) < 3:
            return self.send("ERR BAD_ARGS\n")
        if t[1] not in ("1", "2"):
            return self.send("ERR BAD_CHANNEL\n")
        i = int(t[1]) - 1
        if len(t) == 3 and t[2] == "STATE":
            return self._pwm_reply(i)
        if (len(t) - 2) % 2:
            return self.send("ERR BAD_ARGS\n")
        freq = round(self.pwm_real_freq(i))
        duty = self.pwm[i]["duty"]
        seen = set()
        for k in range(2, len(t), 2):
            key, val = t[k], t[k + 1]
            if key in seen or key not in ("FREQ", "DUTY"):
                return self.send("ERR BAD_PARAM\n")
            seen.add(key)
            if key == "FREQ":
                f = int(val) if val.isdigit() else None
                if f is None or not (1 <= f <= 100000):
                    return self.send("ERR BAD_FREQ\n")
                freq = f
            else:
                d = self._duty(val)
                if d is None:
                    return self.send("ERR BAD_DUTY\n")
                duty = d
        self.pwm[i] = self._timing(freq, duty)
        self._pwm_reply(i)

    def _pwm_reply(self, i):
        d = self.pwm[i]["duty"]
        whole, frac = divmod(d, 100)
        ds = str(whole) if frac == 0 else ("%d.%d" % (whole, frac // 10) if frac % 10 == 0 else "%d.%02d" % (whole, frac))
        self.send("OK PWM %d FREQ %d DUTY %s\n" % (i + 1, round(self.pwm_real_freq(i)), ds))

    def c_adc(self, t):
        if len(t) < 2:
            return self.send("ERR BAD_ARGS\n")
        s = t[1]
        if s == "RD":
            if len(t) != 3:
                return self.send("ERR BAD_ARGS\n")
            if t[2] not in ("1", "2"):
                return self.send("ERR BAD_CHANNEL\n")
            if self.busy_block:
                return self.send("ERR BUSY\n")
            raw = self.analog(int(t[2]), time.monotonic() - self.t0)
            mv = (raw * 3300 + 2047) // 4095
            self.send("OK ADC RD %s %d %d.%03d\n" % (t[2], raw, mv // 1000, mv % 1000))
        elif s == "STREAM":
            if len(t) != 4:
                return self.send("ERR BAD_ARGS\n")
            if t[2] not in ("1", "2"):
                return self.send("ERR BAD_CHANNEL\n")
            if not t[3].isdigit() or not (1 <= int(t[3]) <= 60000):
                return self.send("ERR BAD_PERIOD\n")
            if self.busy_block:
                return self.send("ERR BUSY\n")
            self.stream = (int(t[2]), int(t[3]))
            self.stream_next = time.monotonic()
            self.send("OK ADC STREAM %s %s\n" % (t[2], t[3]))
        elif s == "STOP":
            if len(t) != 2:
                return self.send("ERR BAD_ARGS\n")
            self.stream = None
            self.busy_block = False
            self.block_cancel = True
            self.send("OK ADC STOP\n")
        elif s == "BLOCK":
            if len(t) != 5:
                return self.send("ERR BAD_ARGS\n")
            if t[2] not in ("1", "2"):
                return self.send("ERR BAD_CHANNEL\n")
            n = int(t[3]) if t[3].isdigit() else 0
            if not (16 <= n <= 4096 and (n & (n - 1)) == 0):
                return self.send("ERR BAD_N\n")
            fs = int(t[4]) if t[4].isdigit() else 0
            if not (FS_MIN <= fs <= FS_MAX):
                return self.send("ERR BAD_FS\n")
            if self.stream is not None or self.busy_block:
                return self.send("ERR BUSY\n")
            div = (TIMCLK + fs // 2) // fs
            fs_real = TIMCLK / div
            self.busy_block = True
            self.block_cancel = False
            self.send("OK ADC BLOCK %s %d %.3f\n" % (t[2], n, fs_real))
            threading.Thread(target=self._block_worker, args=(int(t[2]), n, fs_real), daemon=True).start()
        else:
            self.send("ERR BAD_SUBCMD\n")

    def _block_worker(self, ch, n, fs_real):
        t_start = time.monotonic()
        time.sleep(n / fs_real)
        if self.block_cancel:
            return
        base = t_start - self.t0
        vals = [self.analog(ch, base + k / fs_real) for k in range(n)]
        self.busy_block = False
        self.send("DATA %d %.3f %s\n" % (n, fs_real, " ".join(map(str, vals))))

    def stream_tick(self):
        if self.stream is None:
            return
        ch, ms = self.stream
        now = time.monotonic()
        if now >= self.stream_next:
            self.stream_next += ms / 1000.0
            if now > self.stream_next:
                self.stream_next = now + ms / 1000.0
            tms = int((now - self.t0) * 1000)
            self.send("STREAM %d %d %d\n" % (ch, tms, self.analog(ch, now - self.t0)))


def serve(port=5555, dev=None):
    dev = dev or FakeSTM32()
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", port))
    srv.listen(1)
    while True:
        conn, _ = srv.accept()
        lock = threading.Lock()

        def send(s, conn=conn, lock=lock):
            with lock:
                try:
                    conn.sendall(s.encode())
                except OSError:
                    pass
        dev.send = send
        dev.stream = None
        conn.settimeout(0.002)
        buf = b""
        try:
            while True:
                try:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    buf += chunk
                except socket.timeout:
                    pass
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    dev.handle(line.decode(errors="replace").strip())
                dev.stream_tick()
        except OSError:
            pass
        finally:
            dev.stream = None
            conn.close()


def start_in_thread(port=5555, dev=None):
    th = threading.Thread(target=serve, args=(port, dev), daemon=True)
    th.start()
    time.sleep(0.2)
    return th


if __name__ == "__main__":
    p = int(sys.argv[1]) if len(sys.argv) > 1 else 5555
    print("Simulador escuchando en socket://127.0.0.1:%d  (Ctrl+C para salir)" % p)
    try:
        serve(p)
    except KeyboardInterrupt:
        pass
