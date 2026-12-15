#!/bin/bash
# 用 ST-Link 一键烧「串口升级 bootloader + app」到新布局：
#   bootloader.bin -> 0x08000000 (16KB)
#   firmware.bin   -> 0x08004000 (48KB)
#
# 只是第一次把板子切到 IAP 布局（以及 app 被搞坏时救砖）用。
# 烧过之后，以后改固件直接上位机「固件升级…」走串口，不用 ST-Link。
#
# 用法：./burn_all.sh
# 依赖：ST-Link 插在机身上（别插扩展坞），PlatformIO 的 openocd。

set -e
cd "$(dirname "$0")"

echo "[1/3] 编译 app"
pio run
echo "[2/3] 编译 bootloader"
(cd bootloader && pio run)

BOOT=bootloader/.pio/build/bootloader/firmware.bin
APP=.pio/build/gd32f103c8/firmware.bin
OCD="$HOME/.platformio/packages/tool-openocd/bin/openocd"
OCD_SCRIPTS="$HOME/.platformio/packages/tool-openocd/openocd/scripts"

ls -l "$BOOT" "$APP"
echo "[3/3] ST-Link 烧写"
"$OCD" -s "$OCD_SCRIPTS" \
    -f interface/stlink.cfg -f target/stm32f1x.cfg \
    -c "init; reset halt; program {$BOOT} 0x08000000 verify; program {$APP} 0x08004000 verify; reset run; exit"

echo
echo "完成：bootloader @0x08000000 + app @0x08004000"
echo "重新插拔 USB 后，上位机连接应显示 M48T58-PGM 1.1.0"
