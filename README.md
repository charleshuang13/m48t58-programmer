# M48T58 编程器

读写 ST M48T58 / M48T58Y（8K×8 TIMEKEEPER SRAM + RTC）的离线编程器，含原理图、PCB、固件和上位机。

**状态：v1.0 已打样，实物板实测通过**（读全片 / 写全片+校验 / 读写时钟 / 诊断 / 测频都跑通了，细节见 [docs/打样与实测记录.md](docs/打样与实测记录.md)）。

**2026-12-14 晚更新 · 固件 v1.1.0（新玩法 5 项，都在实物板上实测过）**
- **串口升级 bootloader**：Flash 前 16KB 是 bootloader（`firmware/bootloader/`，4.9KB），app 搬去 0x08004000（48KB 空间）。
  上位机诊断页点「固件升级…」→ 设备软复位进 bootloader → 擦除 → 分块写 → CRC32 校验 → 跳回 app，实测 3.9 秒。
  第一次切布局（或救砖）用 `firmware/burn_all.sh`（ST-Link 烧 boot+app），之后升级不用 ST-Link。
- **高精度测频 + 自动校准**（时钟页）：固件用 TIM2 1MHz 时基数 512 个 FT 边沿（≈1 秒），
  实测重复性 ±1 ppm（旧 200ms 粗测是 ±0.4%）；按 M48T58 datasheet 6.4 算出校准值
  （偏快→负校准 S=0 每步 −2.034 ppm；偏慢→正校准 S=1 每步 +4.068 ppm），一键写进 1FF8 低 6 位，
  还可「清除校准」。实物芯片实测：511.9698 Hz（−59 ppm）→ 建议正校准 15 步。
- **体检页 · 芯片验货**（只读）：读状态 + 时钟 8 寄存器 + 整片 SRAM，逐项判断（时钟是否合法/振荡器/时间是否合理/
  电池 BLE-BL/校准位/CEB-CB/FT/SRAM 残留数据），给「疑似全新 / 已使用过 / 电池耗尽」结论，可一键复制报告——
  买二手 M48T58 用来分辨翻新片。
- **体检页 · SRAM 自检 + 坏位图**：6 轮图案（全 00 / 全 FF / 55 / AA / 地址低 8 位 / 地址高 5 位）× 8184 字节
  写读比对，256×32 位图显示哪个地址坏、点格子看哪一位错；默认「测完写回原数据」并校验。
  实物板实测 17 秒，全过、写回一致。
- **稳定页（第 5 页签，就是 `stability_test.py` 的界面版）**：选模式 + 数量 → 「开始测试」，
  实时日志 + 进度条 + PASS/FAIL 大字；跑时串口独占（其他页签/连接按钮临时锁住），「停止」随时可点。
  包含：链路压测（读全片+心跳 N 轮）、写读循环（整片写+读回，自动备份写回）、走时监测（每秒读时钟）、
  协议乱帧 fuzz、复位测试（ST-Link reset）、固件升级循环、一键冒烟（短组合约 2 分钟）。
  掉电保持（要拨 K1）只在命令行 `stability_test.py --mode hold`，界面里暂不放（等 PCB 改版）。
- **数据表可编辑 + 导出差异**：十六进制表双击/直接敲键改字节，改过的行标黄（相对上次读取/加载），
  「导出差异」存成 `地址: 原值 -> 新值` 清单；「与文件比较」的红行保留。

