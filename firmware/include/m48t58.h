#ifndef M48T58_H
#define M48T58_H

#include <stdint.h>

typedef struct {
    uint8_t ctrl;   /* 1FF8: W | R | S | Calibration[4:0] */
    uint8_t sec;    /* 1FF9: ST | 10sec | sec   (BCD)   */
    uint8_t min;    /* 1FFA                              */
    uint8_t hour;   /* 1FFB                              */
    uint8_t day;    /* 1FFC: 0 | FT | CEB | CB | 0 | day */
    uint8_t date;   /* 1FFD: BLE | BL | 10date | date    */
    uint8_t month;  /* 1FFE                              */
    uint8_t year;   /* 1FFF                              */
} rtc_t;

#define CTRL_W   0x80u
#define CTRL_R   0x40u
#define CTRL_S   0x20u

void    rtc_read(rtc_t *r);
void    rtc_write(const rtc_t *r);

void    rtc_start(void);
void    rtc_stop(void);
void    rtc_ft_enable(uint8_t on);
void    rtc_set_ble(void);
uint8_t rtc_flag_bl(void);
uint8_t rtc_get_cal(void);            /* 控制寄存器低 6 位：S<<5 | cal(5bit) */
void    rtc_set_cal(uint8_t v6);      /* 只改 S 位和 5 位校准值，W/R 保持 0 */

uint32_t ft_measure_precise(uint16_t edges, uint16_t *out_edges);  /* 1MHz 时基，返回用时 µs */

int     chip_present(void);
uint8_t rtc_bcd_valid(const rtc_t *r);

uint32_t ft_measure_hz(uint16_t ms);

#endif
