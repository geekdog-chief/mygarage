# My Garage 架构说明（第一阶段）

## 1. 总体结构

```
用户浏览器
   │  http://127.0.0.1:8790（仅本机）
   ▼
┌─────────────────────────────────────┐
│ 后端 FastAPI（backend/app/）         │
│  ├─ routers/    HTTP 接口层          │
│  ├─ schemas.py  入参校验（pydantic）  │
│  ├─ db.py       连接/事务（WAL+FK）   │
│  ├─ migrations.py 版本化迁移         │
│  └─ config.py   路径/端口/常量       │
└──────────────┬──────────────────────┘
               │
   ┌───────────┴───────────┐
   ▼                       ▼
SQLite               附件文件系统
mygarage.db          attachments/<类别>/<UUID>.<扩展名>
```

前端为 React SPA，生产模式由后端托管 `frontend/dist`（`config.frontend_dist()` 自动探测），
开发模式由 Vite 开发服务器代理 `/api` 到后端，无跨域配置。

## 2. 关键工程决策

| 决策 | 内容 | 依据 |
|---|---|---|
| 后端语言 | Python + FastAPI | 裁决 F：运行端零 Node 依赖；打包为 exe 的路径最成熟 |
| 金额存储 | INTEGER 最小货币单位（分） | 规格书 15.1，避免浮点误差 |
| NULL/0 | Optional 字段原样入库；前端留空→null、显式 0→0 | 规格书 21 第 1 条 |
| 附件上传 | POST JSON base64（串行） | 本地单用户无性能压力；换取实现与测试确定性。AI 批量识别同样走串行（裁决 A） |
| 附件命名 | 物理文件名 = UUID，原始文件名仅存元数据 | 裁决 H |
| 数据库 | WAL + busy_timeout=5000 + 外键 ON | 裁决 C；为第四阶段提醒后台服务共享数据库预留 |
| 迁移 | 版本号 + schema_migrations 表，迁移 SQL 内嵌 Python 字符串 | 规格书 19 节；避免 PyInstaller 数据文件路径问题 |
| 错误协议 | `{ "error": { "code", "fields?" } }`，前端按 code 查 i18n | 界面语言与业务字段分离（规格书 18.4） |
| 主键 | UUID TEXT | 规格书 19 节稳定 ID 要求；附件物理文件名复用同一 ID |
| 车辆处置 | status + disposed_at，金额走 financial_transactions（第三阶段） | 裁决 D：删除 ownership_records |

## 3. 进程模型

第一阶段只有一个进程（前端服务，手动启动）。
第四阶段将新增独立的提醒后台服务（开机自启、不跑 AI、低频读库），
两个进程共享同一 SQLite 文件，依赖 WAL + busy_timeout + 短事务保证安全。

## 4. 数据目录

`%LOCALAPPDATA%\MyGarage\`（环境变量 `MYGARAGE_PORT`、`MYGARAGE_DATA_DIR`、`MYGARAGE_DIST` 可覆盖，主要用于测试与打包场景）。
程序升级与卸载均不触碰此目录（规格书 3.3）。

## 4.5 写授权与分享图（Phase 1.1）

- 写授权：编辑密码 PBKDF2 哈希存数据目录 `config/edit_auth.json`；会话 Cookie HttpOnly + HMAC 签名（密钥 `config/secret.key`，600 权限）；写端点统一挂 `require_write` 依赖。未设密码时本机默认可写；设密码后所有写需会话。设置密码端点仅本机可调。
- 公开访问形态更正（负责人裁决）：**不做网络公开暴露**。对外展示 = 前端 Canvas 生成车辆分享图 PNG（`frontend/src/share.ts`），纯离线、零新增依赖。默认监听 127.0.0.1 不变。
- 迁移 002：vehicles 表追加 5 个购车成本字段（ALTER TABLE，历史迁移不改）。

### 绑定安全（1.1b）

`MYGARAGE_HOST` 非回环值必须已设置编辑密码，否则启动拒绝（`auth.assert_binding_safe`）。
默认 127.0.0.1 不受影响。sqlite3 连接使用 check_same_thread=False：FastAPI 同步端点
在线程池执行，连接的创建与关闭可能跨工作线程；连接为请求级私有，文件级并发由 WAL + busy_timeout 保障。

## 5. 实施路线对应

第一阶段＝本文档全部内容。第二至六阶段按裁决 E 的依赖顺序逐模块交付，
每模块独立走完实现→单测→功能测试→库检→前端检→回归→提交七步。
