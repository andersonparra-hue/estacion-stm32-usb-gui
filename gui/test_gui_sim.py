"""Prueba de extremo a extremo de la GUI contra el STM32 simulado (sin hardware).
   py test_gui_sim.py [--shots carpeta]   (modo 'offscreen': no abre ventanas)"""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import numpy as np
from PySide6.QtWidgets import QApplication, QPushButton

import fake_device
from app import MainWindow

PORT = 5599
shots = sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else None
if shots:
    os.makedirs(shots, exist_ok=True)

dev = fake_device.FakeSTM32()
fake_device.start_in_thread(PORT, dev)
app = QApplication([])
import theme; theme.apply(app)
win = MainWindow()
win.show()


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.005)


def wait_for(cond, timeout=4.0):
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.005)
    return False


def click(text, root=None):
    for b in (root or win).findChildren(QPushButton):
        if b.text() == text and b.isVisible():
            b.click()
            return
    raise AssertionError("boton no encontrado: " + text)


def check(cond, msg):
    print(("ok    " if cond else "FALLA ") + msg)
    if not cond:
        raise SystemExit(1)


def shot(name):
    if shots:
        win.grab().save(os.path.join(shots, name + ".png"))


# ------------------------------------------------------------ conexion
win.cb_port.setEditText("socket://127.0.0.1:%d" % PORT)
click("Conectar")
check(wait_for(lambda: win.link.is_open and win.tabs.isEnabled()), "conecta y habilita las pestañas")
check(wait_for(lambda: win.lbl_ping.text().startswith("PONG")), "PING automático: " + win.lbl_ping.text())
check(wait_for(lambda: "OFF" in win.out_lbl[1].text() and "real:" in win.pwm_w[1]["lbl"].text()),
      "estado inicial de OUT y PWM sincronizado")
check(win.pwm_w[1]["f"].value() == 1000, "el control de frecuencia refleja el estado del dispositivo")

# ------------------------------------------------------------ salidas
win.tabs.setCurrentIndex(0)
out1_on = [b for b in win.findChildren(QPushButton) if b.text() == "ON"][0]
out1_on.click()
check(wait_for(lambda: dev.out[0] is True and "ON" in win.out_lbl[1].text()), "OUT1 ON: dispositivo y GUI coinciden")
[b for b in win.findChildren(QPushButton) if b.text() == "TOGGLE"][1].click()
check(wait_for(lambda: dev.out[1] is True and "ON" in win.out_lbl[2].text()), "OUT2 TOGGLE -> ON")

# ------------------------------------------------------------ parpadeo
win.blink_ms[2].setValue(100)
changes = []
win.blink_chk[2].setChecked(True)
last = dev.out[1]
end = time.time() + 1.05
while time.time() < end:
    app.processEvents()
    if dev.out[1] != last:
        changes.append(time.time())
        last = dev.out[1]
    time.sleep(0.002)
check(7 <= len(changes) + 1 <= 12, "OUT2 parpadea a 100 ms: %d cambios de estado en 1 s" % (len(changes) + 1))
win.blink_chk[2].setChecked(False)
pump(0.2)
frozen = dev.out[1]
pump(0.4)
check(dev.out[1] == frozen, "al desmarcar 'Parpadear' la salida deja de cambiar")
win.blink_chk[2].setChecked(True)
[b for b in win.findChildren(QPushButton) if b.text() == "OFF"][1].click()
check(not win.blink_chk[2].isChecked(), "pulsar OFF manual cancela el parpadeo")
pump(0.3)

# ------------------------------------------------------------ PWM
win.pwm_w[1]["f"].setValue(1000)
win.pwm_w[1]["d"].setValue(50.0)
click("Aplicar frecuencia y duty")                   # (el primero: PWM 1)
check(wait_for(lambda: dev.pwm[0]["duty"] == 5000), "PWM1 duty 50 % aplicado")
win.pwm_w[2]["s"].setValue(250)                       # mover el slider del canal 2 a 25.0 %
check(wait_for(lambda: dev.pwm[1]["duty"] == 2500, 1.5), "slider PWM2 -> duty 25 % (con limitación de ritmo)")
check(abs(win.pwm_w[2]["d"].value() - 25.0) < 1e-9, "el slider actualiza el spinbox")
win.pwm_w[2]["f"].setValue(50)
check(wait_for(lambda: round(dev.pwm_real_freq(1)) == 50), "cambiar la frecuencia de PWM2 a 50 Hz")
check(wait_for(lambda: "50 Hz" in win.pwm_w[2]["lbl"].text()), "etiqueta 'real' PWM2: " + win.pwm_w[2]["lbl"].text())
shot("1_salidas_pwm")

