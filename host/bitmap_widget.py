# -*- coding: utf-8 -*-
"""SRAM 坏位图：8192 个地址画成 256×32 格（每格 = 1 字节地址）

绿 = 通过；红 = 该地址任一位出错；灰 = 时钟寄存器区（1FF8-1FFF，不测）；白 = 未测。
点某个格子发 clicked(addr)。
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPainter, QFont
from PySide6.QtWidgets import QWidget

COLS = 256
ROWS = 32
MEM_SIZE = 8192
SRAM_SIZE = 0x1FF8

C_BG_SRAM = QColor("#dcecd8")   # 通过
C_BG_CLOCK = QColor("#e6e6e6")  # 时钟寄存器区
C_BG_BAD = QColor("#d32f2f")    # 出错
C_BG_EMPTY = QColor("#fafafa")  # 未测


class BadBitMap(QWidget):
    clicked = Signal(int)

    def __init__(self):
        super().__init__()
        self.bad = {}
        self.tested = False
        self.setMinimumHeight(140)
        self.setMinimumWidth(400)
        self.setToolTip("每个格子是一个地址（0x0000-0x1FFF，从左到右、从上到下）")

    def clear(self):
        self.bad = {}
        self.tested = False
        self.update()

    def set_result(self, bad: dict, tested: bool = True):
        self.bad = dict(bad)
        self.tested = tested
        self.update()

    # ---------- 画 ----------
    def _geom(self):
        w = max(self.width() - 4, 1)
        h = max(self.height() - 4, 1)
        cell = max(1, min(w // COLS, h // ROWS))
        ox = (self.width() - cell * COLS) // 2
        oy = (self.height() - cell * ROWS) // 2
        return cell, ox, oy

    def paintEvent(self, _e):
        p = QPainter(self)
        cell, ox, oy = self._geom()
        p.fillRect(self.rect(), QColor("#ffffff"))

        for row in range(ROWS):
            base = row * COLS
            for col in range(COLS):
                a = base + col
                if self.tested and a in self.bad:
                    c = C_BG_BAD
                elif not self.tested:
                    c = C_BG_EMPTY if a < SRAM_SIZE else C_BG_CLOCK
                elif a < SRAM_SIZE:
                    c = C_BG_SRAM
                else:
                    c = C_BG_CLOCK
                p.fillRect(ox + col * cell, oy + row * cell, cell, cell, c)

        if not self.tested:
            p.setPen(QColor("#888"))
            p.setFont(QFont("", 10))
            p.drawText(self.rect(), Qt.AlignCenter, "未测（点「开始自检」）")
        p.end()

    def mousePressEvent(self, e):
        cell, ox, oy = self._geom()
        col = int((e.position().x() - ox) // cell)
        row = int((e.position().y() - oy) // cell)
        if 0 <= col < COLS and 0 <= row < ROWS:
            self.clicked.emit(row * COLS + col)
        super().mousePressEvent(e)
