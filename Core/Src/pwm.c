/**
  ******************************************************************************
  * @file    pwm.c
  * @brief   PWM de dos canales con frecuencia/duty en tiempo de ejecucion.
  *          Ver pwm.h para el protocolo.
  *
  * Calculo del temporizador (16 bits):
  *   total = f_timer / f_pedida                 (ciclos por periodo)
  *   PSC   = (total - 1) / 65535                (menor PSC con ARR+1 <= 65535)
  *   ARR   = total / (PSC + 1) - 1
  *   CCR   = round(duty * (ARR + 1))            (duty 100 % => CCR = ARR + 1,
  *                                               salida siempre activa)
  *   f_real = f_timer / ((PSC + 1) * (ARR + 1))
  * Se limita ARR+1 a 65535 para que CCR = ARR+1 quepa en 16 bits.
  *
  * Tras cambiar PSC/ARR se genera un evento de actualizacion (UG) para que los
  * registros sombra se carguen de inmediato y el contador no quede por encima
  * del nuevo ARR.
  ******************************************************************************
  */
#include "pwm.h"
#include "usb_cmd.h"
#include "main.h"          /* HAL y tipos de los TIM (CubeMX)                 */

#include <string.h>
#include <stdlib.h>
#include <stdio.h>

/* Definidos por CubeMX en Core/Src/main.c */
extern TIM_HandleTypeDef htim1;
extern TIM_HandleTypeDef htim3;

/* SYSCLK 96 MHz; APB1 /2 -> timers x2 = 96 MHz; APB2 /1 -> 96 MHz. */
#define PWM_TIMCLK_HZ   96000000u
#define PWM_ARR_PLUS1_MAX 65535u

typedef struct {
    TIM_HandleTypeDef *htim;
    uint32_t           channel;
    uint32_t           psc;         /* valor cargado en PSC           */
    uint32_t           arr;         /* valor cargado en ARR           */
    uint32_t           duty_x100;   /* 0..10000                       */
} pwm_ch_t;

static pwm_ch_t ch_tab[PWM_CHANNELS] = {
    { &htim1, TIM_CHANNEL_1, 0u, 0u, 0u },   /* PWM1: PA8 */
    { &htim3, TIM_CHANNEL_1, 0u, 0u, 0u },   /* PWM2: PA6 */
};

/* ------------------------------------------------------------------ nucleo */

static uint32_t ccr_for(uint32_t arr, uint32_t duty_x100)
{
    return (duty_x100 * (arr + 1u) + 5000u) / 10000u;
}

static void apply(pwm_ch_t *c)
{
    __HAL_TIM_SET_PRESCALER(c->htim, c->psc);
    __HAL_TIM_SET_AUTORELOAD(c->htim, c->arr);
    __HAL_TIM_SET_COMPARE(c->htim, c->channel, ccr_for(c->arr, c->duty_x100));
    c->htim->Instance->EGR = TIM_EGR_UG;
}

static void compute_timing(uint32_t freq_hz, uint32_t *psc, uint32_t *arr)
{
    uint32_t total = PWM_TIMCLK_HZ / freq_hz;
    *psc = (total - 1u) / PWM_ARR_PLUS1_MAX;
    *arr = total / (*psc + 1u) - 1u;
}

static uint32_t real_freq(const pwm_ch_t *c)
{
    uint64_t div = (uint64_t)(c->psc + 1u) * (uint64_t)(c->arr + 1u);
    return (uint32_t)(((uint64_t)PWM_TIMCLK_HZ + div / 2u) / div);
}

bool pwm_set(uint8_t ch, uint32_t freq_hz, uint32_t duty_x100)
{
    if (ch < 1u || ch > PWM_CHANNELS) return false;
    if (freq_hz < PWM_FREQ_MIN_HZ || freq_hz > PWM_FREQ_MAX_HZ) return false;
    if (duty_x100 > 10000u) return false;

    pwm_ch_t *c = &ch_tab[ch - 1u];
    compute_timing(freq_hz, &c->psc, &c->arr);
    c->duty_x100 = duty_x100;
    apply(c);
    return true;
}

bool pwm_get(uint8_t ch, uint32_t *freq_hz, uint32_t *duty_x100)
{
    if (ch < 1u || ch > PWM_CHANNELS || freq_hz == NULL || duty_x100 == NULL) return false;
    const pwm_ch_t *c = &ch_tab[ch - 1u];
    *freq_hz   = real_freq(c);
    *duty_x100 = c->duty_x100;
    return true;
}

