/**
  ******************************************************************************
  * @file    usb_cmd.c
  * @brief   Recepcion/transmision de comandos ASCII sobre USB CDC sin bloqueos.
  ******************************************************************************
  */
#include "usb_cmd.h"
#include "usb_device.h"      /* hUsbDeviceFS                */
#include "usbd_cdc_if.h"     /* CDC_Transmit_FS, tipos CDC  */
#include "gpio_out.h"       /* comando OUT                 */
#include "pcf8574.h"        /* comandos PCF e I2C          */
#include "pwm.h"            /* comando PWM                 */
#include "adc_acq.h"        /* comando ADC                 */

#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <ctype.h>

/* Definido en USB_DEVICE/App/usb_device.c (generado por CubeMX). */
extern USBD_HandleTypeDef hUsbDeviceFS;

/* ---------------------------------------------------------------- Tamanos */
#define RX_SIZE    512u      /* potencia de 2 */
#define TX_SIZE    8192u     /* potencia de 2 (luego servira para ADC BLOCK) */
#define TX_CHUNK   512u      /* bytes por transferencia USB                 */
#define RX_MASK    (RX_SIZE - 1u)
#define TX_MASK    (TX_SIZE - 1u)

/* ------------------------------------------------------- Buffer circular RX
 * Productor: ISR USB (rx_head).  Consumidor: main (rx_tail).               */
static volatile uint8_t  rx_buf[RX_SIZE];
static volatile uint16_t rx_head;
static volatile uint16_t rx_tail;
static volatile bool     rx_overflow;

/* ------------------------------------------------------- Buffer circular TX
 * Productor y consumidor ambos en main (no hay carrera).                    */
static uint8_t  tx_buf[TX_SIZE];
static uint16_t tx_head;
static uint16_t tx_tail;
/* Debe permanecer intacto mientras una transferencia USB esta en curso.     */
static uint8_t  tx_chunk[TX_CHUNK];

/* ----------------------------------------------------- Ensamblado de linea */
static char    line[USB_CMD_LINE_MAX];
static uint8_t line_len;
static bool    line_overflow;
static bool     rx_hold;            /* true: no ejecutar comandos (ver usb_cmd_hold_rx) */

/* ------------------------------------------------------- Tabla de comandos */
typedef void (*cmd_fn_t)(int argc, char *argv[]);

typedef struct {
    const char *name;
    cmd_fn_t    fn;
} cmd_entry_t;

static void cmd_ping(int argc, char *argv[]);

static const cmd_entry_t cmd_table[] = {
    { "PING", cmd_ping },
    { "OUT",  gpio_out_cmd },        /* gpio_out.c  */
    { "I2C",  pcf8574_cmd_i2c },     /* pcf8574.c   */
    { "PCF",  pcf8574_cmd_pcf },     /* pcf8574.c   */
    { "PWM",  pwm_cmd },             /* pwm.c       */
    { "ADC",  adc_cmd },             /* adc_acq.c   */
    /* Pasos siguientes: FFT en el STM32 (opcional), ... */
};
#define CMD_COUNT (sizeof(cmd_table) / sizeof(cmd_table[0]))

/* ============================================================ API publica */

void usb_cmd_init(void)
{
    rx_head = rx_tail = 0;
    tx_head = tx_tail = 0;
    line_len = 0;
    line_overflow = false;
    rx_hold = false;
    rx_overflow = false;
}

void usb_cmd_rx_isr(const uint8_t *buf, uint32_t len)
{
    for (uint32_t i = 0; i < len; i++) {
        uint16_t next = (uint16_t)((rx_head + 1u) & RX_MASK);
        if (next == rx_tail) {          /* buffer lleno: descartar */
            rx_overflow = true;
            continue;
        }
        rx_buf[rx_head] = buf[i];
        rx_head = next;
    }
}

bool usb_cmd_send(const char *s)
{
    size_t n = strlen(s);
    uint16_t used  = (uint16_t)((tx_head - tx_tail) & TX_MASK);
    uint16_t freeb = (uint16_t)((TX_SIZE - 1u) - used);

    if (n > freeb) {
        return false;                   /* todo o nada: no cortar lineas */
    }
    for (size_t i = 0; i < n; i++) {
        tx_buf[tx_head] = (uint8_t)s[i];
        tx_head = (uint16_t)((tx_head + 1u) & TX_MASK);
    }
    return true;
}

