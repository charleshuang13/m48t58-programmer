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

int     chip_present(void);
uint8_t rtc_bcd_valid(const rtc_t *r);

uint32_t ft_measure_hz(uint16_t ms);

#endif