# ------------------------------------------------------------ PCF8574
win.tabs.setCurrentIndex(1)
click("I2C SCAN")
check(wait_for(lambda: "0x20, 0x22" in win.lbl_scan.text()), "I2C SCAN: " + win.lbl_scan.text())
for c in win.pcf_led_chk:
    c.setChecked(True)                                 # cuatro LED (debe escribir 0xF0)
check(wait_for(lambda: dev.pcf[0x20] == 0xF0), "4 LED encendidos -> PCF WR 0x20 0xF0")
win.pcf_led_chk[1].setChecked(False)
check(wait_for(lambda: dev.pcf[0x20] == 0xF2), "apagar P1 -> 0xF2")
dev.buttons = 0b0101                                   # pulsadores en P4 y P6
click("Leer")
check(wait_for(lambda: "PULSADO" in win.pcf_bit_lbl[4].text()), "lectura: P4 pulsado")
check("suelto" in win.pcf_bit_lbl[5].text() and "PULSADO" in win.pcf_bit_lbl[6].text(), "P5 suelto, P6 pulsado")
check("0x" in win.lbl_pcf_val.text(), win.lbl_pcf_val.text())
win.cb_addr.setEditText("0x22")
win.ed_byte.setText("0xA5")
click("Escribir byte")
check(wait_for(lambda: dev.pcf[0x22] == 0xA5), "segunda dirección 0x22: PCF WR 0x22 0xA5")
win.cb_addr.setEditText("0x21")
click("Leer")
check(wait_for(lambda: "I2C_NACK" in win.statusBar().currentMessage()), "dirección ausente -> ERR I2C_NACK: " + win.statusBar().currentMessage())
win.cb_addr.setEditText("0x20")
win.chk_pcf_auto.setChecked(True)
dev.buttons = 0b1000
check(wait_for(lambda: "PULSADO" in win.pcf_bit_lbl[7].text()), "lectura automática detecta P7 pulsado")
win.chk_pcf_auto.setChecked(False)
shot("2_pcf8574")

# ------------------------------------------------------------ ADC RD y STREAM
win.tabs.setCurrentIndex(2)
click("Leer (ADC RD)")
check(wait_for(lambda: "raw" in win.lbl_rd.text() and "canal 1" in win.lbl_rd.text()), "ADC RD: " + win.lbl_rd.text())
win.sp_ms.setValue(10)
click("Iniciar stream")
check(wait_for(lambda: win.streaming), "stream iniciado")
pump(1.6)
n_st = len(win.st_t)
check(120 <= n_st <= 170, "muestras de stream en 1.6 s: %d (esperado ~160)" % n_st)
dts = np.diff(win.st_t)
check(abs(np.median(dts) - 0.010) < 0.0011, "periodo mediano %.1f ms" % (np.median(dts) * 1000))
check("mín:" in win.lbl_stats.text() and "—" not in win.lbl_stats.text(), win.lbl_stats.text())
lo, hi = win.plot_t.viewRange()[1]
check(abs(lo - (-0.099)) < 0.01 and abs(hi - 3.399) < 0.01, "eje vertical de la grafica fijo 0..3.3 V (rango visible %.2f a %.2f)" % (lo, hi))
win.chk_autoy.setChecked(True)
win.chk_autoy.setChecked(False)
shot("3_adc_stream")
tmp = tempfile.mkdtemp()
p1 = os.path.join(tmp, "stream.csv")
win.write_csv(p1)
lines = open(p1, encoding="utf-8").read().splitlines()
check(lines[0].startswith("# fuente: stream") and lines[-1].count(",") == 3 and len(lines) > n_st, "CSV del stream: %d filas con cabecera min/max/media" % (len(lines) - 9))
click("Detener stream")
check(wait_for(lambda: not win.streaming), "stream detenido")
n_after = len(win.st_t)
pump(0.3)
check(len(win.st_t) == n_after, "no llegan más muestras tras ADC STOP")