bool usb_cmd_printf(const char *fmt, ...)
{
    char tmp[160];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(tmp, sizeof(tmp), fmt, ap);
    va_end(ap);
    if (n < 0 || (size_t)n >= sizeof(tmp)) {
        return false;                   /* respuesta truncada: no enviar */
    }
    return usb_cmd_send(tmp);
}

void usb_cmd_ok(void)
{
    usb_cmd_send("OK\n");
}

void usb_cmd_err(const char *reason)
{
    usb_cmd_printf("ERR %s\n", reason);
}

/* ======================================================= Parser / ejecucion */

static void execute_line(char *s)
{
    char *argv[USB_CMD_ARGV_MAX];
    int argc = 0;
    char *p = s;

    /* Tokenizar in-place por espacios/tabs y pasar a mayusculas */
    while (*p) {
        while (*p == ' ' || *p == '\t') p++;
        if (*p == '\0') break;
        if (argc >= (int)USB_CMD_ARGV_MAX) {
            usb_cmd_err("TOO_MANY_ARGS");
            return;
        }
        argv[argc++] = p;
        while (*p && *p != ' ' && *p != '\t') {
            *p = (char)toupper((unsigned char)*p);
            p++;
        }
        if (*p) { *p = '\0'; p++; }
    }
    if (argc == 0) return;              /* linea solo con espacios */

    for (size_t i = 0; i < CMD_COUNT; i++) {
        if (strcmp(argv[0], cmd_table[i].name) == 0) {
            cmd_table[i].fn(argc, argv);
            return;
        }
    }
    usb_cmd_err("UNKNOWN_CMD");
}

static void process_char(uint8_t c)
{
    if (c == '\r') return;

    if (c == '\n') {
        if (line_overflow) {
            usb_cmd_err("LINE_TOO_LONG");
        } else if (line_len > 0) {
            line[line_len] = '\0';
            execute_line(line);
        }
        line_len = 0;
        line_overflow = false;
        return;
    }

    if (line_overflow) return;          /* descartar hasta el fin de linea */
    if (line_len >= USB_CMD_LINE_MAX - 1u) {
        line_overflow = true;
        return;
    }
    line[line_len++] = (char)c;
}

/* ============================================================ Transmision */

static void tx_pump(void)
{
    if (tx_head == tx_tail) return;     /* nada que enviar */

    /* Solo si el host configuro el dispositivo y el endpoint esta libre.
     * IMPORTANTE: comprobar ANTES de copiar a tx_chunk, porque ese buffer
     * esta en uso por el USB mientras TxState != 0.                        */
    if (hUsbDeviceFS.dev_state != USBD_STATE_CONFIGURED) return;
    USBD_CDC_HandleTypeDef *hcdc = (USBD_CDC_HandleTypeDef *)hUsbDeviceFS.pClassData;
    if (hcdc == NULL || hcdc->TxState != 0) return;

    uint16_t avail = (uint16_t)((tx_head - tx_tail) & TX_MASK);
    uint16_t n = (avail > TX_CHUNK) ? (uint16_t)TX_CHUNK : avail;

    for (uint16_t i = 0; i < n; i++) {
        tx_chunk[i] = tx_buf[(tx_tail + i) & TX_MASK];
    }
    if (CDC_Transmit_FS(tx_chunk, n) == USBD_OK) {
        tx_tail = (uint16_t)((tx_tail + n) & TX_MASK);
    }
}

void usb_cmd_hold_rx(bool hold)
{
    rx_hold = hold;
}

void usb_cmd_poll(void)
{
    /* 1) Consumir bytes recibidos (en pausa mientras otro modulo envia una
     *    linea larga, para que ninguna respuesta se intercale en ella). */
    while (!rx_hold && rx_tail != rx_head) {
        uint8_t c = rx_buf[rx_tail];
        rx_tail = (uint16_t)((rx_tail + 1u) & RX_MASK);
        process_char(c);
    }
    if (rx_overflow && !rx_hold) {
        rx_overflow = false;
        usb_cmd_err("RX_OVERFLOW");
    }

    /* 2) Enviar lo pendiente */
    tx_pump();
}

/* ================================================================ Comandos */

static void cmd_ping(int argc, char *argv[])
{
    (void)argv;
    if (argc != 1) {
        usb_cmd_err("BAD_ARGS");
        return;
    }
    usb_cmd_send("OK PONG\n");
}
