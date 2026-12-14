# -*- coding: utf-8 -*-
"""M48T58 编程器上位机"""

import datetime
import os
import platform
import time

from PySide6.QtCore import Qt, QAbstractTableModel, QModelIndex, QTimer
from PySide6.QtGui import QColor, QFont, QIntValidator
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QComboBox, QPushButton, QTabWidget, QTableView, QFileDialog,
    QMessageBox, QProgressBar, QLineEdit, QFrame, QStatusBar, QGroupBox,
    QSizePolicy, QHeaderView, QInputDialog
)

from m48_protocol import (
    M48Device, ProtocolError, list_serial_ports, MEM_SIZE, SRAM_SIZE,
    rtc_to_datetime, datetime_to_rtc, bcd2int, int2bcd
)
from register_panel import RegisterPanel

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
        self.diff_rows = set()

    def rowCount(self, parent=QModelIndex()):
        return MEM_SIZE // 16

    def columnCount(self, parent=QModelIndex()):
        return self.COLS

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
            if r in self.diff_rows:
                return QColor("#ffe3e3")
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
        self.diff_rows.clear()
        self.endResetModel()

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
        for b in (self.btn_load, self.btn_save, self.btn_cmp):
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            row2.addWidget(b, 1)
        v.addLayout(row2)

        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(False)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QTableView.NoSelection)
        self.table.setEditTriggers(QTableView.NoEditTriggers)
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
            "校验/比较只针对 0000–1FF7（8184 字节 SRAM）。"
            "1FF8–1FFF 是时钟寄存器：秒/分/时每秒在变，写入要控制寄存器 W=1，"
            "所以不参与校验。")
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

        self.lb_rtc_msg = QLabel(" ")
        self.lb_rtc_msg.setStyleSheet("color:#666;")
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
        for b in (b1, b2):
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.setMinimumWidth(150)
            row.addWidget(b, 1)
        v.addLayout(row)

        self.reg_panel = RegisterPanel()
        v.addWidget(self.reg_panel, 1)

        tip = QLabel(
            "电池监测需要先点「设置电池监测」，然后把编程器断电再插一次，\n"
            "下次上电时芯片才会重新测量电池电压。")
        tip.setStyleSheet("color:#777;font-size:13px;")
        v.addWidget(tip)
        return w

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
        self._set_connected(True)
        self.statusBar().showMessage(f"已连接 {port} · {info}")
        self.do_refresh_status()

    def _set_connected(self, ok: bool):
        for b in (self.btn_read, self.btn_read_part, self.btn_write, self.btn_verify,
                  self.btn_load, self.btn_save, self.btn_cmp):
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