# ------------------------------------------------------------ BLOCK + FFT con senal conocida
win.pwm_w[1]["f"].setValue(1000)
win.pwm_w[1]["d"].setValue(50.0)
win.apply_pwm(1)
pump(0.2)
win.cb_ch.setCurrentText("2")
win.cb_n.setCurrentText("1024")
win.sp_fs.setValue(25600)
click("Capturar (ADC BLOCK)")
check(wait_for(lambda: win.block is not None, 5), "bloque recibido")
sp = win.spectrum
check(win.block["n"] == 1024 and abs(win.block["fs"] - 25600) < 1e-6, "N=1024, fs_real=%.3f Hz" % win.block["fs"])
check(abs(sp["f_dom"] - 1000) <= sp["df"], "FFT Hann: frecuencia dominante %.1f Hz (esperado 1000)" % sp["f_dom"])
check(1.8 <= sp["a_dom"] <= 2.4, "amplitud de la fundamental %.3f V (esperado ~2.1)" % sp["a_dom"])
check(abs(sp["dc"] - 1.65) < 0.1, "DC = %.3f V" % sp["dc"])
check("Δf = fs/N = 25" in win.lbl_info.text() and "fs/2 = 12800" in win.lbl_info.text(), "info: Δf y fs/2 visibles")
shot("4_adc_fft_hann")
win.cb_window.setCurrentText("Hamming")
check(win.spectrum["window"] == "Hamming" and abs(win.spectrum["f_dom"] - 1000) <= sp["df"], "cambio de ventana a Hamming recalcula la FFT")
win.cb_window.setCurrentText("Hann")
p2 = os.path.join(tmp, "bloque.csv")
win.write_csv(p2)
rows = open(p2, encoding="utf-8").read().splitlines()
check(rows[0].startswith("# fuente: bloque") and len(rows) == 8 + 1 + 1024, "CSV del bloque: cabecera + 1024 filas")
check(any(r.startswith("# media_V") for r in rows), "CSV incluye min/max/media")

# captura repetida y tono distinto
win.pwm_w[1]["f"].setValue(3000)
win.apply_pwm(1)
pump(0.2)
win.cb_n.setCurrentText("2048")
win.sp_fs.setValue(48000)
win.chk_repeat.setChecked(True)
n_before = id(win.block)
click("Capturar (ADC BLOCK)")
check(wait_for(lambda: abs(win.spectrum["f_dom"] - 3000) <= win.spectrum["df"] and win.spectrum["n"] == 2048, 6), "PWM 3 kHz, fs=48 kHz, N=2048 -> pico en %.1f Hz" % win.spectrum["f_dom"])
b1 = win.block
check(wait_for(lambda: win.block is not b1, 5), "con 'Repetir' llega un segundo bloque automáticamente")
win.chk_repeat.setChecked(False)
pump(0.5)
shot("5_adc_fft_3k")

# ------------------------------------------------------------ errores
win.send("PWM 1 FREQ 0")
check(wait_for(lambda: "BAD_FREQ" in win.statusBar().currentMessage()), "error del dispositivo en la barra de estado")
check("BAD_FREQ" in win.log_view.toPlainText(), "el error queda en el registro")
txt = win.log_view.toPlainText()
check("→ PWM 1 FREQ" in txt and "← OK PWM 1 FREQ" in txt, "el registro muestra comandos (→) y respuestas (←)")

# ------------------------------------------------------------ desconexion
click("Desconectar")
check(wait_for(lambda: not win.link.is_open and not win.tabs.isEnabled()), "desconecta y deshabilita las pestañas")
check("Desconectado" in win.lbl_conn.text(), "indicador: desconectado")
win.cb_port.setEditText("socket://127.0.0.1:1")
click("Conectar")
check(wait_for(lambda: "No se pudo abrir" in win.log_view.toPlainText()), "puerto inexistente: mensaje de error, sin colgarse")
print("TODO OK")
