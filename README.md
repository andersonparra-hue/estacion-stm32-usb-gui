# Estación de adquisición y control con STM32 Black Pill, USB y GUI

Trabajo final de **Sistemas Embebidos** — Ingeniería Electrónica, Universidad Tecnológica de Pereira.
Autor: Anderson Parra Guerrero (anderson.parra@utp.edu.co).

Firmware para el **STM32F411CEU6** (Black Pill) que recibe comandos ASCII por **USB CDC**, y una
**interfaz gráfica en Python** que controla todas las funciones: dos PCF8574 por I²C, ADC con gráfica
en tiempo real y FFT, dos salidas digitales y dos canales PWM.

## Estructura del repositorio

```
Core/Src, Core/Inc     Firmware (CubeIDE). Módulos propios:
    usb_cmd.c/.h         Recepción/transmisión de comandos por USB CDC, sin bloqueos
    pcf8574.c/.h         Expansor I²C PCF8574 y escaneo I²C
    adc_acq.c/.h         ADC: lectura, stream y bloque con TIM2 + DMA
    pwm.c/.h             PWM de 2 canales (TIM1 y TIM3)
    gpio_out.c/.h        Dos salidas digitales (PC13 y PB0)
    main.c               Inicialización de CubeMX y bucle principal
Trabajo_final.ioc      Configuración de CubeMX
Drivers/, Middlewares/, USB_DEVICE/   Código generado por CubeMX
gui/                   Interfaz gráfica (PySide6 + pyqtgraph) y simulador del firmware
tests/                 Scripts de prueba automática por puerto serie
docs/informe/          Informe técnico (LaTeX, plantilla IEEEtran) y figuras
```

## Hardware

| Función | Pin |
|---|---|
| USB D− / D+ | PA11 / PA12 |
| I²C1 SCL / SDA | PB6 / PB7 (100 kHz, pull-ups de 1 kΩ en el módulo PCF8574) |
| ADC canal 1 / 2 | PA1 / PA2 |
| PWM 1 / PWM 2 | PA8 (TIM1_CH1) / PA6 (TIM3_CH1) |
| OUT1 | PC13 (LED de la placa, activo en bajo) |
| OUT2 | PB0 (activo en alto) |

Todo el circuito trabaja a 3.3 V. Los LED llevan resistencias de 330 Ω. El PCF8574 (módulo Waveshare)
se usa en las direcciones 0x20 (A2 A1 A0 = 000) y 0x22 (A1 en alto): P0–P3 son LED activos en bajo y
P4–P7 son pulsadores a GND. El esquema de conexiones está en el informe (`docs/informe`).

## Compilar y cargar el firmware

1. Abrir la carpeta como proyecto en **STM32CubeIDE** (File → Open Projects from File System).
2. Compilar (martillo) y cargar con ST-LINK, o poner la Black Pill en modo DFU y cargar el `.elf`.
3. Tras cargar, la placa aparece como puerto COM nuevo (VID 0x0483).

Reloj: HSE 25 MHz → PLL → SYSCLK 96 MHz y 48 MHz para USB. Si se regenera el código con CubeMX, el
código propio está en las zonas `USER CODE` de `main.c`; los demás módulos no se tocan.

## Interfaz gráfica

```
cd gui
py -3.12 -m pip install -r requirements.txt
py -3.12 app.py
```

Elegir el puerto (los STM32 llevan la marca `[STM32]`), pulsar **Conectar**. Más detalles en
[`gui/README.md`](gui/README.md). Sin hardware se puede probar con el simulador:
`py -3.12 gui/fake_device.py` y, en la GUI, el puerto `socket://127.0.0.1:5555`.

## Protocolo (resumen)

Comandos ASCII terminados en `\n`, sin distinguir mayúsculas. Toda respuesta es `OK ...` o `ERR <motivo>`.

| Comando | Respuesta |
|---|---|
| `PING` | `OK PONG` |
| `OUT <1\|2> <ON\|OFF\|TOGGLE\|STATE>` | `OK OUT n ON\|OFF` |
| `I2C SCAN` | `OK I2C SCAN <n> 0x20 0x22 ...` |
| `PCF WR <dir> <valor>` | `OK PCF WR 0x20 0xF0` |
| `PCF RD <dir>` | `OK PCF RD 0x20 0xF7` |
| `PWM <1\|2> FREQ <hz> DUTY <pct>` | `OK PWM n FREQ <hz_real> DUTY <pct>` |
| `ADC RD <1\|2>` | `OK ADC RD ch raw voltios` |
| `ADC STREAM <ch> <ms>` / `ADC STOP` | `OK ADC STREAM ch ms`, luego `STREAM ch t_ms raw` |
| `ADC BLOCK <ch> <N> <fs>` | `OK ADC BLOCK ch N fs_real`, luego `DATA N fs_real v1 ... vN` |

## Pruebas

Con la placa conectada (cambiar `COM14` por tu puerto):

```
py -3.12 -m pip install pyserial numpy
py -3.12 tests/test_step1.py COM14          # PING, errores, línea larga
py -3.12 tests/test_step2.py COM14 0x20     # salidas, I2C SCAN, PCF8574 (repetir con 0x22)
py -3.12 tests/test_step3.py COM14          # PWM
py -3.12 tests/test_step4.py COM14          # ADC, stream, bloque y FFT (PA8 -> PA2)
py -3.12 tests/term.py COM14                # terminal manual de comandos
```

Sin hardware: `py -3.12 gui/test_dsp.py` y `py -3.12 gui/test_gui_sim.py`.

## Resultados principales

* PCF8574 verificado en 0x20 y 0x22 (escritura, lectura de pulsadores, errores `I2C_NACK`).
* FFT validada con un PWM de 1 kHz al 50 % (PA8 → PA2): pico en 1000.00 Hz, 2.065 V (teórico 2.08 V).
* Stream a 10 ms: 150 muestras en 1.5 s, sin pérdidas.

## Limitaciones

* Solo hay un PCF8574 físico; las dos direcciones se probaron cambiando el jumper de A1.
* El stream tiene resolución de 1 ms (temporizador por software); la FFT usa solo bloques con
  temporizador por hardware.
* La FFT se calcula en la PC.

## Referencias

STM32F411xC/E Reference manual (RM0383) y datasheet (DS10314); datasheet del PCF8574 (NXP);
UM10204 (I²C); F. J. Harris, *On the use of windows for harmonic analysis with the DFT*, Proc. IEEE, 1978.
