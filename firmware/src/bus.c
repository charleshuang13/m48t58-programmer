#include "bus.h"
#include "board.h"

/* ============================================================
 * M48T58 并行总线驱动
 *
 * 地址 A0-A7  -> PA0-PA7       (BSRR 低 8 位)
 * 地址 A8-A12 -> PB0-PB4
 * 数据 DQ0-7  -> PB8-PB15      经 74LVC245A
 * E1 /CE PB5, G /OE PB6, W /WE PB7   都是低有效
 * 245: DIR=PA11 (1=写 A->B), /OE=PA12 (低有效)
 *
 * 全部用 BSRR/BRR 寄存器直接操作，不用 HAL_GPIO_WritePin
 * （72MHz 下一次 HAL 调用 ~150ns，直接写 BSRR 只要 ~15ns）
 * ============================================================ */

#define DATA_IN_FLOAT()   do { GPIOB->CRH = 0x44444444u; } while (0)   /* PB8..PB15 输入浮空 */
#define DATA_OUT_PP()     do { GPIOB->CRH = 0x33333333u; } while (0)   /* PB8..PB15 推挽 50MHz */

#define E1_LOW()          do { GPIOB->BRR  = ZIF_E1_PIN; } while (0)
#define E1_HIGH()         do { GPIOB->BSRR = ZIF_E1_PIN; } while (0)
#define G_LOW()           do { GPIOB->BRR  = ZIF_G_PIN;  } while (0)
#define G_HIGH()          do { GPIOB->BSRR = ZIF_G_PIN;  } while (0)
#define W_LOW()           do { GPIOB->BRR  = ZIF_W_PIN;  } while (0)
#define W_HIGH()          do { GPIOB->BSRR = ZIF_W_PIN;  } while (0)

#define NOP4()            do { __NOP(); __NOP(); __NOP(); __NOP(); } while (0)
#define NOP8()            do { NOP4(); NOP4(); } while (0)


static inline void addr_set(uint16_t a)
{
    uint32_t lo = (uint32_t)(a & 0xFFu);
    uint32_t hi = (uint32_t)((a >> 8) & 0x1Fu);

    GPIOA->BSRR = lo | ((~lo & 0xFFu) << 16);
    GPIOB->BSRR = hi | ((~hi & 0x1Fu) << 16);
}

static inline void data_put(uint8_t d)
{
    /* 置位 bit8..15，复位 bit24..31 */
    GPIOB->BSRR = ((uint32_t)d << 8) | ((uint32_t)(~d & 0xFFu) << 24);
}

static inline uint8_t data_get(void)
{
    return (uint8_t)((GPIOB->IDR >> 8) & 0xFFu);
}


