
import os, sys
os.environ["QT_QPA_PLATFORM"]="offscreen"
sys.path.insert(0,".")
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QPixmap, QPainter, QImage, QColor
from PySide6.QtCore import Qt
from main_window import MainWindow, C_OK, C_WARN, C_ERR, C_IDLE

app = QApplication([])
w = MainWindow(); w.resize(1080,760); w.show(); app.processEvents()
data = bytes(((i*37 + (i>>8)) & 0xFF) for i in range(8192))
w.model.load(data); w._set_connected(True)
w.lb_conn.setText("● 已连接"); w.lb_conn.setStyleSheet(f"color:{C_OK};font-weight:bold;")
w.lb_data.setText("已读取 8192 字节，用时 0.87 秒")
app.processEvents(); p1 = w.grab()

w.tabs.setCurrentIndex(1)
w._show_rtc({"ctrl":0,"sec":0x27,"min":0x35,"hour":0x14,"day":0x02,
             "date":0x08,"month":0x12,"year":0x26})
w.lb_rtc_msg.setText("FT 输出 512 Hz（正常 512 Hz）")
app.processEvents(); p2 = w.grab()

W = p1.width(); H = p1.height() + p2.height() + 24
img = QImage(W, H, QImage.Format_RGB32); img.fill(QColor("#e9ebef"))
pt = QPainter(img)
pt.drawPixmap(0, 0, p1)
pt.drawPixmap(0, p1.height()+24, p2)
pt.end()
img.save("ui_all.png")
print("ui_all.png", img.width(), "x", img.height())
