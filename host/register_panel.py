# -*- coding: utf-8 -*-
"""诊断页：M48T58 时钟寄存器原始数据表（1FF8h-1FFFh，共 8 字节）

数据来源：固件 CMD_READ_RTC，固件在读之前先置控制寄存器 R=1 冻结镜像，
保证这 8 个字节是同一时刻的快照。这里只做展示，不做任何换算/写入。
"""

import platform

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QHeaderView, QAbstractItemView, QApplication
)

MONO = "Menlo" if platform.system() == "Darwin" else "Consolas"

# (地址, 寄存器名, read_rtc() 里的键)
REGISTERS = [
    (0x1FF8, "控制寄存器", "ctrl"),
    (0x1FF9, "秒", "sec"),
    (0x1FFA, "分", "min"),
    (0x1FFB, "时", "hour"),
    (0x1FFC, "星期 / 控制位", "day"),
    (0x1FFD, "日期 / 电池", "date"),
    (0x1FFE, "月", "month"),
    (0x1FFF, "年", "year"),
]


def _bcd(v: int) -> int:
    return ((v >> 4) & 0x0F) * 10 + (v & 0x0F)


def _bcd_bad(v: int) -> bool:
    """任一半字节 > 9 就是非法 BCD"""
    return ((v >> 4) & 0x0F) > 9 or (v & 0x0F) > 9


def _dec(v: int) -> str:
    """BCD 转十进制字符串；非法时加标注"""
    s = str(_bcd(v))
    if _bcd_bad(v):
        s += "（BCD 非法）"
    return s


def _bit(v: int, n: int) -> int:
    return (v >> n) & 1


def decode_line(addr: int, v: int) -> str:
    """把单个寄存器原始字节翻成人话（只读展示）"""
    if addr == 0x1FF8:
        cal = v & 0x1F
        return (f"W(写使能)={_bit(v, 7)}  R(读保持)={_bit(v, 6)}  "
                f"S(校准符号)={_bit(v, 5)}  校准值={cal:02X}h")
    if addr == 0x1FF9:
        st = _bit(v, 7)
        return f"秒={_dec(v & 0x7F)}  ST={st}（1=停振 0=走时）"
    if addr == 0x1FFA:
        return f"分={_dec(v & 0x7F)}"
    if addr == 0x1FFB:
        return f"时={_dec(v & 0x3F)}"
    if addr == 0x1FFC:
        return (f"星期={v & 0x07}  FT={_bit(v, 6)}（512Hz）  "
                f"CEB={_bit(v, 5)}  CB={_bit(v, 4)}")
    if addr == 0x1FFD:
        return (f"日期={_dec(v & 0x3F)}  BL={_bit(v, 6)}（1=电池低）  "
                f"BLE={_bit(v, 7)}（1=电池监测使能）")
    if addr == 0x1FFE:
        return f"月={_dec(v & 0x1F)}"
    if addr == 0x1FFF:
        return f"年=20{_dec(v)}"
    return ""


class RegisterPanel(QWidget):
    """8 个时钟寄存器的原始值表（地址 / 原始值 / 二进制 / 含义）"""

    HEADERS = ["地址", "寄存器", "原始值", "二进制", "含义"]

    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)

        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel("时钟寄存器原始数据（1FF8h … 1FFFh）")
        title.setStyleSheet("font-size:15px;font-weight:bold;color:#333;")
        head.addWidget(title)
        head.addStretch(1)
        self.btn_copy = QPushButton("复制原始数据")
        self.btn_copy.setMinimumHeight(28)
        self.btn_copy.clicked.connect(self._copy)
        head.addWidget(self.btn_copy)
        v.addLayout(head)

        self.table = QTableWidget(len(REGISTERS), len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setShowGrid(True)
        self.table.setAlternatingRowColors(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 78)
        self.table.setColumnWidth(1, 120)
        self.table.setColumnWidth(2, 78)
        self.table.setColumnWidth(3, 108)
        self.table.verticalHeader().setDefaultSectionSize(25)

        mono = QFont(MONO, 12)
        for r, (addr, name, _key) in enumerate(REGISTERS):
            it_addr = QTableWidgetItem(f"{addr:04X}h")
            it_name = QTableWidgetItem(name)
            it_addr.setFont(mono)
            it_addr.setTextAlignment(Qt.AlignCenter)
            it_name.setTextAlignment(Qt.AlignCenter)
            it_addr.setForeground(QColor("#555555"))
            self.table.setItem(r, 0, it_addr)
            self.table.setItem(r, 1, it_name)
            for c in (2, 3, 4):
                it = QTableWidgetItem("—")
                it.setFont(mono if c in (2, 3) else QFont("", 12))
                it.setTextAlignment(Qt.AlignCenter if c in (2, 3) else Qt.AlignVCenter | Qt.AlignLeft)
                self.table.setItem(r, c, it)
        v.addWidget(self.table, 1)

        self.lb_info = QLabel("未读取（连接后点「刷新状态」）")
        self.lb_info.setStyleSheet("color:#777;font-size:12px;")
        v.addWidget(self.lb_info)

    # ---------- 数据 ----------
    def set_raw(self, r: dict):
        """r 是 m48_protocol.read_rtc() 的返回字典（8 个原始字节）"""
        for i, (addr, _name, key) in enumerate(REGISTERS):
            v = int(r.get(key, 0)) & 0xFF
            self.table.item(i, 2).setText(f"{v:02X}h")
            self.table.item(i, 3).setText(f"{v:08b}"[:4] + " " + f"{v:08b}"[4:])
            self.table.item(i, 4).setText(decode_line(addr, v))
        self.lb_info.setText(
            "来源：读时钟命令（固件先置 R=1 冻结镜像再读 8 字节） · 星期 1=周日…7=周六 · "
            "这 8 个字节不参与校验/比较")

    def set_idle(self):
        for i in range(len(REGISTERS)):
            for c in (2, 3, 4):
                self.table.item(i, c).setText("—")
        self.lb_info.setText("未读取（连接后点「刷新状态」）")

    def as_text(self) -> str:
        lines = ["地址\t寄存器\t原始值\t二进制\t含义"]
        for i, (addr, name, _key) in enumerate(REGISTERS):
            cells = [self.table.item(i, c).text() for c in range(len(self.HEADERS))]
            lines.append("\t".join(cells))
        return "\n".join(lines)

    def _copy(self):
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self.as_text())
            self.lb_info.setText("原始数据已复制到剪贴板")
