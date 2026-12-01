import { useCallback, useEffect, useState } from 'react'
import {
  ApiError, attachmentApi, maintenanceApi, readFileAsBase64, vehicleApi,
  type MaintenanceRecord, type Vehicle,
} from '../api'
import { useI18n } from '../i18n'
import { useAuth } from '../Layout'
import { notify } from '../notify'

function fmtAmount(cents: number | null): string {
  if (cents === null) return '' // NULL=未记录，不显示 0
  return (cents / 100).toLocaleString(undefined, { minimumFractionDigits: 2 })
}

export default function Maintenance() {
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const [vehicles, setVehicles] = useState<Vehicle[]>([])
  const [vid, setVid] = useState('')
  const [records, setRecords] = useState<MaintenanceRecord[]>([])
  const n0 = new Date()
  const p0 = (x: number) => String(x).padStart(2, '0')
  const today = `${n0.getFullYear()}-${p0(n0.getMonth() + 1)}-${p0(n0.getDate())}`
  const [date, setDate] = useState(today)
  const [odo, setOdo] = useState('')
  const [item, setItem] = useState('')
  const [amount, setAmount] = useState('') // 元，提交时转分
  const [notes, setNotes] = useState('')
  const [attachmentId, setAttachmentId] = useState<string | null>(null)
  const [attachmentName, setAttachmentName] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    vehicleApi.list().then((list) => {
      setVehicles(list)
      if (list.length) setVid(list[0].id)
    }).catch(() => setError(t('error.network')))
  }, [t])

  const load = useCallback(() => {
    if (!vid) return
    maintenanceApi.list(vid).then(setRecords).catch(() => setError(t('error.network')))
  }, [vid, t])
  useEffect(load, [load])

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!vid) return
    if (!item.trim()) {
      notify('err', t('error.validation')); return
    }
    let odometer: number | null = null
    if (odo.trim() !== '') {
      const v = Number(odo)
      if (!Number.isInteger(v) || v < 0) {
        notify('err', t('error.validation')); return
      }
      odometer = v
    }
    let amountCents: number | null = null
    if (amount.trim() !== '') {
      const yuan = Number(amount)
      if (!Number.isFinite(yuan) || yuan < 0) {
        notify('err', t('error.validation')); return
      }
      amountCents = Math.round(yuan * 100)
    }
    try {
      await maintenanceApi.create(vid, {
        record_date: date, odometer, item: item.trim(),
        amount_cents: amountCents, notes: notes.trim() || null,
        attachment_id: attachmentId,
      })
      notify('ok', t('notify.saved'))
      setOdo(''); setItem(''); setAmount(''); setNotes('')
      setAttachmentId(null); setAttachmentName('')
      load()
    } catch (err) {
      notify('err', err instanceof ApiError
        ? (t(`error.${err.code}`) !== `error.${err.code}` ? t(`error.${err.code}`) : err.code)
        : t('error.network'))
    }
  }

  return (
    <div>
      <h1>{t('maintenance.title')}</h1>
      <div className="card">
        <label>{t('vehicles.title')}
          <select value={vid} onChange={(e) => { setVid(e.target.value); setAttachmentId(null); setAttachmentName('') }}>
            {vehicles.map((v) => <option key={v.id} value={v.id}>{v.brand} {v.model}</option>)}
          </select>
        </label>
      </div>

      {canEdit && (
        <form className="card form-grid edit-only" onSubmit={submit}>
          <label>{t('maintenance.recordDate')}
            <input type="date" value={date} max={today} onChange={(e) => setDate(e.target.value)} />
          </label>
          <label>{t('maintenance.item')}
            <input value={item} onChange={(e) => setItem(e.target.value)} required />
          </label>
          <label>{t('maintenance.odometer')}
            <input type="number" min="0" value={odo} onChange={(e) => setOdo(e.target.value)}
              placeholder={t('common.optional')} />
          </label>
          <label>{t('maintenance.amount')}
            <input type="number" min="0" step="0.01" value={amount}
              onChange={(e) => setAmount(e.target.value)}
              placeholder={t('common.optional')} />
          </label>
          <label>{t('common.notes')}
            <input value={notes} onChange={(e) => setNotes(e.target.value)} />
          </label>
          <label>{t('maintenance.receipt')}
            <input type="file" onChange={async (e) => {
              const f = e.target.files?.[0]
              e.target.value = ''
              if (!f) return
              try {
                const b64 = await readFileAsBase64(f)
                const att = await attachmentApi.upload(f.name, 'maintenance', f.type || null, b64)
                setAttachmentId(att.id); setAttachmentName(f.name)
              } catch {
                notify('err', t('error.network'))
              }
            }} />
          </label>
          {attachmentName && (
            <span className="hint">{t('maintenance.receiptAttached')}: {attachmentName}</span>
          )}
          <div className="wide form-actions">
            <button className="primary" type="submit">{t('maintenance.add')}</button>
            <span className="hint">{t('maintenance.appendOnly')}</span>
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
                  <th>{t('maintenance.recordDate')}</th><th>{t('maintenance.item')}</th>
                  <th>{t('maintenance.odometer')}</th><th>{t('maintenance.amount')}</th>
                  <th>{t('common.notes')}</th>
                </tr>
              </thead>
              <tbody>
                {records.map((r) => (
                  <tr key={r.id}>
                    <td>{r.record_date}</td>
                    <td>{r.item}</td>
                    <td>{r.odometer !== null ? `${r.odometer.toLocaleString()} km` : ''}</td>
                    <td>{fmtAmount(r.amount_cents)}</td>
                    <td>{r.notes ?? ''}</td>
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
