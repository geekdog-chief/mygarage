import { useEffect, useRef, useState } from 'react'
import { attachmentApi, vehicleApi, type Vehicle } from '../api'
import { useI18n } from '../i18n'
import { useAuth } from '../Layout'
import { notify } from '../notify'

// 与后端 ai.DOC_TYPES 对齐；fill = 候选可一键填入的模块端点
const DOC_TYPES = [
  { id: 'fuel_receipt', fill: 'energy' },
  { id: 'charging_order', fill: 'energy' },
  { id: 'maintenance_order', fill: 'maintenance' },
  { id: 'odometer_photo', fill: 'odometer' },
  { id: 'insurance_policy', fill: 'insurance' },
  { id: 'inspection_cert', fill: 'inspection' },
  { id: 'repair_order', fill: null },
  { id: 'purchase_invoice', fill: null },
  { id: 'component_package', fill: null },
  { id: 'maintenance_manual', fill: null },
] as const

type FillKind = 'energy' | 'maintenance' | 'odometer' | 'insurance' | 'inspection'

interface Job {
  key: string
  filename: string
  attachmentId: string | null
  importId: string | null
  status: 'uploading' | 'recognizing' | 'pending' | 'failed' | 'confirmed' | 'cancelled'
  candidates: Record<string, unknown> | null
  error: string | null
  duplicate: boolean
}

