# -*- coding: utf-8 -*-
"""离屏 UI 冒烟测试 + 截图（不接硬件）"""
import datetime
import os
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtWidgets import QApplication
from main_window import MainWindow, C_OK, C_WARN, C_ERR, C_IDLE
from chip_check import inspect_chip

app = QApplication([])
w = MainWindow()
w.resize(1080, 780)
w.show()
app.processEvents()

# 假数据
data = bytes(((i * 37 + (i >> 8)) & 0xFF) for i in range(8192))
w.model.load(data)
w._set_connected(True)
w.fw_version = "M48T58-PGM 1.1.0"
w._update_fw_label()
w.lb_conn.setText("● 已连接")
w.lb_conn.setStyleSheet(f"color:{C_OK};font-weight:bold;")
w.lb_data.setText("已读取 8192 字节，用时 0.87 秒")

# 模拟：改了两个字节（黄行）+ 与文件比较不一致（红行）
w.model.setData(w.model.index(2, 5), "AA")   # 0x0024
w.model.setData(w.model.index(7, 12), "3C")  # 0x007B
other = bytearray(w.model.mem)
other[0x0100] ^= 0xFF
other[0x0101] ^= 0x0F
w.model.mark_diff(bytes(other), 0x1FF8)
w.lb_data.setText("已修改 2 字节（黄行）；与文件比较：2 行不同（红行）")
app.processEvents()
w.grab().save("ui_data.png")
print("ui_data.png")

# 时钟页：高精度测频 + 校准建议
w.tabs.setCurrentIndex(1)
w._show_rtc({"ctrl": 0x00, "sec": 0x27, "min": 0x35, "hour": 0x14,
             "day": 0x02, "date": 0x08, "month": 0x12, "year": 0x26})
w.lb_rtc_msg.setText(
    "实测 512.0137 Hz（512 个边沿 / 999996 µs，偏差 +26.8 ppm）\n"
    "建议校准：负校准（S=0，减慢） 13 步（修正 -26.4 ppm，残余 +0.3 ppm）")
app.processEvents()
w.grab().save("ui_rtc.png")
print("ui_rtc.png")

# 诊断页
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

# 体检页：验货报告 + 自检坏位图
w.tabs.setCurrentIndex(3)
rtc_used = {"ctrl": 0x0A, "sec": 0x34, "min": 0x43, "hour": 0x23,
            "day": 0x02, "date": 0x94, "month": 0x12, "year": 0x26}
mem_used = bytearray(b"\xFF" * 8192)
mem_used[0x100:0x118] = b"CFG-VERSION 3.2\x00"
status = {"present": True, "batt_low": False, "osc_run": True, "bcd_ok": True}
rep = inspect_chip(status, rtc_used, bytes(mem_used),
                   now=datetime.datetime(2026, 12, 14, 23, 50, 0))
w._show_report(rep)
w.btn_copy_report.setEnabled(True)
w.bitmap.set_result({0x0100: 0x08, 0x0101: 0x88, 0x0FF0: 0x01, 0x1234: 0x10, 0x1ABC: 0xFF},
                    tested=True)
w.lb_self.setText("发现问题：5 个地址出错（位图上红色）")
w.lb_self.setStyleSheet(f"color:{C_ERR};font-weight:bold;")
w.lb_self_detail.setText("出错地址：0x0100 位3；0x0101 位3,7；0x0FF0 位0；0x1234 位4；0x1ABC 位0,1,2,3,4,5,6,7")
app.processEvents()
w.grab().save("ui_inspect.png")
print("ui_inspect.png")

# 稳定页：假装跑完一轮链路压测
w.tabs.setCurrentIndex(4)
w.cb_stab.setCurrentIndex(0)
app.processEvents()
w.sp_stab.setValue(200)
w.tb_stab.setPlainText("\n".join([
    "link 进度 20/200，失败 0，n=20 平均=1.402s p50=1.401s p99=1.417s max=1.417s",
    "link 进度 40/200，失败 0，n=40 平均=1.401s p50=1.400s p99=1.418s max=1.421s",
    "link 进度 60/200，失败 0，n=60 平均=1.402s p50=1.401s p99=1.417s max=1.421s",
    "== link 结果：200 轮，失败 0，n=200 平均=1.402s p50=1.401s p99=1.418s max=1.425s ==",
]))
w.lb_stab_result.setText("通过：链路压测：读全片 + 心跳（200 轮数）")
w.lb_stab_result.setStyleSheet(f"font-size:16px;font-weight:bold;color:{C_OK};")
w.progress.setMaximum(200)
w.progress.setValue(200)
app.processEvents()
w.grab().save("ui_stability.png")
print("ui_stability.png")

print("OK")
