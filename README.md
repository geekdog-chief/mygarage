# My Garage

私人车辆全生命周期管理软件。完全离线、本地单用户、Windows PC。

- 前端：React + Vite + TypeScript（开发端需要 Node.js；运行端不需要）
- 后端：Python + FastAPI + uvicorn（可打包为单 exe）
- 数据库：SQLite（WAL、外键、迁移脚本）
- 数据目录：`%LOCALAPPDATA%\MyGarage\`（可用环境变量 `MYGARAGE_DATA_DIR` 覆盖）

## 开发模式启动

```bat
scripts\dev.bat
```

后端：http://127.0.0.1:8790 ，Vite 开发服务器：http://localhost:5173 （自动代理 /api）

## 生产模式（本机直接运行）

```bat
scripts\build-frontend.bat     :: 构建前端
cd backend && python run.py      :: 启动并自动打开浏览器
```

## 打包为 Windows 程序

```bat
pip install pyinstaller
scripts\package.bat
```

产物 `backend\dist\mygarage\` 整个文件夹即为分发单元；把 `frontend\dist` 复制到其中 `frontend\dist` 位置。
桌面右键 mygarage.exe → 发送到桌面快捷方式。

## 运行测试

```bat
cd backend
python -m unittest discover -s tests -v
```

## 文档

- docs/architecture.md —— 架构说明
- docs/database.md —— 数据库结构说明
- docs/build-and-run.md —— 构建与运行手册
