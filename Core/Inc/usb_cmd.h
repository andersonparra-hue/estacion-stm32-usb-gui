/**
  ******************************************************************************
  * @file    usb_cmd.h
  * @brief   Modulo de comandos ASCII sobre USB CDC (puerto serie virtual).
  *
  * Arquitectura (sin bloqueos):
  *   USB ISR  --> usb_cmd_rx_isr() --> buffer circular RX
  *   main()   --> usb_cmd_poll()   --> arma lineas, ejecuta comandos,
  *                                     encola respuestas en buffer circular TX
  *                                     y las envia por USB cuando el endpoint
  *                                     esta libre.
  *
  * Protocolo: comandos ASCII terminados en '\n' ('\r' se ignora).
  * Respuesta:  "OK ..."  o  "ERR <motivo>"  (siempre una linea terminada en \n).
  * No distingue mayusculas/minusculas.
  ******************************************************************************
  */
#ifndef USB_CMD_H
#define USB_CMD_H

#include <stdint.h>
#include <stdbool.h>

#define USB_CMD_LINE_MAX   64u   /* largo maximo de una linea de comando   */
#define USB_CMD_ARGV_MAX   8u    /* maximo de tokens por comando           */

/** Inicializa buffers y estado. Llamar una vez antes del while(1). */
void usb_cmd_init(void);

/** Llamar en cada vuelta del while(1). No bloquea. */
void usb_cmd_poll(void);

/** Llamar desde CDC_Receive_FS (contexto de interrupcion USB). */
void usb_cmd_rx_isr(const uint8_t *buf, uint32_t len);

/** Encola una cadena para enviarla por USB. false si no hay espacio. */
bool usb_cmd_send(const char *s);

/** printf hacia el host (maximo ~160 caracteres por llamada). */
bool usb_cmd_printf(const char *fmt, ...) __attribute__((format(printf, 1, 2)));

/**
 * Pausa/reanuda la ejecucion de comandos recibidos. Un modulo que envia una
 * linea larga por partes (ej. ADC BLOCK) la activa mientras envia, para que
 * la respuesta de otro comando no se intercale a mitad de esa linea. Los
 * comandos que llegan mientras tanto quedan en el buffer RX y se ejecutan al
 * reanudar.
 */
void usb_cmd_hold_rx(bool hold);

/** Atajos para respuestas estandar. */
void usb_cmd_ok(void);                    /* "OK\n"            */
void usb_cmd_err(const char *reason);     /* "ERR <reason>\n"  */

#endif /* USB_CMD_H */
