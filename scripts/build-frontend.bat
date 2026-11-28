@echo off
REM 构建前端到 frontend\dist（后端会自动托管）
cd /d %~dp0..\frontend
call npm install --no-audit --no-fund || exit /b 1
call npm run build || exit /b 1
call npm run typecheck || exit /b 1
echo done.
