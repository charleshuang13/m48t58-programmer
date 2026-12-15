/* M48T58 编程器 串口升级 bootloader
 *
 * 占 0x08000000 ~ 0x08003FFF（16KB），app 在 0x08004000 ~ 0x0800FFFF（48KB）。
 * 串口 = CH340N <-> USART1 (PA9/PA10)，115200 8N1，帧格式与 app 完全一致：
 *   AA 55 LEN CMD PAYLOAD... CRC16_L CRC16_H
 *
 * 命令：
 *   0x01 PING        -> "M48T58-BOOT 1.0" + app_area_size(2, 大端)
 *   0x20 BCMD_INFO   -> app_base(4 LE) + app_size(4 LE) + "M48T58-BOOT 1.0"
 *   0x21 BCMD_ERASE  -> 擦除整个 app 区（48 页 x 1KB）
 *   0x22 BCMD_WRITE  -> payload = offset(4 LE) + data(<=64)，写到 APP_BASE+offset
 *   0x23 BCMD_FINISH -> payload = app_len(4 LE) + crc32(4 LE)，校验通过后跳 app
 * 其它命令 -> 错误 0xFF
 */

#include "stm32f1xx_hal.h"
#include "proto.h"
#include <string.h>

UART_HandleTypeDef huart1;

#define BKP_DR1_ADDR    0x40006C04u

#define BOOT_VER_STR    "M48T58-BOOT 1.0"

