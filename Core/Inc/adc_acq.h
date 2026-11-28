/**
  ******************************************************************************
  * @file    adc_acq.h
  * @brief   Adquisicion ADC1 por USB: lectura puntual, flujo continuo (STREAM)
  *          y bloques con frecuencia de muestreo fija (BLOCK, para la FFT).
  *
  *   Canal 1 = PA1 (ADC1_IN1)      Canal 2 = PA2 (ADC1_IN2)
  *   Resolucion 12 bits, Vref = VDDA ~ 3.3 V, tiempo de muestreo 56 ciclos.
  *
  * Protocolo:
  *   ADC RD <ch>               -> OK ADC RD <ch> <raw> <voltios>
  *   ADC STREAM <ch> <ms>      -> OK ADC STREAM <ch> <ms>
  *                                luego, una linea por muestra:
  *                                STREAM <ch> <t_ms> <raw>
  *   ADC STOP                  -> OK ADC STOP   (detiene STREAM o BLOCK)
  *   ADC BLOCK <ch> <N> <fs>   -> OK ADC BLOCK <ch> <N> <fs_real>
  *                                al terminar la captura:
  *                                DATA <N> <fs_real> <v1> <v2> ... <vN>
  *
  *   ms : periodo del STREAM en ms, 1..60000
  *   N  : potencia de 2, 16..4096
  *   fs : Hz, entero 1..100000. El muestreo lo marca el hardware (TIM2 ->
  *        TRGO -> ADC -> DMA), sin jitter de software. Como TIM2 divide un reloj
  *        de 96 MHz, fs_real puede diferir ligeramente de fs pedida cuando 96e6
  *        no es multiplo de fs; la respuesta informa la fs REAL (3 decimales),
  *        que es la que debe usarse en la FFT.
  *   <raw>, <vi> : cuentas 0..4095. voltios = raw * 3.3 / 4095.
  *
  * Errores: BAD_ARGS, BAD_SUBCMD, BAD_CHANNEL, BAD_PERIOD, BAD_N, BAD_FS,
  *          BUSY, ADC_FAIL.
  *   BUSY: ya hay una captura en curso (ADC STOP detiene STREAM y BLOCK).
  *   Mientras se envia la linea DATA de un BLOCK (unos ms) los comandos que
  *   lleguen esperan en el buffer RX y se ejecutan al terminar, de modo que
  *   ninguna respuesta se intercala dentro de la linea DATA.
  *
  * Todo es no bloqueante: adc_acq_poll() debe llamarse en cada vuelta del
  * while(1).
  ******************************************************************************
  */
#ifndef ADC_ACQ_H
#define ADC_ACQ_H

#include <stdint.h>
#include <stdbool.h>

#define ADC_CHANNELS       2u
#define ADC_VREF_MV        3300u
#define ADC_BLOCK_N_MIN    16u
#define ADC_BLOCK_N_MAX    4096u
#define ADC_FS_MIN_HZ      1u
#define ADC_FS_MAX_HZ      100000u
#define ADC_STREAM_MS_MIN  1u
#define ADC_STREAM_MS_MAX  60000u

/** Prepara DMA y estado. Llamar tras MX_ADC1_Init(), una vez antes del while(1). */
void adc_acq_init(void);

/** Llamar en cada vuelta del while(1), despues de usb_cmd_poll(). */
void adc_acq_poll(void);

/** Manejador del comando "ADC ..." (firma de usb_cmd). */
void adc_cmd(int argc, char *argv[]);

#endif /* ADC_ACQ_H */
