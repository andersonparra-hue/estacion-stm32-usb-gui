/**
  ******************************************************************************
  * @file    pcf8574.h
  * @brief   Expansor I/O PCF8574 por I2C1 (PB6 = SCL, PB7 = SDA) y escaneo I2C.
  *
  * Comandos:
  *   I2C SCAN                  -> OK I2C SCAN <n> [0xAA 0xBB ...]
  *   PCF WR <dir> <valor>      -> OK PCF WR <dir> <valor>   (escribe 8 bits)
  *   PCF RD <dir>              -> OK PCF RD <dir> <valor>   (lee 8 bits)
  *
  *   <dir>   direccion de 7 bits: 0x20..0x27 (PCF8574) o 0x38..0x3F (PCF8574A).
  *           Se usan 0x20 (A2A1A0 = 000) y 0x22 (A2A1A0 = 010).
  *   <valor> 0..255. Se acepta "0x.." en hexadecimal o decimal.
  *
  * Errores:  ERR BAD_ARGS | BAD_ADDR | BAD_VALUE | BAD_SUBCMD
  *           ERR I2C_NACK     el dispositivo no contesta (ausente o mal cableado)
  *           ERR I2C_TIMEOUT  el bus no responde (sin pull-ups, linea atascada)
  *           ERR I2C_BUSY     el bus quedo ocupado (se reinicia solo)
  *           ERR I2C_ERR      otro error del periferico
  *
  * Notas del PCF8574 (puerto cuasi-bidireccional):
  *   - Un pin usado como ENTRADA debe tener un 1 escrito; si no, lee 0.
  *   - Un pin en 0 hunde corriente (hasta 25 mA): los LED van de VCC a traves
  *     de una resistencia al pin y se ENCIENDEN con 0.
  *   - Disposicion usada en este proyecto, por cada expansor:
  *     P0..P3 = LED (activos en bajo), P4..P7 = pulsadores (presionado = 0).
  *     Para poder leer los pulsadores, escribir siempre 1 en P4..P7
  *     (ej. 0xFF = LED apagados, 0xF0 = los cuatro encendidos, 0xF5 = P1 y P3 encendidos).
  ******************************************************************************
  */
#ifndef PCF8574_H
#define PCF8574_H

#include <stdint.h>
#include <stdbool.h>

typedef enum {
    PCF_OK = 0,
    PCF_ERR_NACK,
    PCF_ERR_TIMEOUT,
    PCF_ERR_BUSY,
    PCF_ERR_OTHER
} pcf_status_t;

/** Escribe 8 bits en el expansor (direccion de 7 bits). */
pcf_status_t pcf8574_write(uint8_t addr7, uint8_t value);

/** Lee 8 bits del expansor (direccion de 7 bits). */
pcf_status_t pcf8574_read(uint8_t addr7, uint8_t *value);

/** Manejadores de comandos (los llama usb_cmd). */
void pcf8574_cmd_pcf(int argc, char *argv[]);   /* "PCF" */
void pcf8574_cmd_i2c(int argc, char *argv[]);   /* "I2C" */

#endif /* PCF8574_H */
