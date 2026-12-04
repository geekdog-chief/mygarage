"""数据库迁移。迁移脚本内嵌为 Python 字符串，避免打包时的数据文件路径问题。

规则（规格书 19 节）：
- 每个迁移一个版本号，已应用的迁移记录在 schema_migrations。
- 升级只追加新迁移，禁止修改历史迁移内容。
"""
from __future__ import annotations

MIGRATIONS: list[tuple[int, str]] = [
    (1, """
CREATE TABLE IF NOT EXISTS attachments (
  id TEXT PRIMARY KEY,
  category TEXT NOT NULL,
  original_name TEXT NOT NULL,
  stored_name TEXT NOT NULL,
  mime_type TEXT,
  size_bytes INTEGER NOT NULL,
  sha256 TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attachments_category ON attachments(category);

CREATE TABLE IF NOT EXISTS vehicles (
  id TEXT PRIMARY KEY,
  brand TEXT NOT NULL,
  model TEXT NOT NULL,
  year INTEGER CHECK (year IS NULL OR (year >= 1900 AND year <= 2100)),
  trim TEXT,
  plate_no TEXT,
  vin TEXT,
  power_type TEXT NOT NULL CHECK (power_type IN ('gasoline','diesel','ev','phev','hybrid','other')),
  purchase_date TEXT,
  purchase_odometer INTEGER CHECK (purchase_odometer IS NULL OR purchase_odometer >= 0),
  base_price_cents INTEGER CHECK (base_price_cents IS NULL OR base_price_cents >= 0),
  photo_attachment_id TEXT REFERENCES attachments(id),
  notes TEXT,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','sold','scrapped','removed')),
  disposed_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_vehicles_status ON vehicles(status);

CREATE TABLE IF NOT EXISTS app_settings (
  key TEXT PRIMARY KEY,
  value TEXT,
  updated_at TEXT NOT NULL
);
"""),
]


