# -*- coding: utf-8 -*-
"""体检逻辑自测（不需要硬件）：验货判断 + 校准计算 + SRAM 自检算法"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from m48_protocol import calibration_for_hz, SRAM_SIZE, MEM_SIZE
from chip_check import inspect_chip, run_sram_selftest, describe_bad


class FakeMemDev:
    """用内存数组假装一台编程器，只实现 read_mem/write_mem"""

    def __init__(self, mem: bytes, faults=None):
        self.mem = bytearray(mem)
        self.faults = faults or {}     # {pattern_fn_name?} not used

    def read_mem(self, addr, length, progress=None):
        out = bytes(self.mem[addr:addr + length])
        if progress:
            progress(length)
        return out

    def write_mem(self, addr, data, progress=None):
        self.mem[addr:addr + len(data)] = data
        if progress:
            progress(len(data))
        return len(data)


def main():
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

    # ---------- 校准计算（datasheet 6.4 例子） ----------
    c = calibration_for_hz(512.01024)       # +20 ppm → 负校准 10 步
    check("校准：+20ppm → S=0 10 步", c["sign"] == 0 and c["steps"] == 10,
          f"{c['ppm']:+.2f} ppm → S={c['sign']} {c['steps']} 步")
    c = calibration_for_hz(512.0 - 0.4)     # -781 ppm → 正校准 ~192 步 → 限幅 31
    check("校准：偏慢 → S=1 且限幅 31", c["sign"] == 1 and c["steps"] <= 31,
          f"{c['ppm']:+.1f} ppm → S={c['sign']} {c['steps']} 步")
    c = calibration_for_hz(512.0 - 0.001)   # -1.95 ppm → 正校准 0 步（<半步）
    check("校准：偏差很小 → 0 步", c["steps"] == 0, f"{c['ppm']:+.2f} ppm")
    c = calibration_for_hz(511.9969)        # -6 ppm → 正校准 ~1.5 步 → 1 或被四舍五入
    check("校准：-6ppm → S=1", c["sign"] == 1, f"{c['ppm']:+.2f} ppm → {c['steps']} 步")
    check("校准：hz=0 返回 None", calibration_for_hz(0) is None)

    # ---------- 验货 ----------
    now = datetime.datetime(2026, 12, 14, 23, 50, 0)
    fresh_rtc = {"ctrl": 0, "sec": 0x80, "min": 0x00, "hour": 0x00,
                 "day": 0x01, "date": 0x01, "month": 0x01, "year": 0x00}
    fresh_status = {"present": True, "batt_low": False, "osc_run": False, "bcd_ok": True}
    rep = inspect_chip(fresh_status, fresh_rtc, b"\xFF" * MEM_SIZE, now=now)
    check("验货：停振+全FF+校准0 → 疑似全新",
          rep["tone"] == "ok" and "全新" in rep["verdict"], rep["verdict"])

    used_rtc = {"ctrl": 0x0A, "sec": 0x52, "min": 0x43, "hour": 0x23,
                "day": 0x12, "date": 0x80 | 0x14, "month": 0x12, "year": 0x26}
    # year 0x26 = 2026, date 0x14 = 14, month 0x12 = 12, day=2 Tuesday
    used_rtc["day"] = 0x02
    used_rtc["date"] = 0x14
    used_rtc["sec"] = 0x34
    used_rtc["min"] = 0x43
    used_rtc["hour"] = 0x23
    mem_used = bytearray(b"\xFF" * MEM_SIZE)
    mem_used[0x100:0x110] = b"HELLO-OLD-DATA!!"
    used_status = {"present": True, "batt_low": False, "osc_run": True, "bcd_ok": True}
    rep = inspect_chip(used_status, used_rtc, bytes(mem_used), now=now)
    check("验货：校准位+BLE+SRAM有数据 → 已使用",
          rep["tone"] == "warn" and "已使用" in rep["verdict"], rep["verdict"])

    low_status = dict(used_status, batt_low=True)
    rep = inspect_chip(low_status, used_rtc, bytes(mem_used), now=now)
    check("验货：BL=1 → 电池耗尽", rep["tone"] == "err" and "电池" in rep["verdict"],
          rep["verdict"])

    bad_rtc = {"ctrl": 0, "sec": 0x7F, "min": 0x7F, "hour": 0x7F,
               "day": 0x00, "date": 0x3F, "month": 0x1F, "year": 0xFF}
    bad_status = {"present": False, "batt_low": False, "osc_run": False, "bcd_ok": False}
    rep = inspect_chip(bad_status, bad_rtc, b"\xFF" * MEM_SIZE, now=now)
    check("验货：BCD 非法 → 无法判断", rep["tone"] == "err", rep["verdict"])

    # ---------- SRAM 自检算法 ----------
    mem0 = bytes((i * 13 + 7) & 0xFF for i in range(MEM_SIZE))
    dev = FakeMemDev(mem0)
    res = run_sram_selftest(dev)
    check("自检：正常芯片 0 错", res["bad_count"] == 0 and res["total_errors"] == 0,
          f"{len(res['details'])} 轮")
    check("自检：跑完能写回原数据",
          dev.write_mem(0, mem0[:SRAM_SIZE]) and bytes(dev.mem[:SRAM_SIZE]) == mem0[:SRAM_SIZE])

    # 注入一个 stuck-0 的位（地址 0x0100 的 bit3 永远读 0）
    class StuckDev(FakeMemDev):
        def read_mem(self, addr, length, progress=None):
            out = bytearray(super().read_mem(addr, length, progress))
            for i in range(len(out)):
                if addr + i == 0x0100:
                    out[i] &= ~0x08
            return bytes(out)

    dev = StuckDev(mem0)
    res = run_sram_selftest(dev)
    check("自检：能抓到 stuck-0 位",
          res["bad_count"] == 1 and res["bad"].get(0x0100, 0) == 0x08,
          f"bad={ {hex(k): hex(v) for k, v in res['bad'].items()} }")
    rows = describe_bad(res["bad"])
    check("自检：明细给出位号", rows and rows[0][2] == "3", str(rows))

    print(f"\n结果: {ok} 通过, {fail} 失败")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
