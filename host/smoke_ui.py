# -*- coding: utf-8 -*-
"""离屏 UI 冒烟测试 + 截图（不接硬件）"""
import os
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtWidgets import QApplication
from main_window import MainWindow, C_OK, C_WARN, C_ERR, C_IDLE

app = QApplication([])
w = MainWindow()
w.resize(1080, 780)
w.show()
app.processEvents()

# 假数据
data = bytes(((i * 37 + (i >> 8)) & 0xFF) for i in range(8192))
w.model.load(data)
w._set_connected(True)
w.lb_conn.setText("● 已连接")
w.lb_conn.setStyleSheet(f"color:{C_OK};font-weight:bold;")
w.lb_data.setText("已读取 8192 字节，用时 0.87 秒")
app.processEvents()
w.grab().save("ui_data.png")
print("ui_data.png")

w.tabs.setCurrentIndex(1)
w._show_rtc({"ctrl": 0, "sec": 0x27, "min": 0x35, "hour": 0x14,
             "day": 0x02, "date": 0x08, "month": 0x12, "year": 0x26})
w.lb_rtc_msg.setText("FT 输出 512 Hz（正常 512 Hz）")
app.processEvents()
w.grab().save("ui_rtc.png")
print("ui_rtc.png")

w.tabs.setCurrentIndex(2)
w._set_diag("present", "在位", C_OK)
w._set_diag("batt", "正常", C_OK)
w._set_diag("osc", "运行中", C_OK)
w._set_diag("bcd", "有效", C_OK)
w._set_diag("ft", "512 Hz", C_OK)
w.reg_panel.set_raw({"ctrl": 0x00, "sec": 0x27, "min": 0x35, "hour": 0x14,
                     "day": 0x02, "date": 0x08, "month": 0x12, "year": 0x26})
app.processEvents()
w.grab().save("ui_diag.png")
print("ui_diag.png")

print("OK")