def run(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations "
        "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    applied = {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}
    for version, sql in MIGRATIONS:
        if version in applied:
            continue
        conn.executescript(sql)
        conn.execute(
            "INSERT INTO schema_migrations (version, applied_at) "
            "VALUES (?, datetime('now','localtime'))",
            (version,),
        )
    conn.commit()


MIGRATIONS.append((2, """
ALTER TABLE vehicles ADD COLUMN purchase_tax_cents INTEGER
  CHECK (purchase_tax_cents IS NULL OR purchase_tax_cents >= 0);
ALTER TABLE vehicles ADD COLUMN registration_fee_cents INTEGER
  CHECK (registration_fee_cents IS NULL OR registration_fee_cents >= 0);
ALTER TABLE vehicles ADD COLUMN first_year_insurance_cents INTEGER
  CHECK (first_year_insurance_cents IS NULL OR first_year_insurance_cents >= 0);
ALTER TABLE vehicles ADD COLUMN options_accessories_cents INTEGER
  CHECK (options_accessories_cents IS NULL OR options_accessories_cents >= 0);
ALTER TABLE vehicles ADD COLUMN loan_interest_cents INTEGER
  CHECK (loan_interest_cents IS NULL OR loan_interest_cents >= 0);
"""))


MIGRATIONS.append((3, """
CREATE TABLE IF NOT EXISTS vehicle_odometer_logs (
  id TEXT PRIMARY KEY,
  vehicle_id TEXT NOT NULL REFERENCES vehicles(id),
  record_date TEXT NOT NULL,
  odometer INTEGER NOT NULL CHECK (odometer >= 0),
  source TEXT NOT NULL DEFAULT 'manual'
    CHECK (source IN ('manual','dashboard_photo','app_screenshot','import')),
  attachment_id TEXT REFERENCES attachments(id),
  is_confirmed INTEGER NOT NULL DEFAULT 1,
  notes TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_odometer_vehicle_date
  ON vehicle_odometer_logs(vehicle_id, record_date);
"""))


MIGRATIONS.append((4, """
CREATE TABLE IF NOT EXISTS maintenance_records (
  id TEXT PRIMARY KEY,
  vehicle_id TEXT NOT NULL REFERENCES vehicles(id),
  record_date TEXT NOT NULL,
  odometer INTEGER CHECK (odometer IS NULL OR odometer >= 0),
  item TEXT NOT NULL,
  amount_cents INTEGER CHECK (amount_cents IS NULL OR amount_cents >= 0),
  component_id TEXT,
  transaction_id TEXT,
  attachment_id TEXT REFERENCES attachments(id),
  notes TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_maintenance_vehicle_date
  ON maintenance_records(vehicle_id, record_date);
"""))


MIGRATIONS.append((5, """
CREATE TABLE IF NOT EXISTS fault_records (
  id TEXT PRIMARY KEY,
  vehicle_id TEXT NOT NULL REFERENCES vehicles(id),
  found_date TEXT NOT NULL,
  odometer INTEGER CHECK (odometer IS NULL OR odometer >= 0),
  symptom TEXT NOT NULL,
  initial_diagnosis TEXT,
  severity TEXT NOT NULL DEFAULT 'medium'
    CHECK (severity IN ('low','medium','high','critical')),
  affects_driving INTEGER NOT NULL DEFAULT 0 CHECK (affects_driving IN (0,1)),
  status TEXT NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending','suspended','scheduled','repairing','resolved','wontfix')),
  expected_date TEXT,
  attachment_id TEXT REFERENCES attachments(id),
  notes TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_faults_vehicle_date
  ON fault_records(vehicle_id, found_date);
"""))


MIGRATIONS.append((6, """
CREATE TABLE IF NOT EXISTS repair_records (
  id TEXT PRIMARY KEY,
  vehicle_id TEXT NOT NULL REFERENCES vehicles(id),
  repair_date TEXT NOT NULL,
  odometer INTEGER CHECK (odometer IS NULL OR odometer >= 0),
  item TEXT NOT NULL,
  amount_cents INTEGER CHECK (amount_cents IS NULL OR amount_cents >= 0),
  result TEXT,
  resolved INTEGER NOT NULL DEFAULT 1 CHECK (resolved IN (0,1)),
  recurred INTEGER NOT NULL DEFAULT 0 CHECK (recurred IN (0,1)),
  component_id TEXT,
  transaction_id TEXT,
  attachment_id TEXT REFERENCES attachments(id),
  notes TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_repairs_vehicle_date
  ON repair_records(vehicle_id, repair_date);

CREATE TABLE IF NOT EXISTS repair_fault_links (
  repair_id TEXT NOT NULL REFERENCES repair_records(id),
  fault_id TEXT NOT NULL REFERENCES fault_records(id),
  PRIMARY KEY (repair_id, fault_id)
);
CREATE INDEX IF NOT EXISTS idx_repair_fault_links_fault
  ON repair_fault_links(fault_id);
"""))


MIGRATIONS.append((7, """
CREATE TABLE IF NOT EXISTS component_records (
  id TEXT PRIMARY KEY,
  vehicle_id TEXT NOT NULL REFERENCES vehicles(id),
  name TEXT NOT NULL,
  brand TEXT,
  model TEXT,
  part_position TEXT,
  unit_price_cents INTEGER CHECK (unit_price_cents IS NULL OR unit_price_cents >= 0),
  purchase_channel TEXT,
  warranty TEXT,
  notes TEXT,
  repair_id TEXT REFERENCES repair_records(id),
  maintenance_id TEXT REFERENCES maintenance_records(id),
  created_at TEXT NOT NULL,
  CHECK (repair_id IS NOT NULL OR maintenance_id IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS idx_components_vehicle
  ON component_records(vehicle_id, created_at);
"""))


MIGRATIONS.append((8, """
CREATE TABLE IF NOT EXISTS energy_records (
  id TEXT PRIMARY KEY,
  vehicle_id TEXT NOT NULL REFERENCES vehicles(id),
  energy_time TEXT NOT NULL,
  energy_type TEXT NOT NULL CHECK (energy_type IN ('fuel','charging','other')),
  amount_cents INTEGER CHECK (amount_cents IS NULL OR amount_cents >= 0),
  quantity REAL CHECK (quantity IS NULL OR quantity >= 0),
  unit TEXT,
  unit_price REAL,
  is_full INTEGER NOT NULL DEFAULT 0 CHECK (is_full IN (0,1)),
  transaction_id TEXT,
  notes TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_energy_vehicle_time
  ON energy_records(vehicle_id, energy_time);
"""))


MIGRATIONS.append((9, """
CREATE TABLE IF NOT EXISTS insurance_records (
  id TEXT PRIMARY KEY,
  vehicle_id TEXT NOT NULL REFERENCES vehicles(id),
  company TEXT NOT NULL,
  coverage TEXT NOT NULL,
  policy_no TEXT,
  start_date TEXT NOT NULL,
  end_date TEXT NOT NULL,
  premium_cents INTEGER CHECK (premium_cents IS NULL OR premium_cents >= 0),
  attachment_id TEXT REFERENCES attachments(id),
  notes TEXT,
  created_at TEXT NOT NULL,
  CHECK (end_date >= start_date)
);
CREATE INDEX IF NOT EXISTS idx_insurance_vehicle_end
  ON insurance_records(vehicle_id, end_date);
"""))


MIGRATIONS.append((10, """
CREATE TABLE IF NOT EXISTS inspection_records (
  id TEXT PRIMARY KEY,
  vehicle_id TEXT NOT NULL REFERENCES vehicles(id),
  inspect_date TEXT NOT NULL,
  result TEXT NOT NULL CHECK (result IN ('pass','fail')),
  next_date TEXT,
  attachment_id TEXT REFERENCES attachments(id),
  notes TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_inspection_vehicle_date
  ON inspection_records(vehicle_id, inspect_date);
"""))


MIGRATIONS.append((11, """
CREATE TABLE IF NOT EXISTS accident_records (
  id TEXT PRIMARY KEY,
  vehicle_id TEXT NOT NULL REFERENCES vehicles(id),
  accident_date TEXT NOT NULL,
  location TEXT,
  description TEXT NOT NULL,
  liability TEXT,
  loss_cents INTEGER CHECK (loss_cents IS NULL OR loss_cents >= 0),
  counterparty TEXT,
  progress TEXT,
  attachment_id TEXT REFERENCES attachments(id),
  notes TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_accidents_vehicle_date
  ON accident_records(vehicle_id, accident_date);
"""))


MIGRATIONS.append((12, """
CREATE TABLE IF NOT EXISTS disposal_records (
  id TEXT PRIMARY KEY,
  vehicle_id TEXT NOT NULL REFERENCES vehicles(id),
  disposal_date TEXT NOT NULL,
  method TEXT NOT NULL CHECK (method IN ('sold','scrapped')),
  price_cents INTEGER CHECK (price_cents IS NULL OR price_cents >= 0),
  party TEXT,
  notes TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_disposal_vehicle
  ON disposal_records(vehicle_id);
"""))


MIGRATIONS.append((13, """
CREATE TABLE IF NOT EXISTS transactions (
  id TEXT PRIMARY KEY,
  vehicle_id TEXT NOT NULL REFERENCES vehicles(id),
  txn_date TEXT NOT NULL,
  direction TEXT NOT NULL CHECK (direction IN ('expense','income')),
  category TEXT NOT NULL CHECK (category IN (
    'purchase','energy','maintenance','repair','insurance','inspection',
    'misc','other',
    'sale','scrap','other_income'
  )),
  amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
  ref_table TEXT,
  ref_id TEXT,
  notes TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_txn_vehicle_date
  ON transactions(vehicle_id, txn_date);
CREATE UNIQUE INDEX IF NOT EXISTS idx_txn_ref
  ON transactions(ref_table, ref_id) WHERE ref_id IS NOT NULL;
"""))

MIGRATIONS.append((14, """
ALTER TABLE insurance_records ADD COLUMN transaction_id TEXT;
ALTER TABLE inspection_records ADD COLUMN transaction_id TEXT;
ALTER TABLE accident_records ADD COLUMN transaction_id TEXT;
ALTER TABLE component_records ADD COLUMN transaction_id TEXT;
"""))

MIGRATIONS.append((15, """
CREATE TABLE IF NOT EXISTS maintenance_rules (
  id TEXT PRIMARY KEY,
  vehicle_id TEXT NOT NULL REFERENCES vehicles(id),
  item TEXT NOT NULL,
  interval_days INTEGER CHECK (interval_days IS NULL OR interval_days > 0),
  interval_km INTEGER CHECK (interval_km IS NULL OR interval_km > 0),
  lead_days INTEGER CHECK (lead_days IS NULL OR lead_days >= 0),
  source TEXT NOT NULL DEFAULT 'custom' CHECK (source IN ('custom','reference')),
  notes TEXT,
  created_at TEXT NOT NULL,
  CHECK (interval_days IS NOT NULL OR interval_km IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS idx_rules_vehicle ON maintenance_rules(vehicle_id);

CREATE TABLE IF NOT EXISTS reminders (
  id TEXT PRIMARY KEY,
  source_type TEXT NOT NULL CHECK (source_type IN ('maintenance','fault','insurance','inspection')),
  source_id TEXT NOT NULL,
  vehicle_id TEXT NOT NULL REFERENCES vehicles(id),
  item_label TEXT NOT NULL,
  due_date TEXT,
  due_odometer INTEGER,
  status TEXT NOT NULL DEFAULT 'unread' CHECK (status IN ('unread','read','snoozed','done')),
  snooze_until TEXT,
  fired_at TEXT,
  created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_reminders_open
  ON reminders(source_type, source_id) WHERE status != 'done';
"""))

MIGRATIONS.append((16, """
CREATE TABLE IF NOT EXISTS ai_imports (
  id TEXT PRIMARY KEY,
  doc_type TEXT NOT NULL,
  attachment_id TEXT NOT NULL REFERENCES attachments(id),
  status TEXT NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending','confirmed','cancelled','failed')),
  raw_json TEXT,
  candidates_json TEXT,
  error TEXT,
  created_at TEXT NOT NULL,
  resolved_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_ai_imports_attachment ON ai_imports(attachment_id);
"""))

MIGRATIONS.append((17, """
ALTER TABLE ai_imports ADD COLUMN business_table TEXT;
ALTER TABLE ai_imports ADD COLUMN business_id TEXT;
"""))

MIGRATIONS.append((18, """
CREATE TABLE IF NOT EXISTS backup_events (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('manual','auto','protective','restore')),
  filename TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'ok',
  note TEXT,
  created_at TEXT NOT NULL
);
"""))

MIGRATIONS.append((19, """
CREATE TABLE IF NOT EXISTS edit_audits (
  id TEXT PRIMARY KEY,
  table_name TEXT NOT NULL,
  record_id TEXT NOT NULL,
  field_name TEXT NOT NULL,
  old_value TEXT,
  new_value TEXT,
  edited_at TEXT NOT NULL
);
"""))

MIGRATIONS.append((20, """
ALTER TABLE maintenance_records ADD COLUMN edited_at TEXT
"""))
MIGRATIONS.append((21, """
ALTER TABLE attachments ADD COLUMN orphaned INTEGER NOT NULL DEFAULT 0
"""))
