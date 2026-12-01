import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError, attachmentApi, inspectionApi, readFileAsBase64, vehicleApi,
  type InspectionRecord, type Vehicle,
} from '../api'
import { useI18n } from '../i18n'
import { useAuth } from '../Layout'
import { notify } from '../notify'

function localToday(): string {
  const n = new Date()
  const p = (x: number) => String(x).padStart(2, '0')
  return `${n.getFullYear()}-${p(n.getMonth() + 1)}-${p(n.getDate())}`
}

function daysUntil(endDate: string): number {
  const ms = new Date(`${endDate}T23:59:59`).getTime() - new Date().getTime()
  return Math.ceil(ms / 86400000)
}

export default function Inspection() {
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const today = localToday()
  const [vehicles, setVehicles] = useState<Vehicle[]>([])
  const [vid, setVid] = useState('')
  const [records, setRecords] = useState<InspectionRecord[]>([])
  const [date, setDate] = useState(today)
  const [result, setResult] = useState<'pass' | 'fail'>('pass')
  const [next, setNext] = useState('')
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
    inspectionApi.list(vid).then((r) => {
      if (g === genRef.current) setRecords(r)
    }).catch(() => { if (g === genRef.current) setError(t('error.network')) })
  }, [vid, t])

  const resetForm = () => {
    setDate(today); setResult('pass'); setNext(''); setNotes('')
    setAttachmentId(null); setAttachmentName('')
  }

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!vid) return
    const g = genRef.current
    try {
      await inspectionApi.create(vid, {
        inspect_date: date, result,
        next_date: next || null,
        notes: notes.trim() || null, attachment_id: attachmentId,
      })
      if (g !== genRef.current) return
      notify('ok', t('notify.saved'))
      resetForm()
      const g2 = genRef.current
      inspectionApi.list(vid).then((list) => {
        if (g2 === genRef.current) setRecords(list)
      }).catch(() => {})
    } catch (err) {
      if (g !== genRef.current) return
      notify('err', err instanceof ApiError ? err.code : t('error.network'))
    }
  }

  return (
    <div>
      <h1>{t('inspection.title')}</h1>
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
          <label>{t('inspection.date')}
            <input type="date" value={date} max={today} onChange={(e) => setDate(e.target.value)} />
          </label>
          <label>{t('inspection.result')}
            <select value={result} onChange={(e) => setResult(e.target.value as typeof result)}>
              <option value="pass">{t('inspection.pass')}</option>
              <option value="fail">{t('inspection.fail')}</option>
            </select>
          </label>
          <label>{t('inspection.next')}
            <input type="date" value={next} min={date} onChange={(e) => setNext(e.target.value)} />
          </label>
          <label>{t('inspection.doc')}
            <input type="file" onChange={async (e) => {
              const f = e.target.files?.[0]
              e.target.value = ''
              if (!f) return
              const uploadGen = genRef.current
              try {
                const b64 = await readFileAsBase64(f)
                const att = await attachmentApi.upload(f.name, 'inspection', f.type || null, b64)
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
          {attachmentName && <span className="hint">{t('inspection.attached')}: {attachmentName}</span>}
          <label>{t('common.notes')}
            <input value={notes} onChange={(e) => setNotes(e.target.value)} />
          </label>
          <div className="wide form-actions">
            <button className="primary" type="submit">{t('inspection.add')}</button>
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
                  <th>{t('inspection.date')}</th><th>{t('inspection.result')}</th>
                  <th>{t('inspection.next')}</th><th>{t('inspection.daysLeft')}</th>
                  <th>{t('common.notes')}</th>
                </tr>
              </thead>
              <tbody>
                {records.map((r) => {
                  const d = r.next_date ? daysUntil(r.next_date) : null
                  return (
                    <tr key={r.id}
                      className={(r.result === 'fail') || (d !== null && d < 30) ? 'row-safety' : ''}>
                      <td>{r.inspect_date}</td>
                      <td>{t(`inspection.${r.result}`)}</td>
                      <td>{r.next_date ?? ''}</td>
                      <td>{d === null ? '' : d < 0
                        ? `${t('inspection.expired')} ${-d}`
                        : `${d} ${t('inspection.days')}`}</td>
                      <td>
                        {r.attachment_id && (
                          <a href={attachmentApi.previewUrl(r.attachment_id)}
                            target="_blank" rel="noreferrer">{t('inspection.viewDoc')}</a>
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
