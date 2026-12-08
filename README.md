# M48T58 编程器

读写 ST M48T58 / M48T58Y（8K×8 TIMEKEEPER SRAM + RTC）的离线编程器，含固件和上位机。

- 硬件：GD32F103C8T6 核心板 + CH340N + 74LVC245A + 28P 600mil ZIF 座
- 固件：PlatformIO / STM32Cube HAL，串口 115200，自定义帧协议
- 上位机：Python + PySide6 + pyserial，Mac / Windows 都能跑

## 目录

```
├── docs/            方案书
├── hardware/        原理图、接线表、BOM（SVG + PDF）
│   ├── schematic.svg / .pdf    系统原理图
│   ├── wiring.svg / .pdf       ZIF-28 逐个引脚接线表（画 PCB 照这个连）
│   ├── BOM.md                  器件清单
│   └── gen_*.py                出图脚本（改参数重新生成）
├── firmware/        固件（PlatformIO）
│   ├── src/bus.c               M48T58 并行总线时序
│   ├── src/m48t58.c            时钟寄存器 / 电池 / 测频
│   ├── src/proto.c             串口协议
│   └── src/main.c              时钟、UART、主循环
└── host/            上位机（PySide6）
    ├── main.py                 入口
    ├── m48_protocol.py         协议层（可单独测）
    ├── main_window.py          界面
    ├── test_protocol.py        pty 虚拟串口自测（11 项）
    ├── build_mac.sh            Mac 打包
    └── build_win.bat           Windows 打包
```

## 固件

```bash
cd firmware
pio run                  # 编译，产物 .pio/build/gd32f103c8/firmware.bin
pio run -t upload        # ST-Link 烧写
```

- 时钟：HSE 8MHz × 9 = 72MHz；HSE 起不来会自动退回 HSI/2×16 = 64MHz
- 波特率固定 115200（72MHz 下只有这个分频是准的，别改 921600）
- PB3/PB4 当 IO 用，固件里已经关掉 JTAG（保留 SWD）

## 上位机

```bash
cd host
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
./.venv/bin/python main.py

# 打包
./build_mac.sh          # Mac -> dist/M48T58Programmer.app
build_win.bat           # Windows -> dist\M48T58Programmer\M48T58Programmer.exe
```

不接硬件也能验证协议层：

```bash
cd host && ./.venv/bin/python test_protocol.py
```

## 串口协议

帧：`AA 55 LEN CMD PAYLOAD... CRC16_L CRC16_H`

- LEN = 1 + payload 长度（CMD 算 1）
- CRC16-CCITT（多项式 0x1021，初值 0xFFFF），覆盖 LEN 开始的 1+payload 字节
- 单帧 payload 最大 64 字节，8KB 全片读写 = 128 次往返

| CMD | 名称 | 请求 | 响应 |
|---|---|---|---|
| 0x01 | PING | — | 版本串 + 容量 |
| 0x02 | READ_MEM | addr(2) len(2) | 数据 |
| 0x03 | WRITE_MEM | addr(2) len(2) + 数据 | 写入字节数(2) |
| 0x04 | READ_RTC | — | ctrl+7 个时钟字节 |
| 0x05 | WRITE_RTC | sec,min,hour,day,date,month,year（BCD） | — |
| 0x06 | GET_STATUS | — | flags + 上次测频值 |
| 0x07 | SET_FT | 0/1 | 实测频率(4) |
| 0x08 | SET_STOP | 0 启动 / 1 停振 | — |
| 0x09 | SET_BLE | — | — |
| 0x0A | VERIFY | addr(2) len(2) + 数据 | 差异字节数(2) |
| 0x0B | CHIP_CHECK | — | 在位 + BCD 合法 + 时分 |

status flags：bit0 芯片在位 / bit1 电池低 / bit2 振荡器运行 / bit3 时间合法。

## 使用注意

1. **读是安全的，写会覆盖**。第一次上电先「读取全部」并存盘，再考虑写。
2. 写入前上位机会强制把芯片现有内容备份到 `~/M48T58备份/`。
3. DIP 封装的电池是封死的，标称 7 年。电池耗尽的芯片数据不可靠，读到先存。
4. 芯片出厂时振荡器是停的（秒寄存器 D7=1），要「启动振荡」才开始走时。
5. 电池低检测要先使能，再把 USB 拔插一次断电重上电才生效。
