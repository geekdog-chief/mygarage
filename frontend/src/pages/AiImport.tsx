import { useEffect, useRef, useState } from 'react'
import { attachmentApi, vehicleApi, type Vehicle } from '../api'
import { useI18n } from '../i18n'
import { useAuth } from '../Layout'
import { notify } from '../notify'

// ---- 字段编辑器配置（与后端 ai.DOC_TYPES / ai_write 对齐）----
type FieldKind = 'date' | 'datetime' | 'text' | 'number' | 'amount' | 'select' | 'info'
interface FieldDef { key: string; kind: FieldKind; required?: boolean }

const FIELDS: Record<string, FieldDef[]> = {
  fuel_receipt: [
    { key: 'record_date', kind: 'date' }, { key: 'energy_time', kind: 'datetime' },
    { key: 'quantity', kind: 'number' }, { key: 'unit', kind: 'text' },
    { key: 'amount', kind: 'amount' }, { key: 'station', kind: 'text' },
  ],
  charging_order: [
    { key: 'energy_time', kind: 'datetime' }, { key: 'quantity', kind: 'number' },
    { key: 'unit', kind: 'text' }, { key: 'amount', kind: 'amount' },
    { key: 'station', kind: 'text' },
  ],
  maintenance_order: [
    { key: 'record_date', kind: 'date' }, { key: 'item', kind: 'text', required: true },
    { key: 'odometer', kind: 'number' }, { key: 'amount', kind: 'amount' },
    { key: 'shop', kind: 'text' },
  ],
  odometer_photo: [
    { key: 'record_date', kind: 'date', required: true },
    { key: 'odometer', kind: 'number', required: true },
  ],
  insurance_policy: [
    { key: 'company', kind: 'text', required: true },
    { key: 'coverage', kind: 'text', required: true },
    { key: 'policy_no', kind: 'text' },
    { key: 'start_date', kind: 'date', required: true },
    { key: 'end_date', kind: 'date', required: true },
    { key: 'amount', kind: 'amount' },
  ],
  inspection_cert: [
    { key: 'inspect_date', kind: 'date', required: true },
    { key: 'result', kind: 'select', required: true },
    { key: 'next_date', kind: 'date' },
  ],
  repair_order: [
    { key: 'repair_date', kind: 'date', required: true },
    { key: 'item', kind: 'text', required: true },
    { key: 'odometer', kind: 'number' },
    { key: 'amount', kind: 'amount' }, { key: 'shop', kind: 'text' },
  ],
  purchase_invoice: [
    { key: 'purchase_date', kind: 'date' },
    { key: 'amount', kind: 'amount' },
    // 品牌/车型/VIN 仅供核对参考，不写入（购车成本只填日期与裸车价）
    { key: 'brand', kind: 'info' }, { key: 'model', kind: 'info' },
    { key: 'vin', kind: 'info' },
  ],
  component_package: [
    { key: 'name', kind: 'text', required: true },
    { key: 'brand', kind: 'text' }, { key: 'model', kind: 'text' },
    { key: 'amount', kind: 'amount' },
  ],
  maintenance_manual: [
    { key: 'item', kind: 'text', required: true },
    { key: 'interval_days', kind: 'number' },
    { key: 'interval_km', kind: 'number' },
  ],
}

const FILLABLE = new Set(Object.keys(FIELDS))

interface SourceRec { id: string; kind: 'maintenance' | 'repair'; label: string }

interface Job {
  key: string
  filename: string
  attachmentId: string | null
  importId: string | null
  status: 'uploading' | 'recognizing' | 'pending' | 'failed' | 'confirmed' | 'cancelled'
  docType: string
  edits: Record<string, string>
  sourceKey: string
  allowForce: boolean
  error: string | null
  duplicate: boolean
}

const numOrNull = (s: string): number | null => {
  const t = s.trim()
  if (!t) return null
  const n = Number(t)
  return Number.isFinite(n) ? n : null
}

