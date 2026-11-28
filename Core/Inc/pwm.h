/**
  ******************************************************************************
  * @file    pwm.h
  * @brief   Dos canales PWM con frecuencia y ciclo de trabajo ajustables en
  *          tiempo de ejecucion, controlados por USB.
  *
  *   Canal 1: TIM1_CH1 (PA8)      Canal 2: TIM3_CH1 (PA6)
  *
  * Protocolo:
  *   PWM <1|2> FREQ <hz> DUTY <pct>   -> OK PWM n FREQ <hz> DUTY <pct>
  *   PWM <1|2> FREQ <hz>              (cambia solo la frecuencia, conserva duty)
  *   PWM <1|2> DUTY <pct>             (cambia solo el duty, conserva frecuencia)
  *   PWM <1|2> STATE                  -> OK PWM n FREQ <hz> DUTY <pct>
  *
  *   hz  : entero 1..100000
  *   pct : 0..100 con hasta 2 decimales (ej. 50, 7.5, 12.25)
  *   El orden FREQ/DUTY es libre. La respuesta informa la frecuencia REAL
  *   obtenida (el temporizador la cuantiza), no la pedida.
  *
  * Errores: BAD_ARGS, BAD_CHANNEL, BAD_PARAM, BAD_FREQ, BAD_DUTY.
  *
  * Reloj de los temporizadores: 96 MHz (SYSCLK 96 MHz, APB1 /2 y APB2 /1).
  ******************************************************************************
  */
#ifndef PWM_H
#define PWM_H

#include <stdint.h>
#include <stdbool.h>

#define PWM_CHANNELS      2u
#define PWM_FREQ_MIN_HZ   1u
#define PWM_FREQ_MAX_HZ   100000u

/** Arranca los dos canales a 1 kHz con duty 0 %. Llamar tras MX_TIMx_Init(). */
void pwm_init(void);

/**
 * Ajusta un canal. duty_x100 en centesimas de porcentaje (0..10000).
 * Devuelve false si el canal, la frecuencia o el duty estan fuera de rango.
 */
bool pwm_set(uint8_t ch, uint32_t freq_hz, uint32_t duty_x100);

/** Frecuencia real (Hz, redondeada) y duty actual (centesimas de %). */
bool pwm_get(uint8_t ch, uint32_t *freq_hz, uint32_t *duty_x100);

/** Manejador del comando "PWM ..." (firma de usb_cmd). */
void pwm_cmd(int argc, char *argv[]);

#endif /* PWM_H */
