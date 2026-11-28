"""Estacion de adquisicion y control con STM32 Black Pill (USB CDC).

Ejecutar:   py -3.12 app.py

Pestañas: Salidas y PWM | PCF8574 | ADC y FFT.  Registro de comandos abajo.
Dependencias: ver requirements.txt
"""
import bisect
import csv
import html
import sys
import time

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QGridLayout,
    QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QPlainTextEdit,
    QPushButton, QScrollArea, QSlider, QSpinBox, QSplitter, QTabWidget, QVBoxLayout, QWidget, QFrame)

import dsp
import protocol
import theme
from serial_link import SerialLink, list_ports

pg.setConfigOptions(antialias=True, background=theme.PLOT_BG, foreground=theme.PLOT_FG)

PCF_DEFAULT_ADDRS = ("0x20", "0x22")
COLOR_OK, COLOR_BAD, COLOR_OFF = theme.OK, theme.BAD, theme.OFF


def led(on, color=COLOR_OK):
    """Texto HTML de un indicador tipo LED."""
    return '<span style="color:%s; font-size:16px">&#9679;</span>' % (color if on else COLOR_OFF)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Estación de adquisición y control — STM32 Black Pill")
        self.resize(1320, 900)
        self.setMinimumSize(900, 600)

        self.link = SerialLink()
        self.link.lines_received.connect(self.on_lines)
        self.link.line_sent.connect(lambda s: self.log("TX", s))
        self.link.connected_changed.connect(self.on_connected)
        self.link.error.connect(self.on_link_error)

        # estado
        self.ping_t0 = None
        self.sync_pwm = {1: True, 2: True}
        self.streaming = False
        self.capturing = False
        self.st_t, self.st_raw, self.st_t0, self.st_dirty = [], [], None, False
        self.block = None             # dict del ultimo bloque
        self.block_req = None         # (ch, n, fs) pedido
        self.last_kind = None         # 'stream' | 'block'

        root = QWidget()
        self.setCentralWidget(root)
        lay = QVBoxLayout(root)
        lay.setContentsMargins(12, 10, 12, 6)
        lay.setSpacing(8)
        lay.addLayout(self.build_conn_bar())
        split = QSplitter(Qt.Vertical)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.scrolled(self.build_io_tab()), "Salidas y PWM")
        self.tabs.addTab(self.scrolled(self.build_pcf_tab()), "PCF8574 (I2C)")
        self.tabs.addTab(self.build_adc_tab(), "ADC y FFT")
        self.tabs.setEnabled(False)
        split.addWidget(self.tabs)
        split.addWidget(self.build_log())
        split.setStretchFactor(0, 6)
        split.setStretchFactor(1, 1)
        split.setChildrenCollapsible(False)
        lay.addWidget(split)
        self.statusBar().showMessage("Desconectado")

        # temporizadores
        self.plot_timer = QTimer(self, interval=40)
        self.plot_timer.timeout.connect(self.refresh_stream_plot)
        self.plot_timer.start()
        self.pcf_timer = QTimer(self)
        self.pcf_timer.timeout.connect(self.pcf_read)
        self.blk_timer = QTimer(self, singleShot=True)
        self.blk_timer.timeout.connect(self.on_block_timeout)
        self.refresh_ports()

    # ------------------------------------------------------------------ util
    @staticmethod
    def scrolled(w):
        """Envuelve una pestaña en un área con scroll: si la ventana es baja (o la pantalla tiene
        escala alta) nada se aplasta; aparece una barra de desplazamiento."""
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.NoFrame)
        sa.setWidget(w)
        return sa

    @staticmethod
    def cell_style(bg, fg):
        return ("border:1px solid #4a5273; border-radius:6px; padding:8px; font-size:15px; "
                "font-weight:600; background:%s; color:%s;" % (bg, fg))

    def send(self, cmd):
        if not self.link.send(cmd):
            self.statusBar().showMessage("No conectado: no se envió '%s'" % cmd)
            return False
        return True

    def log(self, kind, text):
        color = {"TX": "#64b5f6", "RX": "#dfe3f0", "ERR": "#ff6b6b", "INFO": "#ce93d8"}[kind]
        arrow = {"TX": "→", "RX": "←", "ERR": "⚠", "INFO": "•"}[kind]
        self.log_view.appendHtml('<span style="color:%s">%s %s</span>' % (color, arrow, html.escape(text)))

    # --------------------------------------------------------- barra de conexion
    def build_conn_bar(self):
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Puerto:"))
        self.cb_port = QComboBox()
        self.cb_port.setEditable(True)
        self.cb_port.setMinimumWidth(330)
        self.cb_port.setToolTip("Puerto COM del STM32 (o una URL de pyserial, p. ej. socket://127.0.0.1:5555)")
        bar.addWidget(self.cb_port)
        b = QPushButton("Actualizar")
        b.clicked.connect(self.refresh_ports)
        bar.addWidget(b)
        self.btn_connect = QPushButton("Conectar")
        self.btn_connect.setProperty("primary", True)
        self.btn_connect.clicked.connect(self.toggle_connection)
        bar.addWidget(self.btn_connect)
        self.lbl_conn = QLabel(led(False) + " Desconectado")
        bar.addWidget(self.lbl_conn)
        bar.addStretch(1)
        self.btn_ping = QPushButton("PING")
        self.btn_ping.clicked.connect(self.do_ping)
        self.btn_ping.setEnabled(False)
        bar.addWidget(self.btn_ping)
        self.lbl_ping = QLabel("")
        bar.addWidget(self.lbl_ping)
        return bar

    def refresh_ports(self):
        cur = self.cb_port.currentText()
        self.cb_port.clear()
        for dev, desc in list_ports():
            self.cb_port.addItem("%s  —  %s" % (dev, desc))
        if cur:
            self.cb_port.setEditText(cur)

    def current_port(self):
        txt = self.cb_port.currentText().strip()
        return txt.split()[0] if txt else ""

    def toggle_connection(self):
        if self.link.is_open:
            if self.streaming:
                self.link.send("ADC STOP")
            self.link.close()
        else:
            port = self.current_port()
            if not port:
                self.statusBar().showMessage("Elige o escribe un puerto")
                return
            self.link.open(port)

    def on_connected(self, ok):
        if not ok and self.link.is_open:
            self.link.close()          # la conexion se cayó: limpiar
            return
        self.btn_connect.setText("Desconectar" if ok else "Conectar")
        self.cb_port.setEnabled(not ok)
        self.lbl_conn.setText(led(ok) + (" Conectado a " + self.current_port() if ok else " Desconectado"))
        self.tabs.setEnabled(ok)
        self.btn_ping.setEnabled(ok)
        self.statusBar().showMessage("Conectado" if ok else "Desconectado")
        if ok:
            self.log("INFO", "Conectado a %s" % self.current_port())
            self.sync_pwm = {1: True, 2: True}
            self.do_ping()
            for cmd in ("OUT 1 STATE", "OUT 2 STATE", "PWM 1 STATE", "PWM 2 STATE"):
                self.send(cmd)
        else:
            self.log("INFO", "Desconectado")
            self.streaming = self.capturing = False
            self.blk_timer.stop()
            self.pcf_timer.stop()
            self.chk_pcf_auto.setChecked(False)
            for n in (1, 2):
                self.blink_chk[n].setChecked(False)
            self.btn_stream.setText("Iniciar stream")
            self.btn_capture.setEnabled(True)
            self.lbl_ping.setText("")

    def on_link_error(self, msg):
        self.log("ERR", msg)
        self.statusBar().showMessage(msg)

    def do_ping(self):
        self.ping_t0 = time.perf_counter()
        self.send("PING")

    # ----------------------------------------------------- Salidas digitales y PWM
    def build_io_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)

        g = QGroupBox("Salidas digitales")
        gl = QGridLayout(g)
        self.out_lbl = {}
        self.blink_chk, self.blink_ms, self.blink_timer = {}, {}, {}
        names = {1: "OUT1 — LED de la placa (PC13, activo en bajo)", 2: "OUT2 — salida externa (PB0)"}
        for row, n in enumerate((1, 2)):
            gl.addWidget(QLabel(names[n]), row, 0)
            for col, act in enumerate(("ON", "OFF", "TOGGLE")):
                b = QPushButton(act)
                b.setToolTip("TOGGLE invierte el estado una sola vez; para parpadear usa 'Parpadear'." if act == "TOGGLE" else "")
                b.clicked.connect(lambda _=False, n=n, a=act: self.out_cmd(n, a))
                gl.addWidget(b, row, 1 + col)
            chk = QCheckBox("Parpadear cada")
            sp = QSpinBox()
            sp.setRange(50, 5000)
            sp.setValue(500)
            sp.setSuffix(" ms")
            sp.setSingleStep(50)
            tm = QTimer(self)
            tm.timeout.connect(lambda n=n: self.send("OUT %d TOGGLE" % n) if self.link.is_open else None)
            chk.toggled.connect(lambda on, n=n: self.set_blink(n, on))
            sp.valueChanged.connect(lambda v, n=n: self.blink_timer[n].setInterval(v))
            gl.addWidget(chk, row, 4)
            gl.addWidget(sp, row, 5)
            lbl = QLabel(led(False) + " —")
            gl.addWidget(lbl, row, 6)
            self.out_lbl[n], self.blink_chk[n], self.blink_ms[n], self.blink_timer[n] = lbl, chk, sp, tm
        gl.setColumnStretch(0, 1)
        lay.addWidget(g)

        self.pwm_w = {}
        for n, pin in ((1, "PA8 (TIM1_CH1)"), (2, "PA6 (TIM3_CH1)")):
            lay.addWidget(self.build_pwm_group(n, pin))
        lay.addStretch(1)
        return w

    def out_cmd(self, n, act):
        """ON/OFF/TOGGLE manuales: cancelan el parpadeo de esa salida."""
        self.blink_chk[n].setChecked(False)
        self.send("OUT %d %s" % (n, act))

    def set_blink(self, n, on):
        tm = self.blink_timer[n]
        if on and self.link.is_open:
            tm.start(self.blink_ms[n].value())
            self.send("OUT %d TOGGLE" % n)          # primer cambio inmediato
        else:
            tm.stop()

    def build_pwm_group(self, n, pin):
        g = QGroupBox("PWM %d — %s" % (n, pin))
        gl = QGridLayout(g)
        sp_f = QSpinBox()
        sp_f.setRange(1, 100000)
        sp_f.setValue(1000)
        sp_f.setSuffix(" Hz")
        sp_f.setKeyboardTracking(False)
        sp_d = QDoubleSpinBox()
        sp_d.setRange(0, 100)
        sp_d.setDecimals(2)
        sp_d.setSingleStep(0.5)
        sp_d.setSuffix(" %")
        sp_d.setKeyboardTracking(False)
        sl = QSlider(Qt.Horizontal)
        sl.setRange(0, 1000)
        btn = QPushButton("Aplicar frecuencia y duty")
        lbl = QLabel("real: —")
        gl.addWidget(QLabel("Frecuencia:"), 0, 0)
        gl.addWidget(sp_f, 0, 1)
        gl.addWidget(btn, 0, 2)
        gl.addWidget(QLabel("Duty:"), 1, 0)
        gl.addWidget(sp_d, 1, 1)
        gl.addWidget(sl, 1, 2)
        gl.addWidget(lbl, 2, 0, 1, 3)
        gl.setColumnStretch(2, 1)

        timer = QTimer(self, singleShot=True, interval=70)      # limita el ritmo al mover el slider
        timer.timeout.connect(lambda n=n: self.send("PWM %d DUTY %s" % (n, self.fmt_duty(self.pwm_w[n]["d"].value()))))
        self.pwm_w[n] = {"f": sp_f, "d": sp_d, "s": sl, "lbl": lbl, "timer": timer}

        def duty_from_slider(v, n=n):
            w = self.pwm_w[n]
            w["d"].blockSignals(True)
            w["d"].setValue(v / 10.0)
            w["d"].blockSignals(False)
            w["timer"].start()

        def duty_from_spin(v, n=n):
            w = self.pwm_w[n]
            w["s"].blockSignals(True)
            w["s"].setValue(int(round(v * 10)))
            w["s"].blockSignals(False)
            w["timer"].start()

        sl.valueChanged.connect(duty_from_slider)
        sp_d.valueChanged.connect(duty_from_spin)
        sp_f.valueChanged.connect(lambda _v, n=n: self.apply_pwm(n))
        btn.clicked.connect(lambda _=False, n=n: self.apply_pwm(n))
        return g

    @staticmethod
    def fmt_duty(d):
        s = ("%.2f" % d).rstrip("0").rstrip(".")
        return s if s else "0"

    def apply_pwm(self, n):
        w = self.pwm_w[n]
        w["timer"].stop()
        self.send("PWM %d FREQ %d DUTY %s" % (n, w["f"].value(), self.fmt_duty(w["d"].value())))

    # ---------------------------------------------------------------- PCF8574
    def build_pcf_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)

        help_lbl = QLabel(
            "<b>Cómo funciona.</b> El PCF8574 es un “extensor”: da 8 pines más (P0–P7) y el STM32 los maneja con solo "
            "2 cables (I2C: SDA y SCL). Cada chip tiene una <b>dirección</b> (con A0, A1, A2 en bajo es 0x20; con A1 en alto, 0x22).<br>"
            "<b>1)</b> <i>I2C SCAN</i>: pregunta una por una las direcciones y lista las que responden. "
            "<b>2)</b> Elige una dirección de la lista. "
            "<b>3)</b> Marca un LED: la GUI envía un byte al chip (cada bit es un pin; el LED enciende con 0 porque va a 3V3 con su resistencia). "
            "<b>4)</b> P4–P7 son pulsadores: el chip los mantiene en 1 y al pulsar bajan a 0; pulsa <i>Leer</i> "
            "(o activa la lectura automática) y mantén un botón apretado para verlo en rojo.<br>"
            "Si eliges una dirección en la que no hay chip, el STM32 responde <i>ERR I2C_NACK</i>.")
        help_lbl.setWordWrap(True)
        help_lbl.setStyleSheet("padding:10px; background:#1d3b36; border:1px solid #2e7d6a; border-radius:8px; color:#d9f3ea;")
        lay.addWidget(help_lbl)

        g = QGroupBox("Dispositivo")
        gl = QHBoxLayout(g)
        gl.addWidget(QLabel("Dirección I2C (7 bits):"))
        self.cb_addr = QComboBox()
        self.cb_addr.setEditable(True)
        self.cb_addr.addItems(PCF_DEFAULT_ADDRS)
        gl.addWidget(self.cb_addr)
        b = QPushButton("I2C SCAN")
        b.clicked.connect(lambda: self.send("I2C SCAN"))
        gl.addWidget(b)
        self.lbl_scan = QLabel("Encontrados: —")
        gl.addWidget(self.lbl_scan)
        gl.addStretch(1)
        lay.addWidget(g)

        g = QGroupBox("Escritura (P0–P3 = LED activos en 0; P4–P7 se dejan en 1 para poder leer los pulsadores)")
        gl = QGridLayout(g)
        self.pcf_led_chk = []
        for i in range(4):
            c = QCheckBox("LED en P%d encendido" % i)
            c.toggled.connect(self.pcf_write_leds)
            self.pcf_led_chk.append(c)
            gl.addWidget(c, 0, i)
        gl.addWidget(QLabel("Byte a escribir (hex o decimal):"), 1, 0, 1, 2)
        self.ed_byte = QLineEdit("0xFF")
        self.ed_byte.setMaximumWidth(100)
        gl.addWidget(self.ed_byte, 1, 2)
        b = QPushButton("Escribir byte")
        b.clicked.connect(self.pcf_write_byte)
        gl.addWidget(b, 1, 3)
        lay.addWidget(g)

        g = QGroupBox("Lectura de estado")
        gl = QGridLayout(g)
        self.pcf_bit_lbl = []
        for i in range(8):
            role = "LED" if i < 4 else "botón"
            gl.addWidget(QLabel("P%d (%s)" % (i, role)), 0, i, Qt.AlignCenter)
            lb = QLabel("—")
            lb.setAlignment(Qt.AlignCenter)
            lb.setMinimumWidth(80)
            lb.setStyleSheet(self.cell_style("#2c3248", theme.MUTED))
            gl.addWidget(lb, 1, i)
            self.pcf_bit_lbl.append(lb)
        b = QPushButton("Leer")
        b.clicked.connect(self.pcf_read)
        gl.addWidget(b, 2, 0, 1, 2)
        self.chk_pcf_auto = QCheckBox("Lectura automática cada 200 ms")
        self.chk_pcf_auto.toggled.connect(lambda on: self.pcf_timer.start(200) if on else self.pcf_timer.stop())
        gl.addWidget(self.chk_pcf_auto, 2, 2, 1, 3)
        self.lbl_pcf_val = QLabel("Byte leído: —")
        gl.addWidget(self.lbl_pcf_val, 2, 5, 1, 3)
        lay.addWidget(g)
        lay.addStretch(1)
        return w

    def pcf_addr(self):
        try:
            return int(self.cb_addr.currentText().strip(), 0)
        except ValueError:
            self.statusBar().showMessage("Dirección I2C no válida")
            return None

    def pcf_write_leds(self, _checked=None):
        a = self.pcf_addr()
        if a is None:
            return
        on = sum(1 << i for i, c in enumerate(self.pcf_led_chk) if c.isChecked())
        value = 0xF0 | (~on & 0x0F)                # LED activo en 0
        self.send("PCF WR 0x%02X 0x%02X" % (a, value))

    def pcf_write_byte(self):
        a = self.pcf_addr()
        if a is None:
            return
        try:
            v = int(self.ed_byte.text().strip(), 0)
        except ValueError:
            self.statusBar().showMessage("Byte no válido")
            return
        self.send("PCF WR 0x%02X %d" % (a, v))

    def pcf_read(self):
        a = self.pcf_addr()
        if a is not None and self.link.is_open:
            self.send("PCF RD 0x%02X" % a)

    def show_pcf_value(self, v):
        self.lbl_pcf_val.setText("Byte leído: 0x%02X  (%s)" % (v, format(v, "08b")))
        for i, lb in enumerate(self.pcf_bit_lbl):
            bit = (v >> i) & 1
            if i < 4:
                lb.setText("1 · apagado" if bit else "0 · ENCENDIDO")
                lb.setStyleSheet(self.cell_style(*(("#2c3248", theme.MUTED) if bit else ("#f9a825", "#1b1b1b"))))
            else:
                lb.setText("1 · suelto" if bit else "0 · PULSADO")
                lb.setStyleSheet(self.cell_style(*(("#2c3248", theme.MUTED) if bit else ("#e53935", "#ffffff"))))

    # -------------------------------------------------------------- ADC y FFT
    def build_adc_tab(self):
        w = QWidget()
        lay = QHBoxLayout(w)

        left = QWidget()
        ll = QVBoxLayout(left)

        g = QGroupBox("Canal y lectura puntual")
        gl = QGridLayout(g)
        gl.addWidget(QLabel("Canal:"), 0, 0)
        self.cb_ch = QComboBox()
        self.cb_ch.addItems(["1", "2"])
        self.cb_ch.setToolTip("1 = PA1 (ADC1_IN1), 2 = PA2 (ADC1_IN2)")
        gl.addWidget(self.cb_ch, 0, 1)
        b = QPushButton("Leer (ADC RD)")
        b.clicked.connect(lambda: self.send("ADC RD %s" % self.cb_ch.currentText()))
        gl.addWidget(b, 0, 2)
        self.lbl_rd = QLabel("raw: —   V: —")
        gl.addWidget(self.lbl_rd, 1, 0, 1, 3)
        gl.addWidget(QLabel("Vref (V):"), 2, 0)
        self.sp_vref = QDoubleSpinBox()
        self.sp_vref.setRange(2.5, 3.6)
        self.sp_vref.setDecimals(3)
        self.sp_vref.setSingleStep(0.01)
        self.sp_vref.setValue(3.300)
        self.sp_vref.valueChanged.connect(lambda _v: self.set_y_range())
        self.sp_vref.setToolTip("V = raw · Vref / 4095. Ajústalo si mides el 3V3 real con un multímetro.")
        gl.addWidget(self.sp_vref, 2, 1)
        ll.addWidget(g)

        g = QGroupBox("Gráfica en tiempo real (stream)")
        gl = QGridLayout(g)
        gl.addWidget(QLabel("Periodo de muestreo:"), 0, 0)
        self.sp_ms = QSpinBox()
        self.sp_ms.setRange(1, 60000)
        self.sp_ms.setValue(10)
        self.sp_ms.setSuffix(" ms")
        self.sp_ms.valueChanged.connect(self.update_fs_label)
        gl.addWidget(self.sp_ms, 0, 1)
        self.lbl_fs_stream = QLabel()
        gl.addWidget(self.lbl_fs_stream, 1, 0, 1, 2)
        gl.addWidget(QLabel("Ventana visible:"), 2, 0)
        self.sp_win = QSpinBox()
        self.sp_win.setRange(1, 120)
        self.sp_win.setValue(10)
        self.sp_win.setSuffix(" s")
        gl.addWidget(self.sp_win, 2, 1)
        self.btn_stream = QPushButton("Iniciar stream")
        self.btn_stream.setProperty("primary", True)
        self.btn_stream.clicked.connect(self.toggle_stream)
        gl.addWidget(self.btn_stream, 3, 0, 1, 2)
        self.chk_autoy = QCheckBox("Escala vertical automática")
        self.chk_autoy.setToolTip("Desmarcada: el eje de tensión queda fijo de 0 a Vref (3.3 V).")
        self.chk_autoy.toggled.connect(self.set_y_range)
        gl.addWidget(self.chk_autoy, 4, 0, 1, 2)
        ll.addWidget(g)
        self.update_fs_label()

        g = QGroupBox("Captura de bloque y FFT (fs fija)")
        gl = QGridLayout(g)
        gl.addWidget(QLabel("N muestras:"), 0, 0)
        self.cb_n = QComboBox()
        self.cb_n.addItems([str(2 ** k) for k in range(4, 13)])
        self.cb_n.setCurrentText("1024")
        gl.addWidget(self.cb_n, 0, 1)
        gl.addWidget(QLabel("fs:"), 1, 0)
        self.sp_fs = QSpinBox()
        self.sp_fs.setRange(1, 100000)
        self.sp_fs.setValue(25600)
        self.sp_fs.setSuffix(" Hz")
        gl.addWidget(self.sp_fs, 1, 1)
        gl.addWidget(QLabel("Ventana:"), 2, 0)
        self.cb_window = QComboBox()
        self.cb_window.addItems(dsp.WINDOWS)
        self.cb_window.currentTextChanged.connect(self.recompute_spectrum)
        gl.addWidget(self.cb_window, 2, 1)
        self.btn_capture = QPushButton("Capturar (ADC BLOCK)")
        self.btn_capture.setProperty("primary", True)
        self.btn_capture.clicked.connect(self.capture_block)
        gl.addWidget(self.btn_capture, 3, 0, 1, 2)
        self.chk_repeat = QCheckBox("Repetir continuamente")
        gl.addWidget(self.chk_repeat, 4, 0, 1, 2)
        ll.addWidget(g)

        g = QGroupBox("Estadísticas y archivo")
        gl = QGridLayout(g)
        self.lbl_stats = QLabel("mín: —   máx: —   media: —")
        self.lbl_stats.setWordWrap(True)
        gl.addWidget(self.lbl_stats, 0, 0)
        b = QPushButton("Guardar CSV…")
        b.clicked.connect(self.save_csv)
        gl.addWidget(b, 1, 0)
        ll.addWidget(g)
        ll.addStretch(1)
        sa = self.scrolled(left)                      # solo el panel de controles hace scroll
        sa.setFixedWidth(400)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lay.addWidget(sa)

        right = QVBoxLayout()
        self.plot_t = pg.PlotWidget(title="Señal en el tiempo")
        self.plot_t.setMinimumHeight(180)
        self.plot_t.showGrid(x=True, y=True, alpha=0.2)
        self.plot_t.setLabel("left", "Tensión", "V")
        self.plot_t.setLabel("bottom", "Tiempo", "s")
        self.plot_t.setMouseEnabled(x=True, y=False)
        self.set_y_range()
        self.plot_t.getAxis("bottom").enableAutoSIPrefix(False)
        self.curve_t = self.plot_t.plot(pen=pg.mkPen(theme.CURVE_T, width=2))
        self.plot_f = pg.PlotWidget(title="Espectro de amplitud (FFT)")
        self.plot_f.setMinimumHeight(180)
        self.plot_f.showGrid(x=True, y=True, alpha=0.2)
        self.plot_f.setLabel("left", "Amplitud pico", "V")
        self.plot_f.setLabel("bottom", "Frecuencia", "Hz")
        self.plot_f.getAxis("bottom").enableAutoSIPrefix(False)
        self.plot_f.disableAutoRange()
        self.plot_f.setMouseEnabled(x=True, y=False)
        self.curve_f = self.plot_f.plot(pen=pg.mkPen(theme.CURVE_F, width=2))
        self.peak_line = pg.InfiniteLine(angle=90, pen=pg.mkPen(theme.PEAK, style=Qt.DashLine))
        self.peak_text = pg.TextItem(color=theme.PEAK, anchor=(0, 0.5))
        self.plot_f.addItem(self.peak_line)
        self.plot_f.addItem(self.peak_text)
        self.peak_line.setVisible(False)
        self.peak_text.setVisible(False)
        self.lbl_info = QLabel("Captura un bloque para ver el espectro.")
        self.lbl_info.setStyleSheet("padding:8px; background:%s; border:1px solid %s; border-radius:8px; color:%s;" % (theme.PANEL, theme.BORDER, theme.TEXT))
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setMinimumHeight(58)
        right.addWidget(self.plot_t, 3)
        right.addWidget(self.plot_f, 3)
        right.addWidget(self.lbl_info)
        lay.addLayout(right, 1)
        return w

    def set_y_range(self, *_):
        """Eje de tension de la grafica temporal: fijo 0..Vref, o automatico."""
        if self.chk_autoy.isChecked():
            self.plot_t.enableAutoRange(axis="y", enable=True)
        else:
            self.plot_t.setYRange(0, self.vref(), padding=0.03)     # desactiva el autoajuste en Y

    def update_fs_label(self):
        ms = self.sp_ms.value()
        self.lbl_fs_stream.setText("fs ≈ %.4g Hz (marcada por software, resolución 1 ms)" % (1000.0 / ms))

    def vref(self):
        return self.sp_vref.value()

    # ---- stream
    def toggle_stream(self):
        if self.streaming:
            self.send("ADC STOP")
        else:
            self.send("ADC STREAM %s %d" % (self.cb_ch.currentText(), self.sp_ms.value()))

    def on_stream(self, m):
        if not self.streaming:
            return
        if self.st_t0 is None:
            self.st_t0 = m["t_ms"]
        self.st_t.append(((m["t_ms"] - self.st_t0) & 0xFFFFFFFF) / 1000.0)
        self.st_raw.append(m["raw"])
        self.st_dirty = True

    def refresh_stream_plot(self):
        if not (self.streaming and self.st_dirty and self.st_t):
            return
        self.st_dirty = False
        t_end = self.st_t[-1]
        win = self.sp_win.value()
        i0 = bisect.bisect_left(self.st_t, t_end - win)
        t = np.asarray(self.st_t[i0:])
        v = dsp.counts_to_volts(self.st_raw[i0:], self.vref())
        self.curve_t.setData(t, v)
        self.plot_t.setXRange(t_end - win, t_end, padding=0)
        self.show_stats(v)

    def show_stats(self, v):
        if len(v):
            mn, mx, mean = dsp.stats(v)
            self.lbl_stats.setText("mín: %.3f V   máx: %.3f V   media: %.3f V   (n=%d)" % (mn, mx, mean, len(v)))

    # ---- bloque + FFT
    def capture_block(self):
        ch = self.cb_ch.currentText()
        n = int(self.cb_n.currentText())
        fs = self.sp_fs.value()
        if self.streaming:
            self.send("ADC STOP")
        if self.send("ADC BLOCK %s %d %d" % (ch, n, fs)):
            self.block_req = (int(ch), n, fs)
            self.capturing = True
            self.btn_capture.setEnabled(False)
            self.blk_timer.start(int(n / fs * 1000) + 3000)
            self.statusBar().showMessage("Capturando %d muestras a %d Hz…" % (n, fs))

    def on_block_timeout(self):
        self.log("ERR", "Tiempo agotado esperando los datos del bloque; se envía ADC STOP")
        self.send("ADC STOP")
        self.end_capture()

    def end_capture(self):
        self.capturing = False
        self.blk_timer.stop()
        self.btn_capture.setEnabled(True)

    def on_data(self, m):
        self.end_capture()
        n, fs, raw = m["n"], m["fs"], m["raw"]
        self.block = {"raw": raw, "fs": fs, "n": n, "ch": self.block_req[0] if self.block_req else None}
        self.last_kind = "block"
        v = dsp.counts_to_volts(raw, self.vref())
        t_ms = np.arange(n) / fs * 1000.0
        self.curve_t.setData(t_ms, v)
        self.plot_t.setLabel("bottom", "Tiempo", "ms")
        self.plot_t.setXRange(0, t_ms[-1], padding=0.01)
        self.set_y_range()
        self.show_stats(v)
        self.recompute_spectrum()
        self.statusBar().showMessage("Bloque recibido: %d muestras a %.3f Hz" % (n, fs))
        if self.chk_repeat.isChecked() and self.link.is_open:
            QTimer.singleShot(30, self.capture_block)

    def recompute_spectrum(self, *_):
        if not self.block:
            return
        b = self.block
        v = dsp.counts_to_volts(b["raw"], self.vref())
        win = self.cb_window.currentText()
        sp = dsp.spectrum(v, b["fs"], win)
        self.curve_f.setData(sp["freqs"], sp["amp"])
        self.plot_f.setXRange(0, sp["nyq"], padding=0.01)
        self.plot_f.setYRange(0, max(sp["a_dom"] * 1.15, 0.05))
        self.peak_line.setPos(sp["f_dom"])
        self.peak_text.setText("  f = %.1f Hz\n  A = %.3f V" % (sp["f_dom"], sp["a_dom"]))
        self.peak_text.setPos(sp["f_dom"], sp["a_dom"] * 0.9)
        self.peak_line.setVisible(True)
        self.peak_text.setVisible(True)
        self.lbl_info.setText(
            "fs = %.3f Hz (real) · N = %d · Δf = fs/N = %.4g Hz · fs/2 = %.6g Hz · ventana %s · DC = %.3f V (eliminada)\n"
            "Frecuencia dominante = %.2f Hz · amplitud = %.3f V pico   "
            "(con interpolación parabólica: %.2f Hz, %.3f V)"
            % (sp["fs"], sp["n"], sp["df"], sp["nyq"], sp["window"], sp["dc"],
               sp["f_dom"], sp["a_dom"], sp["f_interp"], sp["a_interp"]))
        self.spectrum = sp

    # ---- CSV
    def save_csv(self):
        if self.last_kind is None or (self.last_kind == "stream" and not self.st_t):
            self.statusBar().showMessage("No hay datos para guardar")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Guardar CSV", "adquisicion.csv", "CSV (*.csv)")
        if not path:
            return
        self.write_csv(path)
        self.statusBar().showMessage("Guardado: %s" % path)

    def write_csv(self, path):
        vref = self.vref()
        if self.last_kind == "block":
            b = self.block
            raw = b["raw"]
            t = np.arange(b["n"]) / b["fs"]
            head = [("fuente", "bloque ADC (ADC BLOCK)"), ("canal", b["ch"]), ("fs_real_Hz", "%.3f" % b["fs"]),
                    ("N", b["n"])]
        else:
            raw = np.asarray(self.st_raw)
            t = np.asarray(self.st_t)
            head = [("fuente", "stream ADC (ADC STREAM)"), ("canal", self.cb_ch.currentText()),
                    ("periodo_ms", self.sp_ms.value()), ("N", len(raw))]
        volts = dsp.counts_to_volts(raw, vref)
        mn, mx, mean = dsp.stats(volts)
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            for k, val in head + [("Vref_V", "%.3f" % vref), ("min_V", "%.4f" % mn),
                                  ("max_V", "%.4f" % mx), ("media_V", "%.4f" % mean)]:
                w.writerow(["# %s: %s" % (k, val)])
            w.writerow(["n", "t_s", "raw", "volts"])
            for i in range(len(raw)):
                w.writerow([i, "%.6f" % t[i], int(raw[i]), "%.5f" % volts[i]])

    # ------------------------------------------------------------- Registro
    def build_log(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(QLabel("Registro de comandos y respuestas"))
        self.chk_log_stream = QCheckBox("incluir líneas STREAM")
        row.addWidget(self.chk_log_stream)
        row.addStretch(1)
        b = QPushButton("Limpiar")
        b.clicked.connect(lambda: self.log_view.clear())
        row.addWidget(b)
        b = QPushButton("Guardar registro…")
        b.clicked.connect(self.save_log)
        row.addWidget(b)
        lay.addLayout(row)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(4000)
        self.log_view.setStyleSheet("font-family: Consolas, monospace; font-size: 12px; background:%s; border:1px solid %s; border-radius:6px;" % (theme.PLOT_BG, theme.BORDER))
        lay.addWidget(self.log_view)
        return w

    def save_log(self):
        path, _ = QFileDialog.getSaveFileName(self, "Guardar registro", "registro.txt", "Texto (*.txt)")
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.log_view.toPlainText())

    # ----------------------------------------------------------- Respuestas
    def on_lines(self, lines):
        for line in lines:
            m = protocol.parse(line)
            if m.kind == "stream":
                if self.chk_log_stream.isChecked():
                    self.log("RX", m.raw)
                self.on_stream(m.data)
                continue
            if m.kind in ("data", "data_bad"):
                self.log("RX", "DATA: %d muestras a %s Hz recibidas" % (len(m.data["raw"]), m.data["fs"]))
            elif m.kind == "err":
                self.log("ERR", m.raw)
            else:
                self.log("RX", m.raw)
            self.dispatch(m)

    def dispatch(self, m):
        d = m.data
        if m.kind == "pong" and self.ping_t0 is not None:
            self.lbl_ping.setText("PONG en %.1f ms" % ((time.perf_counter() - self.ping_t0) * 1000))
            self.ping_t0 = None
        elif m.kind == "out":
            self.out_lbl[d["ch"]].setText(led(d["on"]) + (" ON" if d["on"] else " OFF"))
        elif m.kind == "scan":
            self.lbl_scan.setText("Encontrados: " + (", ".join("0x%02X" % a for a in d["addrs"]) or "ninguno"))
            for a in d["addrs"]:
                s = "0x%02X" % a
                if self.cb_addr.findText(s) < 0:
                    self.cb_addr.addItem(s)
        elif m.kind == "pcf_rd":
            self.show_pcf_value(d["value"])
        elif m.kind == "pwm":
            w = self.pwm_w[d["ch"]]
            w["lbl"].setText("real: %d Hz, duty %s %%" % (d["freq"], self.fmt_duty(d["duty"])))
            if self.sync_pwm.get(d["ch"]):
                self.sync_pwm[d["ch"]] = False
                for key, val in (("f", d["freq"]), ("d", d["duty"])):
                    w[key].blockSignals(True)
                    w[key].setValue(val)
                    w[key].blockSignals(False)
                w["s"].blockSignals(True)
                w["s"].setValue(int(round(d["duty"] * 10)))
                w["s"].blockSignals(False)
        elif m.kind == "adc_rd":
            v = dsp.counts_to_volts(d["raw"], self.vref())
            self.lbl_rd.setText("canal %d: raw %d   V = %.3f (firmware: %.3f)" % (d["ch"], d["raw"], v, d["volts"]))
        elif m.kind == "adc_stream":
            self.streaming = True
            self.st_t, self.st_raw, self.st_t0, self.st_dirty = [], [], None, False
            self.last_kind = "stream"
            self.plot_t.setLabel("bottom", "Tiempo", "s")
            self.btn_stream.setText("Detener stream")
        elif m.kind == "adc_stop":
            self.streaming = False
            self.btn_stream.setText("Iniciar stream")
            if self.capturing:
                self.end_capture()
        elif m.kind == "data":
            self.on_data(d)
        elif m.kind == "data_bad":
            self.end_capture()
            self.log("ERR", "Bloque incompleto: llegaron %d de %d muestras" % (len(d["raw"]), d["n"]))
        elif m.kind == "err":
            self.statusBar().showMessage("Error del dispositivo: " + d["reason"])
            if d["reason"] in ("BAD_N", "BAD_FS", "BUSY", "ADC_FAIL", "BAD_CHANNEL") and self.capturing:
                self.end_capture()

    def closeEvent(self, ev):
        if self.link.is_open:
            if self.streaming:
                self.link.send("ADC STOP")
            self.link.close()
        super().closeEvent(ev)


def main():
    app = QApplication(sys.argv)
    theme.apply(app)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
