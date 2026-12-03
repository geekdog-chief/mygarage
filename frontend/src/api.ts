// 统一 API 封装。错误协议：{ error: { code, fields? } }
export class ApiError extends Error {
  status: number
  code: string
  fields?: Record<string, string>
  constructor(status: number, code: string, fields?: Record<string, string>) {
    super(code)
    this.status = status
    this.code = code
    this.fields = fields
  }
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(path, {
      headers: { 'Content-Type': 'application/json' },
      ...init,
    })
  } catch {
    throw new ApiError(0, 'network')
  }
  const text = await res.text()
  let data: any = null
  try {
    data = text ? JSON.parse(text) : null
  } catch {
    // 非 JSON 错误页（如网关/服务内部错误）：统一收敛为项目错误协议
    throw new ApiError(res.status || 502, 'unknown')
  }
  if (!res.ok) {
    throw new ApiError(res.status, data?.error?.code ?? 'unknown', data?.error?.fields)
  }
  return data as T
}

export interface Vehicle {
  id: string
  brand: string
  model: string
  year: number | null
  trim: string | null
  plate_no: string | null
  vin: string | null
  power_type: string
  purchase_date: string | null
  purchase_odometer: number | null
  base_price_cents: number | null
  purchase_tax_cents: number | null
  registration_fee_cents: number | null
  first_year_insurance_cents: number | null
  options_accessories_cents: number | null
  loan_interest_cents: number | null
  photo_attachment_id: string | null
  notes: string | null
  status: string
  disposed_at: string | null
  created_at: string
  updated_at: string
}

export interface Attachment {
  id: string
  category: string
  original_name: string
  mime_type: string | null
  size_bytes: number
  sha256: string | null
  created_at: string
}

export interface SystemInfo {
  app: string
  version: string
  port: number
  data_dir: string
  db_file: string
  frontend: string
  attachment_categories: string[]
  power_types: string[]
  vehicle_statuses: string[]
}

