#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
M48T58 编程器 原理图生成器
输出: schematic.svg (A3 横向) -> Chrome 转 PDF / PNG
"""

W, H = 1800, 1330
FONT = "'PingFang SC','Heiti SC','Microsoft YaHei',sans-serif"

C_PWR  = "#111111"
C_ADDR = "#1f5fd0"
C_DATA = "#12864a"
C_CTRL = "#c0392b"
C_FT   = "#e07b1a"
C_UART = "#6a3fa0"
C_GRAY = "#6b7280"

out = []


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, s, size=16, color="#111", anchor="start", weight="normal", bg=None):
    if bg:
        w = len(s) * size * 0.62
        out.append(f'<rect x="{x - (w if anchor == "end" else 0) - 3}" y="{y - size + 2}" '
                   f'width="{w + 6}" height="{size + 5}" fill="{bg}" rx="2"/>')
    out.append(f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" fill="{color}" '
               f'text-anchor="{anchor}" font-weight="{weight}">{esc(s)}</text>')


def line(x1, y1, x2, y2, color="#333", w=2, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    out.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" '
               f'stroke-width="{w}" stroke-linecap="round"{d}/>')


def rect(x, y, w, h, fill="#fff", stroke="#333", sw=2, rx=8):
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fill}" '
               f'stroke="{stroke}" stroke-width="{sw}" rx="{rx}"/>')


def module(x, y, w, h, title, color):
    rect(x, y, w, h, "#ffffff", color, 2.5, 10)
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="44" fill="{color}" rx="10"/>')
    out.append(f'<rect x="{x}" y="{y + 30}" width="{w}" height="14" fill="{color}"/>')
    text(x + 16, y + 30, title, 19, "#ffffff", "start", "bold")


# ═════════════════ 画布 ═════════════════
out.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">')
out.append(f'<rect width="{W}" height="{H}" fill="#ffffff"/>')

text(60, 56, "M48T58 芯片编程器 · 原理图", 34, "#111", "start", "bold")
text(60, 88, "DIP-28 离线读写  |  主控 GD32F103C8T6  |  USB 转串口 CH340N  |  v1.0  2026-12-08", 17, C_GRAY)

# 电源轨：5V 给芯片/USB，3.3V 给 MCU 和缓冲器，两条分开画
C_3V3 = "#d97706"
line(60, 116, 1740, 116, C_PWR, 5)
text(64, 108, "5V", 18, C_PWR, "start", "bold")
line(60, 150, 1740, 150, C_3V3, 4)
text(64, 168, "3.3V", 18, C_3V3, "start", "bold")

# 轨上标清楚谁吃哪一路
text(120, 108, "→ U1 核心板 5V 脚 · U2 VCC · J2 pin28/pin26 · R1~R3 上拉 · R8 电源灯", 13, C_GRAY)
text(120, 168, "→ U3 74LVC245A VCC · R4 上拉 · R17 状态灯 · J3 调试口（均由 U1 的 3.3V 引脚输出）", 13, C_GRAY)

# U1 的 3.3V 输出接到 3.3V 轨
line(760, 176, 760, 150, C_3V3, 3)
out.append(f'<circle cx="760" cy="150" r="5" fill="{C_3V3}"/>')

line(60, 1262, 1740, 1262, C_PWR, 5)
text(64, 1286, "GND", 18, C_PWR, "start", "bold")

# ═════════════════ 1. USB 输入 ═════════════════
MX, MY, MW, MH = 60, 186, 250, 460
module(MX, MY, MW, MH, "USB-C 输入 / 保护", C_PWR)
t = MX + 16
text(t, MY + 80, "J1  Type-C 16P 母座", 16, "#111", "start", "bold")
text(t, MY + 108, "电源链路", 14, "#111", "start", "bold")
text(t, MY + 130, "VBUS → F1 500mA", 13, "#111")
text(t, MY + 150, "     → Q1 AO3401 → 5V", 13, "#111")
text(t, MY + 170, "（K1 只切芯片 VCC，见右侧 J2）", 11, C_CTRL)
text(t, MY + 208, "CC1 ─ 5.1k ─ GND", 14, "#111")
text(t, MY + 232, "CC2 ─ 5.1k ─ GND", 14, "#111")
text(t, MY + 270, "D+ ──→ CH340N UD+", 14, C_UART)
text(t, MY + 294, "D- ──→ CH340N UD-", 14, C_UART)
text(t, MY + 332, "C1  100µF / 10V", 14, "#111")
text(t, MY + 356, "C2  0.1µF", 14, "#111")
text(t, MY + 396, "不要用串联肖特基做反接保护，", 12, C_CTRL)
text(t, MY + 414, "0.3V 压降会跌破 M48T58", 12, C_CTRL)
text(t, MY + 432, "的 4.75V 写保护下限。", 12, C_CTRL)

line(MX + MW, 222, 350, 222, C_PWR, 4)

# ═════════════════ 2. CH340N ═════════════════
CX, CY, CW, CH = 350, 186, 240, 330
module(CX, CY, CW, CH, "USB 转串口", C_UART)
text(CX + 16, CY + 80, "U2  CH340N (SOP-8)", 16, "#111", "start", "bold")
text(CX + 16, CY + 112, "5 VCC = 5V    3 GND", 14, "#111")
text(CX + 16, CY + 136, "8 V3 ─ 0.1µF ─ GND", 14, "#111")
text(CX + 16, CY + 168, "1 UD+ ← USB D+", 14, C_UART)
text(CX + 16, CY + 192, "2 UD- ← USB D-", 14, C_UART)
text(CX + 16, CY + 224, "6 TXD → PA10", 14, "#111")
text(CX + 16, CY + 248, "7 RXD ← PA9", 14, "#111")
text(CX + 16, CY + 272, "4 RTS# 悬空", 14, C_GRAY)
text(CX + 16, CY + 304, "IO 3.3V 电平，直连 MCU", 12, C_GRAY)

line(CX + CW, 400, 630, 400, C_UART, 2.5)
line(CX + CW, 424, 630, 424, C_UART, 2.5)

# ═════════════════ 3. 上拉 / 去耦（左侧空白区） ═════════════════
PX, PY, PW, PH = 60, 660, 250, 250
rect(PX, PY, PW, PH, "#fff9f2", C_FT, 2, 8)
text(PX + 16, PY + 30, "上拉 / 去耦", 17, C_FT, "start", "bold")
line(PX + 14, PY + 40, PX + PW - 14, PY + 40, C_FT, 1)
text(PX + 16, PY + 72, "R1  10k  E1 → 5V", 15, "#111")
text(PX + 16, PY + 98, "R2  10k  G  → 5V", 15, "#111")
text(PX + 16, PY + 124, "R3  10k  W  → 5V", 15, "#111")
text(PX + 16, PY + 158, "R4  10k  FT → 3.3V", 15, "#111")
text(PX + 16, PY + 182, "   （FT 开漏，上拉必须）", 13, C_GRAY)
text(PX + 16, PY + 214, "C3  100µF + C4 0.1µF", 15, "#111")
text(PX + 16, PY + 238, "   贴着 ZIF 座放", 13, C_GRAY)

# ---- 指示灯 ----
LX2, LY2, LW2, LH2 = 60, 930, 250, 200
rect(LX2, LY2, LW2, LH2, "#f4fbf5", "#1a7f37", 2, 8)
text(LX2 + 16, LY2 + 30, "指示灯", 17, "#1a7f37", "start", "bold")
line(LX2 + 14, LY2 + 40, LX2 + LW2 - 14, LY2 + 40, "#1a7f37", 1)
text(LX2 + 16, LY2 + 70, "D1  绿 · 电源", 15, "#111")
text(LX2 + 16, LY2 + 92, "5V ─ R8 1k ─ LED ─ GND（常亮）", 12, C_GRAY)
text(LX2 + 16, LY2 + 122, "D2  红 · 状态", 15, "#111")
text(LX2 + 16, LY2 + 144, "3.3V ─ R17 1k ─ LED ─ PA15", 12, C_GRAY)
text(LX2 + 16, LY2 + 166, "低电平点亮；无芯片/出错时亮", 12, C_GRAY)
text(LX2 + 16, LY2 + 188, "心跳灯用核心板自带 PC13（1Hz）", 12, C_GRAY)

# ═════════════════ 4. 主控 ═════════════════
UX, UY, UW, UH = 630, 176, 380, 984
module(UX, UY, UW, UH, "主控 GD32F103C8T6  (LQFP48)", "#243b55")
text(UX + 16, UY + 72, "U1   72MHz / 64KB Flash / 20KB RAM", 15, C_GRAY)

lx = UX + 20
text(lx, UY + 116, "电源 / 调试", 16, "#243b55", "start", "bold")
line(lx, UY + 126, lx + 160, UY + 126, "#243b55", 1)
yy = UY + 158
for s, c in [("5V  ← 5V 轨（只给 LDO 输入）", C_PWR), ("GND", C_PWR), ("3.3V → 3.3V 轨（LDO 输出）", C_3V3),
             ("PA13 → SWDIO", C_GRAY), ("PA14 → SWCLK", C_GRAY), ("PC13 → LED", C_GRAY)]:
    text(lx, yy, s, 14, c)
    yy += 30

text(lx, UY + 372, "串口 USART1", 16, C_UART, "start", "bold")
line(lx, UY + 382, lx + 160, UY + 382, C_UART, 1)
text(lx, UY + 412, "PA9  → TXD", 15, C_UART)
text(lx, UY + 442, "PA10 ← RXD", 15, C_UART)
text(lx, UY + 474, "115200 / 921600  8N1", 13, C_GRAY)

line(UX + 190, UY + 100, UX + 190, UY + UH - 30, "#243b55", 1, dash="6,5")
rx = UX + 200
text(rx, UY + 116, "GPIO 分配", 16, "#243b55", "start", "bold")
line(rx, UY + 126, rx + 164, UY + 126, "#243b55", 1)
gpio_rows = [
    ("PA0", "A0", C_ADDR), ("PA1", "A1", C_ADDR), ("PA2", "A2", C_ADDR),
    ("PA3", "A3", C_ADDR), ("PA4", "A4", C_ADDR), ("PA5", "A5", C_ADDR),
    ("PA6", "A6", C_ADDR), ("PA7", "A7", C_ADDR),
    ("PB0", "A8", C_ADDR), ("PB1", "A9", C_ADDR), ("PB2", "A10", C_ADDR),
    ("PB3", "A11 *", C_ADDR), ("PB4", "A12 *", C_ADDR),
    ("PB5", "E1", C_CTRL), ("PB6", "G", C_CTRL), ("PB7", "W", C_CTRL),
    ("PB8~PB15", "DQ0~DQ7", C_DATA), ("PA8", "FT 输入", C_FT),
    ("PA11", "245 DIR", C_DATA), ("PA12", "245 /OE", C_DATA),
    ("PA15", "错误灯 D2", C_CTRL),
]
yy = UY + 158
for a, b, c in gpio_rows:
    text(rx, yy, a, 15, "#111")
    text(rx + 84, yy, "→", 15, c)
    text(rx + 104, yy, b, 15, c)
    yy += 30
text(rx, yy + 16, "* PB3/PB4 需关 JTAG（SWJ_NOJTAG）", 12, C_GRAY)

# ═════════════════ 地址线：13 条平行 ═════════════════
ADDR_Y0, ADDR_DY = 230, 42
for i, name in enumerate(["A0", "A1", "A2", "A3", "A4", "A5", "A6", "A7",
                          "A8", "A9", "A10", "A11", "A12"]):
    y = ADDR_Y0 + i * ADDR_DY
    line(UX + UW, y, 1330, y, C_ADDR, 2.2)
    text((UX + UW + 1330) / 2, y - 6, name, 13, C_ADDR, "middle", "bold", bg="#ffffff")

# 控制线
for name, y, pull in [("E1  (/CE)", 790, "R1 10k↑5V"),
                      ("G   (/OE)", 832, "R2 10k↑5V"),
                      ("W   (/WE)", 874, "R3 10k↑5V")]:
    line(UX + UW, y, 1330, y, C_CTRL, 2.2)
    text((UX + UW + 1330) / 2, y - 6, name, 13, C_CTRL, "middle", "bold", bg="#ffffff")
    text((UX + UW + 1330) / 2, y + 16, pull, 11, C_FT, "middle", "normal", bg="#ffffff")

# ═════════════════ 5. 74LVC245 ═════════════════
BX, BY, BW, BH = 1080, 940, 180, 240
module(BX, BY, BW, BH, "数据缓冲", C_DATA)
text(BX + 14, BY + 72, "U3  74LVC245A (SOP-20)", 14, "#111", "start", "bold")
text(BX + 14, BY + 96, "20 VCC=3.3V   10 GND", 12, "#111")
text(BX + 14, BY + 120, "2~9   A1~A8 ← PB8~PB15", 12, C_DATA)
text(BX + 14, BY + 142, "18~11 B1~B8 → DQ0~DQ7", 12, C_DATA)
text(BX + 14, BY + 166, "1  DIR = PA11", 12, C_GRAY)
text(BX + 14, BY + 188, "19 /OE = PA12", 12, C_GRAY)
text(BX + 14, BY + 212, "高=写  低=读", 11, C_GRAY)

line(UX + UW, 1085, BX, 1085, C_DATA, 3)
text((UX + UW + BX) / 2, 1076, "PB8~PB15", 11, C_DATA, "middle", "bold", bg="#ffffff")

for i in range(8):
    y = 975 + i * 25
    line(BX + BW, y, 1330, y, C_DATA, 2.2)
    text(BX + BW + 4, y - 4, f"DQ{i}", 11, C_DATA, "start", "bold", bg="#ffffff")

# ═════════════════ 6. ZIF 座 ═════════════════
ZX, ZY, ZW, ZH = 1330, 176, 410, 984
module(ZX, ZY, ZW, ZH, "J2  M48T58  ZIF-28  (600mil)", "#7a3ea1")
text(ZX + 14, ZY + 72, "物理脚序 ↔ 信号（画 PCB 照此表连）", 14, C_GRAY)

zif_left = [
    (1, "FT", C_FT), (2, "A12", C_ADDR), (3, "A7", C_ADDR), (4, "A6", C_ADDR),
    (5, "A5", C_ADDR), (6, "A4", C_ADDR), (7, "A3", C_ADDR), (8, "A2", C_ADDR),
    (9, "A1", C_ADDR), (10, "A0", C_ADDR), (11, "DQ0", C_DATA), (12, "DQ1", C_DATA),
    (13, "DQ2", C_DATA), (14, "VSS", C_PWR),
]
zif_right = [
    (28, "VCC ← K1 ← 5V", C_PWR), (27, "W (/WE)", C_CTRL), (26, "E2 ← K1 常高", C_PWR),
    (25, "A8", C_ADDR), (24, "A9", C_ADDR), (23, "A11", C_ADDR), (22, "G (/OE)", C_CTRL),
    (21, "A10", C_ADDR), (20, "E1 (/CE)", C_CTRL), (19, "DQ7", C_DATA), (18, "DQ6", C_DATA),
    (17, "DQ5", C_DATA), (16, "DQ4", C_DATA), (15, "DQ3", C_DATA),
]

TY = ZY + 108
ROW_H = 60
text(ZX + 22, TY, "脚", 14, C_GRAY, "start", "bold")
text(ZX + 64, TY, "信号", 14, C_GRAY, "start", "bold")
text(ZX + 218, TY, "脚", 14, C_GRAY, "start", "bold")
text(ZX + 260, TY, "信号", 14, C_GRAY, "start", "bold")
line(ZX + 14, TY + 10, ZX + ZW - 14, TY + 10, C_GRAY, 1)

# 斑马纹先画
for i in range(14):
    if i % 2 == 0:
        y = TY + 46 + i * ROW_H
        out.append(f'<rect x="{ZX + 12}" y="{y - 26}" width="{ZW - 24}" height="{ROW_H - 10}" fill="#f6f7fb"/>')

for i in range(14):
    y = TY + 46 + i * ROW_H
    pl, sl, cl = zif_left[i]
    pr, sr, cr = zif_right[i]
    text(ZX + 22, y, str(pl), 17, "#111", "start", "bold")
    text(ZX + 64, y, sl, 16, cl)
    text(ZX + 218, y, str(pr), 17, "#111", "start", "bold")
    text(ZX + 260, y, sr, 16, cr)

# 电源进 ZIF
line(ZX + 130, 116, ZX + 130, ZY, C_PWR, 4)
line(ZX + 320, 1262, ZX + 320, ZY + ZH, C_PWR, 4)

# ═════════════════ 图例 ═════════════════
LY = 1310
x = 60
for c, s in [(C_ADDR, "地址总线 13"), (C_DATA, "数据总线 8"), (C_CTRL, "控制线 3"),
             (C_FT, "FT / 上拉"), (C_UART, "串口 2"), (C_PWR, "5V"), ("#d97706", "3.3V")]:
    line(x, LY, x + 26, LY, c, 4)
    text(x + 32, LY + 5, s, 14, "#333")
    x += 175

text(1740, LY + 5, "读 = 安全 / 写 = 覆盖 · 写前必须先备份", 15, C_CTRL, "end", "bold")

out.append("</svg>")

with open("schematic.svg", "w", encoding="utf-8") as f:
    f.write("\n".join(out))
print("schematic.svg OK")
