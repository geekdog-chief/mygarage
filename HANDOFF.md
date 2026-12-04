# My Garage — 新窗口交接文档

> 本文件面向任何新接手的 AI 窗口。读完本文件 + docs/spec-v1.0.md（需求原文）即可开工，无需历史对话。

## 一句话定义
私人车辆全生命周期管理工具，Windows PC 本机离线运行，技术栈 Python+FastAPI+SQLite(WAL) / React+Vite+TS / PyInstaller 打包 exe。GitHub 私有仓库：https://github.com/geekdog-chief/mygarage

## 不可违反的需求定稿（用户裁决，2026-11-28）
1. 纯本机离线：仅监听 127.0.0.1，无手机/局域网/公网访问。对外分享唯一方式 = 软件内"导出分享图"PNG（前端 Canvas，share.ts）。
2. 金额一律整数分（cents）存储；NULL≠0≠未记录；估算≠真实；AI 候选≠正式数据；折旧不进现金账本。
3. 里程与各类业务历史为追加式，无修改/删除端点（405 锁定），更正靠补录。
4. 无假按钮；导航只放已实现模块。
5. 写授权保留：编辑密码 PBKDF2 存数据目录 config/，HttpOnly HMAC Cookie 会话；非回环绑定必须先设密码（assert_binding_safe）。
6. 禁止：重构、新依赖、改历史迁移、改已冻结模块（无裁决不动）。

## 分工
用户=产品负责人；ChatGPT=架构裁决（需求冲突时以裁决书为准）；Kimi=代码实施。每模块交付：zip + 测试结果 + 用户验收，走七步（实现→单测→功能测试→库检→前端检→回归→Git）。