export const vehicleApi = {
  list: (includeArchived = false) =>
    api<Vehicle[]>(`/api/vehicles?include_archived=${includeArchived}`),
  get: (id: string) => api<Vehicle>(`/api/vehicles/${id}`),
  create: (body: Record<string, unknown>) =>
    api<Vehicle>('/api/vehicles', { method: 'POST', body: JSON.stringify(body) }),
  update: (id: string, body: Record<string, unknown>) =>
    api<Vehicle>(`/api/vehicles/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  setStatus: (id: string, status: string) =>
    api<Vehicle>(`/api/vehicles/${id}/status`, { method: 'POST', body: JSON.stringify({ status }) }),
  remove: (id: string) =>
    api<void>(`/api/vehicles/${id}?confirm=true`, { method: 'DELETE' }),
}

export const attachmentApi = {
  list: () => api<Attachment[]>('/api/attachments'),
  upload: (filename: string, category: string, mimeType: string | null, contentBase64: string) =>
    api<Attachment>('/api/attachments', {
      method: 'POST',
      body: JSON.stringify({ filename, category, mime_type: mimeType, content_base64: contentBase64 }),
    }),
  remove: (id: string) => api<void>(`/api/attachments/${id}`, { method: 'DELETE' }),
  fileUrl: (id: string) => `/api/attachments/${id}/file`,
  previewUrl: (id: string) => `/api/attachments/${id}/file?inline=1`,
}

export const systemApi = {
  info: () => api<SystemInfo>('/api/system/info'),
  getSettings: () => api<Record<string, string>>('/api/settings'),
  putLanguage: (language: string) =>
    api<Record<string, string>>('/api/settings', { method: 'PUT', body: JSON.stringify({ language }) }),
}

export function readFileAsBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => {
      const url = reader.result as string
      resolve(url.slice(url.indexOf(',') + 1))
    }
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(file)
  })
}

export interface AuthStatus {
  password_set: boolean
  authenticated: boolean
}

export const authApi = {
  status: () => api<AuthStatus>('/api/auth/status'),
  setup: (password: string) =>
    api<{ ok: boolean }>('/api/auth/setup', { method: 'POST', body: JSON.stringify({ password }) }),
  login: (password: string) =>
    api<{ ok: boolean }>('/api/auth/login', { method: 'POST', body: JSON.stringify({ password }) }),
  logout: () => api<{ ok: boolean }>('/api/auth/logout', { method: 'POST' }),
}

/** 六个购车成本字段（分）。已知合计、未填数量、是否齐全。 */
export const COST_FIELDS = [
  'base_price_cents', 'purchase_tax_cents', 'registration_fee_cents',
  'first_year_insurance_cents', 'options_accessories_cents', 'loan_interest_cents',
] as const

export function purchaseCostSummary(v: Vehicle) {
  const known = COST_FIELDS.filter((f) => v[f] !== null)
  const knownSum = known.reduce((s, f) => s + (v[f] ?? 0), 0)
  return {
    knownSum,
    knownCount: known.length,
    unknownCount: COST_FIELDS.length - known.length,
    complete: known.length === COST_FIELDS.length,
  }
}

export interface OdometerLog {
  id: string
  vehicle_id: string
  record_date: string
  odometer: number
  source: string
  attachment_id: string | null
  is_confirmed: number
  notes: string | null
  created_at: string
}

export const odometerApi = {
  list: (vehicleId: string) => api<OdometerLog[]>(`/api/vehicles/${vehicleId}/odometer`),
  current: (vehicleId: string) =>
    api<{ current: OdometerLog | null; stale_days: number | null }>(
      `/api/vehicles/${vehicleId}/odometer/current`),
  create: (vehicleId: string, body: Record<string, unknown>) =>
    api<OdometerLog>(`/api/vehicles/${vehicleId}/odometer`,
      { method: 'POST', body: JSON.stringify(body) }),
}

export interface MaintenanceRecord {
  id: string
  vehicle_id: string
  record_date: string
  odometer: number | null
  item: string
  amount_cents: number | null
  component_id: string | null
  transaction_id: string | null
  attachment_id: string | null
  notes: string | null
  created_at: string
  edited_at: string | null
}

export const maintenanceApi = {
  list: (vehicleId: string) =>
    api<MaintenanceRecord[]>(`/api/vehicles/${vehicleId}/maintenance`),
  create: (vehicleId: string, body: Record<string, unknown>) =>
    api<MaintenanceRecord>(`/api/vehicles/${vehicleId}/maintenance`,
      { method: 'POST', body: JSON.stringify(body) }),
  update: (vehicleId: string, recordId: string,
           body: Record<string, unknown>) =>
    api<MaintenanceRecord>(`/api/vehicles/${vehicleId}/maintenance/${recordId}`,
      { method: 'PATCH', body: JSON.stringify(body) }),
}

export type FaultSeverity = 'low' | 'medium' | 'high' | 'critical'
export type FaultStatus = 'pending' | 'suspended' | 'scheduled' | 'repairing' | 'resolved' | 'wontfix'

export interface FaultRecord {
  id: string
  vehicle_id: string
  found_date: string
  odometer: number | null
  symptom: string
  initial_diagnosis: string | null
  severity: FaultSeverity
  affects_driving: 0 | 1
  status: FaultStatus
  expected_date: string | null
  attachment_id: string | null
  notes: string | null
  created_at: string
}

export const faultsApi = {
  list: (vehicleId: string) =>
    api<FaultRecord[]>(`/api/vehicles/${vehicleId}/faults`),
  create: (vehicleId: string, body: Record<string, unknown>) =>
    api<FaultRecord>(`/api/vehicles/${vehicleId}/faults`,
      { method: 'POST', body: JSON.stringify(body) }),
  setStatus: (vehicleId: string, faultId: string, status: string) =>
    api<FaultRecord>(`/api/vehicles/${vehicleId}/faults/${faultId}`,
      { method: 'PATCH', body: JSON.stringify({ status }) }),
  setExpected: (vehicleId: string, faultId: string, status: string,
                expectedDate: string | null) =>
    api<FaultRecord>(`/api/vehicles/${vehicleId}/faults/${faultId}`,
      { method: 'PATCH', body: JSON.stringify({ status, expected_date: expectedDate }) }),
}

export interface RepairRecord {
  id: string
  vehicle_id: string
  repair_date: string
  odometer: number | null
  item: string
  amount_cents: number | null
  result: string | null
  resolved: 0 | 1
  recurred: 0 | 1
  component_id: string | null
  transaction_id: string | null
  attachment_id: string | null
  notes: string | null
  created_at: string
  fault_ids: string[]
}

export const repairsApi = {
  list: (vehicleId: string) =>
    api<RepairRecord[]>(`/api/vehicles/${vehicleId}/repairs`),
  create: (vehicleId: string, body: Record<string, unknown>) =>
    api<RepairRecord>(`/api/vehicles/${vehicleId}/repairs`,
      { method: 'POST', body: JSON.stringify(body) }),
}

export interface ComponentSource {
  kind: 'repair' | 'maintenance'
  date: string
  item: string
  odometer: number | null
}

export interface ComponentRecord {
  id: string
  vehicle_id: string
  name: string
  brand: string | null
  model: string | null
  part_position: string | null
  unit_price_cents: number | null
  purchase_channel: string | null
  warranty: string | null
  notes: string | null
  repair_id: string | null
  maintenance_id: string | null
  created_at: string
  sources: ComponentSource[]
}

export const componentsApi = {
  list: (vehicleId: string) =>
    api<ComponentRecord[]>(`/api/vehicles/${vehicleId}/components`),
  create: (vehicleId: string, body: Record<string, unknown>) =>
    api<ComponentRecord>(`/api/vehicles/${vehicleId}/components`,
      { method: 'POST', body: JSON.stringify(body) }),
}

export type EnergyType = 'fuel' | 'charging' | 'other'

export interface EnergyRecord {
  id: string
  vehicle_id: string
  energy_time: string
  energy_type: EnergyType
  amount_cents: number | null
  quantity: number | null
  unit: string | null
  unit_price: number | null
  is_full: 0 | 1
  transaction_id: string | null
  notes: string | null
  created_at: string
}

export const energyApi = {
  list: (vehicleId: string) =>
    api<EnergyRecord[]>(`/api/vehicles/${vehicleId}/energy`),
  create: (vehicleId: string, body: Record<string, unknown>) =>
    api<EnergyRecord>(`/api/vehicles/${vehicleId}/energy`,
      { method: 'POST', body: JSON.stringify(body) }),
}

export interface InsuranceRecord {
  id: string
  vehicle_id: string
  company: string
  coverage: string
  policy_no: string | null
  start_date: string
  end_date: string
  premium_cents: number | null
  attachment_id: string | null
  notes: string | null
  created_at: string
}

export const insuranceApi = {
  list: (vehicleId: string) =>
    api<InsuranceRecord[]>(`/api/vehicles/${vehicleId}/insurance`),
  create: (vehicleId: string, body: Record<string, unknown>) =>
    api<InsuranceRecord>(`/api/vehicles/${vehicleId}/insurance`,
      { method: 'POST', body: JSON.stringify(body) }),
}

export interface InspectionRecord {
  id: string
  vehicle_id: string
  inspect_date: string
  result: 'pass' | 'fail'
  next_date: string | null
  attachment_id: string | null
  notes: string | null
  created_at: string
}

export const inspectionApi = {
  list: (vehicleId: string) =>
    api<InspectionRecord[]>(`/api/vehicles/${vehicleId}/inspections`),
  create: (vehicleId: string, body: Record<string, unknown>) =>
    api<InspectionRecord>(`/api/vehicles/${vehicleId}/inspections`,
      { method: 'POST', body: JSON.stringify(body) }),
}

export interface AccidentRecord {
  id: string
  vehicle_id: string
  accident_date: string
  location: string | null
  description: string
  liability: string | null
  loss_cents: number | null
  counterparty: string | null
  progress: string | null
  attachment_id: string | null
  notes: string | null
  created_at: string
}

export const accidentsApi = {
  list: (vehicleId: string) =>
    api<AccidentRecord[]>(`/api/vehicles/${vehicleId}/accidents`),
  create: (vehicleId: string, body: Record<string, unknown>) =>
    api<AccidentRecord>(`/api/vehicles/${vehicleId}/accidents`,
      { method: 'POST', body: JSON.stringify(body) }),
}

export interface DisposalRecord {
  id: string
  vehicle_id: string
  disposal_date: string
  method: 'sold' | 'scrapped'
  price_cents: number | null
  party: string | null
  notes: string | null
  created_at: string
}

export const disposalApi = {
  get: (vehicleId: string) =>
    api<DisposalRecord | null>(`/api/vehicles/${vehicleId}/disposal`),
  create: (vehicleId: string, body: Record<string, unknown>) =>
    api<DisposalRecord>(`/api/vehicles/${vehicleId}/disposal`,
      { method: 'POST', body: JSON.stringify(body) }),
}

export type TxnDirection = 'expense' | 'income'

export interface Transaction {
  id: string
  vehicle_id: string
  txn_date: string
  direction: TxnDirection
  category: string
  amount_cents: number
  ref_table: string | null
  ref_id: string | null
  notes: string | null
  created_at: string
}

export const transactionApi = {
  list: (vehicleId?: string) =>
    api<Transaction[]>(`/api/transactions${vehicleId ? `?vehicle_id=${vehicleId}` : ''}`),
  create: (body: Record<string, unknown>) =>
    api<Transaction>('/api/transactions',
      { method: 'POST', body: JSON.stringify(body) }),
  summary: () =>
    api<{
      by_year: { year: string; expense_cents: number; income_cents: number }[]
      by_category: { category: string; expense_cents: number; income_cents: number }[]
      by_vehicle: { vehicle_id: string; expense_cents: number; income_cents: number }[]
      lifecycle: { expense_cents: number; income_cents: number; net_cents: number }
      coverage: { txn_count: number; first_date: string | null; last_date: string | null; incomplete: boolean; missing_purchase_vehicle_ids: string[]; vehicles_with_unknown_cost_fields: number }
    }>('/api/transactions/summary'),
}

// ---- Phase 4 提醒 ----
export type ReminderSource = 'maintenance' | 'fault' | 'insurance' | 'inspection'
export type ReminderStatus = 'unread' | 'read' | 'snoozed' | 'done'

export interface Reminder {
  id: string
  source_type: ReminderSource
  source_id: string
  vehicle_id: string
  item_label: string
  due_date: string | null
  due_odometer: number | null
  status: ReminderStatus
  snooze_until: string | null
  fired_at: string
  created_at: string
  overdue: boolean
}

export const remindersApi = {
  list: () => api<Reminder[]>('/api/reminders'),
  update: (id: string, body: { status: string; snooze_until?: string }) =>
    api<Reminder>(`/api/reminders/${id}`,
      { method: 'PATCH', body: JSON.stringify(body) }),
}

export type RuleSource = 'custom' | 'reference'

export interface MaintenanceRule {
  id: string
  vehicle_id: string
  item: string
  interval_days: number | null
  interval_km: number | null
  lead_days: number | null
  source: RuleSource
  notes: string | null
  created_at: string
}

export const rulesApi = {
  list: (vehicleId: string) =>
    api<MaintenanceRule[]>(`/api/vehicles/${vehicleId}/rules`),
  create: (vehicleId: string, body: Record<string, unknown>) =>
    api<MaintenanceRule>(`/api/vehicles/${vehicleId}/rules`,
      { method: 'POST', body: JSON.stringify(body) }),
  update: (vehicleId: string, ruleId: string,
           body: Record<string, unknown>) =>
    api<MaintenanceRule>(`/api/vehicles/${vehicleId}/rules/${ruleId}`,
      { method: 'PATCH', body: JSON.stringify(body) }),
  remove: (vehicleId: string, ruleId: string) =>
    api<void>(`/api/vehicles/${vehicleId}/rules/${ruleId}`,
      { method: 'DELETE' }),
}

// ---- 折旧估算（spec 二十章） ----
export interface Depreciation {
  vehicle_id: string
  purchase_cost_cents: number
  known_fields: number
  unknown_fields: number
  held_months: number
  useful_months: number
  depreciated_cents: number
  estimated_value_cents: number
  monthly_depreciation_cents: number
  method: string
}

// ---- 车辆状态总览（spec 车辆状态总览 V1.0，只读汇总层） ----
export type TierState = 'none' | 'unknown' | 'not_set' | 'no_anchor'
  | 'no_data' | 'ok' | 'due_90' | 'due_30' | 'overdue'

export interface OverviewOdometer { value: number; updated_at: string }

export interface OverviewMaintenanceNext {
  rule_id: string
  item: string
  due_date: string | null
  due_odometer: number | null
  remaining_days: number | null
  remaining_km: number | null
}

export interface OverviewMaintenanceState {
  state: TierState
  rule_count: number
  next?: OverviewMaintenanceNext
}

export interface OverviewInsuranceUpcoming {
  coverage: string
  group: InsuranceGroup
  end_date: string
  days: number
}

export interface OverviewInsuranceSummary {
  state: TierState
  counts: Record<InsuranceGroup, number>
  nearest: (OverviewPolicy & { days: number }) | null
  upcoming: OverviewInsuranceUpcoming[]
  earliest: Record<InsuranceGroup, (OverviewPolicy & { days: number }) | null>
}

export type InsuranceGroup = 'compulsory' | 'commercial' | 'unknown'

export interface OverviewInspectionState {
  state: TierState
  latest: {
    id: string
    inspect_date: string
    result: string | null
    next_date: string | null
  } | null
  remaining_days: number | null
}

export type OverallState = 'ok' | 'attention' | 'due_soon' | 'due_later' | 'incomplete'

export interface OverviewVehicleCard {
  id: string
  display_name: string
  brand: string
  model: string
  plate_no: string | null
  status: string
  odometer: OverviewOdometer | null
  open_fault_count: number
  last_maintenance: {
    record_date: string
    odometer: number | null
    item: string
    amount_cents: number | null
  } | null
  maintenance: OverviewMaintenanceState
  insurance: OverviewInsuranceSummary
  inspection: OverviewInspectionState
  overall: OverallState
}

export interface OverviewAlert {
  vehicle_id: string
  vehicle_name: string
  kind: string
  priority: number
  label: string
  due_date: string | null
  days: number | null
  route: string
  count?: number
}

export interface OverviewResponse {
  vehicles: OverviewVehicleCard[]
  alerts: OverviewAlert[]
  today: string
}

export interface OverviewPolicy {
  id: string
  coverage: string
  company: string | null
  start_date: string
  end_date: string
  premium_cents: number | null
  days: number
  group: InsuranceGroup
  basis: 'text' | 'price' | null
}

export interface OverviewRuleDetail {
  rule_id: string
  item: string
  interval_days: number | null
  interval_km: number | null
  anchor_date: string | null
  anchor_odometer: number | null
  due_date: string | null
  due_odometer: number | null
  remaining_days: number | null
  remaining_km: number | null
  state: TierState
}

export interface OverviewFault {
  id: string
  symptom: string
  found_date: string
  severity: string | null
  status: string
  notes: string | null
}

export interface OverviewActivity {
  date: string
  type: string
  title: string
  route: string
}

export interface VehicleOverviewResponse {
  card: OverviewVehicleCard
  basic: {
    plate_no: string | null
    status: string
    odometer: OverviewOdometer | null
  }
  insurance_groups: Record<InsuranceGroup, {
    state: TierState
    policies: OverviewPolicy[]
  }>
  maintenance_rules: OverviewRuleDetail[]
  open_faults: OverviewFault[]
  inspection: OverviewInspectionState
  activity: OverviewActivity[]
  today: string
}

export const overviewApi = {
  list: () => api<OverviewResponse>('/api/overview'),
  detail: (vehicleId: string) =>
    api<VehicleOverviewResponse>(`/api/overview/${vehicleId}`),
}
