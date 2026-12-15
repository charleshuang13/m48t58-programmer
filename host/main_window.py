# -*- coding: utf-8 -*-
"""M48T58 编程器上位机"""

import datetime
import html as html_mod
import os
import platform
import time
import types

from PySide6.QtCore import Qt, QAbstractTableModel, QModelIndex, QTimer
from PySide6.QtGui import QColor, QFont, QIntValidator
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QComboBox, QPushButton, QTabWidget, QTableView, QFileDialog,
    QMessageBox, QProgressBar, QLineEdit, QFrame, QStatusBar, QGroupBox,
    QSizePolicy, QHeaderView, QInputDialog, QTextBrowser, QCheckBox,
    QSpinBox, QPlainTextEdit
)

from m48_protocol import (
    M48Device, ProtocolError, list_serial_ports, MEM_SIZE, SRAM_SIZE,
    rtc_to_datetime, datetime_to_rtc, bcd2int, int2bcd,
    calibration_for_hz, APP_MAX_SIZE, BOOT_TAG
)
from register_panel import RegisterPanel
from chip_check import inspect_chip, run_sram_selftest, describe_bad
from bitmap_widget import BadBitMap
from stability_test import (
    run_link, run_rtc, run_fuzz, run_reset, run_upgrade, run_all, DEFAULT_IMAGE
)

IS_MAC = platform.system() == "Darwin"
MONO = "Menlo" if IS_MAC else "Consolas"
C_OK = "#1a7f37"
C_WARN = "#b26a00"
C_ERR = "#c62828"
C_IDLE = "#888888"


