#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""M48T58 编程器 —— 引脚分配交叉自检

布局模型：核心板竖放、ZIF 竖放、左列对左列、右列对右列。

两条总线分开看：
  * 地址 + 控制 + FT（直连 ZIF）—— 统计同侧线序反向（= PCB 必然交叉）的对数
  * 数据 DQ0–DQ7（经 74LVC245A）—— 只看 MCU→245 这一段：必须同列、连续、顺序单调；
    245 的 B 侧到 ZIF 是接线自由度，不算交叉

用法: python3 cross_check.py
"""

LEFT = ["VBAT", "PC13", "PC14", "PC15", "PA0", "PA1", "PA2", "PA3", "PA4", "PA5",
        "PA6", "PA7", "PB0", "PB1", "PB10", "PB11", "NRST", "3V3", "GND", "GND"]
RIGHT = ["3V3", "GND", "5V", "PB9", "PB8", "PB7", "PB6", "PB5", "PB4", "PB3", "PA15",
         "PA12", "PA11", "PA10", "PA9", "PA8", "PB15", "PB14", "PB13", "PB12"]

ZIF_LEFT = [(1, "FT"), (2, "A12"), (3, "A7"), (4, "A6"), (5, "A5"), (6, "A4"),
            (7, "A3"), (8, "A2"), (9, "A1"), (10, "A0"), (14, "VSS")]
ZIF_RIGHT = [(28, "VCC"), (27, "W"), (26, "E2"), (25, "A8"), (24, "A9"), (23, "A11"),
             (22, "G"), (21, "A10"), (20, "E1")]

ZPOS = {}
for y, (pin, sig) in enumerate(ZIF_LEFT):
    ZPOS[sig] = ("L", y, pin)
for y, (pin, sig) in enumerate(ZIF_RIGHT):
    ZPOS[sig] = ("R", y, pin)


def mpos(pin):
    if pin in LEFT:
        return ("L", LEFT.index(pin))
    if pin in RIGHT:
        return ("R", RIGHT.index(pin))
    return None


CUR = {
    "A0": "PA0", "A1": "PA1", "A2": "PA2", "A3": "PA3", "A4": "PA4",
    "A5": "PA5", "A6": "PA6", "A7": "PA7",
    "A8": "PB0", "A9": "PB1", "A10": "PB2", "A11": "PB3", "A12": "PB4",
    "E1": "PB5", "G": "PB6", "W": "PB7", "FT": "PA8",
}

CUR_DATA = ["PB8", "PB9", "PB10", "PB11", "PB12", "PB13", "PB14", "PB15"]

NEW = {
    "A12": "PA0", "A7": "PA1", "A6": "PA2", "A5": "PA3", "A4": "PA4",
    "A3": "PA5", "A2": "PA6", "A1": "PA7", "A0": "PB0",
    "W": "PB1", "G": "PB10", "E1": "PB11",
    "A8": "PB15", "A9": "PB14", "A11": "PB13", "A10": "PB12",
    "FT": "PA8",
}

NEW_DATA = ["PB9", "PB8", "PB7", "PB6", "PB5", "PB4", "PB3", "PA15"]


def check_direct(mapping, name):
    rows, bad, same, crossside = [], [], [], 0
    for sig, mcu in mapping.items():
        zs, zy, zp = ZPOS[sig]
        mp = mpos(mcu)
        if mp is None:
            bad.append((sig, mcu, zp))
            continue
        ms, my = mp
        if ms == zs:
            same.append((sig, ms, my, zy))
            tag = "同侧"
        else:
            crossside += 1
            tag = "跨侧"
        rows.append((zp, sig, mcu, ms, my, zs, zy, tag))

    pairs = []
    for i in range(len(same)):
        for j in range(i + 1, len(same)):
            a, b = same[i], same[j]
            if a[1] != b[1]:
                continue                      # 不同列，走线各走一边，不算交叉
            if (a[2] - b[2]) * (a[3] - b[3]) < 0:
                pairs.append((a[0], b[0]))

    print("=" * 62)
    print(f"{name}  —— 地址 / 控制 / FT（直连，共 {len(mapping)} 根）")
    print("=" * 62)
    for r in sorted(rows):
        print(f"  pin{r[0]:<3} {r[1]:<4} <- {r[2]:<5} {r[7]}"
              f"   MCU {r[3]}y{r[4]} -> ZIF {r[5]}y{r[6]}")
    for sig, mcu, zp in bad:
        print(f"  pin{zp:<3} {sig:<4} <- {mcu:<5}   *** 核心板排针上没有这个脚 ***")
    print("-" * 62)
    print(f"  同侧交叉点        : {len(pairs)}")
    if pairs:
        print(f"    明细            : {', '.join(a + '/' + b for a, b in pairs[:14])}"
              + (" …" if len(pairs) > 14 else ""))
    print(f"  必须跨侧的线      : {crossside} 根")
    print(f"  接不出来的线      : {len(bad)} 根")
    print()


def check_data(pins, name):
    """MCU -> 245 A1..A8 这一段：要求同列、连续、顺序单调（DQ0 在最上）。"""
    locs = []
    for i, p in enumerate(pins):
        mp = mpos(p)
        if mp is None:
            locs.append(None)
            continue
        locs.append(mp)
    print(f"{name}  —— 数据 DQ0..DQ7 -> 245 的 A1..A8")
    for i, p in enumerate(pins):
        print(f"  DQ{i} <- {p:<5} {'✗ 无此脚' if locs[i] is None else f'{locs[i][0]}列 y{locs[i][1]}'}")
    known = [l for l in locs if l]
    cols = {c for c, _ in known}
    ys = [y for _, y in known]
    segs, breaks = 1, []
    for i in range(len(pins) - 1):
        if locs[i] is None or locs[i + 1] is None:
            breaks.append(i)
            segs += 1
        elif locs[i][0] != locs[i + 1][0]:
            breaks.append(i)
            segs += 1
        elif abs(locs[i + 1][1] - locs[i][1]) != 1:
            breaks.append(i)
            segs += 1
    mono = all(ys[i] < ys[i + 1] for i in range(len(ys) - 1))
    print(f"  占用列            : {sorted(cols)}   连续段数: {segs}   顺序单调: {mono}")
    if breaks:
        print(f"  断点              : " + ", ".join(f"DQ{b}->DQ{b+1}" for b in breaks))
    print()


if __name__ == "__main__":
    check_direct(CUR, "现状 v1（board.h 当前分配）")
    check_data(CUR_DATA, "现状 v1")
    check_direct(NEW, "重排方案 v2")
    check_data(NEW_DATA, "重排方案 v2")
