#ifndef PROTO_H
#define PROTO_H

#include <stdint.h>

/* 帧格式:  AA 55 LEN CMD PAYLOAD... CRC16_L CRC16_H
 * LEN = 1 + payload_len  (CMD 计入)
 * CRC16-CCITT (0x1021, init 0xFFFF), 覆盖 LEN..PAYLOAD
 */

#define PROTO_SOF1      0xAAu
#define PROTO_SOF2      0x55u
#define PROTO_MAX_PAYLOAD 64u
#define PROTO_MAX_FRAME   (PROTO_MAX_PAYLOAD + 6u)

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