/* ---------- 时钟（与 app 一样：HSE 8M x 9 = 72MHz，失败退 HSI/2 x 16 = 64MHz） ---- */
static void SystemClock_Config(void)
{
    RCC_OscInitTypeDef osc = {0};
    RCC_ClkInitTypeDef clk = {0};

    osc.OscillatorType = RCC_OSCILLATORTYPE_HSE;
    osc.HSEState       = RCC_HSE_ON;
    osc.HSEPredivValue = RCC_HSE_PREDIV_DIV1;
    osc.PLL.PLLState   = RCC_PLL_ON;
    osc.PLL.PLLSource  = RCC_PLLSOURCE_HSE;
    osc.PLL.PLLMUL     = RCC_PLL_MUL9;

    if (HAL_RCC_OscConfig(&osc) != HAL_OK) {
        osc.OscillatorType  = RCC_OSCILLATORTYPE_HSI;
        osc.HSEState        = RCC_HSE_OFF;
        osc.HSIState        = RCC_HSI_ON;
        osc.HSICalibrationValue = RCC_HSICALIBRATION_DEFAULT;
        osc.PLL.PLLSource   = RCC_PLLSOURCE_HSI_DIV2;
        osc.PLL.PLLMUL      = RCC_PLL_MUL16;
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
    huart1.Init.BaudRate     = 115200;
    huart1.Init.WordLength   = UART_WORDLENGTH_8B;
    huart1.Init.StopBits     = UART_STOPBITS_1;
    huart1.Init.Parity       = UART_PARITY_NONE;
    huart1.Init.Mode         = UART_MODE_TX_RX;
    huart1.Init.HwFlowCtl    = UART_HWCONTROL_NONE;
    huart1.Init.OverSampling = UART_OVERSAMPLING_16;
    HAL_UART_Init(&huart1);
}


void SysTick_Handler(void)
{
    HAL_IncTick();
}


/* ---------- BKP_DR1 标记 ---------- */
static void bkp_unlock(void)
{
    __HAL_RCC_PWR_CLK_ENABLE();
    __HAL_RCC_BKP_CLK_ENABLE();
    PWR->CR |= PWR_CR_DBP;
}

static uint16_t bkp_get(void)
{
    return *(volatile uint16_t *)BKP_DR1_ADDR;
}

static void bkp_set(uint16_t v)
{
    *(volatile uint16_t *)BKP_DR1_ADDR = v;
}


/* ---------- 帧收发（轮询；格式与 app 相同） ---------- */
#define BOOT_MAX_PAYLOAD 68u
#define BOOT_MAX_LEN     (1u + BOOT_MAX_PAYLOAD)
#define BOOT_MAX_FRAME   (BOOT_MAX_LEN + 5u)

static uint8_t rx_frame[BOOT_MAX_FRAME];

static uint16_t crc16_calc(const uint8_t *data, uint16_t len)
{
    uint16_t crc = 0xFFFFu;
    uint16_t i;
    uint8_t  b;

    for (i = 0; i < len; i++) {
        crc ^= (uint16_t)((uint16_t)data[i] << 8);
        for (b = 0; b < 8; b++) {
            if (crc & 0x8000u) crc = (uint16_t)((crc << 1) ^ 0x1021u);
            else               crc = (uint16_t)(crc << 1);
        }
    }
    return crc;
}


static uint32_t crc32_calc(const uint8_t *p, uint32_t len)
{
    uint32_t crc = 0xFFFFFFFFu;
    uint8_t  b;

    while (len--) {
        crc ^= *p++;
        for (b = 0; b < 8; b++)
            crc = (crc >> 1) ^ (0xEDB88320u & (uint32_t)-(int32_t)(crc & 1u));
    }
    return ~crc;
}


static void uart_put(uint8_t b)
{
    while (!(USART1->SR & USART_SR_TXE)) { }
    USART1->DR = b;
}


static void send_rsp(uint8_t cmd, const uint8_t *payload, uint8_t len)
{
    uint8_t  hdr[4];
    uint16_t crc;
    uint8_t  i;

    if (len > BOOT_MAX_PAYLOAD) len = BOOT_MAX_PAYLOAD;

    hdr[0] = (uint8_t)PROTO_SOF1;
    hdr[1] = (uint8_t)PROTO_SOF2;
    hdr[2] = (uint8_t)(len + 1u);
    hdr[3] = cmd;

    /* CRC 覆盖 LEN+CMD+payload（hdr[2..3] + payload），与 app 的 send_rsp 一致 */
    /* 用临时缓冲拼在一起算 */
    {
        uint8_t body[BOOT_MAX_LEN];
        body[0] = hdr[2];
        body[1] = hdr[3];
        if (len) memcpy(&body[2], payload, len);
        crc = crc16_calc(body, (uint16_t)(2u + len));

        for (i = 0; i < 4; i++) uart_put(hdr[i]);
        for (i = 0; i < len; i++) uart_put(payload[i]);
        uart_put((uint8_t)(crc & 0xFFu));
        uart_put((uint8_t)(crc >> 8));
    }
}


static void send_err(uint8_t code)
{
    uint8_t p = code;
    send_rsp(RSP_ERR, &p, 1);
}


/* ---------- Flash 操作 ---------- */
static int flash_erase_app(void)
{
    FLASH_EraseInitTypeDef e;
    uint32_t err = 0;

    HAL_FLASH_Unlock();
    __HAL_FLASH_CLEAR_FLAG(FLASH_FLAG_EOP | FLASH_FLAG_PGERR | FLASH_FLAG_WRPERR);

    e.TypeErase   = FLASH_TYPEERASE_PAGES;
    e.PageAddress = APP_BASE_ADDR;
    e.NbPages     = (uint32_t)(APP_MAX_SIZE / 1024u);

    if (HAL_FLASHEx_Erase(&e, &err) != HAL_OK) {
        HAL_FLASH_Lock();
        return -1;
    }
    HAL_FLASH_Lock();
    return 0;
}


static int flash_write(uint32_t offset, const uint8_t *d, uint16_t len)
{
    uint32_t addr = APP_BASE_ADDR + offset;
    uint16_t i;
    int rc = 0;

    if ((offset & 1u) || (addr + len > APP_BASE_ADDR + APP_MAX_SIZE)) return -1;

    HAL_FLASH_Unlock();
    __HAL_FLASH_CLEAR_FLAG(FLASH_FLAG_EOP | FLASH_FLAG_PGERR | FLASH_FLAG_WRPERR);

    for (i = 0; i < len; i += 2) {
        uint16_t hw = d[i];
        if (i + 1 < len) hw |= (uint16_t)((uint16_t)d[i + 1] << 8);
        else             hw |= 0xFF00u;      /* 奇数长度尾字节补 FF */
        if (HAL_FLASH_Program(FLASH_TYPEPROGRAM_HALFWORD, addr + i, hw) != HAL_OK) {
            rc = -1;
            break;
        }
    }
    HAL_FLASH_Lock();
    return rc;
}


/* ---------- app 有效性 / 跳转 ---------- */
static int app_valid(void)
{
    uint32_t sp = *(volatile uint32_t *)APP_BASE_ADDR;
    uint32_t pc = *(volatile uint32_t *)(APP_BASE_ADDR + 4u);

    if (sp < 0x20000000u || sp > 0x20005000u) return 0;
    if ((pc & 0xFFFFFFFEu) < APP_BASE_ADDR ||
        (pc & 0xFFFFFFFEu) >= APP_BASE_ADDR + APP_MAX_SIZE) return 0;
    return 1;
}


static void jump_to_app(void)
{
    uint32_t sp = *(volatile uint32_t *)APP_BASE_ADDR;
    uint32_t pc = *(volatile uint32_t *)(APP_BASE_ADDR + 4u);
    uint32_t i;

    /* 关掉 bootloader 用过的中断/外设，别带进 app */
    __disable_irq();
    USART1->CR1 = 0;
    SysTick->CTRL = 0;
    SysTick->LOAD = 0;
    SysTick->VAL  = 0;
    SCB->ICSR = SCB_ICSR_PENDSTCLR_Msk;
    for (i = 0; i < 8u; i++) {
        NVIC->ICER[i] = 0xFFFFFFFFu;
        NVIC->ICPR[i] = 0xFFFFFFFFu;
    }

    __set_MSP(sp);
    SCB->VTOR = APP_BASE_ADDR;
    __set_PRIMASK(0);
    ((void (*)(void))(pc | 1u))();   /* Thumb 位 */
    while (1) { }
}


/* ---------- 命令处理 ---------- */
static void handle_frame(void)
{
    uint8_t        cmd  = rx_frame[3];
    const uint8_t *p    = &rx_frame[4];
    uint8_t        plen = (uint8_t)(rx_frame[2] - 1u);
    uint8_t        rsp[BOOT_MAX_PAYLOAD];

    switch (cmd) {

    case CMD_PING: {
        const char *s = BOOT_VER_STR;
        uint8_t n = (uint8_t)strlen(s);
        memcpy(rsp, s, n);
        rsp[n]     = (uint8_t)((APP_MAX_SIZE >> 8) & 0xFFu);
        rsp[n + 1] = (uint8_t)(APP_MAX_SIZE & 0xFFu);
        send_rsp(RSP_OK(CMD_PING), rsp, (uint8_t)(n + 2));
        break;
    }

    case BCMD_INFO: {
        uint8_t n = (uint8_t)strlen(BOOT_VER_STR);
        rsp[0] = (uint8_t)(APP_BASE_ADDR & 0xFFu);
        rsp[1] = (uint8_t)((APP_BASE_ADDR >> 8) & 0xFFu);
        rsp[2] = (uint8_t)((APP_BASE_ADDR >> 16) & 0xFFu);
        rsp[3] = (uint8_t)((APP_BASE_ADDR >> 24) & 0xFFu);
        rsp[4] = (uint8_t)(APP_MAX_SIZE & 0xFFu);
        rsp[5] = (uint8_t)((APP_MAX_SIZE >> 8) & 0xFFu);
        rsp[6] = (uint8_t)((APP_MAX_SIZE >> 16) & 0xFFu);
        rsp[7] = (uint8_t)((APP_MAX_SIZE >> 24) & 0xFFu);
        memcpy(&rsp[8], BOOT_VER_STR, n);
        send_rsp(RSP_OK(BCMD_INFO), rsp, (uint8_t)(8 + n));
        break;
    }

    case BCMD_ERASE: {
        if (flash_erase_app() != 0) send_err(4);
        else send_rsp(RSP_OK(BCMD_ERASE), 0, 0);
        break;
    }

    case BCMD_WRITE: {
        uint32_t offset;
        uint16_t len;

        if (plen < 5) { send_err(1); break; }
        offset = (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
                 ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
        len = (uint16_t)(plen - 4u);
        if (len > 64u || (offset & 1u) || offset + len > APP_MAX_SIZE) { send_err(2); break; }
        if (flash_write(offset, &p[4], len) != 0) send_err(4);
        else send_rsp(RSP_OK(BCMD_WRITE), 0, 0);
        break;
    }

    case BCMD_FINISH: {
        uint32_t len, crc_exp, crc_got;
        const uint8_t *app = (const uint8_t *)APP_BASE_ADDR;

        if (plen < 8) { send_err(1); break; }
        len     = (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
                  ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
        crc_exp = (uint32_t)p[4] | ((uint32_t)p[5] << 8) |
                  ((uint32_t)p[6] << 16) | ((uint32_t)p[7] << 24);
        if (len == 0u || len > APP_MAX_SIZE) { send_err(2); break; }

        crc_got = crc32_calc(app, len);
        if (crc_got != crc_exp) { send_err(3); break; }

        send_rsp(RSP_OK(BCMD_FINISH), 0, 0);
        HAL_Delay(20);               /* 等回包发完 */
        bkp_set(0);                  /* 清升级标记 */
        jump_to_app();
        break;
    }

    default:
        send_err(0xFF);
        break;
    }
}


/* 喂进来一个字节到帧状态机，凑齐一帧返回 1 */
static int rx_byte(uint8_t b)
{
    static uint8_t st;
    static uint8_t cnt;

    switch (st) {
    case 0:
        if (b == PROTO_SOF1) { rx_frame[0] = b; st = 1; }
        break;
    case 1:
        if (b == PROTO_SOF2)      { rx_frame[1] = b; st = 2; }
        else if (b == PROTO_SOF1) { st = 1; }
        else                      { st = 0; }
        break;
    case 2:
        if (b == 0u || b > BOOT_MAX_LEN) { st = 0; break; }
        rx_frame[2] = b;
        cnt = 0;
        st = 3;
        break;
    case 3:
        rx_frame[3 + cnt] = b;
        cnt++;
        if (cnt >= rx_frame[2]) st = 4;
        break;
    case 4:
        rx_frame[3 + rx_frame[2]] = b;      /* CRC 低 */
        st = 5;
        break;
    case 5: {
        uint16_t calc, got;
        rx_frame[4 + rx_frame[2]] = b;      /* CRC 高 */
        calc = crc16_calc(&rx_frame[2], (uint16_t)(1u + rx_frame[2]));
        got  = (uint16_t)(rx_frame[3 + rx_frame[2]] |
                          ((uint16_t)rx_frame[4 + rx_frame[2]] << 8));
        st = 0;
        return (calc == got) ? 1 : 0;
    }
    default:
        st = 0;
        break;
    }
    return 0;
}


int main(void)
{
    HAL_Init();
    SystemClock_Config();
    bkp_unlock();
    UART_Init();

    /* 没升级请求且 app 有效 → 直接跳 app */
    if (bkp_get() != (uint16_t)BOOT_MAGIC && app_valid()) {
        jump_to_app();
    }

    /* boot 模式：等串口命令 */
    {
        uint8_t b;
        while (1) {
            if (USART1->SR & USART_SR_RXNE) {
                b = (uint8_t)(USART1->DR & 0xFFu);
                if (rx_byte(b)) {
                    handle_frame();     /* 处理完立刻回包 */
                }
            }
            /* 清掉可能的溢出/帧错误（读 SR 再读 DR 已读，这里写 ICR 不需要，F1 用 SR 序列） */
        }
    }
}
