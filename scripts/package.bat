@echo off
REM Build Windows executable. Requires: python -m pip install pyinstaller
cd /d %~dp0..\backend
python -m PyInstaller mygarage.spec --noconfirm || exit /b 1
echo.
echo Copy frontend\dist into backend\dist\mygarage\frontend\dist, then distribute the whole backend\dist\mygarage folder.
