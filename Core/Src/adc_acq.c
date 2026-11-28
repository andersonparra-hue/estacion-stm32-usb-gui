/**
  ******************************************************************************
  * @file    adc_acq.c
  * @brief   Adquisicion ADC1: RD, STREAM y BLOCK. Ver adc_acq.h (protocolo).
  *
  * Hardware (se configura aqui, en codigo, sobre el ADC1 que crea CubeMX):
  *   - Lectura puntual / STREAM : inicio por software, consulta (polling).
  *   - BLOCK : TIM2 (32 bits, reloj 96 MHz) genera TRGO en cada desbordamiento;
  *             ese flanco dispara una conversion del ADC1 y DMA2 Stream0 (canal 0)
  *             copia cada resultado a un buffer en RAM. El final se detecta
  *             consultando el contador del DMA (no se usan interrupciones).
  *
  * Reloj del ADC: PCLK2 (96 MHz) / 4 = 24 MHz (maximo del datasheet: 36 MHz con
  * VDDA 2.4-3.6 V). Con 56 ciclos de muestreo la conversion dura 56+12 = 68
  * ciclos = 2.83 us (<= 353 ksps) y la impedancia maxima de la fuente, segun la
  * Ecuacion 1 del datasheet, es del orden de 28 kohm (potenciometros de 10 kohm
  * dan como maximo 2.5 kohm).
  ******************************************************************************
  */
#include "adc_acq.h"
#include "usb_cmd.h"
#include "main.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Definido por CubeMX en Core/Src/main.c */
extern ADC_HandleTypeDef hadc1;

#define TIM2_CLK_HZ       96000000u     /* SYSCLK 96 MHz, APB1 /2 -> timers x2 */
#define ADC_SAMPLE_TIME   ADC_SAMPLETIME_56CYCLES
#define SEND_VALUES_PER_LINE_CHUNK 16u  /* valores por envio a la cola TX      */

typedef enum { MODE_SOFT, MODE_TIMER } hw_mode_t;
typedef enum { ST_IDLE, ST_STREAM, ST_CAPTURE, ST_SEND } state_t;

static const uint32_t adc_chan_tab[ADC_CHANNELS] = { ADC_CHANNEL_1, ADC_CHANNEL_2 };

static TIM_HandleTypeDef htim2_acq;     /* reloj de muestreo del BLOCK */
static DMA_HandleTypeDef hdma_adc1;
static bool              dma_ok;

static hw_mode_t hw_mode = MODE_SOFT;
static uint8_t   hw_ch   = 0xFFu;       /* canal configurado en el ADC (0xFF: ninguno) */

static state_t   state = ST_IDLE;

/* STREAM */
static uint8_t   st_ch;
static uint32_t  st_period_ms;
static uint32_t  st_next_ms;

/* BLOCK */
static uint16_t  blk[ADC_BLOCK_N_MAX];
static uint16_t  blk_n;
static uint32_t  blk_div;               /* ciclos de TIM2 por muestra        */
static uint16_t  snd_idx;
static bool      snd_hdr_done;

/* ----------------------------------------------------------------- Hardware */

static bool hw_config_channel(uint8_t ch)
{
    if (ch == hw_ch) return true;
    ADC_ChannelConfTypeDef c = {0};
    c.Channel      = adc_chan_tab[ch - 1u];
    c.Rank         = 1;
    c.SamplingTime = ADC_SAMPLE_TIME;
    if (HAL_ADC_ConfigChannel(&hadc1, &c) != HAL_OK) return false;
    hw_ch = ch;
    return true;
}

