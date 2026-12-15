#include "board.h"
#include "bus.h"
#include "m48t58.h"
#include "proto.h"

UART_HandleTypeDef huart1;

volatile uint32_t ft_count;
static volatile uint32_t tim2_ovf;

static uint8_t  rx_byte;
static uint32_t err_off_tick;

void led_err_on(uint8_t on);
void led_err_blink(uint32_t ms);
void led_err_task(void);


static void SystemClock_Config(void);
static void GPIO_Init(void);
static void UART_Init(void);
static void tim2_init(void);


int main(void)
{
    /* app 链接在 0x08004000（前面 16KB 是串口升级 bootloader）。
     * Cube 的 SystemInit 在 main 之前把 VTOR 设成了 0x08000000，这里改回来，
     * 必须在 HAL_Init（会配置并开始用 SysTick）之前。 */
    SCB->VTOR = APP_BASE_ADDR;

    HAL_Init();
    SystemClock_Config();
    GPIO_Init();
    tim2_init();
    UART_Init();

    bus_init();
    proto_init();
    bus_idle();

    /* 上电自检：没插芯片或者芯片坏了，红灯常亮 */
    if (!chip_present()) {
        led_err_on(1);
    }

    HAL_UART_Receive_IT(&huart1, &rx_byte, 1);

    {
        uint32_t t = HAL_GetTick();
        while (1) {
            proto_poll();
            led_err_task();

            if (HAL_GetTick() - t >= 500u) {
                t = HAL_GetTick();
                HAL_GPIO_TogglePin(LED_PORT, LED_PIN);   /* 心跳 1Hz */
            }
        }
    }
}


/* ---- 错误指示灯：常亮 / 定时闪一下 ---- */
void led_err_on(uint8_t on)
{
    if (on) {
        ERR_LED_PORT->BRR = ERR_LED_PIN;       /* 低 = 亮 */
        err_off_tick = 0;
    } else {
        ERR_LED_PORT->BSRR = ERR_LED_PIN;
        err_off_tick = 0;
    }
}

void led_err_blink(uint32_t ms)
{
    ERR_LED_PORT->BRR = ERR_LED_PIN;
    err_off_tick = HAL_GetTick() + ms;
    if (err_off_tick == 0) err_off_tick = 1;
}

void led_err_task(void)
{
    if (err_off_tick && (int32_t)(HAL_GetTick() - err_off_tick) >= 0) {
        ERR_LED_PORT->BSRR = ERR_LED_PIN;
        err_off_tick = 0;
    }
}


/* 原来的粗测：200ms 门宽、只数上升沿 → 512Hz 下量化误差 ±0.4%（实测 510Hz）。
 * 保留给 CMD_SET_FT 的旧响应，高精度用下面的 ft_measure_precise。 */
uint32_t ft_measure_hz(uint16_t ms)
{
    uint32_t t0 = HAL_GetTick();
    uint32_t n;

    ft_count = 0;
    while ((HAL_GetTick() - t0) < ms) {
        __NOP();
    }
    n = ft_count;

    return (uint32_t)((uint64_t)n * 1000u / ms);
}


/* ---------------- 高精度 FT 测频：TIM2 1MHz 时基 ---------------- */
void TIM2_IRQHandler(void)
{
    if (TIM2->SR & TIM_SR_UIF) {
        TIM2->SR &= ~TIM_SR_UIF;
        tim2_ovf++;
    }
}


static void tim2_init(void)
{
    __HAL_RCC_TIM2_CLK_ENABLE();
    TIM2->CR1  = 0;
    TIM2->PSC  = 71u;            /* APB1=36MHz，TIM2CLK=72MHz，/72 = 1MHz */
    TIM2->ARR  = 0xFFFFu;
    TIM2->EGR  = TIM_EGR_UG;
    TIM2->SR   = 0;
    TIM2->DIER = TIM_DIER_UIE;   /* 65.536ms 溢出一次，ISR 里计溢出 */
    HAL_NVIC_SetPriority(TIM2_IRQn, 4, 0);
    HAL_NVIC_EnableIRQ(TIM2_IRQn);
}