void pwm_init(void)
{
    for (uint8_t i = 0; i < PWM_CHANNELS; i++) {
        pwm_ch_t *c = &ch_tab[i];
        compute_timing(1000u, &c->psc, &c->arr);
        c->duty_x100 = 0u;
        apply(c);
        HAL_TIM_PWM_Start(c->htim, c->channel);
    }
}

/* ----------------------------------------------------------------- Comando */

/* Entero decimal estricto (solo digitos). */
static bool parse_uint(const char *s, uint32_t *out)
{
    if (s[0] < '0' || s[0] > '9') return false;
    char *end;
    unsigned long v = strtoul(s, &end, 10);
    if (*end != '\0' || v > 0xFFFFFFFFul) return false;
    *out = (uint32_t)v;
    return true;
}

/* "50", "7.5", "12.25" -> centesimas (0..10000). Sin notacion cientifica. */
static bool parse_duty(const char *s, uint32_t *out_x100)
{
    uint32_t whole = 0u, frac = 0u, digits = 0u;
    const char *p = s;

    if (*p < '0' || *p > '9') return false;
    while (*p >= '0' && *p <= '9') {
        whole = whole * 10u + (uint32_t)(*p - '0');
        if (whole > 100u) return false;
        p++;
    }
    if (*p == '.') {
        p++;
        if (*p < '0' || *p > '9') return false;
        while (*p >= '0' && *p <= '9') {
            if (digits >= 2u) return false;            /* max 2 decimales */
            frac = frac * 10u + (uint32_t)(*p - '0');
            digits++;
            p++;
        }
        if (digits == 1u) frac *= 10u;
    }
    if (*p != '\0') return false;

    uint32_t v = whole * 100u + frac;
    if (v > 10000u) return false;
    *out_x100 = v;
    return true;
}

static void reply_state(uint8_t ch)
{
    uint32_t f, d;
    pwm_get(ch, &f, &d);
    uint32_t whole = d / 100u, frac = d % 100u;

    if (frac == 0u) {
        usb_cmd_printf("OK PWM %u FREQ %lu DUTY %lu\n",
                       (unsigned)ch, (unsigned long)f, (unsigned long)whole);
    } else if (frac % 10u == 0u) {
        usb_cmd_printf("OK PWM %u FREQ %lu DUTY %lu.%lu\n",
                       (unsigned)ch, (unsigned long)f,
                       (unsigned long)whole, (unsigned long)(frac / 10u));
    } else {
        usb_cmd_printf("OK PWM %u FREQ %lu DUTY %lu.%02lu\n",
                       (unsigned)ch, (unsigned long)f,
                       (unsigned long)whole, (unsigned long)frac);
    }
}

void pwm_cmd(int argc, char *argv[])
{
    if (argc < 3) {
        usb_cmd_err("BAD_ARGS");
        return;
    }
    if (argv[1][0] < '1' || argv[1][0] > (char)('0' + PWM_CHANNELS) || argv[1][1] != '\0') {
        usb_cmd_err("BAD_CHANNEL");
        return;
    }
    uint8_t ch = (uint8_t)(argv[1][0] - '0');

    if (argc == 3 && strcmp(argv[2], "STATE") == 0) {
        reply_state(ch);
        return;
    }

    /* Pares clave/valor: se validan todos antes de aplicar ninguno. */
    if (((argc - 2) % 2) != 0) {
        usb_cmd_err("BAD_ARGS");
        return;
    }

    uint32_t freq, duty;
    pwm_get(ch, &freq, &duty);          /* valores actuales por defecto */
    bool have_freq = false, have_duty = false;

    for (int i = 2; i < argc; i += 2) {
        if (strcmp(argv[i], "FREQ") == 0 && !have_freq) {
            uint32_t f;
            if (!parse_uint(argv[i + 1], &f) ||
                f < PWM_FREQ_MIN_HZ || f > PWM_FREQ_MAX_HZ) {
                usb_cmd_err("BAD_FREQ");
                return;
            }
            freq = f;
            have_freq = true;
        } else if (strcmp(argv[i], "DUTY") == 0 && !have_duty) {
            uint32_t d;
            if (!parse_duty(argv[i + 1], &d)) {
                usb_cmd_err("BAD_DUTY");
                return;
            }
            duty = d;
            have_duty = true;
        } else {
            usb_cmd_err("BAD_PARAM");   /* palabra desconocida o repetida */
            return;
        }
    }

    pwm_set(ch, freq, duty);
    reply_state(ch);
}