class HexModel(QAbstractTableModel):
    COLS = 17

    def __init__(self):
        super().__init__()
        self.mem = bytearray(MEM_SIZE)
        self.orig = bytearray(MEM_SIZE)   # 基线（上次读取/加载），用来标「改过」
        self.diff_rows = set()            # 与外部文件比较不同的行
        self.dirty_rows = set()           # 相对基线被手动改过的行

    def rowCount(self, parent=QModelIndex()):
        return MEM_SIZE // 16

    def columnCount(self, parent=QModelIndex()):
        return self.COLS

    def flags(self, index):
        base = super().flags(index)
        if not index.isValid():
            return base
        return base | Qt.ItemIsSelectable | (Qt.ItemIsEditable if index.column() > 0 else Qt.ItemIsEnabled)

    def setData(self, index, value, role=Qt.EditRole):
        if role != Qt.EditRole or not index.isValid() or index.column() == 0:
            return False
        txt = str(value).strip().upper()
        if txt.startswith("0X"):
            txt = txt[2:]
        if len(txt) == 0 or len(txt) > 2:
            return False
        try:
            v = int(txt, 16)
        except ValueError:
            return False
        if v < 0 or v > 0xFF:
            return False
        r, c = index.row(), index.column()
        addr = r * 16 + c - 1
        if self.mem[addr] == v:
            return True
        self.mem[addr] = v
        r0 = r * 16
        if bytes(self.mem[r0:r0 + 16]) != bytes(self.orig[r0:r0 + 16]):
            self.dirty_rows.add(r)
        else:
            self.dirty_rows.discard(r)
        self.dataChanged.emit(self.index(r, 0), self.index(r, self.COLS - 1))
        return True

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r, c = index.row(), index.column()
        if role == Qt.DisplayRole:
            if c == 0:
                return f"{r * 16:04X}"
            return f"{self.mem[r * 16 + c - 1]:02X}"
        if role == Qt.TextAlignmentRole:
            return int(Qt.AlignCenter)
        if role == Qt.FontRole:
            f = QFont(MONO, 11)
            return f
        if role == Qt.ForegroundRole:
            if c == 0:
                return QColor("#909090")
            return QColor("#202020")
        if role == Qt.BackgroundRole:
            if r in self.dirty_rows:
                return QColor("#fff3cd")     # 黄：手动改过
            if r in self.diff_rows:
                return QColor("#ffe3e3")     # 红：与比较文件不一致
            if c == 0:
                return QColor("#f4f5f7")
        return None

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return "" if section == 0 else f"{section - 1:X}"
        return None

    def load(self, data: bytes):
        self.beginResetModel()
        self.mem[:] = data[:MEM_SIZE]
        self.orig[:] = data[:MEM_SIZE]
        self.diff_rows.clear()
        self.dirty_rows.clear()
        self.endResetModel()

    def set_orig(self, data: bytes):
        """更新基线（加载文件/读取后）：当前内容视为未修改"""
        self.orig[:] = data[:MEM_SIZE]
        self._recompute_dirty()

    def _recompute_dirty(self):
        self.dirty_rows.clear()
        for r in range(MEM_SIZE // 16):
            a = r * 16
            if self.mem[a:a + 16] != self.orig[a:a + 16]:
                self.dirty_rows.add(r)
        self.model_reset_safe()

    def modified_addrs(self):
        out = []
        for a in range(MEM_SIZE):
            if self.mem[a] != self.orig[a]:
                out.append(a)
        return out

    def mark_diff(self, other: bytes, limit: int = MEM_SIZE):
        """标红不一致的行。limit 之外（时钟寄存器 1FF8-1FFF）不参与比较。"""
        limit = min(limit, MEM_SIZE)
        self.diff_rows.clear()
        for r in range(MEM_SIZE // 16):
            a0 = r * 16
            if a0 >= limit:
                break
            b0 = min(a0 + 16, limit)
            if self.mem[a0:b0] != other[a0:b0]:
                self.diff_rows.add(r)
        self.model_reset_safe()

    def model_reset_safe(self):
        self.dataChanged.emit(self.index(0, 0),
                              self.index(MEM_SIZE // 16 - 1, self.COLS - 1))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.dev = M48Device()
        self.model = HexModel()
        self.backup_path = None
        self.baseline = None
        self._cal_suggestion = None
        self._cal_hz = None
        self.fw_version = ""
        self._selftest_orig = None

        self.setWindowTitle("M48T58 编程器")
        self.resize(1080, 780)

        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)

        self._build()
        self._set_connected(False)
        self.refresh_ports()

    # ================= UI =================
    def _build(self):
        root = QWidget()
        self.setCentralWidget(root)
        v = QVBoxLayout(root)
        v.setContentsMargins(14, 12, 14, 10)
        v.setSpacing(10)

        # ---- 连接栏 ----
        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(QLabel("串口"))
        self.cb_port = QComboBox()
        self.cb_port.setMinimumWidth(200)
        bar.addWidget(self.cb_port)

        self.btn_refresh = QPushButton("刷新")
        self.btn_refresh.setFixedWidth(64)
        self.btn_refresh.clicked.connect(self.refresh_ports)
        bar.addWidget(self.btn_refresh)

        bar.addWidget(QLabel("波特率"))
        self.cb_baud = QComboBox()
        self.cb_baud.addItems(["115200"])
        self.cb_baud.setFixedWidth(100)
        self.cb_baud.setEnabled(False)
        bar.addWidget(self.cb_baud)

        self.btn_connect = QPushButton("连接")
        self.btn_connect.setFixedWidth(80)
        self.btn_connect.clicked.connect(self.toggle_connect)
        bar.addWidget(self.btn_connect)

        bar.addStretch(1)
        self.lb_conn = QLabel("未连接")
        self.lb_conn.setStyleSheet(f"color:{C_IDLE};font-weight:bold;")
        bar.addWidget(self.lb_conn)
        v.addLayout(bar)

        # ---- Tab ----
        self.tabs = QTabWidget()
        self.tabs.addTab(self._tab_data(), "数据")
        self.tabs.addTab(self._tab_rtc(), "时钟")
        self.tabs.addTab(self._tab_diag(), "诊断")
        self.tabs.addTab(self._tab_inspect(), "体检")
        self.tabs.addTab(self._tab_stability(), "稳定")
        v.addWidget(self.tabs, 1)

        # ---- 进度 + 状态 ----
        self.progress = QProgressBar()
        self.progress.setTextVisible(True)
        self.progress.setMaximumHeight(16)
        self.progress.setValue(0)
        v.addWidget(self.progress)

        self.setStatusBar(QStatusBar())
        self.statusBar().showMessage("就绪")

    def _btn(self, text, slot, width=None):
        b = QPushButton(text)
        b.setMinimumHeight(32)
        if width:
            b.setFixedWidth(width)
        b.clicked.connect(slot)
        return b

    def _tab_data(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(10, 12, 10, 10)
        v.setSpacing(10)

        row1 = QHBoxLayout()
        row1.setSpacing(8)
        self.btn_read = self._btn("读取全部", self.do_read_all)
        self.btn_read_part = self._btn("读取区间", self.do_read_part)
        self.btn_write = self._btn("写入芯片", self.do_write)
        self.btn_verify = self._btn("校验", self.do_verify)
        for b in (self.btn_read, self.btn_read_part, self.btn_write, self.btn_verify):
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            row1.addWidget(b, 1)
        v.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        self.btn_load = self._btn("加载文件", self.do_load)
        self.btn_save = self._btn("保存文件", self.do_save)
        self.btn_cmp = self._btn("与文件比较", self.do_compare)
        self.btn_patch = self._btn("导出差异", self.do_export_patch)
        for b in (self.btn_load, self.btn_save, self.btn_cmp, self.btn_patch):
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            row2.addWidget(b, 1)
        v.addLayout(row2)

        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(False)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QTableView.SingleSelection)
        self.table.setSelectionBehavior(QTableView.SelectItems)
        # 双击或选中后直接敲键就能改字节，回车确认
        self.table.setEditTriggers(QTableView.DoubleClicked | QTableView.EditKeyPressed)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.setColumnWidth(0, 56)
        for c in range(1, 17):
            hh.setSectionResizeMode(c, QHeaderView.Stretch)
        self.table.verticalHeader().setDefaultSectionSize(23)
        v.addWidget(self.table, 1)

        self.lb_data = QLabel("等待读取")
        self.lb_data.setStyleSheet("color:#666;")
        v.addWidget(self.lb_data)

        hint = QLabel(
            "表格可以直接双击改字节（十六进制两位）。黄色行=改过还没保存，红色行=和比较文件不同。\n"
            "校验/比较只针对 0000–1FF7（8184 字节 SRAM）；1FF8–1FFF 是时钟寄存器："
            "秒/分/时每秒在变，写入要控制寄存器 W=1，所以不参与校验。")
        hint.setStyleSheet("color:#888;font-size:12px;")
        v.addWidget(hint)
        return w

    def _tab_rtc(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(24, 22, 24, 20)
        v.setSpacing(14)

        self.lb_clock = QLabel("--:--:--")
        self.lb_clock.setAlignment(Qt.AlignCenter)
        self.lb_clock.setStyleSheet(
            f"font-family:{MONO};font-size:44px;font-weight:bold;color:#1b2430;")
        v.addWidget(self.lb_clock)

        self.lb_date = QLabel("----年--月--日")
        self.lb_date.setAlignment(Qt.AlignCenter)
        self.lb_date.setStyleSheet("font-size:18px;color:#555;")
        v.addWidget(self.lb_date)

        self.lb_rtc_state = QLabel(" ")
        self.lb_rtc_state.setAlignment(Qt.AlignCenter)
        self.lb_rtc_state.setStyleSheet("font-size:15px;font-weight:bold;")
        v.addWidget(self.lb_rtc_state)

        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet("color:#ddd;")
        v.addWidget(line)

        row1 = QHBoxLayout()
        row1.setSpacing(8)
        for b in (self._btn("读取时钟", self.do_read_rtc),
                  self._btn("写入本机时间", self.do_write_rtc_now),
                  self._btn("手动设置", self.do_write_rtc_manual)):
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.setMinimumWidth(150)
            row1.addWidget(b, 1)
        v.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        for b in (self._btn("启动振荡", self.do_start_osc),
                  self._btn("停止振荡", self.do_stop_osc),
                  self._btn("测频", self.do_measure_ft)):
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.setMinimumWidth(150)
            row2.addWidget(b, 1)
        v.addLayout(row2)

        row3 = QHBoxLayout()
        row3.setSpacing(8)
        for b in (self._btn("高精度测频", self.do_ft_precise),
                  self._btn("写入校准", self.do_apply_cal),
                  self._btn("清除校准", self.do_clear_cal)):
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.setMinimumWidth(150)
            row3.addWidget(b, 1)
        v.addLayout(row3)

        self.lb_rtc_msg = QLabel(" ")
        self.lb_rtc_msg.setStyleSheet("color:#666;")
        self.lb_rtc_msg.setWordWrap(True)
        v.addWidget(self.lb_rtc_msg)
        v.addStretch(1)
        return w

    def _tab_diag(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(24, 22, 24, 20)
        v.setSpacing(12)

        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(14)

        self.diag = {}
        rows = [
            ("present", "芯片状态"), ("batt", "电池"), ("osc", "振荡器"),
            ("bcd", "时间数据"), ("ft", "FT 频率"),
        ]
        for i, (key, title) in enumerate(rows):
            lab = QLabel(title)
            lab.setStyleSheet("font-size:16px;color:#333;")
            val = QLabel("—")
            val.setStyleSheet("font-size:16px;font-weight:bold;color:#888;")
            grid.addWidget(lab, i, 0)
            grid.addWidget(val, i, 1)
            self.diag[key] = val

        grid.setColumnStretch(2, 1)
        v.addLayout(grid)

        row = QHBoxLayout()
        row.setSpacing(8)
        b1 = self._btn("刷新状态", self.do_refresh_status)
        b2 = self._btn("设置电池监测", self.do_set_ble)
        self.btn_upgrade = self._btn("固件升级…", self.do_upgrade)
        for b in (b1, b2, self.btn_upgrade):
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.setMinimumWidth(150)
            row.addWidget(b, 1)
        v.addLayout(row)

        self.lb_fw = QLabel("固件版本：—（连上后显示）")
        self.lb_fw.setStyleSheet("color:#555;font-size:13px;")
        self.lb_fw.setWordWrap(True)
        v.addWidget(self.lb_fw)

        self.reg_panel = RegisterPanel()
        v.addWidget(self.reg_panel, 1)

        tip = QLabel(
            "电池监测需要先点「设置电池监测」，然后把编程器断电再插一次，\n"
            "下次上电时芯片才会重新测量电池电压。\n"
            "固件升级走串口（设备会重启进 bootloader，写完自己跳回 app）；"
            "首次需要先用 ST-Link 烧一次 bootloader。")
        tip.setStyleSheet("color:#777;font-size:13px;")
        v.addWidget(tip)
        return w

    def _tab_inspect(self):
        """体检页：芯片验货 + SRAM 自检（坏位图）"""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 10)
        v.setSpacing(10)

        # ---- 芯片验货 ----
        g1 = QGroupBox("芯片验货（只读，不动芯片内容）")
        g1.setStyleSheet("QGroupBox{font-weight:bold;} QGroupBox::title{padding:0 4px;}")
        v1 = QVBoxLayout(g1)
        v1.setSpacing(8)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_inspect = self._btn("开始验货", self.do_inspect)
        self.btn_copy_report = self._btn("复制报告", self.do_copy_report)
        self.btn_inspect.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.btn_copy_report.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.btn_copy_report.setEnabled(False)
        row.addWidget(self.btn_inspect, 1)
        row.addWidget(self.btn_copy_report, 1)
        v1.addLayout(row)

        self.lb_verdict = QLabel("还没验过 —— 点「开始验货」（会读整片 8192 字节，约 2 秒）")
        self.lb_verdict.setStyleSheet("font-size:16px;font-weight:bold;color:#666;")
        self.lb_verdict.setWordWrap(True)
        v1.addWidget(self.lb_verdict)

        self.tb_report = QTextBrowser()
        self.tb_report.setStyleSheet("font-size:13px;")
        self.tb_report.setMinimumHeight(120)
        v1.addWidget(self.tb_report, 1)
        v.addWidget(g1, 3)

        # ---- SRAM 自检 ----
        g2 = QGroupBox("SRAM 自检（写测试图案会覆盖芯片内容）")
        g2.setStyleSheet("QGroupBox{font-weight:bold;} QGroupBox::title{padding:0 4px;}")
        v2 = QVBoxLayout(g2)
        v2.setSpacing(8)

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        self.btn_selftest = self._btn("开始自检", self.do_selftest)
        self.chk_restore = QCheckBox("测完写回原数据")
        self.chk_restore.setChecked(True)
        self.lb_self = QLabel("未测")
        self.lb_self.setStyleSheet("color:#666;")
        row2.addWidget(self.btn_selftest, 2)
        row2.addWidget(self.chk_restore, 1)
        row2.addWidget(self.lb_self, 2)
        v2.addLayout(row2)

        self.bitmap = BadBitMap()
        self.bitmap.setToolTip("")
        self.bitmap.clicked.connect(self._on_bitmap_click)
        v2.addWidget(self.bitmap, 1)

        leg = QLabel("绿=通过　红=该地址任一位错　灰=时钟寄存器区（1FF8–1FFF，不测）　"
                     "点格子看该地址出错位")
        leg.setStyleSheet("color:#777;font-size:12px;")
        v2.addWidget(leg)

        self.lb_self_detail = QLabel(" ")
        self.lb_self_detail.setStyleSheet(f"color:#555;font-size:12px;font-family:{MONO};")
        self.lb_self_detail.setWordWrap(True)
        v2.addWidget(self.lb_self_detail)
        v.addWidget(g2, 4)
        return w

    def _tab_stability(self):
        """稳定页：长时间压测（链路/写读/走时/fuzz/复位/升级循环/一键冒烟）"""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 10)
        v.setSpacing(10)

        tip = QLabel(
            "直连实物板跑压力/老化测试：测试期间串口独占，其他页签和连接按钮会临时禁用，"
            "「停止」随时可点（当前这一轮做完就停）。\n"
            "读全片一轮约 1.4 秒；写读循环会覆盖芯片（自动备份+写回）；"
            "固件升级循环用 firmware/.pio/build/gd32f103c8/firmware.bin，每轮消耗 1 次 Flash 擦写周期。")
        tip.setStyleSheet("color:#666;font-size:12px;")
        tip.setWordWrap(True)
        v.addWidget(tip)

        # 也是给 _stab_modes 做数据源
        self._stab_modes = [
            ("link", "链路压测：读全片 + 心跳", 200, "轮数"),
            ("write", "写读循环：整片写 + 读回", 50, "轮数"),
            ("rtc", "走时监测：每秒读时钟", 3600, "秒数"),
            ("fuzz", "协议乱帧 fuzz", 500, "轮数"),
            ("reset", "复位测试：ST-Link reset", 20, "次数"),
            ("upgrade", "固件升级循环", 3, "轮数"),
            ("all", "一键冒烟：短组合（约 2 分钟）", 0, "—"),
        ]

        row = QHBoxLayout()
        row.setSpacing(8)
        self.cb_stab = QComboBox()
        for _k, title, _dv, _unit in self._stab_modes:
            self.cb_stab.addItem(title)
        self.cb_stab.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        row.addWidget(self.cb_stab, 4)
        self.lb_stab_n = QLabel("轮数")
        self.lb_stab_n.setStyleSheet("font-size:13px;color:#444;")
        row.addWidget(self.lb_stab_n)
        self.sp_stab = QSpinBox()
        self.sp_stab.setRange(0, 10_000_000)
        self.sp_stab.setFixedWidth(110)
        self.sp_stab.setMinimumHeight(30)
        row.addWidget(self.sp_stab)
        v.addLayout(row)

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        self.btn_stab_start = self._btn("开始测试", self.do_stability_start)
        self.btn_stab_stop = self._btn("停止", self.do_stability_stop)
        self.btn_stab_stop.setEnabled(False)
        for b in (self.btn_stab_start, self.btn_stab_stop):
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            row2.addWidget(b, 1)
        v.addLayout(row2)

        self.lb_stab_result = QLabel("空闲 —— 选一项点「开始测试」")
        self.lb_stab_result.setStyleSheet(f"font-size:16px;font-weight:bold;color:{C_IDLE};")
        self.lb_stab_result.setWordWrap(True)
        v.addWidget(self.lb_stab_result)

        self.tb_stab = QPlainTextEdit()
        self.tb_stab.setReadOnly(True)
        self.tb_stab.setStyleSheet(f"font-family:{MONO};font-size:12px;")
        self.tb_stab.setMinimumHeight(140)
        v.addWidget(self.tb_stab, 1)

        self.cb_stab.currentIndexChanged.connect(self._stab_mode_changed)
        self._stab_stop = False
        self._stab_running = False
        self._stab_mode_changed()
        return w

    def _stab_mode_changed(self):
        key, _title, dv, unit = self._stab_modes[self.cb_stab.currentIndex()]
        self.sp_stab.setEnabled(key != "all")
        self.sp_stab.setValue(dv)
        self.lb_stab_n.setText(unit)

    # ================= 连接 =================
    def refresh_ports(self):
        ports = list_serial_ports()
        cur = self.cb_port.currentText()
        self.cb_port.clear()
        self.cb_port.addItems(ports)
        if cur in ports:
            self.cb_port.setCurrentText(cur)
        if not ports:
            self.statusBar().showMessage("没找到串口设备")

    def toggle_connect(self):
        if self.dev.connected:
            self.dev.close()
            self._set_connected(False)
            self.statusBar().showMessage("已断开")
            return
        port = self.cb_port.currentText().strip()
        if not port:
            QMessageBox.warning(self, "提示", "先选一个串口")
            return
        try:
            info = self.dev.open(port, 115200)
        except Exception as e:
            QMessageBox.critical(self, "连接失败", str(e))
            return
        self.fw_version = info.split(" / ")[0].strip()
        self._update_fw_label()
        self._set_connected(True)
        self.statusBar().showMessage(f"已连接 {port} · {info}")
        self.do_refresh_status()

    def _update_fw_label(self):
        v = self.fw_version
        if not v:
            self.lb_fw.setText("固件版本：—（连上后显示）")
            self.lb_fw.setStyleSheet("color:#555;font-size:13px;")
        elif BOOT_TAG in v:
            self.lb_fw.setText(f"当前在 bootloader 模式：{v} —— 点「固件升级…」重写 app")
            self.lb_fw.setStyleSheet(f"color:{C_WARN};font-size:13px;font-weight:bold;")
        elif v.endswith("1.0.0"):
            self.lb_fw.setText(
                f"固件版本：{v}（老版本：没有高精度测频/校准/串口升级；"
                "要新功能得先用 ST-Link 烧一次 firmware/burn_all.sh）")
            self.lb_fw.setStyleSheet(f"color:{C_WARN};font-size:13px;")
        else:
            self.lb_fw.setText(f"固件版本：{v}")
            self.lb_fw.setStyleSheet(f"color:{C_OK};font-size:13px;font-weight:bold;")

    def _set_connected(self, ok: bool):
        for b in (self.btn_read, self.btn_read_part, self.btn_write, self.btn_verify,
                  self.btn_load, self.btn_save, self.btn_cmp, self.btn_patch,
                  self.btn_inspect, self.btn_selftest, self.btn_stab_start):
            b.setEnabled(ok)
        for b in self.tabs.widget(1).findChildren(QPushButton):
            b.setEnabled(ok)
        for b in self.tabs.widget(2).findChildren(QPushButton):
            b.setEnabled(ok)

        self.btn_connect.setText("断开" if ok else "连接")
        self.cb_port.setEnabled(not ok)
        self.btn_refresh.setEnabled(not ok)
        if ok:
            self.lb_conn.setText("● 已连接")
            self.lb_conn.setStyleSheet(f"color:{C_OK};font-weight:bold;")
            self.timer.start()
        else:
            self.fw_version = ""
            self._update_fw_label()
            self.lb_conn.setText("● 未连接")
            self.lb_conn.setStyleSheet(f"color:{C_IDLE};font-weight:bold;")
            self.timer.stop()
            self.reg_panel.set_idle()

    def _tick(self):
        if not self.dev.connected:
            return
        try:
            r = self.dev.read_rtc()
            self._show_rtc(r)
            self.reg_panel.set_raw(r)
        except Exception:
            pass

    # ================= 数据操作 =================
    def _guard(self):
        if not self.dev.connected:
            QMessageBox.warning(self, "提示", "先连接编程器")
            return False
        return True

    def _progress_cb(self, maximum):
        self.progress.setMaximum(maximum)
        self.progress.setValue(0)

        def cb(n):
            self.progress.setValue(n)
            QApplication.processEvents()

        return cb

    def do_read_all(self):
        if not self._guard():
            return
        t0 = time.time()
        try:
            cb = self._progress_cb(MEM_SIZE)
            data = self.dev.read_mem(0, MEM_SIZE, cb)
        except Exception as e:
            QMessageBox.critical(self, "读取失败", str(e))
            return
        self.model.load(data)
        self.baseline = bytes(data)
        self.backup_path = None
        dt = time.time() - t0
        self.lb_data.setText(f"已读取 {len(data)} 字节，用时 {dt:.2f} 秒")
        self.statusBar().showMessage("读取完成")

    def do_read_part(self):
        if not self._guard():
            return
        text, ok = QInputDialog.getText(
            self, "读取区间", "输入起始地址和长度，格式：起始,长度（十六进制也行，带 0x）")
        if not ok or not text.strip():
            return
        try:
            a, n = [x.strip() for x in text.replace("，", ",").split(",")]
            addr = int(a, 0)
            length = int(n, 0)
            if addr < 0 or length <= 0 or addr + length > MEM_SIZE:
                raise ValueError
        except Exception:
            QMessageBox.warning(self, "格式错误", "例子：0x1000,256")
            return
        try:
            cb = self._progress_cb(length)
            data = self.dev.read_mem(addr, length, cb)
        except Exception as e:
            QMessageBox.critical(self, "读取失败", str(e))
            return
        self.model.mem[addr:addr + length] = data
        self.model.model_reset_safe()
        self.lb_data.setText(f"读取 0x{addr:04X} 起 {length} 字节")

    def do_write(self):
        if not self._guard():
            return
        if not self._ensure_backup():
            return

        r = QMessageBox.question(
            self, "确认写入",
            "这会把 8192 字节全部写进芯片，原来的数据会被覆盖。\n\n"
            f"当前芯片内容已备份到：\n{self.backup_path}\n\n确定写入吗？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if r != QMessageBox.Yes:
            return

        payload = bytes(self.model.mem)
        try:
            cb = self._progress_cb(MEM_SIZE)
            self.dev.write_mem(0, payload, cb)
            cb = self._progress_cb(SRAM_SIZE)
            diff = self.dev.verify(0, payload[:SRAM_SIZE], cb)
        except Exception as e:
            QMessageBox.critical(self, "写入失败", str(e))
            return

        if diff == 0:
            self.lb_data.setText(
                "写入完成，校验通过（0000–1FF7 共 8184 字节一致；时钟寄存器不参与校验）")
            self.statusBar().showMessage("写入并校验成功")
            self.model.set_orig(bytes(self.model.mem))     # 芯片与界面一致了，清掉「改过」标记
        else:
            QMessageBox.critical(self, "校验失败",
                                 f"写入后校验发现 {diff} 个字节不一致，重新写一次或者检查芯片。")
            self.lb_data.setText(f"写入完成但校验失败：{diff} 字节不一致")

    def do_verify(self):
        if not self._guard():
            return
        payload = bytes(self.model.mem)
        try:
            cb = self._progress_cb(SRAM_SIZE)
            diff = self.dev.verify(0, payload[:SRAM_SIZE], cb)
            actual = self.dev.read_mem(0, SRAM_SIZE, cb)
        except Exception as e:
            QMessageBox.critical(self, "校验失败", str(e))
            return
        self.model.mark_diff(actual, SRAM_SIZE)
        if diff == 0:
            self.lb_data.setText(
                "校验通过：0000–1FF7 共 8184 字节一致（时钟寄存器 1FF8–1FFF 不参与校验）")
        else:
            self.lb_data.setText(
                f"校验不一致：{diff} 个字节，差异行已标红（范围 0000–1FF7）")

    def _ensure_backup(self):
        if self.backup_path and os.path.exists(self.backup_path):
            return True
        try:
            cb = self._progress_cb(MEM_SIZE)
            cur = self.dev.read_mem(0, MEM_SIZE, cb)
        except Exception as e:
            QMessageBox.critical(self, "备份失败", f"写入前读不出芯片内容：{e}")
            return False
        d = os.path.join(os.path.expanduser("~"), "M48T58备份")
        os.makedirs(d, exist_ok=True)
        fn = os.path.join(d, f"M48T58_{datetime.datetime.now():%Y%m%d-%H%M%S}_backup.bin")
        with open(fn, "wb") as f:
            f.write(cur)
        self.backup_path = fn
        self.statusBar().showMessage(f"已备份到 {fn}")
        return True

    def do_load(self):
        fn, _ = QFileDialog.getOpenFileName(
            self, "加载数据文件", "", "二进制镜像 (*.bin);;Intel HEX (*.hex);;所有文件 (*)")
        if not fn:
            return
        try:
            if fn.lower().endswith(".hex"):
                data = self._read_hex(fn)
            else:
                with open(fn, "rb") as f:
                    data = f.read()
        except Exception as e:
            QMessageBox.critical(self, "读取失败", str(e))
            return
        if len(data) < MEM_SIZE:
            data = data + b"\xFF" * (MEM_SIZE - len(data))
        self.model.load(data[:MEM_SIZE])
        self.lb_data.setText(f"已加载 {os.path.basename(fn)}（{len(data)} 字节）")

    def do_save(self):
        fn, _ = QFileDialog.getSaveFileName(
            self, "保存数据", "M48T58.bin", "二进制镜像 (*.bin);;Intel HEX (*.hex)")
        if not fn:
            return
        try:
            if fn.lower().endswith(".hex"):
                self._write_hex(fn, bytes(self.model.mem))
            else:
                with open(fn, "wb") as f:
                    f.write(bytes(self.model.mem))
        except Exception as e:
            QMessageBox.critical(self, "保存失败", str(e))
            return
        self.statusBar().showMessage(f"已保存 {fn}")

    def do_compare(self):
        fn, _ = QFileDialog.getOpenFileName(
            self, "选择要比较的文件", "", "二进制镜像 (*.bin);;所有文件 (*)")
        if not fn:
            return
        try:
            if fn.lower().endswith(".hex"):
                other = self._read_hex(fn)
            else:
                with open(fn, "rb") as f:
                    other = f.read()
        except Exception as e:
            QMessageBox.critical(self, "读取失败", str(e))
            return
        if len(other) < MEM_SIZE:
            other = other + b"\xFF" * (MEM_SIZE - len(other))
        self.model.mark_diff(other[:MEM_SIZE], SRAM_SIZE)
        n = len(self.model.diff_rows) * 16
        self.lb_data.setText(
            f"与 {os.path.basename(fn)} 比较（只比 0000–1FF7）：{len(self.model.diff_rows)} 行不同")

    def do_export_patch(self):
        """导出相对基线（上次读取/加载）被改过的字节清单"""
        mods = self.model.modified_addrs()
        if not mods:
            QMessageBox.information(self, "导出差异", "和上次读取/加载的内容一样，没有改过任何字节。")
            return
        fn, _ = QFileDialog.getSaveFileName(
            self, "导出差异", "M48T58_修改.txt", "文本 (*.txt)")
        if not fn:
            return
        lines = [f"# M48T58 修改清单  {datetime.datetime.now():%Y-%m-%d %H:%M:%S}",
                 f"# 共 {len(mods)} 处（地址: 原值 -> 新值）"]
        for a in mods:
            lines.append(f"0x{a:04X}: {self.model.orig[a]:02X} -> {self.model.mem[a]:02X}")
        try:
            with open(fn, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except Exception as e:
            QMessageBox.critical(self, "保存失败", str(e))
            return
        self.lb_data.setText(f"已导出 {len(mods)} 处修改到 {os.path.basename(fn)}")
        self.statusBar().showMessage(f"已导出 {fn}")

    # ---------- Intel HEX ----------
    @staticmethod
    def _read_hex(fn):
        mem = bytearray(0x10000)
        with open(fn, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line.startswith(":"):
                    continue
                b = bytes.fromhex(line[1:])
                n, addr, typ = b[0], (b[1] << 8) | b[2], b[3]
                if typ == 0:
                    mem[addr:addr + n] = b[4:4 + n]
        return bytes(mem[:MEM_SIZE])

    @staticmethod
    def _write_hex(fn, data: bytes):
        with open(fn, "w", encoding="utf-8") as f:
            for i in range(0, len(data), 16):
                chunk = data[i:i + 16]
                rec = bytes([len(chunk), (i >> 8) & 0xFF, i & 0xFF, 0]) + chunk
                crc = (-sum(rec)) & 0xFF
                f.write(":" + (rec + bytes([crc])).hex().upper() + "\n")
            f.write(":00000001FF\n")

    # ================= 时钟 =================
    def _show_rtc(self, r):
        dt = rtc_to_datetime(r)
        stopped = bool(r["sec"] & 0x80)
        if dt is None:
            self.lb_clock.setText("数据无效")
            self.lb_date.setText("")
        else:
            self.lb_clock.setText(dt.strftime("%H:%M:%S"))
            wd = "一二三四五六日"
            try:
                wi = (dt.weekday() + 1) % 7
                wd_s = "星期" + wd[wi]
            except Exception:
                wd_s = ""
            self.lb_date.setText(f"{dt.year} 年 {dt.month} 月 {dt.day} 日  {wd_s}")

        if stopped:
            self.lb_rtc_state.setText("振荡器已停止（时间不走）")
            self.lb_rtc_state.setStyleSheet(f"font-size:15px;font-weight:bold;color:{C_ERR};")
        else:
            self.lb_rtc_state.setText("运行中")
            self.lb_rtc_state.setStyleSheet(f"font-size:15px;font-weight:bold;color:{C_OK};")

    def do_read_rtc(self):
        if not self._guard():
            return
        try:
            r = self.dev.read_rtc()
        except Exception as e:
            QMessageBox.critical(self, "读取时钟失败", str(e))
            return
        self._show_rtc(r)
        self.lb_rtc_msg.setText("已读取")

    def do_write_rtc_now(self):
        if not self._guard():
            return
        r = datetime_to_rtc(datetime.datetime.now())
        try:
            self.dev.write_rtc(r)
        except Exception as e:
            QMessageBox.critical(self, "写入时钟失败", str(e))
            return
        time.sleep(0.2)
        try:
            self.dev.set_stop(False)
        except Exception:
            pass
        self.do_read_rtc()
        self.lb_rtc_msg.setText("已写入本机时间并启动振荡")

    def do_write_rtc_manual(self):
        if not self._guard():
            return
        text, ok = QInputDialog.getText(
            self, "手动设置时间", "格式：2026-12-08 14:30:00")
        if not ok or not text.strip():
            return
        try:
            dt = datetime.datetime.strptime(text.strip(), "%Y-%m-%d %H:%M:%S")
        except Exception:
            QMessageBox.warning(self, "格式错误", "例子：2026-12-08 14:30:00")
            return
        try:
            self.dev.write_rtc(datetime_to_rtc(dt))
            self.dev.set_stop(False)
        except Exception as e:
            QMessageBox.critical(self, "写入时钟失败", str(e))
            return
        self.do_read_rtc()
        self.lb_rtc_msg.setText("已写入")

    def do_start_osc(self):
        if not self._guard():
            return
        try:
            self.dev.set_stop(False)
        except Exception as e:
            QMessageBox.critical(self, "操作失败", str(e))
            return
        self.lb_rtc_msg.setText("已启动振荡，1 秒内开始走时")
        self.do_read_rtc()

    def do_stop_osc(self):
        if not self._guard():
            return
        try:
            self.dev.set_stop(True)
        except Exception as e:
            QMessageBox.critical(self, "操作失败", str(e))
            return
        self.lb_rtc_msg.setText("已停止振荡")
        self.do_read_rtc()

    def do_measure_ft(self):
        if not self._guard():
            return
        try:
            hz = self.dev.set_ft(True)
        except Exception as e:
            QMessageBox.critical(self, "测频失败", str(e))
            return
        self.lb_rtc_msg.setText(
            f"FT 输出 {hz} Hz（正常 512 Hz，偏差说明晶振频偏）")
        self.do_refresh_status()

    # ================= 高精度测频 + 校准 =================
    def do_ft_precise(self):
        if not self._guard():
            return
        self._cal_suggestion = None
        self.lb_rtc_msg.setStyleSheet("color:#666;")
        self.lb_rtc_msg.setText("正在高精度测频（约 1 秒）…")
        QApplication.processEvents()
        try:
            r = self.dev.ft_precise()
        except Exception as e:
            self.lb_rtc_msg.setText(" ")
            QMessageBox.critical(self, "高精度测频失败", str(e))
            return
        if not r["hz"]:
            self.lb_rtc_msg.setText("没测到 FT 信号（振荡器没起振 / 芯片不在位 / 固件太老）")
            self.lb_rtc_msg.setStyleSheet(f"color:{C_WARN};font-weight:bold;")
            return
        cal = calibration_for_hz(r["hz"])
        self._cal_suggestion = cal
        self._cal_hz = r["hz"]
        mode = "正校准（S=1，加快）" if cal["sign"] == 1 else "负校准（S=0，减慢）"
        self.lb_rtc_msg.setText(
            f"实测 {r['hz']:.4f} Hz（{r['edges']} 个边沿 / {r['us']} µs，偏差 {cal['ppm']:+.1f} ppm）\n"
            f"建议校准：{mode} {cal['steps']} 步"
            f"（修正 {cal['applied_ppm']:+.1f} ppm，残余 {cal['residual_ppm']:+.1f} ppm）")
        self.lb_rtc_msg.setStyleSheet("color:#333;")
        self.do_refresh_status()

    def do_apply_cal(self):
        if not self._guard():
            return
        if self._cal_suggestion is None:
            self.do_ft_precise()
            if self._cal_suggestion is None:
                return
        cal = self._cal_suggestion
        mode = "正校准 S=1（加快）" if cal["sign"] == 1 else "负校准 S=0（减慢）"
        r = QMessageBox.question(
            self, "写入校准",
            f"按刚才测的 {self._cal_hz:.4f} Hz（偏差 {cal['ppm']:+.1f} ppm）：\n\n"
            f"写入 {mode} {cal['steps']} 步\n"
            f"（修正 {cal['applied_ppm']:+.1f} ppm，校准后残余约 {cal['residual_ppm']:+.1f} ppm）\n\n"
            "校准位写进 1FF8 低 6 位，立即生效（每 64 分钟微调一次）。写入吗？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if r != QMessageBox.Yes:
            return
        try:
            v6 = self.dev.set_cal(cal["sign"], cal["steps"])
        except Exception as e:
            QMessageBox.critical(self, "写入校准失败", str(e))
            return
        self._cal_suggestion = None
        self.lb_rtc_msg.setText(
            f"已写入校准：1FF8 低 6 位 = 0x{v6:02X}（S={v6 >> 5}，校准值={v6 & 0x1F}）")
        self.lb_rtc_msg.setStyleSheet(f"color:{C_OK};font-weight:bold;")
        self.do_refresh_status()

    def do_clear_cal(self):
        if not self._guard():
            return
        r = QMessageBox.question(self, "清除校准", "把校准位清零（S=0，校准值=0），恢复不校准。继续吗？",
                                 QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if r != QMessageBox.Yes:
            return
        try:
            v6 = self.dev.set_cal(0, 0)
        except Exception as e:
            QMessageBox.critical(self, "清除校准失败", str(e))
            return
        self._cal_suggestion = None
        self.lb_rtc_msg.setText(f"已清除校准：1FF8 低 6 位 = 0x{v6:02X}")
        self.lb_rtc_msg.setStyleSheet(f"color:{C_OK};font-weight:bold;")
        self.do_refresh_status()

    # ================= 诊断 =================
    def do_refresh_status(self):
        if not self.dev.connected:
            return
        try:
            s = self.dev.status()
        except Exception as e:
            self.statusBar().showMessage(f"状态读取失败: {e}")
            return
        try:
            self.reg_panel.set_raw(self.dev.read_rtc())
        except Exception:
            self.reg_panel.set_idle()
        self._set_diag("present", "在位" if s["present"] else "未检测到",
                       C_OK if s["present"] else C_ERR)
        if s["batt_low"]:
            self._set_diag("batt", "低（数据可能不可靠）", C_ERR)
        else:
            self._set_diag("batt", "正常", C_OK)
        self._set_diag("osc", "运行中" if s["osc_run"] else "已停止",
                       C_OK if s["osc_run"] else C_WARN)
        self._set_diag("bcd", "有效" if s["bcd_ok"] else "无效",
                       C_OK if s["bcd_ok"] else C_ERR)
        hz = s["ft_hz"]
        if hz:
            good = abs(hz - 512) <= 5
            self._set_diag("ft", f"{hz} Hz" + ("" if good else "（偏离 512）"),
                           C_OK if good else C_WARN)
        else:
            self._set_diag("ft", "未测量", C_IDLE)

    def _set_diag(self, key, text, color):
        lb = self.diag[key]
        lb.setText(text)
        lb.setStyleSheet(f"font-size:16px;font-weight:bold;color:{color};")

    def do_set_ble(self):
        if not self._guard():
            return
        try:
            self.dev.set_ble()
        except Exception as e:
            QMessageBox.critical(self, "操作失败", str(e))
            return
        QMessageBox.information(
            self, "已设置",
            "电池监测已使能。\n\n现在把编程器的 USB 拔掉再插上（芯片断电一次），\n"
            "然后点「刷新状态」就能看到电池电压是否偏低。")

    def closeEvent(self, e):
        self.timer.stop()
        self.dev.close()
        super().closeEvent(e)

    # ================= 体检：验货 =================
    _LEVEL_NAME = {"ok": "正常", "info": "信息", "warn": "注意", "err": "异常"}
    _LEVEL_COLOR = {"ok": C_OK, "info": "#666666", "warn": C_WARN, "err": C_ERR}

    def do_inspect(self):
        if not self._guard():
            return
        self.timer.stop()
        try:
            self.progress.setMaximum(3)
            self.progress.setValue(0)
            QApplication.processEvents()
            status = self.dev.status()
            self.progress.setValue(1)
            QApplication.processEvents()
            rtc = self.dev.read_rtc()
            self.progress.setValue(2)
            QApplication.processEvents()
            cb = self._progress_cb(MEM_SIZE)
            mem = self.dev.read_mem(0, MEM_SIZE, cb)
            self.progress.setValue(3)
        except Exception as e:
            self.timer.start()
            QMessageBox.critical(self, "验货失败", str(e))
            return
        rep = inspect_chip(status, rtc, mem)
        self._inspect_rep = rep
        self._show_report(rep)
        self.btn_copy_report.setEnabled(True)
        self.statusBar().showMessage("验货完成")
        self.timer.start()

    def _show_report(self, rep: dict):
        tone_color = self._LEVEL_COLOR.get(rep["tone"], "#333")
        self.lb_verdict.setText("综合结论：" + rep["verdict"])
        self.lb_verdict.setStyleSheet(
            f"font-size:16px;font-weight:bold;color:{tone_color};")
        rows = []
        for it in rep["items"]:
            col = self._LEVEL_COLOR.get(it["level"], "#333")
            lv = self._LEVEL_NAME.get(it["level"], it["level"])
            rows.append(
                '<tr>'
                f'<td style="color:{col};font-weight:bold;white-space:nowrap;padding:2px 10px 2px 0;">{lv}</td>'
                f'<td style="white-space:nowrap;padding:2px 10px 2px 0;color:#333;"><b>{html_mod.escape(it["name"])}</b></td>'
                f'<td style="padding:2px 0;color:#333;">{html_mod.escape(it["text"])}</td>'
                '</tr>')
        self.tb_report.setHtml(
            f'<div style="color:{tone_color};font-weight:bold;font-size:14px;margin-bottom:4px;">'
            f'{html_mod.escape(rep["verdict"])}</div>'
            f'<table cellspacing="0" cellpadding="2">{"".join(rows)}</table>')

    def do_copy_report(self):
        rep = getattr(self, "_inspect_rep", None)
        if not rep:
            return
        lines = [f"M48T58 芯片验货报告  {datetime.datetime.now():%Y-%m-%d %H:%M:%S}",
                 f"结论：{rep['verdict']}", ""]
        for it in rep["items"]:
            lv = self._LEVEL_NAME.get(it["level"], it["level"])
            lines.append(f"[{lv}] {it['name']}：{it['text']}")
        QApplication.clipboard().setText("\n".join(lines))
        self.statusBar().showMessage("验货报告已复制到剪贴板")

    # ================= 体检：SRAM 自检 =================
    def do_selftest(self):
        if not self._guard():
            return
        restore = self.chk_restore.isChecked()
        msg = "自检会把 6 种测试图案写进 SRAM（0000–1FF7），芯片里原来的数据会被覆盖。\n\n"
        if restore:
            msg += "已勾选「测完写回原数据」：开始前把原数据读出来，测完写回并校验。\n"
        else:
            msg += "没有勾选「测完写回原数据」：原数据测完就没了！\n"
        msg += "\n大约 15 秒，中途别拔芯片。继续吗？"
        r = QMessageBox.question(self, "SRAM 自检", msg,
                                 QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if r != QMessageBox.Yes:
            return

        self.timer.stop()
        self.btn_selftest.setEnabled(False)
        try:
            orig = None
            if restore:
                cb = self._progress_cb(SRAM_SIZE)
                orig = self.dev.read_mem(0, SRAM_SIZE, cb)

            def prog(done, total):
                self.progress.setMaximum(total)
                self.progress.setValue(done)
                QApplication.processEvents()

            res = run_sram_selftest(self.dev, progress=prog)
            self._selftest_result = res
            self.bitmap.set_result(res["bad"], tested=True)

            if res["bad_count"] == 0:
                self.lb_self.setText("通过：6 轮 × 8184 字节，没有发现位错误")
                self.lb_self.setStyleSheet(f"color:{C_OK};font-weight:bold;")
                self.lb_self_detail.setText(" ")
            else:
                self.lb_self.setText(
                    f"发现问题：{res['bad_count']} 个地址出错（位图上红色）")
                self.lb_self.setStyleSheet(f"color:{C_ERR};font-weight:bold;")
                rows = describe_bad(res["bad"])
                parts = [f"0x{a:04X} 位{bits}" for a, _m, bits in rows[:20]]
                more = "" if res["bad_count"] <= 20 else f"   …共 {res['bad_count']} 个地址"
                self.lb_self_detail.setText("出错地址：" + "；".join(parts) + more)

            if restore and orig is not None:
                cb = self._progress_cb(SRAM_SIZE)
                self.dev.write_mem(0, orig, cb)
                diff = self.dev.verify(0, orig, cb)
                if diff == 0:
                    self.statusBar().showMessage("自检完成，原数据已写回并校验通过")
                else:
                    QMessageBox.warning(
                        self, "写回不完整",
                        f"原数据写回后校验还有 {diff} 个字节不一致 —— 没有原始备份的话就回不去了，请检查芯片。")
            else:
                self.statusBar().showMessage("自检完成（未写回原数据）")
        except Exception as e:
            QMessageBox.critical(self, "自检失败", str(e))
        finally:
            self.progress.setValue(0)
            self.btn_selftest.setEnabled(True)
            self.timer.start()

    def _on_bitmap_click(self, addr: int):
        res = getattr(self, "_selftest_result", None)
        if not res:
            return
        if addr >= SRAM_SIZE:
            self.lb_self_detail.setText(f"0x{addr:04X} 是时钟寄存器区（1FF8–1FFF，不参与自检）")
            return
        m = res["bad"].get(addr, 0)
        if not m:
            self.lb_self_detail.setText(f"0x{addr:04X}：通过（各轮图案都一致）")
        else:
            bits = ",".join(f"D{b}" for b in range(8) if m & (1 << b))
            self.lb_self_detail.setText(
                f"0x{addr:04X}：出错位 {bits}（位掩码 0x{m:02X}）")

    # ================= 固件升级 =================
    def do_upgrade(self):
        if not self._guard():
            return
        start_dir = os.path.normpath(os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "..", "firmware", ".pio", "build", "gd32f103c8"))
        fn, _ = QFileDialog.getOpenFileName(
            self, "选择 app 固件（firmware.bin）", start_dir, "固件镜像 (*.bin)")
        if not fn:
            return
        try:
            with open(fn, "rb") as f:
                image = f.read()
        except Exception as e:
            QMessageBox.critical(self, "读取失败", str(e))
            return
        if not image or len(image) > APP_MAX_SIZE:
            QMessageBox.warning(
                self, "文件不对",
                f"固件大小 {len(image)} 字节，app 区上限 {APP_MAX_SIZE} 字节（0x08004000–0x0800FFFF）。")
            return
        r = QMessageBox.question(
            self, "固件升级",
            f"文件：{os.path.basename(fn)}（{len(image)} 字节）\n"
            f"当前固件：{self.fw_version or '未知'}\n\n"
            "走串口升级（CH340）。设备会重启进 bootloader，擦除 app 区后重新写入，约 3–6 秒。\n"
            "过程中别拔 USB、别断电。写完自动校验 CRC 并跳回 app。\n\n"
            "继续吗？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if r != QMessageBox.Yes:
            return

        self.timer.stop()
        self.btn_upgrade.setEnabled(False)

        def on_prog(done, total):
            self.progress.setMaximum(total)
            self.progress.setValue(done)
            QApplication.processEvents()

        def on_log(s):
            self.statusBar().showMessage(s)
            QApplication.processEvents()

        try:
            self.progress.setMaximum(len(image))
            self.progress.setValue(0)
            ver = self.dev.upgrade_firmware(image, progress=on_prog, log=on_log)
            self.fw_version = ver
            self._update_fw_label()
            self.statusBar().showMessage(f"固件升级完成：{ver}")
            QMessageBox.information(self, "升级完成", f"固件升级成功，现在是：{ver}")
            self.do_refresh_status()
        except Exception as e:
            QMessageBox.critical(
                self, "固件升级失败",
                f"{e}\n\n设备现在可能在 bootloader 模式（界面显示 M48T58-BOOT）。"
                "可以重新点「固件升级…」再试，或用 firmware/burn_all.sh（ST-Link）救。")
        finally:
            self.progress.setValue(0)
            self.btn_upgrade.setEnabled(True)
            self.timer.start()

    # ================= 稳定测试 =================
    def do_stability_start(self):
        if not self._guard() or self._stab_running:
            return
        key, title, _dv, unit = self._stab_modes[self.cb_stab.currentIndex()]
        n = self.sp_stab.value() if key != "all" else 0
        if key in ("link", "write", "fuzz", "reset", "upgrade") and n < 1:
            QMessageBox.warning(self, "参数不对", f"{unit}至少填 1")
            return
        if key == "rtc" and n < 2:
            QMessageBox.warning(self, "参数不对", "走时监测至少 2 秒")
            return
        if key == "upgrade" and not os.path.exists(DEFAULT_IMAGE):
            QMessageBox.warning(
                self, "没找到固件",
                f"先编译固件（cd firmware && pio run）：\n{DEFAULT_IMAGE}")
            return
        if key == "write":
            ans = QMessageBox.question(
                self, "写读循环",
                "每轮会把整片 SRAM 写成测试图案（开始前备份、结束自动写回并校验）。\n继续吗？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ans != QMessageBox.Yes:
                return

        self._stab_stop = False
        self._stab_running = True
        self.timer.stop()

        # 串口独占：锁住其它页签 + 连接栏
        cur = self.tabs.currentIndex()
        self._stab_locked_tabs = []
        for i in range(self.tabs.count()):
            if i != cur and self.tabs.isTabEnabled(i):
                self._stab_locked_tabs.append(i)
                self.tabs.setTabEnabled(i, False)
        self.btn_connect.setEnabled(False)
        self.cb_port.setEnabled(False)
        self.btn_refresh.setEnabled(False)
        self.cb_stab.setEnabled(False)
        self.sp_stab.setEnabled(False)
        self.btn_stab_start.setEnabled(False)
        self.btn_stab_stop.setEnabled(True)

        self.tb_stab.clear()
        self.progress.setMaximum(1)
        self.progress.setValue(0)
        self.lb_stab_result.setText(f"运行中：{title}…")
        self.lb_stab_result.setStyleSheet(
            f"font-size:16px;font-weight:bold;color:{C_WARN};")
        QApplication.processEvents()

        def log(s):
            self.tb_stab.appendPlainText(s)
            sb = self.tb_stab.verticalScrollBar()
            sb.setValue(sb.maximum())
            QApplication.processEvents()

        def stop():
            QApplication.processEvents()      # 让「停止」按钮的点击能进来
            return self._stab_stop

        def prog(a, b):
            if b and b > 0:
                self.progress.setMaximum(int(b))
                self.progress.setValue(min(int(a), int(b)))
            QApplication.processEvents()

        NS = types.SimpleNamespace
        ok = None
        err = None
        try:
            if key == "link":
                ok = run_link(self.dev, NS(rounds=n, write_loop=False),
                              log, stop=stop, progress=prog)
            elif key == "write":
                ok = run_link(self.dev, NS(rounds=n, write_loop=True),
                              log, stop=stop, progress=prog)
            elif key == "rtc":
                ok = run_rtc(self.dev, NS(seconds=n, interval=1.0),
                             log, stop=stop, progress=prog)
            elif key == "fuzz":
                ok = run_fuzz(self.dev, NS(rounds=n), log, stop=stop, progress=prog)
            elif key == "reset":
                ok = run_reset(self.dev, NS(rounds=n), log, stop=stop, progress=prog)
            elif key == "upgrade":
                ok = run_upgrade(self.dev, NS(rounds=n, image=""),
                                 log, stop=stop, progress=prog)
            else:
                res = run_all(self.dev, log, stop=stop, progress=prog)
                ok = None if res is None else all(res.values())
        except Exception as e:
            err = str(e)
            log(f"异常：{e}")
        finally:
            self._stab_running = False
            self._stab_stop = False
            for i in getattr(self, "_stab_locked_tabs", []):
                self.tabs.setTabEnabled(i, True)
            self._stab_locked_tabs = []
            self.cb_stab.setEnabled(True)
            self.sp_stab.setEnabled(key != "all")
            self.btn_stab_stop.setEnabled(False)
            self.btn_connect.setEnabled(True)
            self.progress.setValue(0)
            if self.dev.connected:
                self._set_connected(True)
            else:
                self._set_connected(False)

        if err is not None:
            self.lb_stab_result.setText("测试异常：" + err)
            self.lb_stab_result.setStyleSheet(
                f"font-size:16px;font-weight:bold;color:{C_ERR};")
        elif ok is None:
            self.lb_stab_result.setText("已手动停止")
            self.lb_stab_result.setStyleSheet(
                f"font-size:16px;font-weight:bold;color:{C_WARN};")
        elif ok:
            suffix = f"（{n} {unit}）" if n else ""
            self.lb_stab_result.setText(f"通过：{title}{suffix}")
            self.lb_stab_result.setStyleSheet(
                f"font-size:16px;font-weight:bold;color:{C_OK};")
        else:
            self.lb_stab_result.setText("有失败项 —— 看上面的日志")
            self.lb_stab_result.setStyleSheet(
                f"font-size:16px;font-weight:bold;color:{C_ERR};")

    def do_stability_stop(self):
        if not self._stab_running:
            return
        self._stab_stop = True
        self.statusBar().showMessage("正在停止…（当前这一轮做完就停）")