static bool hw_set_mode(hw_mode_t m)
{
    if (m == hw_mode) return true;
    if (m == MODE_TIMER) {
        hadc1.Init.ExternalTrigConvEdge  = ADC_EXTERNALTRIGCONVEDGE_RISING;
        hadc1.Init.ExternalTrigConv      = ADC_EXTERNALTRIGCONV_T2_TRGO;
        hadc1.Init.DMAContinuousRequests = ENABLE;
    } else {
        hadc1.Init.ExternalTrigConvEdge  = ADC_EXTERNALTRIGCONVEDGE_NONE;
        hadc1.Init.ExternalTrigConv      = ADC_SOFTWARE_START;
        hadc1.Init.DMAContinuousRequests = DISABLE;
    }
    if (HAL_ADC_Init(&hadc1) != HAL_OK) return false;
    hw_mode = m;
    return true;
}

/** Una conversion por software (unos 3 us). */
static bool hw_read(uint8_t ch, uint16_t *raw)
{
    if (!hw_set_mode(MODE_SOFT) || !hw_config_channel(ch)) return false;
    if (HAL_ADC_Start(&hadc1) != HAL_OK) return false;
    if (HAL_ADC_PollForConversion(&hadc1, 2) != HAL_OK) {
        HAL_ADC_Stop(&hadc1);
        return false;
    }
    *raw = (uint16_t)HAL_ADC_GetValue(&hadc1);
    HAL_ADC_Stop(&hadc1);
    return true;
}

static bool hw_block_start(uint8_t ch, uint16_t n, uint32_t div)
{
    if (!dma_ok) return false;
    if (!hw_set_mode(MODE_TIMER) || !hw_config_channel(ch)) return false;

    __HAL_RCC_TIM2_CLK_ENABLE();
    htim2_acq.Instance               = TIM2;
    htim2_acq.Init.Prescaler         = 0;
    htim2_acq.Init.CounterMode       = TIM_COUNTERMODE_UP;
    htim2_acq.Init.Period            = div - 1u;
    htim2_acq.Init.ClockDivision     = TIM_CLOCKDIVISION_DIV1;
    htim2_acq.Init.AutoReloadPreload = TIM_AUTORELOAD_PRELOAD_ENABLE;
    if (HAL_TIM_Base_Init(&htim2_acq) != HAL_OK) return false;

    TIM_MasterConfigTypeDef mc = {0};
    mc.MasterOutputTrigger = TIM_TRGO_UPDATE;
    mc.MasterSlaveMode     = TIM_MASTERSLAVEMODE_DISABLE;
    if (HAL_TIMEx_MasterConfigSynchronization(&htim2_acq, &mc) != HAL_OK) return false;

    if (HAL_ADC_Start_DMA(&hadc1, (uint32_t *)blk, n) != HAL_OK) return false;
    if (HAL_TIM_Base_Start(&htim2_acq) != HAL_OK) {
        HAL_ADC_Stop_DMA(&hadc1);
        return false;
    }
    return true;
}

static bool hw_block_done(void)
{
    return __HAL_DMA_GET_COUNTER(&hdma_adc1) == 0u;
}

static void hw_block_stop(void)
{
    HAL_TIM_Base_Stop(&htim2_acq);
    HAL_ADC_Stop_DMA(&hadc1);
}

void adc_acq_init(void)
{
    __HAL_RCC_DMA2_CLK_ENABLE();
    hdma_adc1.Instance                 = DMA2_Stream0;
    hdma_adc1.Init.Channel             = DMA_CHANNEL_0;
    hdma_adc1.Init.Direction           = DMA_PERIPH_TO_MEMORY;
    hdma_adc1.Init.PeriphInc           = DMA_PINC_DISABLE;
    hdma_adc1.Init.MemInc              = DMA_MINC_ENABLE;
    hdma_adc1.Init.PeriphDataAlignment = DMA_PDATAALIGN_HALFWORD;
    hdma_adc1.Init.MemDataAlignment    = DMA_MDATAALIGN_HALFWORD;
    hdma_adc1.Init.Mode                = DMA_NORMAL;
    hdma_adc1.Init.Priority            = DMA_PRIORITY_HIGH;
    hdma_adc1.Init.FIFOMode            = DMA_FIFOMODE_DISABLE;
    dma_ok = (HAL_DMA_Init(&hdma_adc1) == HAL_OK);
    if (dma_ok) {
        __HAL_LINKDMA(&hadc1, DMA_Handle, hdma_adc1);
    }
    hw_mode = MODE_SOFT;
    hw_ch   = 0xFFu;                    /* forzar a configurar el canal 1ra vez */
    state   = ST_IDLE;
    usb_cmd_hold_rx(false);
}

