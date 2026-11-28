@echo off
REM 开发模式：启动后端 + Vite 开发服务器（代理 /api 到 8790）
cd /d %~dp0..\backend
start "MyGarage backend" python run.py
cd /d %~dp0..\frontend
call npm run dev
