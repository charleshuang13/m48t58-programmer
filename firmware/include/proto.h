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
#define CMD_FT_PRECISE  0x0C   /* 高精度测频：返回 elapsed_us(4LE) + edges(2LE) */
#define CMD_SET_CAL     0x0D   /* 写校准位 payload = S<<5|cal(5bit)，响应 = 读回的 ctrl 低 6 位 */
#define CMD_REBOOT_BOOT 0x0E   /* 写 BKP 魔数并复位，进入串口升级 bootloader */

#define RSP_OK(c)       ((uint8_t)((c) | 0x80u))
#define RSP_ERR         0xEEu

#define FW_VERSION      "1.1.0"

/* 串口升级 bootloader 专用命令（只有 bootloader 认，app 收到会回错误） */
#define BCMD_INFO       0x20   /* → app_base(4LE) app_size(4LE) boot 版本串 */
#define BCMD_ERASE      0x21   /* 擦除 app 区 */
#define BCMD_WRITE      0x22   /* payload = offset(4LE) + 数据(≤64) */
#define BCMD_FINISH     0x23   /* payload = app_len(4LE) + crc32(4LE)，校验通过后跳 app */

/* Bootloader 与应用共用 RAM 之外的备份寄存器标记（BKP_DR1，软复位不丢） */
#define BOOT_MAGIC      0xB007u
#define APP_BASE_ADDR   0x08004000u   /* app 链接起始地址（bootloader 占前 16KB） */
#define APP_MAX_SIZE    (48u * 1024u) /* app 区 48KB */

void proto_init(void);
void proto_rx_byte(uint8_t b);
void proto_poll(void);

uint16_t crc16_ccitt(const uint8_t *data, uint16_t len);

#endif
