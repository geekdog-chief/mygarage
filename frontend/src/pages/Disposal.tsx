import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError, disposalApi, vehicleApi, type DisposalRecord, type Vehicle,
} from '../api'
import { useI18n } from '../i18n'
import { useAuth } from '../Layout'
import { notify } from '../notify'

function localToday(): string {
  const n = new Date()
  const p = (x: number) => String(x).padStart(2, '0')
  return `${n.getFullYear()}-${p(n.getMonth() + 1)}-${p(n.getDate())}`
}

export default function Disposal() {
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const today = localToday()
  const [vehicles, setVehicles] = useState<Vehicle[]>([])
  const [vid, setVid] = useState('')
  const [rec, setRec] = useState<DisposalRecord | null>(null)
  const [vstatus, setVstatus] = useState('')
  const [date, setDate] = useState(today)
  const [method, setMethod] = useState<'sold' | 'scrapped'>('sold')
  const [price, setPrice] = useState('')
  const [party, setParty] = useState('')
  const [notes, setNotes] = useState('')
  const [error, setError] = useState('')
  const genRef = useRef(0)

  useEffect(() => {
    vehicleApi.list(true).then((list) => {  // 含已处置车辆
      setVehicles(list)
      if (list.length) setVid(list[0].id)
    }).catch(() => setError(t('error.network')))
  }, [t])

  const load = useCallback(() => {
    if (!vid) return
    const g = genRef.current
    vehicleApi.get(vid).then((v) => {
      if (g !== genRef.current) return
      setVstatus(v.status)
    }).catch(() => {})
    disposalApi.get(vid).then((d) => {
      if (g === genRef.current) setRec(d)
    }).catch(() => { if (g === genRef.current) setRec(null) })
  }, [vid])

  useEffect(() => {
    if (!vid) return
    const g = genRef.current
    vehicleApi.list(true).then((list) => {
      if (g !== genRef.current) return
      const v = list.find((x) => x.id === vid)
      setVstatus(v?.status ?? '')
    }).catch(() => {})
    disposalApi.get(vid).then((d) => {
      if (g === genRef.current) setRec(d)
    }).catch(() => { if (g === genRef.current) setRec(null) })
  }, [vid])

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!vid) return
    const g = genRef.current
    let priceCents: number | null = null
    if (price.trim() !== '') {
      const yuan = Number(price)
      if (!Number.isFinite(yuan) || yuan < 0) { notify('err', t('error.validation')); return }
      priceCents = Math.round(yuan * 100)
    }
    try {
      await disposalApi.create(vid, {
        disposal_date: date, method, price_cents: priceCents,
        party: party.trim() || null, notes: notes.trim() || null,
      })
      if (g !== genRef.current) return
      notify('ok', t('notify.saved'))
      setPrice(''); setParty(''); setNotes('')
      load()
    } catch (err) {
      if (g !== genRef.current) return
      notify('err', err instanceof ApiError ? err.code : t('error.network'))
    }
  }

  return (
    <div>
      <h1>{t('disposal.title')}</h1>
      <div className="card">
        <label>{t('vehicles.title')}
          <select value={vid} onChange={(e) => {
            genRef.current += 1
            setVid(e.target.value)
            setRec(null); setVstatus('')
            setDate(today); setPrice(''); setParty(''); setNotes('')
          }}>
            {vehicles.map((v) => (
              <option key={v.id} value={v.id}>
                {v.brand} {v.model}{v.status !== 'active' ? ` (${t(`status.${v.status}`)})` : ''}
              </option>
            ))}
          </select>
        </label>
      </div>

      {canEdit && vstatus === 'active' && !rec && (
        <form className="card form-grid edit-only" onSubmit={submit}>
          <label>{t('disposal.date')}
            <input type="date" value={date} max={today} onChange={(e) => setDate(e.target.value)} />
          </label>
          <label>{t('disposal.method')}
            <select value={method} onChange={(e) => setMethod(e.target.value as typeof method)}>
              <option value="sold">{t('disposal.sold')}</option>
              <option value="scrapped">{t('disposal.scrapped')}</option>
            </select>
          </label>
          <label>{t('disposal.price')}
            <input type="number" min="0" step="0.01" value={price}
              onChange={(e) => setPrice(e.target.value)} placeholder={t('common.optional')} />
          </label>
          <label>{t('disposal.party')}
            <input value={party} onChange={(e) => setParty(e.target.value)}
              placeholder={method === 'sold' ? t('disposal.buyerHint') : t('disposal.recyclerHint')} />
          </label>
          <label>{t('common.notes')}
            <input value={notes} onChange={(e) => setNotes(e.target.value)} />
          </label>
          <div className="wide form-actions">
            <button className="primary warn" type="submit">{t('disposal.submit')}</button>
            <span className="hint">{t('disposal.warning')}</span>
          </div>
        </form>
      )}

      {rec && (
        <div className="card">
          <h3>{t('disposal.recordTitle')}</h3>
          <p>{t('disposal.date')}: {rec.disposal_date}</p>
          <p>{t('disposal.method')}: {t(`disposal.${rec.method}`)}</p>
          {rec.price_cents !== null && rec.price_cents !== undefined && (
            <p>{t('disposal.price')}: {(Number(rec.price_cents) / 100).toLocaleString()}</p>
          )}
          {rec.party && <p>{t('disposal.party')}: {rec.party}</p>}
          {rec.notes && <p>{t('common.notes')}: {rec.notes}</p>}
          <p className="hint">{t('disposal.historyKept')}</p>
        </div>
      )}
      {vstatus !== 'active' && !rec && (
        <p className="muted">{t('disposal.alreadyDisposed')}</p>
      )}
      {error && <p className="error">{error}</p>}
    </div>
  )
}