static inline uint32_t tim2_now(void)
{
    return (tim2_ovf << 16) | (TIM2->CNT & 0xFFFFu);
}


/* 数 edges 个 FT 上升沿（对齐第一个沿做起点），返回用时 µs；0 = 没信号/超时。
 * 512 个沿 ≈ 1 秒；误差主要来自 8MHz HSE 晶振与中断延迟（几个 ppm 级）。 */
uint32_t ft_measure_precise(uint16_t edges, uint16_t *out_edges)
{
    uint32_t t0, t1, start;

    if (out_edges) *out_edges = 0;
    if (edges == 0) edges = 512;   /* 1 秒 */
    if (edges > 4000) edges = 4000;

    tim2_ovf  = 0;
    TIM2->CNT = 0;
    TIM2->SR  = 0;
    TIM2->CR1 |= TIM_CR1_CEN;

    /* 起点对齐到第一个上升沿 */
    ft_count = 0;
    start = HAL_GetTick();
    while (ft_count < 1u) {
        if (HAL_GetTick() - start > 3000u) {
            TIM2->CR1 &= ~TIM_CR1_CEN;
            return 0;
        }
    }
    t0 = tim2_now();
    ft_count = 0;
    start = HAL_GetTick();
    while (ft_count < edges) {
        if (HAL_GetTick() - start > 6000u) {
            TIM2->CR1 &= ~TIM_CR1_CEN;
            return 0;
        }
    }
    t1 = tim2_now();
    TIM2->CR1 &= ~TIM_CR1_CEN;

    if (out_edges) *out_edges = edges;
    return t1 - t0;
}


static void SystemClock_Config(void)
{
    RCC_OscInitTypeDef osc = {0};
    RCC_ClkInitTypeDef clk = {0};

    osc.OscillatorType  = RCC_OSCILLATORTYPE_HSE;
    osc.HSEState        = RCC_HSE_ON;
    osc.HSEPredivValue  = RCC_HSE_PREDIV_DIV1;
    osc.PLL.PLLState    = RCC_PLL_ON;
    osc.PLL.PLLSource   = RCC_PLLSOURCE_HSE;
    osc.PLL.PLLMUL      = RCC_PLL_MUL9;          /* 8M x 9 = 72MHz */

    if (HAL_RCC_OscConfig(&osc) != HAL_OK) {
        /* GD32 的 HSE 起振偏慢，起不来就退回内部 HSI：8/2 x 16 = 64MHz */
        osc.OscillatorType = RCC_OSCILLATORTYPE_HSI;
        osc.HSEState       = RCC_HSE_OFF;
        osc.HSIState       = RCC_HSI_ON;
        osc.HSICalibrationValue = RCC_HSICALIBRATION_DEFAULT;
        osc.PLL.PLLSource  = RCC_PLLSOURCE_HSI_DIV2;
        osc.PLL.PLLMUL     = RCC_PLL_MUL16;
        (void)HAL_RCC_OscConfig(&osc);
    }

    clk.ClockType      = RCC_CLOCKTYPE_HCLK | RCC_CLOCKTYPE_SYSCLK |
                         RCC_CLOCKTYPE_PCLK1 | RCC_CLOCKTYPE_PCLK2;
    clk.SYSCLKSource   = RCC_SYSCLKSOURCE_PLLCLK;
    clk.AHBCLKDivider  = RCC_SYSCLK_DIV1;
    clk.APB1CLKDivider = RCC_HCLK_DIV2;
    clk.APB2CLKDivider = RCC_HCLK_DIV1;
    (void)HAL_RCC_ClockConfig(&clk, FLASH_LATENCY_2);
}


