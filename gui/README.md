# Estación de adquisición y control — GUI (Python)

Interfaz de escritorio para el firmware del STM32F411 (Black Pill) que habla un
protocolo ASCII por USB CDC. Hecha con **PySide6** (Qt) y **pyqtgraph**.

## Instalación (Windows, Python 3.12)

```
py -3.12 -m pip install -r requirements.txt
py -3.12 app.py
```

1. Conecta la Black Pill por el USB-C (puerto COM nuevo, VID 0x0483).
2. En la ventana, pulsa **Actualizar**, elige el puerto (los STM32 llevan la marca `[STM32]`)
   y pulsa **Conectar**. Al conectar se envía `PING` y se leen los estados de OUT y PWM.

## Pestañas

| Pestaña | Qué hace |
|---|---|
| **Salidas y PWM** | OUT1/OUT2: ON, OFF, TOGGLE y estado. PWM 1 y 2: frecuencia (1–100000 Hz) y duty (0–100 %); el slider cambia el duty en vivo; "real" muestra la frecuencia que el temporizador consiguió. |
| **PCF8574 (I2C)** | `I2C SCAN`; elegir dirección (0x20, 0x22…); LED de P0–P3 (activos en 0; P4–P7 se mantienen en 1); escribir un byte cualquiera; leer el estado de los 8 pines (pulsadores P4–P7) una vez o cada 200 ms. |
| **ADC y FFT** | Lectura puntual (`ADC RD`) con `raw` y voltios; **stream** con gráfica en tiempo real (periodo configurable); **captura de bloque** con fs fija y N potencia de 2 → señal en el tiempo y espectro en Hz con ventana Hann/Hamming/rectangular, Δf, fs/2, frecuencia dominante y amplitud; estadísticas mín/máx/media; **Guardar CSV**. |

Debajo hay un **registro** de comandos (→, azul), respuestas (←) y errores (⚠, rojo), que se puede limpiar y guardar.

## Protocolo (resumen)

Comandos terminados en `\n`, sin distinguir mayúsculas. Cada respuesta es una línea `OK …` o `ERR <motivo>`.

```
PING                              -> OK PONG
OUT <1|2> <ON|OFF|TOGGLE|STATE>   -> OK OUT n ON|OFF
I2C SCAN                          -> OK I2C SCAN <n> 0x20 0x22 ...
PCF WR <dir> <valor>              -> OK PCF WR 0x20 0xF0
PCF RD <dir>                      -> OK PCF RD 0x20 0xF7
PWM <1|2> FREQ <hz> DUTY <pct>    -> OK PWM n FREQ <hz_real> DUTY <pct>      (también solo FREQ o solo DUTY; PWM n STATE)
ADC RD <1|2>                      -> OK ADC RD ch raw voltios
ADC STREAM <ch> <ms>              -> OK ADC STREAM ch ms ; luego líneas  STREAM ch t_ms raw
ADC STOP                          -> OK ADC STOP
ADC BLOCK <ch> <N> <fs>           -> OK ADC BLOCK ch N fs_real ; al terminar  DATA N fs_real v1 ... vN
```

Errores: `UNKNOWN_CMD, BAD_ARGS, BAD_SUBCMD, BAD_CHANNEL, BAD_ACTION, BAD_ADDR, BAD_VALUE,
I2C_NACK, I2C_BUSY, BAD_FREQ, BAD_DUTY, BAD_PARAM, BAD_PERIOD, BAD_N, BAD_FS, BUSY, ADC_FAIL,
LINE_TOO_LONG, TOO_MANY_ARGS, RX_OVERFLOW`. La GUI los muestra en rojo y en la barra de estado.

Canales ADC: 1 = PA1, 2 = PA2. PWM: 1 = PA8 (TIM1_CH1), 2 = PA6 (TIM3_CH1).

## Detalles que conviene conocer

* **FFT**: se usa solo en la captura de bloque, porque ahí el muestreo lo marca un temporizador de
  hardware (fs exacta y conocida). El stream tiene marcas de tiempo de 1 ms de resolución y no sirve
  para una FFT rigurosa. La FFT quita la media (DC), aplica la ventana (periódica), usa `rfft` y escala
  a **amplitud pico en voltios** (`A = 2·|X| / Σw`). Δf = fs/N; el eje llega hasta fs/2.
* **fs real**: el firmware divide un reloj de 96 MHz; si 96e6 no es múltiplo de fs, informa la fs
  real (3 decimales) y la GUI usa esa para el eje de frecuencias.
* **Voltios**: `V = raw · Vref / 4095` con Vref = 3.300 V por defecto; se puede ajustar en la GUI si
  se mide el 3V3 real de la placa.
* Mientras el firmware envía un bloque (unos ms) los comandos que lleguen esperan; no se mezclan con los datos.
* Con un tono entre dos bins, la amplitud leída en el pico baja unos % (efecto "scalloping");
  junto al valor del pico se muestra la estimación interpolada.

## CSV

`Guardar CSV…` guarda lo último mostrado (bloque o stream) con cabecera de comentarios
(`# fuente`, `# canal`, `# fs_real_Hz`/`# periodo_ms`, `# N`, `# Vref_V`, `# min_V`, `# max_V`, `# media_V`)
y columnas `n, t_s, raw, volts`. Se lee con `pandas.read_csv(f, comment="#")`.

## Probar sin hardware

```
py -3.12 fake_device.py            # simulador del firmware (TCP, puerto 5555)
```
En la GUI escribe `socket://127.0.0.1:5555` en el selector de puerto y pulsa Conectar. El canal 2
del simulador reproduce el puente PA8 → PA2 (onda cuadrada del PWM 1), así que la FFT muestra el
tono del PWM.

## Pruebas automáticas

```
py -3.12 test_dsp.py        # FFT con señales sintéticas, conversión, analizador de protocolo
py -3.12 test_gui_sim.py    # GUI completa contra el simulador (sin abrir ventanas)
```

## Archivos

| Archivo | Contenido |
|---|---|
| `app.py` | Ventana principal (pestañas, gráficas, registro) |
| `serial_link.py` | Conexión serie con hilo lector (COM o URL de pyserial) |
| `protocol.py` | Análisis de las líneas que envía el STM32 |
| `dsp.py` | Voltios, estadísticas, ventanas y espectro |
| `theme.py` | Tema oscuro (paleta y hoja de estilo) |
| `fake_device.py` | Simulador del firmware |
| `test_dsp.py`, `test_gui_sim.py` | Pruebas |
