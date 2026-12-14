# -*- coding: utf-8 -*-
"""协议端到端自测：用 pty 虚拟串口跑一个假固件，把上位机协议层完整走一遍。
   Mac/Linux 可用；Windows 没有 pty，跳过（真机才测）。"""
import os
import select
import struct
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from m48_protocol import (M48Device, crc16_ccitt, SOF1, SOF2, MEM_SIZE,
                          CMD_PING, CMD_READ_MEM, CMD_WRITE_MEM, CMD_READ_RTC,
                          CMD_WRITE_RTC, CMD_GET_STATUS, CMD_SET_FT,
                          CMD_SET_STOP, CMD_SET_BLE, CMD_VERIFY, CMD_CHIP_CHECK)


# 固件 include/proto.h 的 PROTO_MAX_LEN：CMD(1) + payload(68) = 69。
# 超长帧固件会直接丢掉、不回包（正是 64 字节写块 LEN=69 曾在上位机里超时的原因）。
FIRMWARE_MAX_LEN = 69


class FakeFirmware:
    def __init__(self, mem: bytes):
        self.mem = bytearray(mem)
        self.max_len_seen = 0
        self.master, self.slave = os.openpty()
        self.path = os.ttyname(self.slave)
        self.running = True
        self.rtc = {"ctrl": 0, "sec": 0x27, "min": 0x35, "hour": 0x14,
                    "day": 0x02, "date": 0x08, "month": 0x12, "year": 0x26}
        self.ft_hz = 512
        self.stopped = False
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def stop(self):
        self.running = False

    def _w(self, cmd, payload=b""):
        body = bytes([len(payload) + 1, cmd]) + payload
        frame = bytes([SOF1, SOF2]) + body + struct.pack("<H", crc16_ccitt(body))
        os.write(self.master, frame)

    def _loop(self):
        buf = bytearray()
        while self.running:
            r, _, _ = select.select([self.master], [], [], 0.05)
            if not r:
                continue
            try:
                buf += os.read(self.master, 512)
            except OSError:
                break
            while True:
                i = buf.find(bytes([SOF1, SOF2]))
                if i < 0:
                    break
                if i:
                    del buf[:i]
                if len(buf) < 3:
                    break
                ln = buf[2]
                if len(buf) < 5 + ln:
                    break
                body = bytes(buf[2:3 + ln])
                crc = struct.unpack("<H", buf[3 + ln:5 + ln])[0]
                cmd = buf[3]
                p = bytes(buf[4:3 + ln])
                del buf[:5 + ln]
                if crc16_ccitt(body) != crc:
                    self._w(0xEE, b"\x05")
                    continue
                # 模拟固件 proto.c 的长度检查：LEN 超限整帧丢弃，不回任何包
                if ln == 0 or ln > FIRMWARE_MAX_LEN:
                    continue
                self.max_len_seen = max(self.max_len_seen, ln)
                self._handle(cmd, p)

    def _handle(self, cmd, p):
        if cmd == CMD_PING:
            s = b"M48T58-PGM 1.0.0"
            self._w(0x81, s + bytes([MEM_SIZE >> 8, MEM_SIZE & 0xFF]))
        elif cmd == CMD_READ_MEM:
            a, n = struct.unpack(">HH", p[:4])
            self._w(0x82, bytes(self.mem[a:a + n]))
        elif cmd == CMD_WRITE_MEM:
            a, n = struct.unpack(">HH", p[:4])
            self.mem[a:a + n] = p[4:4 + n]
            self._w(0x83, bytes([n >> 8, n & 0xFF]))
        elif cmd == CMD_VERIFY:
            a, n = struct.unpack(">HH", p[:4])
            d = sum(1 for i in range(n) if self.mem[a + i] != p[4 + i])
            self._w(0x8A, bytes([d >> 8, d & 0xFF]))
        elif cmd == CMD_READ_RTC:
            r = self.rtc
            self._w(0x84, bytes([r["ctrl"], r["sec"], r["min"], r["hour"],
                                 r["day"], r["date"], r["month"], r["year"]]))
        elif cmd == CMD_WRITE_RTC:
            keys = ["sec", "min", "hour", "day", "date", "month", "year"]
            for k, v in zip(keys, p[:7]):
                self.rtc[k] = v
            self._w(0x85)
        elif cmd == CMD_GET_STATUS:
            f = 0x01 | 0x08 | (0 if self.stopped else 0x04)
            hz = self.ft_hz
            self._w(0x86, bytes([f]) + struct.pack("<I", hz))
        elif cmd == CMD_SET_FT:
            self._w(0x87, struct.pack("<I", 512))
        elif cmd == CMD_SET_STOP:
            self.stopped = bool(p[0])
            self._w(0x88)
        elif cmd == CMD_SET_BLE:
            self._w(0x89)
        elif cmd == CMD_CHIP_CHECK:
            self._w(0x8B, bytes([1, 1, self.rtc["sec"], self.rtc["min"], self.rtc["hour"]]))
        else:
            self._w(0xEE, b"\xFF")


def main():
    src = bytes(((i * 37 + (i >> 8)) & 0xFF) for i in range(MEM_SIZE))
    fw = FakeFirmware(src)
    dev = M48Device()
    ok = 0
    fail = 0

    def check(name, cond, extra=""):
        nonlocal ok, fail
        if cond:
            ok += 1
            print(f"  PASS  {name} {extra}")
        else:
            fail += 1
            print(f"  FAIL  {name} {extra}")

    try:
        info = dev.open(fw.path, 115200)
        check("握手", "M48T58-PGM" in info, info)

        d = dev.read_mem(0, MEM_SIZE)
        check("读全片", d == src, f"{len(d)} 字节")

        new = bytes((i ^ 0x5A) & 0xFF for i in range(MEM_SIZE))
        n = dev.write_mem(0, new)
        check("写全片", n == MEM_SIZE and bytes(fw.mem) == new, f"{n} 字节")

        diff = dev.verify(0, new)
        check("校验一致", diff == 0, f"差异 {diff}")

        fw.mem[100] ^= 0xFF
        diff = dev.verify(0, new)
        check("校验能发现差异", diff == 1, f"差异 {diff}")

        r = dev.read_rtc()
        check("读时钟", r["year"] == 0x26 and r["month"] == 0x12, str(r))

        dev.write_rtc({"sec": 0x00, "min": 0x00, "hour": 0x09,
                       "day": 0x03, "date": 0x09, "month": 0x12, "year": 0x26})
        check("写时钟", fw.rtc["hour"] == 0x09 and fw.rtc["date"] == 0x09)

        s = dev.status()
        check("状态", s["present"] and s["osc_run"] and s["ft_hz"] == 512, str(s))

        hz = dev.set_ft(True)
        check("测频", hz == 512, f"{hz} Hz")

        dev.set_stop(True)
        s = dev.status()
        check("停振生效", not s["osc_run"], str(s))

        dev.set_ble()
        check("电池监测命令", True)

        check("写/校验帧长不超固件上限",
              fw.max_len_seen <= FIRMWARE_MAX_LEN,
              f"最大 LEN={fw.max_len_seen}（上限 {FIRMWARE_MAX_LEN}）")

    except Exception as e:
        fail += 1
        print("  EXCEPTION:", e)
    finally:
        dev.close()
        fw.stop()

    print(f"\n结果: {ok} 通过, {fail} 失败")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
