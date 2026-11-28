/**
  ******************************************************************************
  * @file    gpio_out.h
  * @brief   Dos salidas digitales (OUT1, OUT2) controladas por USB.
  *
  * Comando:   OUT <1|2> <ON|OFF|TOGGLE|STATE>
  * Respuesta: OK OUT <n> <ON|OFF>      (siempre informa el estado resultante)
  * Errores:   ERR BAD_ARGS | ERR BAD_CHANNEL | ERR BAD_ACTION
  *
  * Logica de cada salida (ON/OFF es el estado LOGICO, no el nivel del pin):
  *   OUT1 = PC13  LED de la Black Pill, activo en BAJO  -> ON  = pin en 0
  *   OUT2 = PB0   salida externa, activa en ALTO        -> ON  = pin en 1
  ******************************************************************************
  */
#ifndef GPIO_OUT_H
#define GPIO_OUT_H

#include <stdbool.h>
#include <stdint.h>

#define GPIO_OUT_COUNT  2u

/** Pone todas las salidas en OFF. Llamar una vez antes del while(1). */
void gpio_out_init(void);

/** ch = 1..GPIO_OUT_COUNT. false si el canal no existe. */
bool gpio_out_set(uint8_t ch, bool on);
bool gpio_out_toggle(uint8_t ch);
bool gpio_out_get(uint8_t ch, bool *on);

/** Manejador del comando "OUT" (lo llama usb_cmd). */
void gpio_out_cmd(int argc, char *argv[]);

#endif /* GPIO_OUT_H */