**2026-12-14 晚更新（上一轮）**
- 诊断页新增「时钟寄存器原始数据」表：1FF8h–1FFFh 八个寄存器逐行列出 地址 / 寄存器 / 原始值(HEX) / 二进制 / 含义（逐位解码），一键复制原始数据。
- 校验、写入后校验、与文件比较只比 0000–1FF7（8184 字节 SRAM）；1FF8–1FFF 时钟寄存器不参与（秒/分/时每秒在变，写要 W=1），界面有常驻提示。
- 修「写入/校验 超时」：固件协议 LEN 上限算错（写块 payload 68 字节 → LEN 69 被整帧丢弃），固件已改并重新烧板实测（写全片 1.44 s / 校验 1.46 s）。
- 上位机串口接收不再空等 timeout：读全片 15.4 s → 1.38 s。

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
│   ├── screenshots/               上位机截图（实测-01~03 硬件实测 / 界面-01~02 新界面）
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
│   ├── src/m48t58.c              时钟寄存器 / 电池 / 测频 / 校准位
│   ├── src/proto.c               串口协议
│   ├── src/main.c                时钟、UART、TIM2 高精度测频、主循环
│   ├── stm32f103c8_app.ld        app 链接脚本（0x08004000，48KB）
│   ├── burn_all.sh               ST-Link 烧 bootloader + app（首次 / 救砖）
│   └── bootloader/               串口升级 bootloader（16KB @0x08000000）
│       ├── src/main.c            帧收发 + Flash 擦写 + CRC32 + 跳 app
│       ├── stm32f103c8_boot.ld
│       └── platformio.ini
└── host/                        上位机（PySide6）
    ├── main.py                   入口
    ├── m48_protocol.py           协议层（可单独测；含校准计算 / 串口升级流程）
    ├── main_window.py            界面
    ├── chip_check.py             体检逻辑：验货分析 + SRAM 自检算法（无 Qt）
    ├── bitmap_widget.py          坏位图控件（256×32）
    ├── register_panel.py         诊断页：时钟寄存器原始数据表（1FF8h–1FFFh）
    ├── test_protocol.py          pty 虚拟串口自测（18 项，含假 bootloader 升级流程）
    ├── test_inspect.py           体检/校准逻辑自测（13 项）
    ├── stability_test.py         硬件在环稳定性测试（CLI + 上位机「稳定」页共用同一套逻辑）
    ├── smoke_ui.py               离屏 UI 冒烟 + 截图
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
pio run                  # 编译 app，产物 .pio/build/gd32f103c8/firmware.bin
pio run -t upload        # ST-Link 只烧 app（要烧到 0x08004000，推荐用 burn_all.sh）
./burn_all.sh            # ★ 一键编译 + ST-Link 烧 bootloader(0x08000000) + app(0x08004000)
```

- 布局：bootloader 占 0x08000000–0x08003FFF（4.9KB），app 在 0x08004000–0x0800FFFF（9.0KB），
  app 的 `main()` 第一行把 `SCB->VTOR` 指到 0x08004000（Cube 的 SystemInit 默认 0x08000000）
- 烧过一次 bootloader 之后，改固件不用 ST-Link：上位机诊断页「固件升级…」走串口
  （app 收到 `CMD_REBOOT_BOOT` → 写 BKP_DR1=0xB007 并软复位 → bootloader 只认 PING/0x20–0x23 命令 → CRC32 对了跳 app）
- 升级到一半断电/写坏：设备留在 bootloader（上位机显示 `M48T58-BOOT 1.0`），可重新升级；再不行用 `burn_all.sh` 救
- 现状：app Flash 9040 字节、RAM 228；bootloader Flash 4856 字节、RAM 236
- 时钟：HSE 8MHz × 9 = 72MHz；HSE 起不来会自动退回 HSI/2×16 = 64MHz
- 波特率固定 115200（72MHz 下只有这个分频是准的，别改 921600）
- `platformio.ini` 里 `default_envs = gd32f103c8`；`serial_isp` env（stm32flash 串口 ISP）仍未实测（板上没 BOOT0 跳线）
- 高精度测频用 TIM2：PSC=71 → 1MHz 时基、溢出中断计 65.5ms，等 512 个 FT 上升沿（≈1 秒），
  返回 `elapsed_us` + `edges`，上位机算 Hz 和 ppm；测完自动把 FT 位清掉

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

不接硬件也能验证协议层和体检逻辑：

```bash
cd host
./.venv/bin/python test_protocol.py   # 18 项：pty 假固件（含假 bootloader 升级全流程）
./.venv/bin/python test_inspect.py    # 13 项：验货判断 / 校准计算 / 自检算法
./.venv/bin/python smoke_ui.py        # 离屏 UI 冒烟 + 出四张截图
```

硬件在环的稳定性测试（通信压测 / 走时 / fuzz / 复位 / 升级循环 / 掉电保持）见
[docs/稳定性测试方案.md](docs/稳定性测试方案.md)。带界面的可以直接用上位机第 5 个页签「稳定」，
命令行版本参数如下：

```bash
./.venv/bin/python stability_test.py --mode all                     # 2 分钟短组合
./.venv/bin/python stability_test.py --mode link --rounds 2000      # 通宵链路压测
./.venv/bin/python stability_test.py --mode rtc --seconds 28800     # 8 小时走时
./.venv/bin/python stability_test.py --mode hold --stage a          # 掉电保持（阶段 a，仅命令行）
./.venv/bin/python stability_test.py --mode hold --stage b          # 拨 K1 复电后（阶段 b）
```

界面分五页：**数据**（读全片 / 读区间 / 写芯片 / 校验 / 可编辑十六进制表格 / 导出差异）、
**时钟**（读写 RTC、启停振荡、测频、高精度测频 + 校准）、
**诊断**（在位、电池、振荡、时间是否合法 + 1FF8–1FFF 寄存器原始值表 + 固件升级）、
**体检**（芯片验货报告 + SRAM 自检坏位图）、
**稳定**（链路/写读/走时/fuzz/复位/升级循环/一键冒烟，见下）。

- **数据表可编辑**：双击或选中直接敲十六进制两位改字节，回车确认。黄行 = 相对上次读取/加载改过；
  红行 = 「与文件比较」不一致；「导出差异」存 `0x地址: 原值 -> 新值` 清单。
- **高精度测频 + 校准**（时钟页）：点「高精度测频」→ 固件测 1 秒 FT 边沿 → 显示实测 Hz、ppm 偏差、
  建议校准（S 符号 + 步数 + 修正后的残余 ppm）→「写入校准」写进 1FF8 低 6 位（写前弹确认）。
  「清除校准」写 0。校准步长：负校准 −2.034 ppm/步（S=0），正校准 +4.068 ppm/步（S=1）——
  按 M48T58 datasheet 6.4，偏快才用负校准、偏慢用正校准。
- **体检页 · 芯片验货**：只读。读状态 + 时钟 + 整片 SRAM → 逐项结论（时钟合法/振荡器/时间合理性/
  电池 BLE-BL/校准位/CEB-CB/FT/SRAM 残留）→ 综合「疑似全新 / 已使用过 / 电池耗尽」。
  「复制报告」拷纯文本。
- **体检页 · SRAM 自检**：写 6 轮图案（全 00 / 全 FF / 55 / AA / 地址低 8 位 / 地址高 5 位）逐字节比对，
  256×32 坏位图：绿=过、红=该地址任一位错、灰=时钟寄存器区；点格子看具体哪一位。
  默认勾选「测完写回原数据」（先读原 SRAM，测完写回并校验）。约 17 秒。
- **诊断页 · 固件升级…**：选 `firmware/.pio/build/gd32f103c8/firmware.bin` → 设备重启进 bootloader →
  擦除 → 64 字节分块写 → CRC32 校验 → 跳回 app（如实测 3.9 秒）。设备当前版本会显示在按钮下方；
  老固件（1.0.0）或 bootloader 模式都有提示。
- **诊断页寄存器原始数据表**：1FF8h–1FFFh 共 8 行，列为 地址 / 寄存器 / 原始值 / 二进制 / 含义；
  含义按位解码（如 `W(写使能)=0 R(读保持)=0 S(校准符号)=0 校准值=00h`、`秒=27 ST=0(1=停振 0=走时)`、
  `BL=0(1=电池低) BLE=0(1=电池监测使能)`），BCD 非法会标「（BCD 非法）」；右上角「复制原始数据」把整表以
  制表符文本拷到剪贴板。数据取自读时钟命令（固件先置 R=1 冻结镜像再读 8 字节），连接后每秒自动刷新。
- **校验范围**：校验 / 写入后校验 / 与文件比较只比 0000–1FF7（8184 字节 SRAM）。1FF8–1FFF 时钟寄存器
  （秒/分/时每秒在变，写要控制寄存器 W=1）不参与，数据页底部有常驻提示，诊断页寄存器表下也注明。

### 界面截图

**数据页：读全片（8192 字节），底部为校验范围提示**

![数据页：读全片](docs/screenshots/%E7%95%8C%E9%9D%A2-01-%E6%95%B0%E6%8D%AE%E9%A1%B5.png)

**时钟页：RTC 读写 / 测频（实物板实测）**

![时钟页：RTC 读写 / 测频](docs/screenshots/%E5%AE%9E%E6%B5%8B-02-%E6%97%B6%E9%92%9F%E8%AF%BB%E5%86%99.png)

**诊断页：在位 / 电池 / 振荡 + 时钟寄存器原始数据表（1FF8h–1FFFh）**

![诊断页：在位 / 电池 / 振荡 + 寄存器原始数据表](docs/screenshots/%E7%95%8C%E9%9D%A2-02-%E8%AF%8A%E6%96%AD-%E5%AF%84%E5%AD%98%E5%99%A8.png)

**体检页：芯片验货报告 + SRAM 自检坏位图（256×32，红点=出错地址）**

![体检页：验货 + 坏位图](docs/screenshots/%E7%95%8C%E9%9D%A2-03-%E4%BD%93%E6%A3%80.png)

**时钟页：高精度测频 + 校准建议（偏差 ppm → 校准步数）**

![时钟页：高精度测频 + 校准](docs/screenshots/%E7%95%8C%E9%9D%A2-04-%E6%97%B6%E9%92%9F-%E6%A0%A1%E5%87%86.png)

**数据页：可编辑十六进制表（黄行=改过、红行=比较不一致）+ 导出差异**

![数据页：可编辑 + 导出差异](docs/screenshots/%E7%95%8C%E9%9D%A2-05-%E6%95%B0%E6%8D%AE-%E7%BC%96%E8%BE%91.png)

**诊断页：固件升级入口 + 固件版本显示**

![诊断页：固件升级](docs/screenshots/%E7%95%8C%E9%9D%A2-06-%E8%AF%8A%E6%96%AD-%E5%8D%87%E7%BA%A7.png)

**稳定页：压测模式选择 + 日志 + 结果（界面版稳定性测试）**

![稳定页](docs/screenshots/%E7%95%8C%E9%9D%A2-07-%E7%A8%B3%E5%AE%9A.png)

## 串口协议

帧：`AA 55 LEN CMD PAYLOAD... CRC16_L CRC16_H`

- LEN = 1 + payload 长度（CMD 算 1）
- CRC16-CCITT（多项式 0x1021，初值 0xFFFF），覆盖 LEN + CMD + PAYLOAD
- 单帧 payload 最大 68 字节（写/校验：4 字节地址长度头 + 64 字节数据），LEN 最大 69；8KB 全片读写 = 128 次往返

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
| 0x0C | FT_PRECISE | — | elapsed_us(4,LE) + edges(2,LE)；1MHz 时基数 512 个上升沿 |
| 0x0D | SET_CAL | S<<5\|cal（1 字节） | 读回的 1FF8 低 6 位 |
| 0x0E | REBOOT_BOOT | — | 回包后写 BKP_DR1=0xB007 并软复位进 bootloader |

status flags：bit0 芯片在位 / bit1 电池低 / bit2 振荡器运行 / bit3 时间合法。

**bootloader 模式专用（0x20–0x23，只有 bootloader 认，app 收到回错误 0xFF）**

| CMD | 名称 | 请求 | 响应 |
|---|---|---|---|
| 0x20 | BCMD_INFO | — | app_base(4,LE)=0x08004000 + app_size(4,LE)=49152 + 版本串 |
| 0x21 | BCMD_ERASE | — | 擦除 app 区 48 页×1KB |
| 0x22 | BCMD_WRITE | offset(4,LE) + 数据(≤64) | — |
| 0x23 | BCMD_FINISH | app_len(4,LE) + crc32(4,LE) | CRC 对上回包、清 BKP、跳 app；不对回错误 3 |

PING 在两个模式下都回版本串：app = `M48T58-PGM 1.1.0 / 8192 字节`，boot = `M48T58-BOOT 1.0 / 49152 字节`。

## 使用注意

1. **读是安全的，写会覆盖**。第一次上电先「读取全部」并存盘，再考虑写。
2. 写入前上位机会强制把芯片现有内容备份到 `~/M48T58备份/`。
3. DIP 封装的电池是封死的，标称 7 年。电池耗尽的芯片数据不可靠，读到先存。
4. 芯片出厂时振荡器是停的（秒寄存器 D7=1），要「启动振荡」才开始走时。
5. 电池低检测要先使能（「设置电池监测」），再把 USB 拔插一次断电重上电才生效。
6. **SRAM 自检会覆盖芯片内容**：默认勾选「测完写回原数据」（读原 SRAM → 测 → 写回 + 校验）；
   取消勾选前先自己备份。
7. **校准位/FT 位会改芯片状态**：「写入校准」写 1FF8 低 6 位（可「清除校准」还原）；
   测频会把 FT 位（1FFC D6）打开——高精度测频测完自动清掉，老的「测频」按钮会留着 FT=1，
   验货时会被当成「FT 位被打开过」的使用痕迹。
8. **固件升级**：板上必须先有 bootloader（`firmware/burn_all.sh` 用 ST-Link 烧一次）。
   升级中别拔 USB；失败会停在 bootloader（显示 `M48T58-BOOT`），可重新升级，或再跑 burn_all.sh 救砖。
