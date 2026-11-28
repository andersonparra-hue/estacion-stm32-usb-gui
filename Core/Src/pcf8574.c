/**
  ******************************************************************************
  * @file    pcf8574.c
  * @brief   Expansor I/O PCF8574 por I2C1 y escaneo I2C.
  *          Ver pcf8574.h para el protocolo y las notas del dispositivo.
  *
  * Bloqueo: cada transaccion I2C dura ~0,2 ms a 100 kHz. Solo si el bus falla
  * se espera hasta I2C_TIMEOUT_MS (20 ms) y se reinicia el periferico.
  ******************************************************************************
  */
#include "pcf8574.h"
#include "usb_cmd.h"
#include "main.h"

#include <stdlib.h>
#include <string.h>

extern I2C_HandleTypeDef hi2c1;        /* generado por CubeMX en main.c */

#define I2C_TIMEOUT_MS   20u
#define SCAN_FIRST_ADDR  0x08u         /* direcciones reservadas I2C: 0x00-0x07 y 0x78-0x7F */
#define SCAN_LAST_ADDR   0x77u

/* ------------------------------------------------------------------ Bajo nivel */

static pcf_status_t classify(HAL_StatusTypeDef st)
{
    if (st == HAL_OK) return PCF_OK;

    uint32_t err = HAL_I2C_GetError(&hi2c1);
    pcf_status_t res;

    if (st == HAL_BUSY) {
        res = PCF_ERR_BUSY;
    } else if (err & HAL_I2C_ERROR_AF) {
        return PCF_ERR_NACK;           /* NACK normal: el bus esta sano */
    } else if (st == HAL_TIMEOUT) {
        res = PCF_ERR_TIMEOUT;
    } else {
        res = PCF_ERR_OTHER;
    }

    /* El bus pudo quedar atascado: reiniciar el periferico */
    HAL_I2C_DeInit(&hi2c1);
    HAL_I2C_Init(&hi2c1);
    return res;
}

pcf_status_t pcf8574_write(uint8_t addr7, uint8_t value)
{
    HAL_StatusTypeDef st = HAL_I2C_Master_Transmit(
        &hi2c1, (uint16_t)(addr7 << 1), &value, 1, I2C_TIMEOUT_MS);
    return classify(st);
}

pcf_status_t pcf8574_read(uint8_t addr7, uint8_t *value)
{
    HAL_StatusTypeDef st = HAL_I2C_Master_Receive(
        &hi2c1, (uint16_t)(addr7 << 1), value, 1, I2C_TIMEOUT_MS);
    return classify(st);
}

/* ------------------------------------------------------------------ Utilidades */

static const char *status_text(pcf_status_t s)
{
    switch (s) {
        case PCF_ERR_NACK:    return "I2C_NACK";
        case PCF_ERR_TIMEOUT: return "I2C_TIMEOUT";
        case PCF_ERR_BUSY:    return "I2C_BUSY";
        default:              return "I2C_ERR";
    }
}

/* Numero entero sin signo: "0x.." hexadecimal o decimal. false si es invalido. */
static bool parse_u(const char *s, uint32_t max, uint32_t *out)
{
    if (s == NULL || *s == '\0') return false;
    char *end;
    unsigned long v = strtoul(s, &end, 0);
    if (*end != '\0' || v > max) return false;
    *out = (uint32_t)v;
    return true;
}

static bool valid_pcf_addr(uint32_t a)
{
    return (a >= 0x20u && a <= 0x27u) ||   /* PCF8574  */
           (a >= 0x38u && a <= 0x3Fu);     /* PCF8574A */
}

/* ------------------------------------------------------------------ Comando PCF */

void pcf8574_cmd_pcf(int argc, char *argv[])
{
    if (argc < 2) {
        usb_cmd_err("BAD_ARGS");
        return;
    }

    bool is_wr = (strcmp(argv[1], "WR") == 0);
    bool is_rd = (strcmp(argv[1], "RD") == 0);
    if (!is_wr && !is_rd) {
        usb_cmd_err("BAD_SUBCMD");
        return;
    }
    if (argc != (is_wr ? 4 : 3)) {
        usb_cmd_err("BAD_ARGS");
        return;
    }

    uint32_t addr;
    if (!parse_u(argv[2], 0x7Fu, &addr) || !valid_pcf_addr(addr)) {
        usb_cmd_err("BAD_ADDR");
        return;
    }

    if (is_wr) {
        uint32_t val;
        if (!parse_u(argv[3], 0xFFu, &val)) {
            usb_cmd_err("BAD_VALUE");
            return;
        }
        pcf_status_t s = pcf8574_write((uint8_t)addr, (uint8_t)val);
        if (s != PCF_OK) {
            usb_cmd_err(status_text(s));
            return;
        }
        usb_cmd_printf("OK PCF WR 0x%02X 0x%02X\n", (unsigned)addr, (unsigned)val);
    } else {
        uint8_t val = 0;
        pcf_status_t s = pcf8574_read((uint8_t)addr, &val);
        if (s != PCF_OK) {
            usb_cmd_err(status_text(s));
            return;
        }
        usb_cmd_printf("OK PCF RD 0x%02X 0x%02X\n", (unsigned)addr, (unsigned)val);
    }
}

/* ------------------------------------------------------------------ Comando I2C */

void pcf8574_cmd_i2c(int argc, char *argv[])
{
    if (argc != 2) {
        usb_cmd_err("BAD_ARGS");
        return;
    }
    if (strcmp(argv[1], "SCAN") != 0) {
        usb_cmd_err("BAD_SUBCMD");
        return;
    }

    uint8_t found[SCAN_LAST_ADDR - SCAN_FIRST_ADDR + 1u];
    uint8_t n = 0;
    bool bus_fail = false;

    for (uint8_t a = SCAN_FIRST_ADDR; a <= SCAN_LAST_ADDR; a++) {
        HAL_StatusTypeDef st = HAL_I2C_IsDeviceReady(&hi2c1, (uint16_t)(a << 1), 1, 2);
        if (st == HAL_OK) {
            found[n++] = a;
        } else if (st == HAL_BUSY) {
            /* El bus esta ocupado (sin pull-ups, linea atascada o sin cablear).
             * Cada intento tardaria 25 ms: abortar para no bloquear el firmware. */
            bus_fail = true;
            break;
        }
        /* HAL_ERROR = NACK normal (no hay dispositivo en esa direccion) */
    }

    /* Si el bus quedo en mal estado tras el escaneo, reiniciarlo */
    if (bus_fail || HAL_I2C_GetState(&hi2c1) != HAL_I2C_STATE_READY) {
        HAL_I2C_DeInit(&hi2c1);
        HAL_I2C_Init(&hi2c1);
    }
    if (bus_fail) {
        usb_cmd_err("I2C_BUSY");
        return;
    }

    usb_cmd_printf("OK I2C SCAN %u", (unsigned)n);
    for (uint8_t i = 0; i < n; i++) {
        usb_cmd_printf(" 0x%02X", (unsigned)found[i]);
    }
    usb_cmd_send("\n");
}
