# 数据库结构说明（V1，迁移版本 1）

文件：`%LOCALAPPDATA%\MyGarage\database\mygarage.db`
约束：journal_mode=WAL，foreign_keys=ON，busy_timeout=5000。

## schema_migrations
| 列 | 类型 | 说明 |
|---|---|---|
| version | INTEGER PK | 迁移版本号 |
| applied_at | TEXT | 应用时间 |

## attachments（附件元数据）
| 列 | 类型 | 说明 |
|---|---|---|
| id | TEXT PK (UUID) | 同时作为物理文件名主体（裁决 H） |
| category | TEXT | 类别，白名单见 config.ATTACHMENT_CATEGORIES |
| original_name | TEXT | 原始文件名，仅用于展示 |
| stored_name | TEXT | 物理文件名（id + 扩展名），内部字段不对外 |
| mime_type | TEXT NULL | MIME 类型 |
| size_bytes | INTEGER | 字节数 |
| sha256 | TEXT NULL | 完整性校验值 |
| created_at | TEXT | 创建时间 ISO |

## vehicles（车辆档案）
| 列 | 类型 | 说明 |
|---|---|---|
| id | TEXT PK (UUID) | |
| brand / model | TEXT | 品牌 / 车型，必填 |
| year | INTEGER NULL | 年款 1900–2100 |
| trim | TEXT NULL | 配置 |
| plate_no / vin | TEXT NULL | 车牌 / VIN |
| power_type | TEXT | gasoline/diesel/ev/phev/hybrid/other（存代码不存显示文字） |
| purchase_date | TEXT NULL | YYYY-MM-DD |
| purchase_odometer | INTEGER NULL | 购买时里程 |
| base_price_cents | INTEGER NULL | 裸车价（分）。NULL=未录入，0=确认为零 |
| purchase_tax_cents | INTEGER NULL | 购置税（分），迁移 002 追加 |
| registration_fee_cents | INTEGER NULL | 上牌费（分），迁移 002 追加 |
| first_year_insurance_cents | INTEGER NULL | 首年保险（分），迁移 002 追加 |
| options_accessories_cents | INTEGER NULL | 选装及配件（分），迁移 002 追加 |
| loan_interest_cents | INTEGER NULL | 贷款利息（分），迁移 002 追加 |
| photo_attachment_id | TEXT NULL FK→attachments | 车辆照片 |
| notes | TEXT NULL | |
| status | TEXT | active/sold/scrapped/removed（裁决 D） |
| disposed_at | TEXT NULL | 出售/报废时间 |
| created_at / updated_at | TEXT | |

索引：idx_vehicles_status、idx_attachments_category。

## 迁移历史
- V1：attachments / vehicles / app_settings（基础档案）
- V2：vehicles 追加 5 个购车成本字段（仅 ALTER，幂等）
- V3：vehicle_odometer_logs（里程，追加式，无修改/删除端点）

## vehicle_odometer_logs（里程记录，迁移 003）
| 列 | 类型 | 说明 |
|---|---|---|
| id | TEXT PK (UUID) | |
| vehicle_id | TEXT NOT NULL FK→vehicles | |
| record_date | TEXT NOT NULL | 记录日期，禁止未来日期 |
| odometer | INTEGER NOT NULL | 里程 km，>= 0 |
| source | TEXT | manual/dashboard_photo/app_screenshot/import（AI 来源值预留） |
| attachment_id | TEXT NULL FK→attachments | 原始附件 |
| is_confirmed | INTEGER | 当前显示值只取已确认记录 |
| notes | TEXT NULL | |
| created_at | TEXT | |

追加式：不提供修改/删除端点（405），更正靠补录新记录。

## app_settings（全局键值设置）
| 列 | 类型 | 说明 |
|---|---|---|
| key | TEXT PK | 如 language、maintenance_reminder_days（裁决 G 预留） |
| value | TEXT NULL | |
| updated_at | TEXT | |

## 口径约定（规格书 21 节）
1. NULL ≠ 0：所有可空金额/数值列不做默认值转换。
2. 迁移只增不改：结构升级追加新版本迁移脚本。
3. 里程表（vehicle_odometer_logs）等业务表在第二阶段按模块加入。
