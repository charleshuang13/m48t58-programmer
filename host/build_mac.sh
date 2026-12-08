#!/bin/bash
# Mac 打包：生成 dist/M48T58Programmer.app
set -e
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
./.venv/bin/pip install -q -i https://pypi.tuna.tsinghua.edu.cn/simple     "PySide6>=6.6" "pyserial>=3.5" pyinstaller

rm -rf build dist
./.venv/bin/pyinstaller --noconfirm --clean --windowed \
    --name M48T58Programmer \
    --osx-bundle-identifier com.m48t58.programmer \
    main.py

echo
echo "完成：dist/M48T58Programmer.app"
