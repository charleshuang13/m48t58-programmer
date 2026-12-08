@echo off
chcp 65001 >nul
rem Windows 打包：生成 dist\M48T58Programmer\M48T58Programmer.exe
cd /d "%~dp0"

if not exist .venv (
    python -m venv .venv
)
call .venv\Scripts\activate
python -m pip install -q -i https://pypi.tuna.tsinghua.edu.cn/simple "PySide6>=6.6" "pyserial>=3.5" pyinstaller
if errorlevel 1 goto fail

rmdir /s /q build 2>nul
rmdir /s /q dist 2>nul
pyinstaller --noconfirm --clean --windowed --name M48T58Programmer main.py
if errorlevel 1 goto fail

echo.
echo 完成：dist\M48T58Programmer\M48T58Programmer.exe
pause
exit /b 0

:fail
echo.
echo [失败] 上面有报错，别关窗口，把输出发出来
pause
exit /b 1