/** 金额：界面按元显示与编辑，提交时唯一一次换算为整数分（后端只收分） */
const yuanToCents = (s: string): number | null => {
  const n = numOrNull(s)
  return n == null ? null : Math.round(n * 100)
}
const centsToYuan = (cents: unknown): string => {
  if (cents == null || cents === '') return ''
  const n = Number(cents)
  return Number.isFinite(n) ? String(n / 100) : ''
}

/** AI 录入页（spec 十六章 + 审计整改）：
 * 批量上传→独立识别→候选编辑（P2-3）→后端单事务 commit（P1-2 幂等）→业务表。 */
export default function AiImport() {
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const [docType, setDocType] = useState<string>('fuel_receipt')
  const [vehicles, setVehicles] = useState<Vehicle[]>([])
  const [vehicleId, setVehicleId] = useState('')
  const [jobs, setJobs] = useState<Job[]>([])
  const [busy, setBusy] = useState(false)
  const [sources, setSources] = useState<SourceRec[]>([])
  const fileRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    vehicleApi.list().then((vs) => {
      setVehicles(vs)
      if (vs.length > 0) setVehicleId(vs[0].id)
    }).catch(() => {})
  }, [])

  // 零部件来源记录选择器数据（维修/保养列表）
  useEffect(() => {
    if (!vehicleId) { setSources([]); return }
    Promise.all([
      fetch(`/api/vehicles/${vehicleId}/maintenance`).then((r) => r.json()).catch(() => []),
      fetch(`/api/vehicles/${vehicleId}/repairs`).then((r) => r.json()).catch(() => []),
    ]).then(([ms, rs]) => {
      setSources([
        ...ms.map((m: any) => ({
          id: m.id, kind: 'maintenance' as const,
          label: `${t('ai.srcMaintenance')} · ${m.record_date} · ${m.item}`,
        })),
        ...rs.map((r: any) => ({
          id: r.id, kind: 'repair' as const,
          label: `${t('ai.srcRepair')} · ${r.repair_date} · ${r.item}`,
        })),
      ])
    })
  }, [vehicleId, t])

  const patch = (key: string, p: Partial<Job>) =>
    setJobs((js) => js.map((j) => (j.key === key ? { ...j, ...p } : j)))

  const editField = (key: string, field: string, value: string) =>
    setJobs((js) => js.map((j) => (j.key === key
      ? { ...j, edits: { ...j.edits, [field]: value } } : j)))

  const uploadAndRecognize = async (file: File) => {
    const key = `${Date.now()}-${file.name}-${Math.random()}`
    const dt = docType
    setJobs((js) => [...js, {
      key, filename: file.name, attachmentId: null, importId: null,
      status: 'uploading', docType: dt, edits: {}, sourceKey: '',
      allowForce: false, error: null, duplicate: false,
    }])
    try {
      const b64 = await new Promise<string>((resolve, reject) => {
        const r = new FileReader()
        r.onload = () => resolve(String(r.result).split(',')[1])
        r.onerror = reject
        r.readAsDataURL(file)
      })
      const att = await attachmentApi.upload(
        file.name, 'invoices', file.type || null, b64)
      patch(key, { attachmentId: att.id, status: 'recognizing' })
      const res = await fetch('/api/ai/recognize', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ attachment_id: att.id, doc_type: dt }),
      })
      const body = await res.json()
      if (!res.ok) throw new Error(body?.error?.code ?? 'unknown')
      const candidates = body.candidates ?? {}
      const edits: Record<string, string> = {}
      for (const f of FIELDS[dt] ?? []) {
        const v = candidates[f.key]
        edits[f.key] = f.kind === 'amount' ? centsToYuan(v)
          : v == null ? '' : String(v)
      }
      patch(key, {
        importId: body.import_id, status: body.status,
        edits, error: body.error ?? null, duplicate: !!body.duplicate,
      })
    } catch (e: any) {
      patch(key, { status: 'failed', error: e?.message ?? 'network' })
    }
  }

  const onPick = async (files: FileList | null) => {
    if (!files || files.length === 0) return
    setBusy(true)
    for (const f of Array.from(files)) await uploadAndRecognize(f)  // 逐张独立
    setBusy(false)
    if (fileRef.current) fileRef.current.value = ''
  }

  const buildFields = (j: Job): Record<string, unknown> | null => {
    const defs = FIELDS[j.docType] ?? []
    for (const f of defs) {
      if (f.required && !(j.edits[f.key] ?? '').trim()) {
        notify('err', t(f.key === 'result' ? 'ai.needResult' : 'error.validation'))
        return null
      }
    }
    const INTEGER_KEYS = new Set(['odometer', 'interval_days', 'interval_km'])
    const out: Record<string, unknown> = {}
    for (const f of defs) {
      const v = (j.edits[f.key] ?? '').trim()
      if (f.kind === 'amount') {
        // 统一键名：后端只收整数分 amount_cents
        out.amount_cents = yuanToCents(j.edits[f.key] ?? '')
      } else if (f.kind === 'number') {
        const n = numOrNull(j.edits[f.key] ?? '')
        out[f.key] = n == null ? null
          : INTEGER_KEYS.has(f.key) ? Math.round(n) : n
      } else out[f.key] = v || null
    }
    if (j.docType === 'inspection_cert') {
      // P1-1：必须显式选择，绝不缺省转 pass
      out.result = (j.edits.result ?? '').trim() || null
      if (out.result !== 'pass' && out.result !== 'fail') {
        notify('err', t('ai.needResult'))
        return null
      }
    }
    if (j.docType === 'component_package') {
      const src = sources.find((s) => s.id === j.sourceKey)
      if (!src) { notify('err', t('ai.needSource')); return null }
      out[src.kind === 'maintenance' ? 'maintenance_id' : 'repair_id'] = src.id
    }
    return out
  }

  const commit = async (j: Job, force: boolean) => {
    const fields = buildFields(j)
    if (!fields || !j.importId) return
    try {
      const res = await fetch(`/api/ai/imports/${j.importId}/commit`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ vehicle_id: vehicleId, fields, force }),
      })
      const body = await res.json().catch(() => null)
      if (res.ok || body?.error?.code === 'already_resolved') {
        // 幂等：重试/双击撞 409 already_resolved 视为成功（后端保证无重复记录）
        patch(j.key, { status: 'confirmed' })
        notify('ok', t('notify.saved'))
        return
      }
      if (body?.error?.code === 'duplicate_content') {
        patch(j.key, { allowForce: true })
        notify('err', t('ai.duplicate'))
        return
      }
      notify('err', t(body?.error?.code === 'validation_error'
        ? 'error.validation' : 'error.unknown'))
    } catch {
      notify('err', t('error.network'))
    }
  }

  const cancel = async (j: Job) => {
    if (!j.importId) return
    try {
      await fetch(`/api/ai/imports/${j.importId}/resolve`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'cancelled' }),
      }).then(async (r) => { if (!r.ok) throw new Error('resolve') })
      patch(j.key, { status: 'cancelled' })
      notify('ok', t('notify.saved'))
    } catch {
      notify('err', t('error.unknown'))
    }
  }

  const defs = FIELDS[docType] ?? []
  const fillable = FILLABLE.has(docType)

  return (
    <div>
      <h1>{t('ai.title')}</h1>
      <div className="card">
        <label>{t('ai.docType')}
          <select value={docType} onChange={(e) => setDocType(e.target.value)}>
            {Object.keys(FIELDS).map((d) => (
              <option key={d} value={d}>{t(`ai.dt.${d}`)}</option>
            ))}
          </select>
        </label>{' '}
        <label>{t('ai.vehicle')}
          <select value={vehicleId} onChange={(e) => setVehicleId(e.target.value)}>
            {vehicles.map((v) => (
              <option key={v.id} value={v.id}>{v.brand} {v.model}</option>
            ))}
          </select>
        </label>
        <p className="muted">{t('ai.hint')}</p>
        <p className="muted">{t('ai.formatHint')}</p>
        {canEdit && (
          <input ref={fileRef} type="file" multiple accept=".jpg,.jpeg,.png,image/jpeg,image/png"
            disabled={busy || vehicles.length === 0}
            onChange={(e) => onPick(e.target.files)} />
        )}
        {!canEdit && <p className="muted">{t('mobile.readonly')}</p>}
      </div>
      {jobs.map((j) => {
        const jdefs = FIELDS[j.docType] ?? defs
        return (
          <div key={j.key} className="card ai-job">
            <h3>{j.filename}</h3>
            {j.status === 'uploading' && <p className="muted">{t('ai.uploading')}</p>}
            {j.status === 'recognizing' && <p className="muted">{t('ai.recognizing')}</p>}
            {j.status === 'failed' && <p className="error">{t('ai.failed')}: {j.error}</p>}
            {j.duplicate && <p className="error">{t('ai.duplicate')}</p>}
            {j.status === 'pending' && (
              <table className="kv"><tbody>
                {jdefs.map((f) => (
                  <tr key={f.key}>
                    <th>{t(`ai.f.${f.key}`)}{f.required ? ' *' : ''}</th>
                    <td>
                      {f.kind === 'info' ? (
                        <span className="muted">{(j.edits[f.key] ?? '') || t('common.notFilled')}</span>
                      ) : f.kind === 'select' ? (
                        <select value={j.edits[f.key] ?? ''}
                          onChange={(ev) => editField(j.key, f.key, ev.target.value)}>
                          <option value="">—</option>
                          <option value="pass">{t('inspection.pass')}</option>
                          <option value="fail">{t('inspection.fail')}</option>
                        </select>
                      ) : (
                        <input
                          type={f.kind === 'date' ? 'date'
                            : f.kind === 'datetime' ? 'text' : 'text'}
                          placeholder={f.kind === 'datetime' ? 'YYYY-MM-DD HH:MM' : ''}
                          value={j.edits[f.key] ?? ''}
                          onChange={(ev) => editField(j.key, f.key, ev.target.value)} />
                      )}
                    </td>
                  </tr>
                ))}
                {j.docType === 'component_package' && (
                  <tr>
                    <th>{t('ai.sourceRecord')} *</th>
                    <td>
                      <select value={j.sourceKey}
                        onChange={(ev) => patch(j.key, { sourceKey: ev.target.value })}>
                        <option value="">—</option>
                        {sources.map((s) => (
                          <option key={s.id} value={s.id}>{s.label}</option>
                        ))}
                      </select>
                    </td>
                  </tr>
                )}
              </tbody></table>
            )}
            <div className="row-actions">
              {j.status === 'pending' && fillable && (
                <button className="primary" disabled={!canEdit}
                  onClick={() => commit(j, false)}>
                  {t('ai.fillSubmit')}
                </button>
              )}
              {j.status === 'pending' && !fillable && (
                <span className="muted">{t('ai.manualOnly')}</span>
              )}
              {j.status === 'pending' && j.allowForce && (
                <button disabled={!canEdit}
                  onClick={() => {
                    if (window.confirm(t('ai.forceConfirm'))) commit(j, true)
                  }}>
                  {t('ai.forceSubmit')}
                </button>
              )}
              {j.status === 'pending' && (
                <button disabled={!canEdit} onClick={() => cancel(j)}>
                  {t('common.cancel')}
                </button>
              )}
              {(j.status === 'confirmed' || j.status === 'cancelled') && (
                <span className="badge rm-read">
                  {t(j.status === 'confirmed' ? 'ai.confirmed' : 'ai.cancelled')}
                </span>
              )}
            </div>
          </div>
        )
      })}
    </div>
  )
}