/* ----------------------------------------------------------- Utilidades */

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

static bool parse_channel(const char *s, uint8_t *ch)
{
    if (s[0] < '1' || s[0] > (char)('0' + ADC_CHANNELS) || s[1] != '\0') return false;
    *ch = (uint8_t)(s[0] - '0');
    return true;
}

static bool is_pow2(uint32_t v) { return v != 0u && (v & (v - 1u)) == 0u; }

/* ---------------------------------------------------------------- Poll */

static void poll_stream(void)
{
    uint32_t now = HAL_GetTick();
    if ((int32_t)(now - st_next_ms) < 0) return;

    st_next_ms += st_period_ms;
    if ((int32_t)(now - st_next_ms) >= 0) {
        st_next_ms = now + st_period_ms;        /* nos atrasamos: resincronizar */
    }

    uint16_t raw;
    if (!hw_read(st_ch, &raw)) {
        state = ST_IDLE;
        usb_cmd_err("ADC_FAIL");
        return;
    }
    char line[48];
    snprintf(line, sizeof line, "STREAM %u %lu %u\n",
             (unsigned)st_ch, (unsigned long)now, (unsigned)raw);
    (void)usb_cmd_send(line);                   /* si la cola esta llena se pierde la muestra */
}

static void format_fs(char *dst, size_t n, uint32_t div)
{
    uint64_t x1000 = ((uint64_t)TIM2_CLK_HZ * 1000u + div / 2u) / div;
    snprintf(dst, n, "%lu.%03lu",
             (unsigned long)(x1000 / 1000u), (unsigned long)(x1000 % 1000u));
}

static void poll_send(void)
{
    if (!snd_hdr_done) {
        char fs[24], hdr[64];
        format_fs(fs, sizeof fs, blk_div);
        snprintf(hdr, sizeof hdr, "DATA %u %s", (unsigned)blk_n, fs);
        if (!usb_cmd_send(hdr)) return;         /* sin espacio: reintentar */
        snd_hdr_done = true;
    }

    while (snd_idx < blk_n) {
        char line[SEND_VALUES_PER_LINE_CHUNK * 6u + 4u];
        size_t len = 0;
        uint16_t k = 0;
        while (k < SEND_VALUES_PER_LINE_CHUNK && (uint16_t)(snd_idx + k) < blk_n) {
            len += (size_t)snprintf(line + len, sizeof line - len, " %u",
                                    (unsigned)blk[snd_idx + k]);
            k++;
        }
        if ((uint16_t)(snd_idx + k) >= blk_n) {
            line[len++] = '\n';                 /* ultimo trozo: cierra la linea */
            line[len]   = '\0';
        }
        if (!usb_cmd_send(line)) return;        /* cola TX llena: seguir luego */
        snd_idx = (uint16_t)(snd_idx + k);
    }
    state = ST_IDLE;
    usb_cmd_hold_rx(false);
}

void adc_acq_poll(void)
{
    switch (state) {
    case ST_STREAM:
        poll_stream();
        break;
    case ST_CAPTURE:
        if (hw_block_done()) {
            hw_block_stop();
            snd_idx      = 0;
            snd_hdr_done = false;
            state        = ST_SEND;
            usb_cmd_hold_rx(true);      /* nada se intercala en la linea DATA */
            poll_send();
        }
        break;
    case ST_SEND:
        poll_send();
        break;
    case ST_IDLE:
    default:
        break;
    }
}

/* ------------------------------------------------------------- Comando */

