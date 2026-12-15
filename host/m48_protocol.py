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
CMD_FT_PRECISE = 0x0C
CMD_SET_CAL    = 0x0D
CMD_REBOOT_BOOT = 0x0E

# 串口升级 bootloader 专用命令（只有 boot 模式才认）
BCMD_INFO   = 0x20
BCMD_ERASE  = 0x21
BCMD_WRITE  = 0x22
BCMD_FINISH = 0x23
APP_BASE    = 0x08004000     # app 链接地址（前 16KB 是 bootloader）
APP_MAX_SIZE = 48 * 1024
BOOT_TAG    = "M48T58-BOOT"

ERR_RSP = 0xEE
MAX_PAYLOAD = 64
MEM_SIZE = 8192        # 芯片整片：0000-1FFF
SRAM_SIZE = 0x1FF8     # 0000-1FF7 普通 SRAM（8184 字节）；1FF8-1FFF 是时钟寄存器，不参与校验

# M48T58 datasheet 6.4：每步校准的修正量（ppm）
CAL_PPM_NEG = 2.034    # S=0 负校准：每步把时钟调慢 2.034 ppm
CAL_PPM_POS = 4.068    # S=1 正校准：每步把时钟调快 4.068 ppm


def calibration_for_hz(hz: float) -> dict:
    """按测得的 FT 频率（标称 512Hz）算校准值。

    hz > 512（晶振偏快，时钟走快）→ 负校准（S=0），每步 -2.034 ppm；
    hz < 512（偏慢）→ 正校准（S=1），每步 +4.068 ppm。
    （datasheet 例子：512.01024Hz = +20ppm → 负校准 10 步。）
    返回 {'ppm','sign','steps','applied_ppm','residual_ppm'}；hz<=0 返回 None。
    """
    if not hz or hz <= 0:
        return None
    ppm = (hz - 512.0) / 512.0 * 1e6
    if ppm > 0:
        sign = 0
        steps = min(31, int(round(ppm / CAL_PPM_NEG)))
        applied = -steps * CAL_PPM_NEG
    else:
        sign = 1
        steps = min(31, int(round(-ppm / CAL_PPM_POS)))
        applied = steps * CAL_PPM_POS
    return {
        "ppm": ppm, "sign": sign, "steps": steps,
        "applied_ppm": applied, "residual_ppm": ppm + applied,
    }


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

    def ft_precise(self, timeout: float = 4.0) -> dict:
        """高精度测频（固件用 TIM2 1MHz 时基数 512 个 FT 边沿，≈1 秒）。
        返回 {'us','edges','hz','ppm'}；hz=0 表示没信号。"""
        _, p = self._cmd(CMD_FT_PRECISE, timeout=timeout)
        if len(p) < 6:
            raise ProtocolError("高精度测频返回长度不对（要新版固件 1.1.0+）")
        us = int.from_bytes(p[0:4], "little")
        edges = int.from_bytes(p[4:6], "little")
        hz = (edges * 1_000_000.0 / us) if us else 0.0
        return {"us": us, "edges": edges, "hz": hz,
                "ppm": ((hz - 512.0) / 512.0 * 1e6) if hz else None}

    def set_cal(self, sign: int, value: int) -> int:
        """写校准位（1FF8 D5=S 符号，D4-D0=校准值 0-31），返回读回的控制字节低 6 位。"""
        v = ((1 if sign else 0) << 5) | (int(value) & 0x1F)
        _, p = self._cmd(CMD_SET_CAL, bytes([v]))
        return p[0] if p else v

    def reboot_boot(self):
        """让 app 写 BKP 标记并软复位，进 bootloader。设备会重启，串口输出会变。"""
        self._cmd(CMD_REBOOT_BOOT, timeout=2.0)

    # ---------- 串口升级（bootloader 模式） ----------
    def boot_info(self) -> dict:
        _, p = self._cmd(BCMD_INFO)
        if len(p) < 8:
            raise ProtocolError("bootloader INFO 返回长度不对")
        return {
            "base": int.from_bytes(p[0:4], "little"),
            "size": int.from_bytes(p[4:8], "little"),
            "version": p[8:].decode("ascii", "replace"),
        }

    def boot_erase(self):
        self._cmd(BCMD_ERASE, timeout=10.0)

    def boot_write(self, offset: int, data: bytes):
        if len(data) > 64:
            raise ProtocolError("boot_write 块不能超过 64 字节")
        self._cmd(BCMD_WRITE, struct.pack("<I", offset) + data, timeout=2.0)

    def boot_finish(self, length: int, crc: int):
        self._cmd(BCMD_FINISH, struct.pack("<II", length, crc & 0xFFFFFFFF), timeout=8.0)

    def upgrade_firmware(self, image: bytes, progress=None, log=None) -> str:
        """串口升级 app 固件：重启进 bootloader → 擦除 → 分块写 → CRC 校验 → 跳回 app。
        image = firmware.bin（app 部分，链接在 0x08004000，不含 bootloader）。
        返回升级后 app 的版本串。progress(值, 最大值)；log(str)。"""
        import zlib
        if not image:
            raise ProtocolError("固件文件是空的")
        if len(image) > APP_MAX_SIZE:
            raise ProtocolError(f"固件 {len(image)} 字节超过 app 区上限 {APP_MAX_SIZE}")
        if log:
            log("让设备重启进入 bootloader…")
        # 如果上次升级中断、设备已经停在 bootloader，就不需要再重启（bootloader 不认
        # CMD_REBOOT_BOOT，会回 0xFF 导致升级永远失败）
        already_boot = False
        try:
            v0, _ = self.ping()
            already_boot = BOOT_TAG in v0
        except ProtocolError:
            pass
        if already_boot:
            if log:
                log("设备已在 bootloader，直接继续")
        else:
            self.reboot_boot()
            time.sleep(0.5)
        try:
            self.ser.reset_input_buffer()
        except Exception:
            pass

        ver = None
        for _ in range(12):
            try:
                ver, _size = self.ping()
                break
            except ProtocolError:
                time.sleep(0.15)
        if not ver or BOOT_TAG not in ver:
            raise ProtocolError(
                f"设备没有进入 bootloader（应答：{ver!r}）。\n"
                "如果固件还是老的 1.0.0，需要先用 ST-Link 烧一次 bootloader + app（见 firmware/burn_all.sh）")
        if log:
            log(f"bootloader 就绪：{ver}")
        info = self.boot_info()
        if log:
            log(f"app 区 0x{info['base']:08X}，大小 {info['size']} 字节")
        if len(image) > info["size"]:
            raise ProtocolError(f"固件 {len(image)} 字节放不进 app 区（{info['size']}）")

        if log:
            log("擦除 app 区…")
        self.boot_erase()

        total = len(image)
        step = 0
        if log:
            log(f"写入 {total} 字节…")
        while step < total:
            blk = image[step:step + 64]
            if len(blk) % 2 == 1:
                blk = blk + b"\xFF"          # 半字对齐（bootloader 支持奇长度，这里保险）
            self.boot_write(step, blk)
            step += 64
            if progress:
                progress(min(step, total), total)

        crc = zlib.crc32(image) & 0xFFFFFFFF
        if log:
            log(f"校验 CRC32 0x{crc:08X}…")
        self.boot_finish(total, crc)
        time.sleep(0.6)
        try:
            self.ser.reset_input_buffer()
        except Exception:
            pass

        for _ in range(15):
            try:
                ver2, _ = self.ping()
                if BOOT_TAG not in ver2:
                    if log:
                        log(f"app 已启动：{ver2}")
                    return ver2
            except ProtocolError:
                pass
            time.sleep(0.2)
        raise ProtocolError("固件写完了但 app 没响应（CRC 不过或固件链接地址不对）；"
                            "设备应停在 bootloader，可重新升级或用 ST-Link 救")


# ---------- BCD 工具 ----------
def bcd2int(v: int) -> int:
    return ((v >> 4) & 0x0F) * 10 + (v & 0x0F)


def int2bcd(n: int) -> int:
    return ((n // 10) << 4) | (n % 10)


def rtc_to_datetime(r: dict):
    """8 个时钟寄存器 → datetime。高位控制位先掩掉（ST/FT/CEB/CB/BLE/BL），
    这样停振（ST=1）的芯片也能解出停住时的时刻。"""
    import datetime
    try:
        year = 2000 + bcd2int(r["year"] & 0xFF)
        month = bcd2int(r["month"] & 0x1F)
        date = bcd2int(r["date"] & 0x3F)
        hour = bcd2int(r["hour"] & 0x3F)
        minute = bcd2int(r["min"] & 0x7F)
        sec = bcd2int(r["sec"] & 0x7F)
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