static void GPIO_Init(void)
{
    GPIO_InitTypeDef g = {0};

    __HAL_RCC_GPIOA_CLK_ENABLE();
    __HAL_RCC_GPIOB_CLK_ENABLE();
    __HAL_RCC_GPIOC_CLK_ENABLE();
    __HAL_RCC_AFIO_CLK_ENABLE();

    /* PB3/PB4 是 JTDO / NJTRST，当普通 IO 用必须关 JTAG，保留 SWD */
    __HAL_AFIO_REMAP_SWJ_NOJTAG();

    /* PA15 = 错误指示灯，默认灭（高） */
    GPIOA->BSRR = ERR_LED_PIN;
    g.Pin   = ERR_LED_PIN;
    g.Mode  = GPIO_MODE_OUTPUT_PP;
    g.Pull  = GPIO_NOPULL;
    g.Speed = GPIO_SPEED_FREQ_LOW;
    HAL_GPIO_Init(ERR_LED_PORT, &g);

    /* PA8 = FT 输入，上升沿中断计数 */
    g.Pin  = FT_PIN;
    g.Mode = GPIO_MODE_IT_RISING;
    g.Pull = GPIO_NOPULL;
    HAL_GPIO_Init(FT_PORT, &g);

    HAL_NVIC_SetPriority(EXTI9_5_IRQn, 5, 0);
    HAL_NVIC_EnableIRQ(EXTI9_5_IRQn);
}


static void UART_Init(void)
{
    GPIO_InitTypeDef g = {0};

    __HAL_RCC_USART1_CLK_ENABLE();
    __HAL_RCC_GPIOA_CLK_ENABLE();

    g.Pin   = GPIO_PIN_9;              /* TX */
    g.Mode  = GPIO_MODE_AF_PP;
    g.Speed = GPIO_SPEED_FREQ_HIGH;
    HAL_GPIO_Init(GPIOA, &g);

    g.Pin  = GPIO_PIN_10;              /* RX */
    g.Mode = GPIO_MODE_INPUT;
    g.Pull = GPIO_PULLUP;
    HAL_GPIO_Init(GPIOA, &g);

    huart1.Instance          = USART1;
    huart1.Init.BaudRate     = 115200;  /* 72MHz 下只有 115200 是准的，别改 921600 */
    huart1.Init.WordLength   = UART_WORDLENGTH_8B;
    huart1.Init.StopBits     = UART_STOPBITS_1;
    huart1.Init.Parity       = UART_PARITY_NONE;
    huart1.Init.Mode         = UART_MODE_TX_RX;
    huart1.Init.HwFlowCtl    = UART_HWCONTROL_NONE;
    huart1.Init.OverSampling = UART_OVERSAMPLING_16;
    HAL_UART_Init(&huart1);

    HAL_NVIC_SetPriority(USART1_IRQn, 3, 0);
    HAL_NVIC_EnableIRQ(USART1_IRQn);
}


void USART1_IRQHandler(void)
{
    HAL_UART_IRQHandler(&huart1);
}


void HAL_UART_RxCpltCallback(UART_HandleTypeDef *huart)
{
    if (huart->Instance == USART1) {
        proto_rx_byte(rx_byte);
        HAL_UART_Receive_IT(&huart1, &rx_byte, 1);
    }
}


void HAL_UART_ErrorCallback(UART_HandleTypeDef *huart)
{
    if (huart->Instance == USART1) {
        __HAL_UART_CLEAR_OREFLAG(huart);
        HAL_UART_Receive_IT(&huart1, &rx_byte, 1);
    }
}


void EXTI9_5_IRQHandler(void)
{
    if (__HAL_GPIO_EXTI_GET_IT(FT_PIN) != RESET) {
        __HAL_GPIO_EXTI_CLEAR_IT(FT_PIN);
        ft_count++;
    }
}


void SysTick_Handler(void)
{
    HAL_IncTick();
}
