#include "proto.h"
#include "board.h"
#include "bus.h"
#include "m48t58.h"
#include <string.h>

extern UART_HandleTypeDef huart1;
extern volatile uint32_t  ft_count;

void led_err_on(uint8_t on);
void led_err_blink(uint32_t ms);

/* ---- 接收状态机 ---- */
static uint8_t  rx_state;
static uint8_t  rx_len;
static uint8_t  rx_cnt;
static uint8_t  rx_frame[PROTO_MAX_FRAME];
static volatile uint8_t frame_ready;

/* ---- 最近一次测频结果（GET_STATUS 直接给，不阻塞） ---- */
static uint32_t ft_last_hz;

/* ---- 串口升级标记：BKP_DR1（备份域寄存器，软复位不丢，断电清零） ---- */
#define BKP_DR1_ADDR   0x40006C04u

static void bkp_set_magic(uint16_t v)
{
    __HAL_RCC_PWR_CLK_ENABLE();
    __HAL_RCC_BKP_CLK_ENABLE();
    PWR->CR |= PWR_CR_DBP;      /* 允许写备份域 */
    *(volatile uint16_t *)BKP_DR1_ADDR = v;
}


uint16_t crc16_ccitt(const uint8_t *data, uint16_t len)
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


void proto_init(void)
{
    rx_state = 0;
    rx_cnt   = 0;
    frame_ready = 0;
    ft_last_hz = 0;
}


void proto_rx_byte(uint8_t b)
{
    if (frame_ready) return;          /* 上一帧还没处理完，丢掉 */

    switch (rx_state) {
    case 0:
        if (b == PROTO_SOF1) { rx_frame[0] = b; rx_state = 1; }
        break;

    case 1:
        if (b == PROTO_SOF2)      { rx_frame[1] = b; rx_state = 2; }
        else if (b == PROTO_SOF1) { rx_state = 1; }
        else                      { rx_state = 0; }
        break;

    case 2:
        if (b == 0u || b > PROTO_MAX_LEN) { rx_state = 0; break; }
        rx_len = b;
        rx_frame[2] = b;
        rx_cnt = 0;
        rx_state = 3;
        break;

    case 3:
        rx_frame[3 + rx_cnt] = b;
        rx_cnt++;
        if (rx_cnt >= rx_len) rx_state = 4;
        break;

    case 4:
        rx_frame[3 + rx_len] = b;
        rx_state = 5;
        break;

    case 5:
        rx_frame[4 + rx_len] = b;
        {
            uint16_t calc = crc16_ccitt(&rx_frame[2], (uint16_t)(1u + rx_len));
            uint16_t got  = (uint16_t)(rx_frame[3 + rx_len] |
                                       ((uint16_t)rx_frame[4 + rx_len] << 8));
            if (calc == got) frame_ready = 1;
        }
        rx_state = 0;
        break;

    default:
        rx_state = 0;
        break;
    }
}


static void send_rsp(uint8_t cmd, const uint8_t *payload, uint8_t len)
{
    uint8_t  buf[PROTO_MAX_FRAME];
    uint16_t crc;

    if (len > PROTO_MAX_PAYLOAD) len = PROTO_MAX_PAYLOAD;

    buf[0] = PROTO_SOF1;
    buf[1] = PROTO_SOF2;
    buf[2] = (uint8_t)(len + 1u);
    buf[3] = cmd;
    if (len) memcpy(&buf[4], payload, len);

    /* CRC 覆盖 长度字段(1) + cmd(1) + payload(len) = 2+len 字节。
       原来写的是 1+len，少算 payload 最后一个字节，上位机永远校验不过。 */
    crc = crc16_ccitt(&buf[2], (uint16_t)(2u + len));
    buf[4 + len] = (uint8_t)(crc & 0xFFu);
    buf[5 + len] = (uint8_t)(crc >> 8);

    HAL_UART_Transmit(&huart1, buf, (uint16_t)(6u + len), 300);
}


static void send_err(uint8_t code)
{
    uint8_t p = code;
    led_err_blink(600);
    send_rsp(RSP_ERR, &p, 1);
}


