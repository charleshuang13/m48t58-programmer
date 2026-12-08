#include "board.h"
#include "bus.h"
#include "m48t58.h"
#include "proto.h"

UART_HandleTypeDef huart1;

volatile uint32_t ft_count;

static uint8_t  rx_byte;
static uint32_t err_off_tick;

void led_err_on(uint8_t on);
void led_err_blink(uint32_t ms);
void led_err_task(void);


static void SystemClock_Config(void);
static void GPIO_Init(void);
static void UART_Init(void);


int main(void)
{
    HAL_Init();
    SystemClock_Config();
    GPIO_Init();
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
