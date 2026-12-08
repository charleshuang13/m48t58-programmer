#ifndef BOARD_H
#define BOARD_H

#include "stm32f1xx_hal.h"

/* =====================================================================
 * M48T58 28P ZIF 接线  —— 与 hardware/wiring.svg 一一对应
 *
 *  ZIF 脚      信号        接到
 *  ---------------------------------------------------------------
 *   1          FT          PA8  (EXTI8 计数, 10k 上拉 3.3V)
 *   2          A12         PB4  (需关 JTAG)
 *   3..10      A7..A0      PA7..PA0
 *   11..13     DQ0..DQ2    PB8..PB10  (经 74LVC245A)
 *   14         VSS         GND
 *   15..19     DQ3..DQ7    PB11..PB15 (经 74LVC245A)
 *   20         E1 (/CE)    PB5  低有效
 *   21         A10         PB2
 *   22         G  (/OE)    PB6  低有效
 *   23         A11         PB3  (需关 JTAG)
 *   24         A9          PB1
 *   25         A8          PB0
 *   26         E2 (CE2)    5V   常高（高有效，固件不管）
 *   27         W  (/WE)    PB7  低有效
 *   28         VCC         5V
 *
 *  74LVC245A:  DIR=PA11 (高=写 A->B, 低=读 B->A)
 *              /OE=PA12 (低有效)
 *  UART1:      PA9=TX PA10=RX   115200 8N1
 *  LED:        PC13
 * ===================================================================== */

#define ZIF_E1_PORT    GPIOB
#define ZIF_E1_PIN     GPIO_PIN_5

#define ZIF_G_PORT     GPIOB
#define ZIF_G_PIN      GPIO_PIN_6

#define ZIF_W_PORT     GPIOB
#define ZIF_W_PIN      GPIO_PIN_7

#define BUF_DIR_PORT   GPIOA
#define BUF_DIR_PIN    GPIO_PIN_11

#define BUF_OE_PORT    GPIOA
#define BUF_OE_PIN     GPIO_PIN_12

#define FT_PORT        GPIOA
#define FT_PIN         GPIO_PIN_8

#define LED_PORT       GPIOC
#define LED_PIN        GPIO_PIN_13   /* 核心板自带的心跳灯，低电平点亮 */

#define ERR_LED_PORT   GPIOA
#define ERR_LED_PIN    GPIO_PIN_15   /* 板载红色指示灯：无芯片 / 出错 时常亮 */

#define MEM_SIZE       8192u
#define M48_RTC_BASE   0x1FF8u   /* 名字别叫 RTC_BASE，会和 CMSIS 的宏撞 */

#endif