static void handle_frame(void)
{
    uint8_t        cmd  = rx_frame[3];
    const uint8_t *p    = &rx_frame[4];
    uint8_t        plen = (uint8_t)(rx_len - 1u);
    uint8_t        rsp[PROTO_MAX_PAYLOAD];

    switch (cmd) {

    case CMD_PING: {
        const char *s = "M48T58-PGM " FW_VERSION;
        uint8_t n = (uint8_t)strlen(s);
        memcpy(rsp, s, n);
        rsp[n]     = (uint8_t)(MEM_SIZE >> 8);
        rsp[n + 1] = (uint8_t)(MEM_SIZE & 0xFF);
        send_rsp(RSP_OK(CMD_PING), rsp, (uint8_t)(n + 2));
        break;
    }

    case CMD_READ_MEM: {
        uint16_t addr, len;
        if (plen < 4) { send_err(1); break; }
        addr = (uint16_t)(((uint16_t)p[0] << 8) | p[1]);
        len  = (uint16_t)(((uint16_t)p[2] << 8) | p[3]);
        if (len > PROTO_MAX_PAYLOAD) len = PROTO_MAX_PAYLOAD;
        if ((uint32_t)addr + len > MEM_SIZE) { send_err(2); break; }
        bus_read_block(addr, rsp, len);
        send_rsp(RSP_OK(CMD_READ_MEM), rsp, (uint8_t)len);
        break;
    }

    case CMD_WRITE_MEM: {
        uint16_t addr, len;
        if (plen < 4) { send_err(1); break; }
        addr = (uint16_t)(((uint16_t)p[0] << 8) | p[1]);
        len  = (uint16_t)(((uint16_t)p[2] << 8) | p[3]);
        if (len > PROTO_MAX_PAYLOAD || plen < 4u + len) { send_err(1); break; }
        if ((uint32_t)addr + len > MEM_SIZE) { send_err(2); break; }
        bus_write_block(addr, &p[4], len);
        rsp[0] = (uint8_t)(len >> 8);
        rsp[1] = (uint8_t)(len & 0xFF);
        send_rsp(RSP_OK(CMD_WRITE_MEM), rsp, 2);
        break;
    }

    case CMD_VERIFY: {
        uint16_t addr, len, i, diff = 0;
        uint8_t  tmp[PROTO_MAX_PAYLOAD];
        if (plen < 4) { send_err(1); break; }
        addr = (uint16_t)(((uint16_t)p[0] << 8) | p[1]);
        len  = (uint16_t)(((uint16_t)p[2] << 8) | p[3]);
        if (len > PROTO_MAX_PAYLOAD || plen < 4u + len) { send_err(1); break; }
        if ((uint32_t)addr + len > MEM_SIZE) { send_err(2); break; }
        bus_read_block(addr, tmp, len);
        for (i = 0; i < len; i++) if (tmp[i] != p[4 + i]) diff++;
        rsp[0] = (uint8_t)(diff >> 8);
        rsp[1] = (uint8_t)(diff & 0xFF);
        send_rsp(RSP_OK(CMD_VERIFY), rsp, 2);
        break;
    }

    case CMD_READ_RTC: {
        rtc_t r;
        rtc_read(&r);
        rsp[0] = r.ctrl;  rsp[1] = r.sec;   rsp[2] = r.min;  rsp[3] = r.hour;
        rsp[4] = r.day;   rsp[5] = r.date;  rsp[6] = r.month; rsp[7] = r.year;
        send_rsp(RSP_OK(CMD_READ_RTC), rsp, 8);
        break;
    }

    case CMD_WRITE_RTC: {
        rtc_t r;
        /* payload = sec, min, hour, day, date, month, year （7 字节，都是 BCD）
         * 控制寄存器在现场重读，避免把校准位覆盖掉 */
        if (plen < 7) { send_err(1); break; }
        r.ctrl  = 0;
        r.sec   = p[0];  r.min = p[1]; r.hour = p[2];
        r.day   = p[3];  r.date = p[4]; r.month = p[5]; r.year = p[6];
        rtc_write(&r);
        send_rsp(RSP_OK(CMD_WRITE_RTC), 0, 0);
        break;
    }

    case CMD_GET_STATUS: {
        rtc_t   r;
        uint8_t flags = 0;

        rtc_read(&r);
        if (rtc_bcd_valid(&r))  flags |= 0x08u;
        if (flags & 0x08u)      flags |= 0x01u;   /* 时间合法 = 芯片在位 */
        if (r.sec & 0x80u)      { /* ST=1 停振 */ }
        else                    flags |= 0x04u;
        if (r.date & 0x40u)     flags |= 0x02u;   /* BL 电池低 */

        rsp[0] = flags;
        rsp[1] = (uint8_t)(ft_last_hz & 0xFF);
        rsp[2] = (uint8_t)((ft_last_hz >> 8) & 0xFF);
        rsp[3] = (uint8_t)((ft_last_hz >> 16) & 0xFF);
        rsp[4] = (uint8_t)((ft_last_hz >> 24) & 0xFF);
        send_rsp(RSP_OK(CMD_GET_STATUS), rsp, 5);
        break;
    }

    case CMD_SET_FT: {
        if (plen < 1) { send_err(1); break; }
        rtc_ft_enable(p[0] ? 1u : 0u);
        if (p[0]) { rtc_start(); ft_last_hz = ft_measure_hz(200); }
        {
            uint8_t hz[4];
            hz[0] = (uint8_t)(ft_last_hz & 0xFF);
            hz[1] = (uint8_t)((ft_last_hz >> 8) & 0xFF);
            hz[2] = (uint8_t)((ft_last_hz >> 16) & 0xFF);
            hz[3] = (uint8_t)((ft_last_hz >> 24) & 0xFF);
            send_rsp(RSP_OK(CMD_SET_FT), hz, 4);
        }
        break;
    }

    case CMD_SET_STOP: {
        if (plen < 1) { send_err(1); break; }
        if (p[0]) rtc_stop(); else rtc_start();
        send_rsp(RSP_OK(CMD_SET_STOP), 0, 0);
        break;
    }

    case CMD_SET_BLE: {
        rtc_set_ble();
        send_rsp(RSP_OK(CMD_SET_BLE), 0, 0);
        break;
    }

    case CMD_CHIP_CHECK: {
        rtc_t r;
        rtc_read(&r);
        rsp[0] = chip_present() ? 1u : 0u;
        rsp[1] = rtc_bcd_valid(&r) ? 1u : 0u;
        rsp[2] = r.sec;  rsp[3] = r.min; rsp[4] = r.hour;
        send_rsp(RSP_OK(CMD_CHIP_CHECK), rsp, 5);
        break;
    }

    case CMD_FT_PRECISE: {
        uint16_t edges = 0;
        uint32_t us;
        rtc_ft_enable(1);
        rtc_start();
        HAL_Delay(5);              /* 等 FT 输出稳定 */
        us = ft_measure_precise(512, &edges);   /* ≈1 秒测 512 个上升沿 */
        rtc_ft_enable(0);          /* 测完把 FT 位清掉，别把芯片留在测频模式 */
        rsp[0] = (uint8_t)(us & 0xFFu);
        rsp[1] = (uint8_t)((us >> 8) & 0xFFu);
        rsp[2] = (uint8_t)((us >> 16) & 0xFFu);
        rsp[3] = (uint8_t)((us >> 24) & 0xFFu);
        rsp[4] = (uint8_t)(edges & 0xFFu);
        rsp[5] = (uint8_t)(edges >> 8);
        send_rsp(RSP_OK(CMD_FT_PRECISE), rsp, 6);
        break;
    }

    case CMD_SET_CAL: {
        if (plen < 1) { send_err(1); break; }
        rtc_set_cal((uint8_t)(p[0] & 0x3Fu));
        rsp[0] = rtc_get_cal();
        send_rsp(RSP_OK(CMD_SET_CAL), rsp, 1);
        break;
    }

    case CMD_REBOOT_BOOT: {
        send_rsp(RSP_OK(CMD_REBOOT_BOOT), 0, 0);
        HAL_Delay(20);             /* 等串口把回包发完 */
        bkp_set_magic(BOOT_MAGIC);
        NVIC_SystemReset();
        break;
    }

    default:
        send_err(0xFF);
        break;
    }
}


void proto_poll(void)
{
    if (!frame_ready) return;
    handle_frame();
    frame_ready = 0;
}