## 当前进度（截至 2026-12-01）
- Phase 1（基础）已冻结验收：车辆档案、附件（UUID 命名、预览白名单 png/jpeg/webp/gif）、购车成本六字段、图片预览、分享图、中英双语、深色主题、写授权、移动端只读。
- Phase 2（业务记录）**10/10 完成**：**里程记录**（11-28）、**保养记录**（12-01，v4，ChatGPT 审计 5 项整改闭环，整改版 v3）、**故障记录**（12-01，v5，状态机六档受限 PATCH，审计 P1×2 已整改：expected_date 允许未来、PATCH model_fields_set 三分支）、**维修记录**（12-01，v6，repair_records + repair_fault_links 多对多，跨车关联 422）。、**零部件目录**（12-01，v7，component_records：禁游离 422、双来源、来源里程回显不重复存储；审计整改：渠道/保修列入历史表、切车清来源、generation token 竞态防护）。、**能源记录**（12-01，v8，energy_records：fuel/charging/other 三类型、金额非负、单价服务端自动计算=金额/量、满充 flag、时间禁未来；后端 112/112 双环境通过）、**保险记录**（12-01，v9，insurance_records：起止校验（止>=起，允许未来预购）、保费非负、有附件列（insurance 类别）、前端到期倒计时；后端 129/129 双环境通过）、**年检记录**（12-01，v10，同上标准）。、**事故记录**（12-01，v11，accident_records：描述必填、损失整数分、accidents 附件类别三处同步、三清单同步；后端 158/158 双环境通过）、**出售报废**（12-01，v12，disposal_records：处置与状态流转同事务、一车一处置 409、require_active 守卫接入 9 类业务写端点、spec 六章完整闭环）。**Phase 2 十个模块全部交付（10/10）**，后端 171/171 双环境通过。
- 12-01 阶段性集中整改（事故模块前）：ATTACHMENT_REFS 补 insurance/inspection 封共享附件误删；保险/年检附件类别强校验；能源动力匹配校验（后端最终）；Repairs token 化破 A→B→A；四页面上传失配孤儿附件尝试清理；保险/年检历史附件查看入口；保养页 UTC 改本地。后端 148/148 双环境通过。
- 统一约束：新业务模块落地时必须同步 vehicles.py 的 BUSINESS_TABLES / ATTACHMENT_REFS 与 attachments.py 的 REF_CHECKS（attachments.py REF_CHECKS 含 odometer/maintenance/faults/repairs 四表（有 attachment_id 列）；component_records 无附件列，只在 vehicles.py 的 BUSINESS_TABLES 删除清单（不含 ATTACH_COL_TABLES））；repair_fault_links 无 vehicle_id 列，车辆删除须先于 repair_records 显式清理。
- Phase 2 Phase 2 全部完成。**Phase 3 财务后端已交付（12-01）**：v13 transactions 表（部分唯一索引防重复记账）+ v14 五表补 transaction_id 列；账本 API（查询/手工杂费/四口径汇总含数据覆盖说明）；8 业务模块 create 自动流水（金额>0 才生成，零金额不进账本）；零部件回填所属流水（spec 十五同一 transaction_id）；出售报废收入流水（sold→sale/scrapped→scrap）；后端 180/180 双环境通过；Finance.tsx 前端页已交付（生命周期净成本卡+按年/按类别汇总+杂费手工记账+流水列表+统计范围提示），tsc/build 通过。剩余：ChatGPT 审计 + 用户 push。。
- **Phase 4 提醒已交付（12-01，v15）**：maintenance_rules（时间/里程双条件、source 区分厂家参考/自定义、至少一项间隔）+ reminders（四态状态机 + 开提醒部分唯一索引 + done 抑制重建）；引擎四类来源（保养锚点=同项目最近记录、无锚点不推算、规则级 lead_days 优先全局；故障未终态+expected_date；保险每车最近保单；年检最近记录 next_date），本地轮询无后台服务（裁决覆盖 spec 十七章后台服务原文）；前端 Reminders 页 + 导航未读徽标 + Home 待处理卡 + 60s 轮询与 visibilitychange 补查 + 桌面通知（设置页授权开关）+ 中英 i18n。后端 208/208 双环境通过，tsc/build 通过，E2E（真实 uvicorn + Playwright）截图验证。车辆删除联动清理两新表（vehicles.py BUSINESS_TABLES）。待办：ChatGPT 审计（与财务合并送审）、用户 push。
- **Phase 5 AI 录入已交付（12-01，v16）**：ai_imports 表 + app/ai.py 适配层（Ollama urllib 零新依赖；配置位 ai_provider/ai_base_url/ai_model 在 app_settings，不硬编码，默认 ollama/127.0.0.1:11434/gemma4:latest；固定中文结构化 JSON 提示词；金额归一整数分、日期归一 ISO、识别不出留空不编造、十类单据白名单）；routers/ai.py（单图/批量识别逐图隔离、sha256 重复检测、resolve 确认/取消、imports 历史、config 端点）；AI 不直写业务表（铁律），确认后走现有业务端点写入并自动流水；attachments/vehicles 两文件 REF_CHECKS 加 ai_imports。后端 227/227 双环境通过，tsc/build 通过；E2E 为桩模型全链路（实机 gemma4 识别质量待用户自验；模型服务由用户实机 Ollama 提供）。前端 AiImport 页 + 导航 + zh/en 395 键对齐。待办：ChatGPT 审计（财务+提醒+AI 合并送审）、用户 push。
- **AI 模块审计整改已交付（12-01 晚，v17）**：
  P1-1 年检 result 强制显式 pass/fail（前后端双闸，未知值零写入）；
  P1-2 幂等：`POST /api/ai/imports/{id}/commit` 单事务"条件 UPDATE 状态闸门（pending→confirmed，0 行即 409 already_resolved）→ 业务写入 → 回写 business_ref"，校验失败整体回滚回 pending 可安全重试；双击/断网重试/4 线程并发实测只落一条；前端 409 already_resolved 视为成功；
  P2-3 候选可编辑 + raw_json 保留模型原始输出；金额 UI 按元、单次换算为分；
  P2-4 sha256 重复硬阻断（409 duplicate_content），force=true 为人工覆盖通道；
  P2-5 ai_write.py 统一写入层：维修单/零部件（来源归属校验）/保养说明书（存 reference 规则）/购车发票（只填 NULL 字段，空≠0）；
  P2-6 PDF 诚实不支持：非 image/* 识别 422 并提示逐页导出图片，未引入 PDF 库；
  附带修复：transactions 补进车辆删除清单（预存 FK 500）、energy 动力校验与业务路由对齐。
  后端 244/244（新增 test_ai_rectify.py 17 用例），tsc/build 通过，三场景 E2E（桩模型）实测。
  二轮审计三条遗留同轮修掉：resolve 只许 cancelled（confirmed 唯一入口 /commit，堵绕过）、购车发票品牌/车型/VIN 改只读参考（与写入字段一致）、ai_write 保险允许未来起保日（与业务路由对齐）。回归 244/244。
  **数据安全专项整改已交付（12-01 深夜）**：
  备份 P1：自动备份线程接入 run.py（幂等单例+atexit 停止+事件驱动循环）、备份全程持 DB_LOCK（库快照与附件同一一致性点）、verify 增加库 sha256 校验（与 integrity_check 并存）、恢复改原子切换（改名旧目录→就位→验证→清理，失败回滚）；
  备份 P2：db_session for_write 读写分离（只读 GET 不触发备份）、失败退避重试（60s 指数到 10min，不清脏标记）、线程行为测试（启动/去抖/合并/退避/停止）；
  财务四条遗留全修：购车成本合计进 purchase 流水（创建时求和>0 记账、更新时差额补记独立 ref 防复用吞账——根因是 create_txn 的 (vehicles,vid) 复用逻辑）、summary 增加 incomplete 判定（缺购车流水车辆清单+未知成本计数）、手工流水白名单收窄 misc/other/other_income（自动类别 422）、/status 禁置 sold/scrapped（409 指向处置模块，4 处旧测试改走正式处置流程）；
  回归 262/262（新增 test_security_rectify.py 10 用例），tsc/build 通过，前端财务页 incomplete 警示条。
  三轮审计两条 P1 已修：恢复改整体原子切换（当前库+附件整体挪暂存位→备份整体就位→验证→清理，失败整体回滚，无库新附件旧中间态）；get_db/get_db_w 全路由逐端点核对清零错配（ai 写端点/附件上传标记写连接，imports/config/详情等 GET 全部只读）。回归 262/262。
  Phase 7 数据安全整改已交付（12-01 深夜）：P1-1 恢复整体原子切换（当前库+附件整体挪暂存位→备份整体就位→附件数验证→清理，任一步失败整体回滚，无混合状态；三失败场景测试：附件切换失败回滚/中途崩溃回滚/count 不一致拒绝）；P1-2 全路由 dirty 审计清零（ai 写端点/附件上传删除标写连接，imports/config/详情/summary 等 GET 全只读；dirty 读写状态测试）；P2-1 财务完整性逐项判断（NULL/0/正数三态，全填 0 不再误报缺购车记录，四场景测试）。回归 270/270（新增 test_phase7.py 8 用例）。
  **追溯审计收尾已交付（12-02 凌晨）**：spec 二十章折旧估算落地（routers/valuation.py 直线法，预计使用月数 settings 可调默认 120，数据不足 422 不估算，不进账本；test_depreciation.py 6 用例）；spec 十八章首页补全（年度支出卡 + 最近车辆/附件列表，Home.tsx 重写）；车辆详情页加折旧卡。AI 多页资料合并与网页图片识别按用户指示正式取消（记入此条）。回归 276/276。
  **P0 热修（12-02，用户实测触发）**：db_session 跨 yield 持 DB_LOCK 与 anyio 依赖销毁异线程冲突，RLock 跨线程 release 崩（RuntimeError: cannot release un-acquired lock，点取消时触发）。修复：db_session 去锁（并发安全由 WAL+busy_timeout 保证）；恢复互斥改 RESTORING 标志（恢复期间新请求 503，内部 protective 备份/事件记录走 bypass_restore_gate 放行）；备份一致性改"快照后附件数比对漂移重试"（attachment_drift 提示）。backup.py 全文件重写。回归 276/276。
  P0 热修 v2（12-02，验证任务确认的四个风险全修）：db.py 加活跃连接计数+Condition——RESTORING 检查与计数+1 原子化（竞态消除），restore_backup 走 connection_drain（置位+等在途连接排空，超时 409；fd 全释放后 rename，Windows 不再被打开文件阻塞、POSIX 无写旧 inode 路径）；Q4 双道全量 sha256——备份后磁盘 vs zip 全量比对（漂移重试）+ 间隔期预检（last_backup_manifest.json，上次备份后被改/删/增的附件进 last_error 提示）；Q5 rmtree(old_db) 类型错误改 unlink。新增 test_backup_concurrency.py 5 用例（在途排空/超时 409/恢复中 503/同尺寸篡改检测/旧库清理）。回归 281/281。
  未解决问题：真实 gemma4 识别质量用户自验。
- **Phase 6 备份恢复已交付（12-01，v18）**：app/backup.py（手动/自动/保护性三态；SQLite backup API 在线快照；zip 含库+全附件+manifest[版本兼容信息/逐文件 sha256/行数]；文件名微秒防同秒撞名；恢复五步验证：zip 完整→版本兼容→integrity_check→附件逐文件校验→通过才动手；恢复前自动保护性备份；全程 DB_LOCK 换库）；自动备份线程 15s 巡检、60s 去抖合并、留 10 份、失败记 last_error；db_session 全局 RLock+脏标记；v18 backup_events 审计表；前端 Settings 备份卡（立即备份/列表/恢复确认/失败提示）。后端 252/252（test_backup.py 8 用例含 spec 实测全链路），tsc/build 通过，Playwright E2E：备份→删车→恢复→车辆/能源/附件全回 + 设置页备份卡渲染。**至此 spec 二十三章全部落地。**
- 遗留待办（KNOWN_ISSUES）：P1 文件删除与事务窗口（阶段末前清）、P2 保养页 UTC 日期（下次改保养模块时顺手）。
- **备份恢复模块挂起已解除（2026-12-03 专项审计完成）**：原挂起两问题均已局部修复并验证，模块通过专项验收。①连接创建失败导致 _active_conns 计数泄漏——connect 移入 try，finally 内 conn is not None 才回补（test_backup_audit.py 2 用例锚定）；②多恢复任务并发——connection_drain 改 @contextmanager，_restore_lock 非阻塞互斥，第二个 restore 直接 409 restore_in_progress（1 用例锚定）。另：匿名快照连接泄漏（Windows PermissionError P0）由另一会话修复（commit b754a60）。回归 352/352。
- 测试纪律：回归必须在无 dist 干净环境跑；带 dist 结果仅作参考。
- 基准备注：GitHub 仓库已包含维修模块代码（12-01 push）。Repairs.tsx 审计 P2×3 已整改：切车全量重置（date+selFaults+附件+表单）、effect 级 cancelled 竞态保护、提交/附件上传 vidRef 竞态标记（完成时校验车未切走才刷新重置）。
- **备份恢复最后一轮整改完成（2026-12-03，审计基准 69285ab0）**：P0 回归修复——backup.py 的 counts=_counts(sqlite3.connect(str(snap))) 匿名连接恢复为显式 try/finally close（69285ab0 曾撤销上一轮修复，本次恢复并加回归锚定）；全文件审计确认其余三处连接本就有 close。前两项修复（connect 入 try 计数回补、_restore_lock 非阻塞互斥）无回归。新增 test_backup_final.py 5 用例：_counts 正常/异常后连接均关闭、connect 失败计数归零、并发恢复 409、恢复异常后锁与 RESTORING 状态释放且可再恢复。回归 357/357。**模块标记阶段性冻结**——无未解决 P0/P1，后续 P2/P3 进待办清单不阻塞开发。未在 Windows 实机验证（沙箱 Linux），Windows 场景靠显式 close 代码模式 + b754a60 实机验证佐证。

- **车辆状态总览模块完成（2026-12-03）**：spec 四阶段落地。后端新 `routers/overview.py`（GET /api/overview 全局汇总+异常四级分级、GET /api/overview/{vehicle_id} 单车详情），纯只读零迁移不写表不标脏；前端 `pages/Overview.tsx` 替换 `/`（原 Home 两卡由 /finance、/reminders 承接，Home.tsx 已删）+ `pages/VehicleOverview.tsx`（/overview/:id），zh/en 各 70 键。用户裁决：保险险种=文本("交强"/"商业")+价格双重验证（唯一最低价<次低×0.7=交强险推断；矛盾/单条/无价=unknown 绝不硬归类）；全局异常独立只读计算，reminders 引擎不动；车辆名=品牌+型号组合；处置车全列但不产生异常；年检费用不显示（spec 3.5 该项豁免，inspection 表无金额列）。回归 309/309；tsc/build 0 错误；E2E 截图 6 张（桌面/手机/空态/详情）见交付包 e2e-evidence/。
- **基线测试时间炸弹修复（2026-12-03）**：test_backup/test_phase7/test_security_rectify/test_transactions 共 6 处能源造数写"今天 08:00"，零点至早 8 点间跑回归必挂（future_time_not_allowed 422 → 自动流水缺失），已改"昨天 08:00"并补 timedelta 导入。教训：测试造数时间一律相对昨天，禁止"今天+固定时刻"。

- **保养周期管理模块完成（2026-12-03）**：用户发现周期规则只有 API 无 UI（rulesApi 定义后零页面调用）。已补：rules.py 新增 PATCH/DELETE（部分更新；改后须至少保留一个条件否则 422；空 PATCH 400；处置车 409），Maintenance.tsx 改"记录/周期"双标签（添加/行内编辑/删除确认，表单校验正整数与双条件至少填一），zh/en 各 12 键。**设计变更（用户批准）：保养规则原追加式锁定（PUT/DELETE 显式 405，test_reminders 405 用例即锁），本次解除可改删**；test_rule_405_locked 改为未知 id→404。test_rules.py 新增 15 用例（含标脏锚定与总览联动）。**顺手修缺陷**：规则创建原走只读连接不标脏（改周期不触发自动备份），已切 get_db_w。回归 324/324，tsc/build 0 错误，E2E 截图 rules_tab/rules_edit 见 e2e-evidence/。
## 本地 AI 环境（用户实机核验，2026-11-28）
- Ollama 0.40.18 @ http://127.0.0.1:11434；模型 gemma4:latest（6.6G，默认）、gemma4:12b（8G）。
- 视觉能力实测通过（地图识别）。已知：经第三方聊天界面会问出日语 → 接入时提示词必须固定简体中文 + 结构化 JSON。
- Phase 5 才接 AI；调用走 Model Adapter（provider/base_url/model_name 配置位，不硬编码）。

## Windows 打包踩坑清单（实机验证过）
1. venv 内先 `pip install -r requirements.txt` 再装 pyinstaller，否则缺 uvicorn。
2. run.py 已含 NullStream 补丁：PyInstaller console=False 下 sys.stdout 为 None，uvicorn 的 isatty() 会崩——补丁必须在 import uvicorn 之前，已就位勿动。
3. 重打包前必须 `Get-Process mygarage | Stop-Process -Force` 杀进程，否则 PermissionError 5。
4. 一切命令在 `backend\` 目录执行；venv 是 `backend\.venv`（根目录曾有空壳 .venv，勿混淆）。
5. 打包后 `xcopy /E /I /Y ..\frontend\dist dist\mygarage\frontend\dist`；分发整个 `dist\mygarage\` 文件夹。

## 测试与质量基线
后端 `cd backend && python -m unittest discover -s tests -v` 当前 31/31。前端 `npm ci && npm run typecheck && npm run build`。E2E 用 Playwright + 真实 uvicorn 服务截图验证（单测测不出的问题：sqlite 跨线程关闭、isatty、权限边界）。

## 开工指令模板（新窗口第一步）
用户说"开工模块 X"时：①读 docs/spec-v1.0.md 对应章节；②追加迁移（只 ALTER/CREATE 新表）；③后端 API+测试；④前端页面+导航+i18n 中英；⑤tsc+构建+E2E；⑥打 zip 交付并更新本文件进度段。
- **保养记录纠错编辑完成（2026-12-03）**：**重大设计变更——保养记录追加式锁定经用户批准解除**（原 PUT/DELETE 显式 405）。PATCH /api/vehicles/{vid}/maintenance/{rid} 可改日期/里程/项目/金额/备注/附件：每次修改逐字段写 edit_audits 审计（v19 建表，旧值 JSON 留痕），金额变动同事务联动镜像流水（改值调整/清空删除/补录生成），幂等（同值无操作），处置车 409，未来日期 422，仍无删除端点。v20 给 maintenance_records 加 edited_at 列。前端记录表行内编辑（编辑过的行带 * 角标），VehicleOverview 保养区补渲染到期里程。顺手修缺陷：GET 保养列表原误用写连接会标脏，已切只读。test_maintenance_edit.py 14 用例（审计/金额三态/幂等/总览锚点联动 85500）。回归 338/338，tsc/build 0 错误，E2E 截图 edit_before/edit_after2/edit_overview 见 e2e-evidence/。

- **保养锚点语义变更（2026-12-03 用户裁决）**：锚点从"按项目名精确匹配"改为"**该车最新一条保养时里程（odometer）非空的保养记录**"。理由：换机油/机滤填里程即锚点；轮胎/电瓶/改色膜等一次性零件不填里程，自然排除，不产生"无保养锚点"误导。overview.py 与 reminders.py 引擎同步改；周期页规则 item 字段降级为纯标签（每车一套周期参数：天数+km+提前天数）。test_overview 新增 test_anchor_ignores_item_name_uses_latest_odometer（轮胎无里程+机油有里程异名，断言锚 78000/到期 85500）。回归 339/339，tsc/build 0 错误，E2E 截图 anchor_fix.png 验证总览显示"到期里程 85,500 km · 剩 7,509 km [正常]"。

- **保险分组倒计时完成（2026-12-03 用户裁决）**：首页卡片保险行不再只显示"正常"，改为按险种各自显示最早到期保单倒计时（交强险 X 天后到期 · 商业险 Y 天后到期），无 90 天阈值（永远可见），过期标红，无保单险种显示"未录入"，unknown 组并入提示。后端 _insurance_summary 新增 earliest 字段（per-group earliest policy）；前端 Overview.tsx 卡片保险行重写。test_overview 新增 2 用例。回归 341/341，tsc/build 0 错误，E2E 截图 insurance_groups.png 验证双险独立倒计时。

- **保险归类兜底修正（2026-12-03 用户裁决）**：用户实机数据形态（交强险漏录保费+商业险有价）被旧规则判成"其他/未知"。修正 _classify_insurance：单条无文本保单→有价归商业险/无价归交强险；一张有价一张无价→有价归商业险、无价归交强险。依据：交强险是法定基础险，要么漏录保费要么最便宜，商业险一定更贵。test_overview 改 3 用例期望（NULL 保费单条 unknown→compulsory、单条有价 unknown→commercial）+新增"有价+无价各归位"用例。回归 343/343，E2E 截图 classify_fix.png 验证"交强险 247 天 · 商业险 207 天"，其他/未知消失。

- **保险归类终局规则（2026-12-03 用户铁律）**：废掉"其他/未知"类别（一辆车只有交强险/商业险两种，不存在第三种）。终局规则：①文本含"商业"→商业险、含"交强"→交强险（text 确认）；②其余按价格：有价中最贵→商业险，其余（含无价）→交强险（price 推断）；③只有一张保单→交强险（不上交强不能上路）；④文本已确认某一险存在时，不再从其余保单提价/降格（避免双商业/双交强）。test_overview 改写 4 用例期望（unknown 归零）。回归 344/344，E2E 截图 classify_final.png 验证"交强险 247 天 · 商业险 207 天"并存，无未录入/无其他未知。

- **独立审计单轮整改完成（2026-12-03，审计基准 23015bbc）**：P1-01 历史保单污染当前状态——新增 _current_policies()（每险种取 end_date 最新一张为当前保单），_insurance_summary/详情分组/异常分级全部改用当前保单，历史保单保留展示但不污染状态；P1-03 缺失数据误报正常——_overall() 新增 incomplete 状态（无数据/部分未录入≠正常），前端卡片显示"信息不完整"角标；P2-01 卡片补最近保养日期；P2-02 最近动态纳入故障记录；P2-03 days==0 统一为"今天到期"（进 30 天档，前端 daysText 显示"今天到期"）。P1-02/P1-04 与现行代码不符（锚点语义 2026-12-03 已按用户裁决改为"最新有里程记录"，里程缺失返回 no_data 非 ok），未改代码，书面回应。保险分类测试（驾乘意外险）按用户铁律"单车单保单=交强险"维持，书面回应。回归 349/349，tsc/build 0 错误，E2E 截图 audit_fix.png 验证续保不误报+不完整角标。

- **附件一致性专项完成 + 第二轮审计整改（2026-12-03，回归 367/367）**：第一轮：软删除（delete_attachment 先 UPDATE orphaned=1 提交→删文件（失败 409 file_locked 可重试）→成功删记录）、GET /orphans 检测报告、POST /orphans/cleanup 清理、v21 迁移加 orphaned 列、test_attachment_consistency.py 10 用例。第二轮审计三项整改：①cleanup/retry 加 require_write + get_db_w（标脏触发自动备份）；②category/stored_name 精确匹配替代子串匹配，根目录未知文件只报告不删（unmatched_not_deleted），被引用记录文件丢失保留；③新增 POST /orphans/retry 重试端点（orphaned 闭环：锁定→隐藏→解锁→retry→清记录）。7 个 AI i18n 缺失键（ai.forceConfirm 等）已补并进交付包。模块待最终复审，通过后阶段性冻结。

