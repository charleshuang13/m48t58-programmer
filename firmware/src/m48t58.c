#include "m48t58.h"
#include "bus.h"
#include "board.h"

#define RTC_CTRL   0x1FF8u
#define RTC_SEC    0x1FF9u
#define RTC_MIN    0x1FFAu
#define RTC_HOUR   0x1FFBu
#define RTC_DAY    0x1FFCu
#define RTC_DATE   0x1FFDu
#define RTC_MONTH  0x1FFEu
#define RTC_YEAR   0x1FFFu

/* 1FFC 的 D6 = FT，1FFD 的 D7 = BLE / D6 = BL */
#define BIT_FT     0x40u
#define BIT_BLE    0x80u
#define BIT_BL     0x40u
#define BIT_ST     0x80u


void rtc_read(rtc_t *r)
{
    uint8_t ctrl = bus_read(RTC_CTRL);

    /* 置 R=1 冻结镜像，保证 8 个字节是同一时刻 */
    bus_write(RTC_CTRL, (uint8_t)((ctrl & ~CTRL_W) | CTRL_R));

    r->ctrl  = ctrl;
    r->sec   = bus_read(RTC_SEC);
    r->min   = bus_read(RTC_MIN);
    r->hour  = bus_read(RTC_HOUR);
    r->day   = bus_read(RTC_DAY);
    r->date  = bus_read(RTC_DATE);
    r->month = bus_read(RTC_MONTH);
    r->year  = bus_read(RTC_YEAR);

    bus_write(RTC_CTRL, (uint8_t)(ctrl & ~(CTRL_W | CTRL_R)));
}


void rtc_write(const rtc_t *r)
{
    uint8_t ctrl = bus_read(RTC_CTRL);

    /* 置 W=1，写期间保持校准位 S/D4..D0 原值 */
    bus_write(RTC_CTRL, (uint8_t)((ctrl & ~(CTRL_W | CTRL_R)) | CTRL_W));

    bus_write(RTC_SEC,   r->sec);
    bus_write(RTC_MIN,   r->min);
    bus_write(RTC_HOUR,  r->hour);
    bus_write(RTC_DAY,   r->day);
    bus_write(RTC_DATE,  r->date);
    bus_write(RTC_MONTH, r->month);
    bus_write(RTC_YEAR,  r->year);

    /* 清 W，写入的值 1 秒内生效 */
    bus_write(RTC_CTRL, (uint8_t)(ctrl & ~(CTRL_W | CTRL_R)));
}


void rtc_start(void)
{
    uint8_t s = bus_read(RTC_SEC);
    bus_write(RTC_SEC, (uint8_t)(s & ~BIT_ST));
}


void rtc_stop(void)
{
    uint8_t s = bus_read(RTC_SEC);
    bus_write(RTC_SEC, (uint8_t)(s | BIT_ST));
}


void rtc_ft_enable(uint8_t on)
{
    uint8_t ctrl = bus_read(RTC_CTRL);
    uint8_t d;

    bus_write(RTC_CTRL, (uint8_t)((ctrl & ~(CTRL_W | CTRL_R)) | CTRL_W));
    d = bus_read(RTC_DAY);
    if (on) d |= BIT_FT;
    else    d &= (uint8_t)~BIT_FT;
    bus_write(RTC_DAY, d);
    bus_write(RTC_CTRL, (uint8_t)(ctrl & ~(CTRL_W | CTRL_R)));
}


void rtc_set_ble(void)
{
    uint8_t d = bus_read(RTC_DATE);
    bus_write(RTC_DATE, (uint8_t)(d | BIT_BLE));
}


uint8_t rtc_flag_bl(void)
{
    uint8_t d = bus_read(RTC_DATE);
    return (d & BIT_BL) ? 1u : 0u;
}


uint8_t rtc_get_cal(void)
{
    return (uint8_t)(bus_read(RTC_CTRL) & 0x3Fu);
}


void rtc_set_cal(uint8_t v6)
{
    /* 控制寄存器 D7=W D6=R 写 0（保持正常读写），D5=S，D4..D0=校准值。
     * 写控制寄存器本身不需要 W=1（datasheet 6.4）。 */
    bus_write(RTC_CTRL, (uint8_t)(v6 & 0x3Fu));
}


/* 各寄存器的高位不是数据，必须按 datasheet Table 11 逐位掩掉再判：
 *   sec  : D7=ST   D6-D4=10s
 *   min  :         D6-D4=10m
 *   hour :         D5-D4=10h
 *   day  : D6=FT D5=CEB D4=CB D3=0 D2-D0=day
 *   date : D7=BLE D6=BL  D5-D4=10d
 *   month:         D4=10M
 *   year :         D7-D4=10y
 */
uint8_t rtc_bcd_valid(const rtc_t *r)
{
    uint8_t t, o;

    t = (uint8_t)((r->sec >> 4) & 0x07); o = (uint8_t)(r->sec & 0x0F);
    if (t > 5 || o > 9) return 0;

    t = (uint8_t)((r->min >> 4) & 0x07); o = (uint8_t)(r->min & 0x0F);
    if (t > 5 || o > 9) return 0;

    t = (uint8_t)((r->hour >> 4) & 0x03); o = (uint8_t)(r->hour & 0x0F);
    if (o > 9 || (uint8_t)(t * 10 + o) > 23) return 0;

    if ((r->day & 0x07) < 1 || (r->day & 0x07) > 7) return 0;

    t = (uint8_t)((r->date >> 4) & 0x03); o = (uint8_t)(r->date & 0x0F);
    if (o > 9 || (uint8_t)(t * 10 + o) < 1 || (uint8_t)(t * 10 + o) > 31) return 0;

    t = (uint8_t)((r->month >> 4) & 0x01); o = (uint8_t)(r->month & 0x0F);
    if (o > 9 || (uint8_t)(t * 10 + o) < 1 || (uint8_t)(t * 10 + o) > 12) return 0;

    t = (uint8_t)((r->year >> 4) & 0x0F); o = (uint8_t)(r->year & 0x0F);
    if (t > 9 || o > 9) return 0;

    return 1;
}


int chip_present(void)
{
    rtc_t r;

    rtc_read(&r);

    if (!rtc_bcd_valid(&r)) return 0;

    /* 年份不是 00（空片常见 00），月份有效已经基本排除空座 */
    return 1;
}
