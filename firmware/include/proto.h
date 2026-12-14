#ifndef PROTO_H
#define PROTO_H

#include <stdint.h>

/* 帧格式:  AA 55 LEN CMD PAYLOAD... CRC16_L CRC16_H
 * LEN = 1 + payload_len  (CMD 计入)
 * CRC16-CCITT (0x1021, init 0xFFFF), 覆盖 LEN..PAYLOAD
 */

#define PROTO_SOF1      0xAAu
#define PROTO_SOF2      0x55u
/* 一帧的 payload 上限：写内存/校验 = 4 字节（地址+长度头）+ 64 字节数据 = 68。
 * 原来只有 64，导致 64 字节写块的帧（LEN=69）在 proto_rx_byte 里被当成非法长度
 * 整帧丢掉，上位机永远等不到回包 → "等待编程器响应超时"。 */
#define PROTO_MAX_PAYLOAD 68u
#define PROTO_MAX_LEN    (1u + PROTO_MAX_PAYLOAD)   /* LEN 字段 = 1(CMD) + payload，最大 69 */
#define PROTO_MAX_FRAME  (PROTO_MAX_LEN + 5u)       /* 整帧缓冲 = 2(SOF) + LEN + 内容 + 2(CRC) = 74 */

#define CMD_PING        0x01
#define CMD_READ_MEM    0x02
#define CMD_WRITE_MEM   0x03
#define CMD_READ_RTC    0x04
#define CMD_WRITE_RTC   0x05
#define CMD_GET_STATUS  0x06
#define CMD_SET_FT      0x07
#define CMD_SET_STOP    0x08
#define CMD_SET_BLE     0x09
#define CMD_VERIFY      0x0A
#define CMD_CHIP_CHECK  0x0B

#define RSP_OK(c)       ((uint8_t)((c) | 0x80u))
#define RSP_ERR         0xEEu

#define FW_VERSION      "1.0.0"

void proto_init(void);
void proto_rx_byte(uint8_t b);
void proto_poll(void);

uint16_t crc16_ccitt(const uint8_t *data, uint16_t len);

#endif