function toCents(v: unknown): number | null {
  if (v == null || v === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? Math.round(n) : null
}

/** AI 录入页（spec 十六章）：批量上传→独立识别→候选确认→经业务端点写入。 */
export default function AiImport() {
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const [docType, setDocType] = useState<string>('fuel_receipt')
  const [vehicles, setVehicles] = useState<Vehicle[]>([])
  const [vehicleId, setVehicleId] = useState('')
  const [jobs, setJobs] = useState<Job[]>([])
  const [busy, setBusy] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    vehicleApi.list().then((vs) => {
      setVehicles(vs)
      if (vs.length > 0) setVehicleId(vs[0].id)
    }).catch(() => {})
  }, [])

  const patch = (key: string, p: Partial<Job>) =>
    setJobs((js) => js.map((j) => (j.key === key ? { ...j, ...p } : j)))

  const uploadAndRecognize = async (file: File) => {
    const key = `${Date.now()}-${file.name}-${Math.random()}`
    setJobs((js) => [...js, {
      key, filename: file.name, attachmentId: null, importId: null,
      status: 'uploading', candidates: null, error: null, duplicate: false,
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
        body: JSON.stringify({ attachment_id: att.id, doc_type: docType }),
      })
      const body = await res.json()
      if (!res.ok) throw new Error(body?.error?.code ?? 'unknown')
      patch(key, {
        importId: body.import_id, status: body.status,
        candidates: body.candidates ?? null, error: body.error ?? null,
        duplicate: !!body.duplicate,
      })
    } catch (e: any) {
      patch(key, { status: 'failed', error: e?.message ?? 'network' })
    }
  }

  const onPick = async (files: FileList | null) => {
    if (!files || files.length === 0) return
    setBusy(true)
    // 逐张独立：失败互不影响
    for (const f of Array.from(files)) await uploadAndRecognize(f)
    setBusy(false)
    if (fileRef.current) fileRef.current.value = ''
  }

  const resolve = async (j: Job, action: 'confirmed' | 'cancelled') => {
    if (!j.importId) return
    try {
      await fetch(`/api/ai/imports/${j.importId}/resolve`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action }),
      }).then(async (r) => { if (!r.ok) throw new Error('resolve') })
      patch(j.key, { status: action })
      notify('ok', t('notify.saved'))
    } catch {
      notify('err', t('error.unknown'))
    }
  }

  const fill = DOC_TYPES.find((d) => d.id === docType)?.fill ?? null

  const submitFill = async (j: Job) => {
    if (!j.candidates || !vehicleId) return
    const c = j.candidates as Record<string, any>
    let path = ''
    let body: Record<string, unknown> = {}
    if (fill === 'energy') {
      path = `/api/vehicles/${vehicleId}/energy`
      body = {
        energy_time: c.energy_time ?? c.record_date ?? null,
        energy_type: docType === 'charging_order' ? 'charging' : 'fuel',
        quantity: c.quantity ?? null, unit: c.unit ?? null,
        amount_cents: toCents(c.amount),
        notes: c.station ? `${t('ai.fromAi')}: ${c.station}` : t('ai.fromAi'),
      }
      if (!body.energy_time) { notify('err', t('ai.needDate')); return }
    } else if (fill === 'maintenance') {
      path = `/api/vehicles/${vehicleId}/maintenance`
      body = {
        record_date: c.record_date ?? null, odometer: c.odometer ?? null,
        item: c.item ?? '', amount_cents: toCents(c.amount),
        notes: c.shop ? `${t('ai.fromAi')}: ${c.shop}` : t('ai.fromAi'),
      }
      if (!body.record_date || !body.item) { notify('err', t('ai.needItem')); return }
    } else if (fill === 'odometer') {
      path = `/api/vehicles/${vehicleId}/odometer`
      body = { record_date: c.record_date ?? null, odometer: c.odometer }
      if (!body.record_date || c.odometer == null) { notify('err', t('ai.needOdometer')); return }
    } else if (fill === 'insurance') {
      path = `/api/vehicles/${vehicleId}/insurance`
      body = {
        company: c.company ?? '', coverage: c.coverage ?? '',
        policy_no: c.policy_no ?? null,
        start_date: c.start_date ?? null, end_date: c.end_date ?? null,
        premium_cents: toCents(c.amount),
        notes: t('ai.fromAi'),
      }
      if (!body.start_date || !body.end_date) { notify('err', t('ai.needDate')); return }
    } else if (fill === 'inspection') {
      path = `/api/vehicles/${vehicleId}/inspections`
      body = {
        inspect_date: c.inspect_date ?? null,
        result: c.result === 'fail' ? 'fail' : 'pass',
        next_date: c.next_date ?? null, notes: t('ai.fromAi'),
      }
      if (!body.inspect_date) { notify('err', t('ai.needDate')); return }
    }
    try {
      const r = await fetch(path, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      })
      if (!r.ok) {
        const e = await r.json().catch(() => null)
        throw new Error(e?.error?.code ?? 'unknown')
      }
      await resolve(j, 'confirmed')
    } catch (e: any) {
      notify('err', t(e?.message === 'validation_error' ? 'error.validation' : 'error.unknown'))
    }
  }

  return (
    <div>
      <h1>{t('ai.title')}</h1>
      <div className="card">
        <label>{t('ai.docType')}
          <select value={docType} onChange={(e) => setDocType(e.target.value)}>
            {DOC_TYPES.map((d) => (
              <option key={d.id} value={d.id}>{t(`ai.dt.${d.id}`)}</option>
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
        {canEdit && (
          <input ref={fileRef} type="file" multiple accept="image/*"
            disabled={busy || vehicles.length === 0}
            onChange={(e) => onPick(e.target.files)} />
        )}
        {!canEdit && <p className="muted">{t('mobile.readonly')}</p>}
      </div>
      {jobs.map((j) => (
        <div key={j.key} className="card ai-job">
          <h3>{j.filename}</h3>
          {j.status === 'uploading' && <p className="muted">{t('ai.uploading')}</p>}
          {j.status === 'recognizing' && <p className="muted">{t('ai.recognizing')}</p>}
          {j.status === 'failed' && <p className="error">{t('ai.failed')}: {j.error}</p>}
          {j.duplicate && <p className="error">{t('ai.duplicate')}</p>}
          {j.candidates && (
            <table className="kv"><tbody>
              {Object.entries(j.candidates).map(([k, v]) => (
                <tr key={k}><th>{t(`ai.f.${k}`)}</th>
                  <td>{v == null ? t('common.notFilled') : String(v)}</td></tr>
              ))}
            </tbody></table>
          )}
          <div className="row-actions">
            {j.status === 'pending' && fill && (
              <button className="primary" disabled={!canEdit}
                onClick={() => submitFill(j)}>
                {t('ai.fillSubmit')}
              </button>
            )}
            {j.status === 'pending' && !fill && (
              <span className="muted">{t('ai.manualOnly')}</span>
            )}
            {j.status === 'pending' && (
              <button disabled={!canEdit} onClick={() => resolve(j, 'cancelled')}>
                {t('common.cancel')}
              </button>
            )}
            {(j.status === 'confirmed' || j.status === 'cancelled') && (
              <span className={`badge rm-${j.status === 'confirmed' ? 'read' : 'read'}`}>
                {t(j.status === 'confirmed' ? 'ai.confirmed' : 'ai.cancelled')}
              </span>
            )}
          </div>
        </div>
      ))}
    </div>
  )
}