void bus_init(void)
{
    GPIO_InitTypeDef g = {0};

    __HAL_RCC_GPIOA_CLK_ENABLE();
    __HAL_RCC_GPIOB_CLK_ENABLE();
    __HAL_RCC_GPIOC_CLK_ENABLE();

    /* 关键顺序：先把 ODR 预置成"非选中"电平，再切输出模式。
     * 否则 GPIO 一配成输出就是低电平，E1/G/W 同时为低 = 误写。 */
    GPIOB->BSRR = ZIF_E1_PIN | ZIF_G_PIN | ZIF_W_PIN;
    GPIOA->BSRR = BUF_OE_PIN;      /* 245 /OE = 1  高阻 */
    GPIOA->BRR  = BUF_DIR_PIN;     /* DIR   = 0    读方向 */

    /* PA0..PA7 地址 */
    g.Pin   = GPIO_PIN_0 | GPIO_PIN_1 | GPIO_PIN_2 | GPIO_PIN_3 |
              GPIO_PIN_4 | GPIO_PIN_5 | GPIO_PIN_6 | GPIO_PIN_7;
    g.Mode  = GPIO_MODE_OUTPUT_PP;
    g.Pull  = GPIO_NOPULL;
    g.Speed = GPIO_SPEED_FREQ_HIGH;
    HAL_GPIO_Init(GPIOA, &g);

    /* PB0..PB7 : A8..A12 + E1/G/W */
    g.Pin = GPIO_PIN_0 | GPIO_PIN_1 | GPIO_PIN_2 | GPIO_PIN_3 |
            GPIO_PIN_4 | ZIF_E1_PIN | ZIF_G_PIN | ZIF_W_PIN;
    HAL_GPIO_Init(GPIOB, &g);

    /* PB8..PB15 数据总线，先做输入 */
    g.Pin  = GPIO_PIN_8 | GPIO_PIN_9 | GPIO_PIN_10 | GPIO_PIN_11 |
             GPIO_PIN_12 | GPIO_PIN_13 | GPIO_PIN_14 | GPIO_PIN_15;
    g.Mode = GPIO_MODE_INPUT;
    HAL_GPIO_Init(GPIOB, &g);

    /* 245 控制脚 */
    g.Pin  = BUF_DIR_PIN | BUF_OE_PIN;
    g.Mode = GPIO_MODE_OUTPUT_PP;
    HAL_GPIO_Init(GPIOA, &g);
    GPIOA->BSRR = BUF_OE_PIN;

    /* LED */
    g.Pin  = LED_PIN;
    g.Mode = GPIO_MODE_OUTPUT_PP;
    HAL_GPIO_Init(GPIOC, &g);
    GPIOA->BSRR = 0;
    GPIOC->BSRR = LED_PIN;         /* 高 = 灭 */
}


void bus_idle(void)
{
    E1_HIGH();
    G_HIGH();
    W_HIGH();
    GPIOA->BSRR = BUF_OE_PIN;      /* 245 关掉输出 */
    DATA_IN_FLOAT();
}


static inline void prep_read(void)
{
    GPIOA->BSRR = BUF_OE_PIN;      /* 先禁用，避免换向撞车 */
    GPIOA->BRR  = BUF_DIR_PIN;     /* B -> A */
    DATA_IN_FLOAT();
    W_HIGH();
    G_HIGH();
    GPIOA->BRR  = BUF_OE_PIN;
}

static inline void prep_write(void)
{
    GPIOA->BSRR = BUF_OE_PIN;
    GPIOA->BSRR = BUF_DIR_PIN;     /* A -> B */
    DATA_OUT_PP();
    GPIOA->BRR  = BUF_OE_PIN;
}


uint8_t bus_read(uint16_t addr)
{
    uint8_t d;

    prep_read();
    addr_set(addr);
    E1_LOW();
    G_LOW();
    NOP4();                        /* tAVQV = 70ns，留足 */
    d = data_get();
    G_HIGH();
    E1_HIGH();
    bus_idle();
    return d;
}


void bus_write(uint16_t addr, uint8_t data)
{
    prep_write();
    G_HIGH();                      /* 写周期 G 必须是高 */
    addr_set(addr);
    data_put(data);
    E1_LOW();
    W_LOW();
    NOP8();                        /* 写脉冲 >= 45ns */
    W_HIGH();
    E1_HIGH();
    bus_idle();
}


void bus_read_block(uint16_t addr, uint8_t *buf, uint16_t len)
{
    uint16_t i;

    prep_read();
    for (i = 0; i < len; i++) {
        addr_set((uint16_t)(addr + i));
        E1_LOW();
        G_LOW();
        NOP4();
        buf[i] = data_get();
        G_HIGH();
        E1_HIGH();
    }
    bus_idle();
}


void bus_write_block(uint16_t addr, const uint8_t *buf, uint16_t len)
{
    uint16_t i;

    prep_write();
    G_HIGH();
    for (i = 0; i < len; i++) {
        addr_set((uint16_t)(addr + i));
        data_put(buf[i]);
        E1_LOW();
        W_LOW();
        NOP8();
        W_HIGH();
        E1_HIGH();
    }
    bus_idle();
}
