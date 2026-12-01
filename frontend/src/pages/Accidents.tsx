import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError, accidentsApi, attachmentApi, readFileAsBase64, vehicleApi,
  type AccidentRecord, type Vehicle,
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

export default function Accidents() {
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const today = localToday()
  const [vehicles, setVehicles] = useState<Vehicle[]>([])
  const [vid, setVid] = useState('')
  const [records, setRecords] = useState<AccidentRecord[]>([])
  const [date, setDate] = useState(today)
  const [location, setLocation] = useState('')
  const [desc, setDesc] = useState('')
  const [liability, setLiability] = useState('')
  const [loss, setLoss] = useState('')
  const [counterparty, setCounterparty] = useState('')
  const [progress, setProgress] = useState('')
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
    accidentsApi.list(vid).then((r) => {
      if (g === genRef.current) setRecords(r)
    }).catch(() => { if (g === genRef.current) setError(t('error.network')) })
  }, [vid, t])

  const resetForm = () => {
    setDate(today); setLocation(''); setDesc(''); setLiability('')
    setLoss(''); setCounterparty(''); setProgress(''); setNotes('')
    setAttachmentId(null); setAttachmentName('')
  }

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!vid) return
    const g = genRef.current
    let lossCents: number | null = null
    if (loss.trim() !== '') {
      const yuan = Number(loss)
      if (!Number.isFinite(yuan) || yuan < 0) { notify('err', t('error.validation')); return }
      lossCents = Math.round(yuan * 100)
    }
    try {
      await accidentsApi.create(vid, {
        accident_date: date, location: location.trim() || null,
        description: desc.trim(), liability: liability.trim() || null,
        loss_cents: lossCents, counterparty: counterparty.trim() || null,
        progress: progress.trim() || null,
        notes: notes.trim() || null, attachment_id: attachmentId,
      })
      if (g !== genRef.current) return
      notify('ok', t('notify.saved'))
      resetForm()
      const g2 = genRef.current
      accidentsApi.list(vid).then((list) => {
        if (g2 === genRef.current) setRecords(list)
      }).catch(() => {})
    } catch (err) {
      if (g !== genRef.current) return
      notify('err', err instanceof ApiError ? err.code : t('error.network'))
    }
  }

  return (
    <div>
      <h1>{t('accidents.title')}</h1>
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
          <label>{t('accidents.date')}
            <input type="date" value={date} max={today} onChange={(e) => setDate(e.target.value)} />
          </label>
          <label>{t('accidents.location')}
            <input value={location} onChange={(e) => setLocation(e.target.value)} />
          </label>
          <label className="wide">{t('accidents.desc')} *
            <input value={desc} onChange={(e) => setDesc(e.target.value)} required />
          </label>
          <label>{t('accidents.liability')}
            <input value={liability} onChange={(e) => setLiability(e.target.value)}
              placeholder={t('accidents.liabilityHint')} />
          </label>
          <label>{t('accidents.loss')}
            <input type="number" min="0" step="0.01" value={loss}
              onChange={(e) => setLoss(e.target.value)} placeholder={t('common.optional')} />
          </label>
          <label>{t('accidents.counterparty')}
            <input value={counterparty} onChange={(e) => setCounterparty(e.target.value)}
              placeholder={t('accidents.counterpartyHint')} />
          </label>
          <label>{t('accidents.progress')}
            <input value={progress} onChange={(e) => setProgress(e.target.value)}
              placeholder={t('accidents.progressHint')} />
          </label>
          <label>{t('accidents.photo')}
            <input type="file" onChange={async (e) => {
              const f = e.target.files?.[0]
              e.target.value = ''
              if (!f) return
              const g = genRef.current
              try {
                const b64 = await readFileAsBase64(f)
                const att = await attachmentApi.upload(f.name, 'accidents', f.type || null, b64)
                if (g !== genRef.current) {
                  attachmentApi.remove(att.id).catch(() => {})
                  return
                }
                setAttachmentId(att.id); setAttachmentName(f.name)
              } catch {
                if (g === genRef.current) notify('err', t('error.network'))
              }
            }} />
          </label>
          {attachmentName && <span className="hint">{t('accidents.attached')}: {attachmentName}</span>}
          <label>{t('common.notes')}
            <input value={notes} onChange={(e) => setNotes(e.target.value)} />
          </label>
          <div className="wide form-actions">
            <button className="primary" type="submit">{t('accidents.add')}</button>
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
                  <th>{t('accidents.date')}</th><th>{t('accidents.location')}</th>
                  <th>{t('accidents.desc')}</th><th>{t('accidents.liability')}</th>
                  <th>{t('accidents.loss')}</th><th>{t('accidents.progress')}</th>
                </tr>
              </thead>
              <tbody>
                {records.map((r) => (
                  <tr key={r.id}>
                    <td>{r.accident_date}</td>
                    <td>{r.location ?? ''}</td>
                    <td>
                      {r.description}
                      {r.attachment_id && (
                        <a href={attachmentApi.previewUrl(r.attachment_id)}
                          target="_blank" rel="noreferrer"> 📎</a>
                      )}
                    </td>
                    <td>{r.liability ?? ''}</td>
                    <td>{fmtAmount(r.loss_cents)}</td>
                    <td>{r.progress ?? ''}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
