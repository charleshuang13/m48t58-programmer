# M48T58 编程器

读写 ST M48T58 / M48T58Y（8K×8 TIMEKEEPER SRAM + RTC）的离线编程器，含原理图、PCB、固件和上位机。

**状态：v1.0 已打样，实物板实测通过**（读全片 / 读写时钟 / 诊断 / 测频都跑通了，细节见 [docs/打样与实测记录.md](docs/打样与实测记录.md)）。

![实物板](hardware/photos/%E5%AE%9E%E7%89%A9%E5%9B%BE-%E6%AD%A3%E9%9D%A2.jpg)

- 硬件：STM32F103C8T6（LQFP48 裸片直贴，GD32F103C8 引脚兼容可直替）+ CH340N + SN74HC245 + 28P 600mil ZIF 座
- 固件：PlatformIO / STM32Cube HAL，串口 115200，自定义帧协议
- 上位机：Python + PySide6 + pyserial，Mac / Windows 都能跑

## 目录

```
├── docs/                        方案与实测
│   ├── M48T58编程器方案.md        最初的方案书（按核心板写的）
│   ├── 引脚方案-LQFP48裸片.md     ★ 打样板用的引脚分配（LQFP48 裸片）
│   ├── 引脚重排方案.md            更早的核心板版本，已作废
│   ├── 打样与实测记录.md          ★ 打样、上机实测、打样后修掉的问题
│   ├── screenshots/               上位机实测截图（读全片 / 时钟 / 诊断）
│   └── cross_check.py             引脚冲突与网络自检脚本
├── hardware/                    原理图、接线表、BOM、PCB 工程
│   ├── schematic.svg / .pdf       系统原理图
│   ├── wiring.svg / .pdf          ZIF-28 逐个引脚接线表（画 PCB 照这个连）
│   ├── BOM.md                     器件清单（v1 核心板版的采购价与选型说明）
│   ├── AI-prompt-netlist.md       网表：60 个网络 143 个连接点
│   ├── eda/                       ★ 立创EDA 专业版工程（原理图 + PCB，可直接打样）
│   ├── photos/                    打样板实物照片
│   └── gen_*.py                   出图脚本（改参数重新生成）
├── firmware/                    固件（PlatformIO）
│   ├── src/bus.c                 M48T58 并行总线时序
│   ├── src/m48t58.c              时钟寄存器 / 电池 / 测频
│   ├── src/proto.c               串口协议
│   └── src/main.c                时钟、UART、主循环
└── host/                        上位机（PySide6）
    ├── main.py                   入口
    ├── m48_protocol.py           协议层（可单独测）
    ├── main_window.py            界面
    ├── test_protocol.py          pty 虚拟串口自测（11 项）
    ├── build_mac.sh              Mac 打包
    └── build_win.bat             Windows 打包
```

## 硬件

两个版本，别混着看：

- **实际打样板（v1.0）**：主控裸片 LQFP48 直贴，不插核心板。引脚分配看 `docs/引脚方案-LQFP48裸片.md`，
  完整原理图 + PCB 在 `hardware/eda/`（立创EDA 专业版 `.epro`，双击导入即可打开，PCB 版本名「Final 打板版」）。
- **早期方案（核心板版）**：`hardware/schematic.*`、`hardware/wiring.*`、`hardware/BOM.md` 都是按
  「GD32F103C8T6 最小系统板插排母」画的，器件选型/采购价参考仍然有用，但 PCB 以 `hardware/eda/` 为准。

板子要点：

- ZIF 座是 **600mil**（行距 15.24mm），别按 300mil 画
- K1 自锁开关**只切 ZIF 的 VCC**，MCU 不断电 —— 换芯片不用拔 USB
- 5V 走线 ≥ 1mm，100µF 电容贴着 ZIF 座
- 数据线经 245 到 ZIF 每根串 100Ω；地址线不串阻（M48T58 的 VIH 只有 2.2V）
- PA13/PA14 留 SWD 排针，第一次烧程序要用；PB3/PB4 当 IO，固件里已 `__HAL_AFIO_REMAP_SWJ_NOJTAG()`

## 固件

```bash
cd firmware
pio run                  # 编译，产物 .pio/build/gd32f103c8/firmware.bin
pio run -t upload        # ST-Link 烧写
```

- 现状：Flash 8148 / 65536 字节（12.4%），RAM 208 / 20480
- 时钟：HSE 8MHz × 9 = 72MHz；HSE 起不来会自动退回 HSI/2×16 = 64MHz
- 波特率固定 115200（72MHz 下只有这个分频是准的，别改 921600）
- `platformio.ini` 里 `default_envs = gd32f103c8`，`pio run` 只编这一个；另一个 `serial_isp` env 是串口 ISP 备用通道，板上没留 BOOT0 跳线，**未实测**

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

界面分三页：**数据**（读全片 / 读区间 / 写芯片 / 校验，十六进制表格）、**时钟**（读写 RTC、启停振荡、测频）、**诊断**（在位、电池、振荡、时间是否合法 + 1FF8–1FFF 时钟寄存器原始值表）。

> 校验/比较只比 0000–1FF7（8184 字节 SRAM）；1FF8–1FFF 是时钟寄存器（秒/分/时每秒在变，写要 W=1），不参与校验。

### 界面截图（实物板实测）

**数据页：读全片（8192 字节）**

![数据页：读全片（8192 字节）](docs/screenshots/%E5%AE%9E%E6%B5%8B-01-%E8%AF%BB%E5%8F%96%E5%85%A8%E9%83%A8.png)

**时钟页：RTC 读写 / 测频**

![时钟页：RTC 读写 / 测频](docs/screenshots/%E5%AE%9E%E6%B5%8B-02-%E6%97%B6%E9%92%9F%E8%AF%BB%E5%86%99.png)

**诊断页：在位 / 电池 / 振荡**

![诊断页：在位 / 电池 / 振荡](docs/screenshots/%E5%AE%9E%E6%B5%8B-03-%E8%AF%8A%E6%96%AD.png)

## 串口协议

帧：`AA 55 LEN CMD PAYLOAD... CRC16_L CRC16_H`

- LEN = 1 + payload 长度（CMD 算 1）
- CRC16-CCITT（多项式 0x1021，初值 0xFFFF），覆盖 LEN + CMD + PAYLOAD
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
5. 电池低检测要先使能（「设置电池监测」），再把 USB 拔插一次断电重上电才生效。
