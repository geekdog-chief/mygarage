@echo off
REM 打包 Windows 可执行程序
REM 前置：pip install pyinstaller
cd /d %~dp0..\backend
pyinstaller mygarage.spec --noconfirm || exit /b 1
echo.
echo 将 frontend\dist 复制到 backend\dist\mygarage\frontend\dist 后，分发 backend\dist\mygarage 整个文件夹。
