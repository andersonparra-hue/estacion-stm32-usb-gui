/**
  ******************************************************************************
  * @file    gpio_out.c
  * @brief   Dos salidas digitales (OUT1, OUT2) controladas por USB.
  *          Ver gpio_out.h para el protocolo y la logica de cada salida.
  ******************************************************************************
  */
#include "gpio_out.h"
#include "usb_cmd.h"
#include "main.h"          /* OUT1_Pin, OUT1_GPIO_Port, OUT2_Pin, ... (CubeMX) */

#include <string.h>

typedef struct {
    GPIO_TypeDef *port;
    uint16_t      pin;
    bool          active_low;   /* true: ON = pin en 0 */
} out_desc_t;

static const out_desc_t outs[GPIO_OUT_COUNT] = {
    { OUT1_GPIO_Port, OUT1_Pin, true  },   /* OUT1: LED de la placa (PC13) */
    { OUT2_GPIO_Port, OUT2_Pin, false },   /* OUT2: salida externa  (PB0)  */
};

static GPIO_PinState level_for(const out_desc_t *o, bool on)
{
    bool pin_high = o->active_low ? !on : on;
    return pin_high ? GPIO_PIN_SET : GPIO_PIN_RESET;
}

void gpio_out_init(void)
{
    for (uint8_t i = 0; i < GPIO_OUT_COUNT; i++) {
        HAL_GPIO_WritePin(outs[i].port, outs[i].pin, level_for(&outs[i], false));
    }
}

bool gpio_out_set(uint8_t ch, bool on)
{
    if (ch < 1u || ch > GPIO_OUT_COUNT) return false;
    const out_desc_t *o = &outs[ch - 1u];
    HAL_GPIO_WritePin(o->port, o->pin, level_for(o, on));
    return true;
}

bool gpio_out_get(uint8_t ch, bool *on)
{
    if (ch < 1u || ch > GPIO_OUT_COUNT || on == NULL) return false;
    const out_desc_t *o = &outs[ch - 1u];
    bool pin_high = (HAL_GPIO_ReadPin(o->port, o->pin) == GPIO_PIN_SET);
    *on = o->active_low ? !pin_high : pin_high;
    return true;
}

bool gpio_out_toggle(uint8_t ch)
{
    bool on;
    if (!gpio_out_get(ch, &on)) return false;
    return gpio_out_set(ch, !on);
}

/* ------------------------------------------------------------- Comando OUT */

void gpio_out_cmd(int argc, char *argv[])
{
    if (argc != 3) {
        usb_cmd_err("BAD_ARGS");
        return;
    }

    /* Canal: exactamente un digito, "1" o "2" */
    if (argv[1][0] < '1' || argv[1][0] > (char)('0' + GPIO_OUT_COUNT) || argv[1][1] != '\0') {
        usb_cmd_err("BAD_CHANNEL");
        return;
    }
    uint8_t ch = (uint8_t)(argv[1][0] - '0');

    const char *act = argv[2];
    if (strcmp(act, "ON") == 0) {
        gpio_out_set(ch, true);
    } else if (strcmp(act, "OFF") == 0) {
        gpio_out_set(ch, false);
    } else if (strcmp(act, "TOGGLE") == 0) {
        gpio_out_toggle(ch);
    } else if (strcmp(act, "STATE") != 0) {
        usb_cmd_err("BAD_ACTION");
        return;
    }

    bool on = false;
    gpio_out_get(ch, &on);
    usb_cmd_printf("OK OUT %u %s\n", (unsigned)ch, on ? "ON" : "OFF");
}
