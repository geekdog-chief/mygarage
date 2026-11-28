# 构建与运行手册

## 开发环境要求
- Python 3.11+（开发机）
- Node.js 20+（仅开发/构建需要；运行机不需要）

## 1. 开发模式
```bat
git clone <私有仓库>
cd mygarage
python -m venv .venv && .venv\Scripts\activate
pip install -r backend\requirements.txt
scripts\dev.bat
```
- 后端 http://127.0.0.1:8790（API 文档 http://127.0.0.1:8790/api/docs）
- 前端 http://localhost:5173（代理 /api）
- 数据写入 %LOCALAPPDATA%\MyGarage\，可用 set MYGARAGE_DATA_DIR=D:\testdata 隔离测试数据

## 2. 生产模式（源码直跑）
```bat
scripts\build-frontend.bat
cd backend && python run.py
```
自动打开 http://127.0.0.1:8790 。设 MYGARAGE_NO_BROWSER=1 关闭自动打开。

## 3. 打包 Windows 程序
```bat
pip install pyinstaller
scripts\package.bat
xcopy /E /I frontend\dist backend\dist\mygarage\frontend\dist
```
分发 `backend\dist\mygarage\` 整个文件夹。exe 只监听 127.0.0.1。

## 4. 运行测试
```bat
cd backend
python -m unittest discover -s tests -v
```
测试使用临时数据目录，不触碰真实数据。

## 5. 桌面快捷方式
右键 mygarage.exe → 发送到 → 桌面快捷方式。目标示例：
`C:\Tools\mygarage\mygarage.exe`

## 6. Git 纪律（规格书 2.2）
- 仓库只含源码、迁移、文档、测试、虚构示例数据。
- .gitignore 已排除 *.db、附件、日志。提交前 `git status` 确认无私人数据。
- 私有仓库。

## 7. 编辑授权（Phase 1.1）

- 首次在本机打开页面，顶栏出现"设置密码"（仅本机可调此端点）。
- 设置后所有写入（增删改、上传、设置）需点"授权编辑"输入密码；会话 7 天有效，可"退出编辑"。
- 密码哈希存于数据目录 config/ 下，不进数据库、不进 Git。
- 车辆档案页"导出分享图"生成 PNG，可自由对外发送；软件本身不开放网络访问。
