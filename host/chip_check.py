# -*- coding: utf-8 -*-
"""芯片体检：验货分析 + SRAM 自检（纯逻辑，无 Qt，可单独测）

验货：根据 状态/时钟寄存器/SRAM 内容 判断这块 M48T58 是全新、用过、电池耗尽……
      不写入芯片，只读。
自检：写 6 种图案到 SRAM 逐字节比对，生成坏位图（每地址哪些 bit 出差错）。
      会覆盖芯片内容 → 调用方负责先备份/事后恢复。
"""

import datetime

SRAM_SIZE = 0x1FF8          # 0000-1FF7，时钟寄存器 1FF8-1FFF 不参与


# ---------------------------------------------------------------- 验货
def _ascii_runs(mem, minlen=4):
    """挑出 SRAM 里连续可打印 ASCII 片段，返回 (总数, 前几个样例)"""
    runs = []
    cur = bytearray()
    for b in mem[:SRAM_SIZE]:
        if 0x20 <= b < 0x7F:
            cur.append(b)
        else:
            if len(cur) >= minlen:
                runs.append(cur.decode("ascii", "replace"))
            cur.clear()
    if len(cur) >= minlen:
        runs.append(cur.decode("ascii", "replace"))
    return len(runs), runs[:5]


def inspect_chip(status: dict, rtc: dict, mem: bytes, now=None) -> dict:
    """返回 {'verdict': 结论, 'tone': 'ok'|'warn'|'err', 'items': [{'level','name','text'}]}

    status: M48Device.status() 的结果
    rtc:    M48Device.read_rtc() 的 8 个原始字节
    mem:    整片 8192 字节
    """
    from m48_protocol import rtc_to_datetime
    now = now or datetime.datetime.now()
    items = []
    traces = []

    def add(level, name, text):
        items.append({"level": level, "name": name, "text": text})

    present = bool(status.get("present"))
    batt_low = bool(status.get("batt_low"))
    bcd_ok = bool(status.get("bcd_ok"))
    dt = rtc_to_datetime(rtc) if bcd_ok else None
    stopped = bool(rtc.get("sec", 0) & 0x80)
    ctrl = int(rtc.get("ctrl", 0))
    day = int(rtc.get("day", 0))
    date = int(rtc.get("date", 0))

    # 1. 在位 / 时钟数据是否合法
    if present and bcd_ok and dt is not None:
        add("ok", "时钟数据", "合法（BCD 有效，芯片有应答）")
    else:
        add("err", "时钟数据", "不是合法 BCD —— 读不到有效时间（空片未初始化，或芯片坏/接触不良）")

    # 2. 振荡器
    if stopped:
        add("info", "振荡器", "停止（ST=1）—— 出厂默认停振，未使用的新片就是这样")
    else:
        add("ok", "振荡器", "运行中（ST=0）—— 芯片上过电并且启动过走时")
        traces.append("振荡器在走")

    # 3. 时间合理性
    if dt is not None:
        delta = (now - dt).total_seconds()
        if stopped:
            add("info", "时钟时间", f"停在 {dt:%Y-%m-%d %H:%M:%S}（振荡器停着，不走时）")
        elif abs(delta) <= 2 * 86400:
            add("ok", "时钟时间", f"{dt:%Y-%m-%d %H:%M:%S}，与当前时间相差 {abs(delta)/3600:.1f} 小时")
        elif delta > 0:
            days = delta / 86400.0
            add("warn", "时钟时间",
                f"停在过去 {dt:%Y-%m-%d %H:%M:%S}，比现在慢 {days:.1f} 天"
                "（曾经断过电/停过振，或被人设成旧时间）")
            traces.append("时钟落后很多")
        else:
            add("warn", "时钟时间", f"{dt:%Y-%m-%d %H:%M:%S} 在未来，被人设过"
                                    "（不是出厂原样）")
            traces.append("时钟被设到未来")
    else:
        add("info", "时钟时间", "无法解读")

    # 4. 电池
    ble = bool(date & 0x80)
    if batt_low:
        add("err", "电池", "BL=1 电池已低 —— 掉电后数据保不住")
    elif ble:
        add("ok", "电池", "电池监测已使能，BL=0 表示电池电压正常")
        traces.append("电池监测被使能过")
    else:
        add("info", "电池", "电池监测未使能（BLE=0），只能说明没报低，不能保证电池状态")

    # 5. 校准 / 控制位痕迹
    cal_bits = ctrl & 0x3F
    if cal_bits:
        s = bool(ctrl & 0x20)
        val = ctrl & 0x1F
        add("warn", "校准位", f"非 0（S={int(s)} 校准值={val}）—— 有人校准过时钟")
        traces.append("校准位被设过")
    else:
        add("info", "校准位", "0（出厂默认）")

    ce_bits = day & 0x30
    if ce_bits:
        add("warn", "世纪位", f"CEB={int(bool(day & 0x20))} CB={int(bool(day & 0x10))} 被改过")
        traces.append("世纪位被改过")
    if day & 0x40:
        add("warn", "FT 位", "FT=1 频率测试开着（上次测完没关）")
        traces.append("FT 位被打开过")

    # 6. SRAM 内容
    sram = mem[:SRAM_SIZE]
    n_ff = sram.count(0xFF)
    n_00 = sram.count(0x00)
    n_other = SRAM_SIZE - n_ff - n_00
    if n_ff >= SRAM_SIZE * 0.995:
        add("info", "SRAM 内容", f"几乎全 0xFF（{n_ff}/{SRAM_SIZE} 字节）—— 空白，没有数据")
    elif n_00 >= SRAM_SIZE * 0.995:
        add("info", "SRAM 内容", f"几乎全 0x00（{n_00}/{SRAM_SIZE} 字节）—— 空白，没有数据")
    else:
        n_runs, runs = _ascii_runs(sram)
        sample = ""
        if runs:
            sample = "；片段示例：" + " / ".join(r[:24].replace("  ", " ").strip() for r in runs[:3])
        add("warn", "SRAM 内容",
            f"有数据：{n_other} 字节既不是 0xFF 也不是 0x00，英文片段 {n_runs} 段{sample}")
        traces.append("SRAM 里有旧数据")

    # 7. 综合结论
    if not (present and bcd_ok and dt is not None):
        verdict, tone = "无法判断（读不到有效芯片数据）", "err"
    elif batt_low:
        verdict, tone = "旧片：电池已耗尽，数据不可靠", "err"
    elif len(traces) >= 2 or ("振荡器在走" in traces and len(traces) >= 1):
        verdict = "已使用过（不是全新片）：" + "、".join(traces)
        tone = "warn"
    elif len(traces) == 1 and "SRAM 里有旧数据" not in traces:
        verdict = f"基本全新，只有一点痕迹：{traces[0]}"
        tone = "warn"
    elif len(traces) == 1:
        verdict = "基本全新（SRAM 里有残留数据，可能测试写过）"
        tone = "warn"
    else:
        verdict = "疑似全新未使用（停振、校准 0、SRAM 空白、无设置痕迹）"
        tone = "ok"

    return {"verdict": verdict, "tone": tone, "items": items,
            "traces": traces, "sram_other": n_other}