static void cmd_rd(int argc, char *argv[])
{
    uint8_t ch;
    if (argc != 3) { usb_cmd_err("BAD_ARGS"); return; }
    if (!parse_channel(argv[2], &ch)) { usb_cmd_err("BAD_CHANNEL"); return; }
    if (state == ST_CAPTURE || state == ST_SEND) { usb_cmd_err("BUSY"); return; }

    uint16_t raw;
    if (!hw_read(ch, &raw)) { usb_cmd_err("ADC_FAIL"); return; }

    uint32_t mv = ((uint32_t)raw * ADC_VREF_MV + 2047u) / 4095u;
    usb_cmd_printf("OK ADC RD %u %u %lu.%03lu\n", (unsigned)ch, (unsigned)raw,
                   (unsigned long)(mv / 1000u), (unsigned long)(mv % 1000u));
}

static void cmd_stream(int argc, char *argv[])
{
    uint8_t ch;
    uint32_t ms;
    if (argc != 4) { usb_cmd_err("BAD_ARGS"); return; }
    if (!parse_channel(argv[2], &ch)) { usb_cmd_err("BAD_CHANNEL"); return; }
    if (!parse_uint(argv[3], &ms) || ms < ADC_STREAM_MS_MIN || ms > ADC_STREAM_MS_MAX) {
        usb_cmd_err("BAD_PERIOD");
        return;
    }
    if (state == ST_CAPTURE || state == ST_SEND) { usb_cmd_err("BUSY"); return; }

    st_ch        = ch;
    st_period_ms = ms;
    st_next_ms   = HAL_GetTick();               /* primera muestra de inmediato */
    state        = ST_STREAM;
    usb_cmd_printf("OK ADC STREAM %u %lu\n", (unsigned)ch, (unsigned long)ms);
}

static void cmd_stop(int argc, char *argv[])
{
    (void)argv;
    if (argc != 2) { usb_cmd_err("BAD_ARGS"); return; }
    if (state == ST_CAPTURE) hw_block_stop();
    state = ST_IDLE;
    usb_cmd_send("OK ADC STOP\n");
}

static void cmd_block(int argc, char *argv[])
{
    uint8_t ch;
    uint32_t n, fs;
    if (argc != 5) { usb_cmd_err("BAD_ARGS"); return; }
    if (!parse_channel(argv[2], &ch)) { usb_cmd_err("BAD_CHANNEL"); return; }
    if (!parse_uint(argv[3], &n) || !is_pow2(n) ||
        n < ADC_BLOCK_N_MIN || n > ADC_BLOCK_N_MAX) {
        usb_cmd_err("BAD_N");
        return;
    }
    if (!parse_uint(argv[4], &fs) || fs < ADC_FS_MIN_HZ || fs > ADC_FS_MAX_HZ) {
        usb_cmd_err("BAD_FS");
        return;
    }
    if (state != ST_IDLE) { usb_cmd_err("BUSY"); return; }

    uint32_t div = (TIM2_CLK_HZ + fs / 2u) / fs;            /* ciclos de TIM2 por muestra */
    blk_n   = (uint16_t)n;
    blk_div = div;
    if (!hw_block_start(ch, blk_n, div)) { usb_cmd_err("ADC_FAIL"); return; }
    state = ST_CAPTURE;

    char fsr[24];
    format_fs(fsr, sizeof fsr, div);
    usb_cmd_printf("OK ADC BLOCK %u %u %s\n", (unsigned)ch, (unsigned)n, fsr);
}

void adc_cmd(int argc, char *argv[])
{
    if (argc < 2) { usb_cmd_err("BAD_ARGS"); return; }

    if      (strcmp(argv[1], "RD")     == 0) cmd_rd(argc, argv);
    else if (strcmp(argv[1], "STREAM") == 0) cmd_stream(argc, argv);
    else if (strcmp(argv[1], "STOP")   == 0) cmd_stop(argc, argv);
    else if (strcmp(argv[1], "BLOCK")  == 0) cmd_block(argc, argv);
    else                                     usb_cmd_err("BAD_SUBCMD");
}
