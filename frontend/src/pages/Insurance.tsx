import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError, attachmentApi, insuranceApi, readFileAsBase64, vehicleApi,
  type InsuranceRecord, type Vehicle,
} from '../api'
import { useI18n } from '../i18n'
import { useAuth } from '../Layout'
import { notify } from '../notify'

function localToday(): string {
  const n = new Date()
  const p = (x: number) => String(x).padStart(2, '0')
  return `${n.getFullYear()}-${p(n.getMonth() + 1)}-${p(n.getDate())}`
}

function fmtAmount(cents: number | null): string {
  if (cents === null) return ''
  return (cents / 100).toLocaleString(undefined, { minimumFractionDigits: 2 })
}

function daysUntil(endDate: string): number {
  const ms = new Date(`${endDate}T23:59:59`).getTime() - new Date().getTime()
  return Math.ceil(ms / 86400000)
}

export default function Insurance() {
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const today = localToday()
  const [vehicles, setVehicles] = useState<Vehicle[]>([])
  const [vid, setVid] = useState('')
  const [records, setRecords] = useState<InsuranceRecord[]>([])
  const [company, setCompany] = useState('')
  const [coverage, setCoverage] = useState('')
  const [policyNo, setPolicyNo] = useState('')
  const [start, setStart] = useState(today)
  const [end, setEnd] = useState('')
  const [premium, setPremium] = useState('')
  const [notes, setNotes] = useState('')
  const [attachmentId, setAttachmentId] = useState<string | null>(null)
  const [attachmentName, setAttachmentName] = useState('')
  const [error, setError] = useState('')
  const genRef = useRef(0)

  useEffect(() => {
    vehicleApi.list().then((list) => {
      setVehicles(list)
      if (list.length) setVid(list[0].id)
    }).catch(() => setError(t('error.network')))
  }, [t])

  useEffect(() => {
    if (!vid) return
    const g = genRef.current
    insuranceApi.list(vid).then((r) => {
      if (g === genRef.current) setRecords(r)
    }).catch(() => { if (g === genRef.current) setError(t('error.network')) })
  }, [vid, t])

  const resetForm = () => {
    setCompany(''); setCoverage(''); setPolicyNo(''); setStart(today)
    setEnd(''); setPremium(''); setNotes('')
    setAttachmentId(null); setAttachmentName('')
  }

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!vid) return
    const g = genRef.current
    if (!end) { notify('err', t('error.validation')); return }
    let premiumCents: number | null = null
    if (premium.trim() !== '') {
      const yuan = Number(premium)
      if (!Number.isFinite(yuan) || yuan < 0) { notify('err', t('error.validation')); return }
      premiumCents = Math.round(yuan * 100)
    }
    try {
      await insuranceApi.create(vid, {
        company: company.trim(), coverage: coverage.trim(),
        policy_no: policyNo.trim() || null,
        start_date: start, end_date: end, premium_cents: premiumCents,
        notes: notes.trim() || null, attachment_id: attachmentId,
      })
      if (g !== genRef.current) return
      notify('ok', t('notify.saved'))
      resetForm()
      const g2 = genRef.current
      insuranceApi.list(vid).then((list) => {
        if (g2 === genRef.current) setRecords(list)
      }).catch(() => {})
    } catch (err) {
      if (g !== genRef.current) return
      notify('err', err instanceof ApiError ? err.code : t('error.network'))
    }
  }

  return (
    <div>
      <h1>{t('insurance.title')}</h1>
      <div className="card">
        <label>{t('vehicles.title')}
          <select value={vid} onChange={(e) => {
            genRef.current += 1
            setVid(e.target.value); resetForm()
          }}>
            {vehicles.map((v) => <option key={v.id} value={v.id}>{v.brand} {v.model}</option>)}
          </select>
        </label>
      </div>

      {canEdit && (
        <form className="card form-grid edit-only" onSubmit={submit}>
          <label>{t('insurance.company')} *
            <input value={company} onChange={(e) => setCompany(e.target.value)} required />
          </label>
          <label>{t('insurance.coverage')} *
            <input value={coverage} onChange={(e) => setCoverage(e.target.value)} required
              placeholder={t('insurance.coverageHint')} />
          </label>
          <label>{t('insurance.policyNo')}
            <input value={policyNo} onChange={(e) => setPolicyNo(e.target.value)} />
          </label>
          <label>{t('insurance.start')}
            <input type="date" value={start} onChange={(e) => setStart(e.target.value)} />
          </label>
          <label>{t('insurance.end')}
            <input type="date" value={end} min={start} onChange={(e) => setEnd(e.target.value)} />
          </label>
          <label>{t('insurance.premium')}
            <input type="number" min="0" step="0.01" value={premium}
              onChange={(e) => setPremium(e.target.value)} placeholder={t('common.optional')} />
          </label>
          <label>{t('insurance.policyDoc')}
            <input type="file" onChange={async (e) => {
              const f = e.target.files?.[0]
              e.target.value = ''
              if (!f) return
              const uploadGen = genRef.current
              try {
                const b64 = await readFileAsBase64(f)
                const att = await attachmentApi.upload(f.name, 'insurance', f.type || null, b64)
                if (genRef.current !== uploadGen) {
                  // 上传期间已切车：附件成孤儿，尝试清理（后端引用守卫兜底）
                  attachmentApi.remove(att.id).catch(() => {})
                  return
                }
                setAttachmentId(att.id); setAttachmentName(f.name)
              } catch {
                if (genRef.current === uploadGen) notify('err', t('error.network'))
              }
            }} />
          </label>
          {attachmentName && <span className="hint">{t('insurance.attached')}: {attachmentName}</span>}
          <label>{t('common.notes')}
            <input value={notes} onChange={(e) => setNotes(e.target.value)} />
          </label>
          <div className="wide form-actions">
            <button className="primary" type="submit">{t('insurance.add')}</button>
          </div>
        </form>
      )}
      {error && <p className="error">{error}</p>}

      <div className="card">
        {records.length === 0 ? <p className="muted">{t('common.empty')}</p> : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>{t('insurance.company')}</th><th>{t('insurance.coverage')}</th>
                  <th>{t('insurance.policyNo')}</th><th>{t('insurance.period')}</th>
                  <th>{t('insurance.premium')}</th><th>{t('insurance.daysLeft')}</th>
                  <th>{t('common.notes')}</th>
                </tr>
              </thead>
              <tbody>
                {records.map((r) => {
                  const d = daysUntil(r.end_date)
                  return (
                    <tr key={r.id} className={d < 30 ? 'row-safety' : ''}>
                      <td>{r.company}</td>
                      <td>{r.coverage}</td>
                      <td>{r.policy_no ?? ''}</td>
                      <td>{r.start_date} → {r.end_date}</td>
                      <td>{fmtAmount(r.premium_cents)}</td>
                      <td>{d < 0 ? `${t('insurance.expired')} ${-d}` : `${d} ${t('insurance.days')}`}</td>
                      <td>
                      {r.attachment_id && (
                        <a href={attachmentApi.previewUrl(r.attachment_id)}
                          target="_blank" rel="noreferrer">{t('insurance.viewDoc')}</a>
                      )}
                      {r.notes ?? ''}
                    </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