# ---------------------------------------------------------------- SRAM 自检
def march_patterns():
    """(名称, 生成函数(addr)->byte)。6 轮覆盖：数据线 stuck-0/1、位间桥接、地址线。"""
    return [
        ("全 0x00", lambda a: 0x00),
        ("全 0xFF", lambda a: 0xFF),
        ("0x55 棋盘", lambda a: 0x55),
        ("0xAA 棋盘", lambda a: 0xAA),
        ("地址低 8 位", lambda a: a & 0xFF),
        ("地址高 5 位", lambda a: (a >> 8) & 0x1F),
    ]


def run_sram_selftest(dev, sram_size=SRAM_SIZE, progress=None, per_pattern=None):
    """写图案→读回→比对，返回 {bad: {addr: 出错bit掩码}, details: [...], bad_count, total_errors}

    progress(done, total)：按字节推进（写+读各算一遍）；per_pattern(完成轮数, 总轮数)
    """
    pats = march_patterns()
    total = len(pats) * sram_size * 2

    bad = {}
    details = []

    for pidx, (name, fn) in enumerate(pats):
        base = pidx * sram_size * 2
        exp = bytes(fn(a) for a in range(sram_size))

        # write_mem/read_mem 的 progress 给的是「本次调用内累计」字节数
        def wprog(n, base=base):
            if progress:
                progress(base + n, total)

        def rprog(n, base=base):
            if progress:
                progress(base + sram_size + n, total)

        dev.write_mem(0, exp, progress=wprog)
        got = dev.read_mem(0, sram_size, progress=rprog)
        n_err = 0
        first = []
        for a in range(sram_size):
            d = got[a] ^ exp[a]
            if d:
                n_err += 1
                bad[a] = bad.get(a, 0) | d
                if len(first) < 8:
                    first.append((a, exp[a], got[a], d))
        details.append({"name": name, "errors": n_err, "first": first})
        if per_pattern:
            per_pattern(len(details), len(pats))

    return {
        "bad": bad,
        "details": details,
        "bad_count": len(bad),
        "total_errors": sum(d["errors"] for d in details),
        "sram_size": sram_size,
    }


def describe_bad(bad: dict, limit=200):
    """坏地址明细文本行（addr, 掩码, 哪些位）"""
    rows = []
    for a in sorted(bad)[:limit]:
        m = bad[a]
        bits = ",".join(str(b) for b in range(8) if m & (1 << b))
        rows.append((a, m, bits))
    return rows
