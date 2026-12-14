# -*- coding: utf-8 -*-
"""M48T58 编程器 串口协议层（不依赖 Qt，可单独测）"""

import struct
import time

import serial
from serial.tools import list_ports

SOF1 = 0xAA
SOF2 = 0x55

CMD_PING       = 0x01
CMD_READ_MEM   = 0x02
CMD_WRITE_MEM  = 0x03
CMD_READ_RTC   = 0x04
CMD_WRITE_RTC  = 0x05
CMD_GET_STATUS = 0x06
CMD_SET_FT     = 0x07
CMD_SET_STOP   = 0x08
CMD_SET_BLE    = 0x09
CMD_VERIFY     = 0x0A
CMD_CHIP_CHECK = 0x0B

ERR_RSP = 0xEE
MAX_PAYLOAD = 64
MEM_SIZE = 8192        # 芯片整片：0000-1FFF
SRAM_SIZE = 0x1FF8     # 0000-1FF7 普通 SRAM（8184 字节）；1FF8-1FFF 是时钟寄存器，不参与校验


class ProtocolError(Exception):
    pass


class DeviceNotFound(ProtocolError):
    pass


def crc16_ccitt(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def list_serial_ports():
    return [p.device for p in list_ports.comports()]


class M48Device:
    def __init__(self):
        self.ser = None
        self.port = None

    # ---------- 连接 ----------
    @property
    def connected(self) -> bool:
        return self.ser is not None and self.ser.is_open

    def open(self, port: str, baud: int = 115200) -> str:
        self.close()
        try:
            self.ser = serial.Serial(port, baud, timeout=0.05, write_timeout=3)
        except Exception as e:
            raise ProtocolError(f"打开串口失败: {e}")
        time.sleep(0.15)
        self.ser.reset_input_buffer()
        self.port = port
        try:
            version, size = self.ping()
        except ProtocolError:
            self.close()
            raise DeviceNotFound("串口通了但编程器没回应，检查是否烧了固件 / 波特率")
        return f"{version} / {size} 字节"

    def close(self):
        if self.ser is not None:
            try:
                self.ser.close()
            except Exception:
                pass
        self.ser = None
        self.port = None

    # ---------- 帧收发 ----------
    def _send(self, cmd: int, payload: bytes = b""):
        if not self.connected:
            raise ProtocolError("串口未连接")
        body = bytes([len(payload) + 1, cmd]) + payload
        frame = bytes([SOF1, SOF2]) + body + struct.pack("<H", crc16_ccitt(body))
        self.ser.write(frame)
        self.ser.flush()

    def _recv(self, timeout: float = 1.5):
        buf = bytearray()
        t0 = time.time()
        while time.time() - t0 < timeout:
            # 有数据就先把缓冲区里现成的都读走；没有才阻塞等 1 个字节（超时=ser.timeout）。
            # 原来固定 read(256)：一帧不满 256 字节也会一直等到 ser.timeout(50ms) 才返回，
            # 读全片 128 帧就白白多花好几秒。
            chunk = self.ser.read(self.ser.in_waiting or 1)
            if chunk:
                buf += chunk
            # 找帧头
            idx = buf.find(bytes([SOF1, SOF2]))
            if idx < 0:
                if len(buf) > 4:
                    buf.clear()
                continue
            if idx > 0:
                del buf[:idx]
            if len(buf) < 3:
                continue
            ln = buf[2]
            total = 5 + ln
            if len(buf) < total:
                continue
            frame = bytes(buf[:total])
            calc = crc16_ccitt(frame[2:3 + ln])
            got = struct.unpack("<H", frame[3 + ln:5 + ln])[0]
            if calc != got:
                del buf[:1]
                continue
            cmd = frame[3]
            payload = frame[4:3 + ln]
            return cmd, payload
        raise ProtocolError("等待编程器响应超时")

    def _cmd(self, cmd: int, payload: bytes = b"", timeout: float = 1.5):
        self._send(cmd, payload)
        rcmd, rpayload = self._recv(timeout)
        if rcmd == ERR_RSP:
            code = rpayload[0] if rpayload else 0
            raise ProtocolError(f"编程器返回错误 0x{code:02X}")
        return rcmd, rpayload

    # ---------- 命令 ----------
    def ping(self):
        _, p = self._cmd(CMD_PING, timeout=1.0)
        txt = p[:-2].decode("ascii", "replace")
        size = (p[-2] << 8) | p[-1]
        return txt, size

    def read_mem(self, addr: int, length: int, progress=None) -> bytes:
        out = bytearray()
        while length > 0:
            n = min(MAX_PAYLOAD, length)
            _, p = self._cmd(CMD_READ_MEM, struct.pack(">HH", addr, n), timeout=2.0)
            if len(p) != n:
                raise ProtocolError(f"读回长度不符：要 {n} 实际 {len(p)}")
            out += p
            addr += n
            length -= n
            if progress:
                progress(len(out))
        return bytes(out)

    def write_mem(self, addr: int, data: bytes, progress=None) -> int:
        total = 0
        while data:
            blk = data[:MAX_PAYLOAD]
            data = data[MAX_PAYLOAD:]
            _, p = self._cmd(CMD_WRITE_MEM,
                             struct.pack(">HH", addr, len(blk)) + blk,
                             timeout=2.0)
            if len(p) >= 2:
                n = (p[0] << 8) | p[1]
                if n != len(blk):
                    raise ProtocolError("写入确认长度不符")
            addr += len(blk)
            total += len(blk)
            if progress:
                progress(total)
        return total

    def verify(self, addr: int, data: bytes, progress=None) -> int:
        diff = 0
        total = 0
        while data:
            blk = data[:MAX_PAYLOAD]
            data = data[MAX_PAYLOAD:]
            _, p = self._cmd(CMD_VERIFY,
                             struct.pack(">HH", addr, len(blk)) + blk,
                             timeout=2.0)
            if len(p) >= 2:
                diff += (p[0] << 8) | p[1]
            addr += len(blk)
            total += len(blk)
            if progress:
                progress(total)
        return diff

    def read_rtc(self) -> dict:
        _, p = self._cmd(CMD_READ_RTC)
        if len(p) < 8:
            raise ProtocolError("时钟数据长度不对")
        return {
            "ctrl": p[0], "sec": p[1], "min": p[2], "hour": p[3],
            "day": p[4], "date": p[5], "month": p[6], "year": p[7],
        }

    def write_rtc(self, r: dict):
        payload = bytes([r["sec"], r["min"], r["hour"],
                         r["day"], r["date"], r["month"], r["year"]])
        self._cmd(CMD_WRITE_RTC, payload)

    def status(self) -> dict:
        _, p = self._cmd(CMD_GET_STATUS)
        flags = p[0] if p else 0
        hz = 0
        if len(p) >= 5:
            hz = p[1] | (p[2] << 8) | (p[3] << 16) | (p[4] << 24)
        return {
            "present": bool(flags & 0x01),
            "batt_low": bool(flags & 0x02),
            "osc_run": bool(flags & 0x04),
            "bcd_ok": bool(flags & 0x08),
            "ft_hz": hz,
        }

    def chip_check(self) -> dict:
        _, p = self._cmd(CMD_CHIP_CHECK)
        return {
            "present": bool(p[0]) if len(p) > 0 else False,
            "bcd_ok": bool(p[1]) if len(p) > 1 else False,
            "sec": p[2] if len(p) > 2 else 0,
        }

    def set_ft(self, on: bool) -> int:
        _, p = self._cmd(CMD_SET_FT, bytes([1 if on else 0]), timeout=3.0)
        if len(p) >= 4:
            return p[0] | (p[1] << 8) | (p[2] << 16) | (p[3] << 24)
        return 0

    def set_stop(self, stop: bool):
        self._cmd(CMD_SET_STOP, bytes([1 if stop else 0]))

    def set_ble(self):
        self._cmd(CMD_SET_BLE)


# ---------- BCD 工具 ----------
def bcd2int(v: int) -> int:
    return ((v >> 4) & 0x0F) * 10 + (v & 0x0F)


def int2bcd(n: int) -> int:
    return ((n // 10) << 4) | (n % 10)


def rtc_to_datetime(r: dict):
    import datetime
    try:
        year = 2000 + bcd2int(r["year"])
        month = bcd2int(r["month"])
        date = bcd2int(r["date"])
        hour = bcd2int(r["hour"])
        minute = bcd2int(r["min"])
        sec = bcd2int(r["sec"])
        return datetime.datetime(year, month, date, hour, minute, sec)
    except Exception:
        return None


def datetime_to_rtc(dt) -> dict:
    # 星期：1=Sunday .. 7=Saturday（datasheet Day 1-7）
    weekday = (dt.weekday() + 1) % 7 + 1   # python Mon=0 -> 我们 Sun=1
    return {
        "sec": int2bcd(dt.second),
        "min": int2bcd(dt.minute),
        "hour": int2bcd(dt.hour),
        "day": weekday,
        "date": int2bcd(dt.day),
        "month": int2bcd(dt.month),
        "year": int2bcd(dt.year % 100),
    }
