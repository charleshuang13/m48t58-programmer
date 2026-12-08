#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""M48T58 编程器 接线对照表（画 PCB 照着连）"""

W, H = 1320, 1580
FONT = "'PingFang SC','Heiti SC','Microsoft YaHei',sans-serif"
C_ADDR, C_DATA, C_CTRL, C_FT, C_PWR = "#1f5fd0", "#12864a", "#c0392b", "#e07b1a", "#111111"
C_GRAY = "#6b7280"

out = []


def text(x, y, s, size=16, color="#111", anchor="start", weight="normal"):
    s = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    out.append(f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" fill="{color}" '
               f'text-anchor="{anchor}" font-weight="{weight}">{s}</text>')


def line(x1, y1, x2, y2, color="#333", w=2):
    out.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="{w}"/>')


out.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">')
out.append(f'<rect width="{W}" height="{H}" fill="#ffffff"/>')

text(50, 56, "M48T58 编程器 · 接线对照表", 32, "#111", "start", "bold")
text(50, 88, "ZIF-28 座逐个引脚 → GD32F103C8T6   |   画 PCB 就照这张表连", 17, C_GRAY)

# 表头
COLS = [(50, "ZIF 脚"), (140, "芯片信号"), (330, "方向"), (450, "GD32 引脚"),
        (600, "中间器件 74LVC245A"), (840, "备注")]
HY = 130
out.append(f'<rect x="40" y="{HY - 32}" width="{W - 80}" height="44" fill="#243b55" rx="6"/>')
for x, name in COLS:
    text(x, HY, name, 17, "#ffffff", "start", "bold")

ROWS = [
    (1, "FT", "芯片→MCU", "PA8", "—", "开漏输出，10k 上拉到 3.3V", C_FT),
    (2, "A12", "MCU→芯片", "PB4", "—", "PB3/PB4 需关 JTAG（SWJ_NOJTAG）", C_ADDR),
    (3, "A7", "MCU→芯片", "PA7", "—", "", C_ADDR),
    (4, "A6", "MCU→芯片", "PA6", "—", "", C_ADDR),
    (5, "A5", "MCU→芯片", "PA5", "—", "", C_ADDR),
    (6, "A4", "MCU→芯片", "PA4", "—", "", C_ADDR),
    (7, "A3", "MCU→芯片", "PA3", "—", "", C_ADDR),
    (8, "A2", "MCU→芯片", "PA2", "—", "", C_ADDR),
    (9, "A1", "MCU→芯片", "PA1", "—", "", C_ADDR),
    (10, "A0", "MCU→芯片", "PA0", "—", "", C_ADDR),
    (11, "DQ0", "双向", "PB8", "A1 / B1   （脚 2 / 18）", "数据线串 100Ω", C_DATA),
    (12, "DQ1", "双向", "PB9", "A2 / B2   （脚 3 / 17）", "同上", C_DATA),
    (13, "DQ2", "双向", "PB10", "A3 / B3   （脚 4 / 16）", "同上", C_DATA),
    (14, "VSS", "接地", "GND", "—", "100µF + 0.1µF 就近放", C_PWR),
    (15, "DQ3", "双向", "PB11", "A4 / B4   （脚 5 / 15）", "数据线串 100Ω", C_DATA),
    (16, "DQ4", "双向", "PB12", "A5 / B5   （脚 6 / 14）", "同上", C_DATA),
    (17, "DQ5", "双向", "PB13", "A6 / B6   （脚 7 / 13）", "同上", C_DATA),
    (18, "DQ6", "双向", "PB14", "A7 / B7   （脚 8 / 12）", "同上", C_DATA),
    (19, "DQ7", "双向", "PB15", "A8 / B8   （脚 9 / 11）", "同上", C_DATA),
    (20, "E1 (/CE)", "MCU→芯片", "PB5", "—", "10k 上拉到 5V（上电防误写）", C_CTRL),
    (21, "A10", "MCU→芯片", "PB2", "—", "", C_ADDR),
    (22, "G (/OE)", "MCU→芯片", "PB6", "—", "10k 上拉到 5V", C_CTRL),
    (23, "A11", "MCU→芯片", "PB3", "—", "PB3/PB4 需关 JTAG", C_ADDR),
    (24, "A9", "MCU→芯片", "PB1", "—", "", C_ADDR),
    (25, "A8", "MCU→芯片", "PB0", "—", "", C_ADDR),
    (26, "E2 (CE2)", "接 5V", "VCC", "—", "高有效片选，常接高", C_PWR),
    (27, "W (/WE)", "MCU→芯片", "PB7", "—", "10k 上拉到 5V（上电防误写）", C_CTRL),
    (28, "VCC", "5V", "5V", "—", "USB 5V，勿串肖特基", C_PWR),
]

ROW_H = 42
y = HY + 40
for i, (pin, sig, direction, mcu, mid, note, color) in enumerate(ROWS):
    if i % 2 == 0:
        out.append(f'<rect x="40" y="{y - 28}" width="{W - 80}" height="{ROW_H}" fill="#f6f7fb"/>')
    text(58, y, str(pin), 18, "#111", "start", "bold")
    text(140, y, sig, 17, color, "start", "bold")
    text(330, y, direction, 15, C_GRAY)
    text(450, y, mcu, 17, "#111")
    text(600, y, mid, 15, "#555")
    text(840, y, note, 14, "#555")
    y += ROW_H

# 底部：245 与 CH340N 引脚速查
BY = y + 30
out.append(f'<rect x="40" y="{BY}" width="600" height="150" fill="#f3f8f4" stroke="{C_DATA}" stroke-width="2" rx="8"/>')
text(58, BY + 30, "74LVC245A  (SOP-20) 引脚", 17, C_DATA, "start", "bold")
text(58, BY + 58, "1 DIR   20 VCC   19 /OE   10 GND", 15, "#111")
text(58, BY + 82, "A1~A8 = 脚 2~9      → 接 PB8~PB15", 15, "#111")
text(58, BY + 106, "B1~B8 = 脚 18~11（倒序） → 接 DQ0~DQ7", 15, "#111")
text(58, BY + 132, "DIR 高=写入（A→B），低=读出（B→A）", 14, C_GRAY)

out.append(f'<rect x="660" y="{BY}" width="620" height="150" fill="#f7f4fb" stroke="#6a3fa0" stroke-width="2" rx="8"/>')
text(678, BY + 30, "CH340N  (SOP-8) 引脚", 17, "#6a3fa0", "start", "bold")
text(678, BY + 58, "1 UD+   2 UD-   3 GND   4 RTS#（悬空）", 15, "#111")
text(678, BY + 82, "5 VCC=5V   6 TXD→PA10   7 RXD←PA9", 15, "#111")
text(678, BY + 106, "8 V3 ─ 0.1µF ─ GND（内部 3.3V，IO 电平跟随）", 15, "#111")
text(678, BY + 132, "USB D+/D- 直连，不加串联电阻", 14, C_GRAY)

out.append("</svg>")
open("wiring.svg", "w", encoding="utf-8").write("\n".join(out))
print("wiring.svg OK")
