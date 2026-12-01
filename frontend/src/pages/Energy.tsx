import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError, energyApi, vehicleApi, type EnergyRecord, type Vehicle,
} from '../api'
import { useI18n } from '../i18n'
import { useAuth } from '../Layout'
import { notify } from '../notify'

const TYPES = ['fuel', 'charging', 'other'] as const
const UNITS: Record<string, string> = { fuel: 'L', charging: 'kWh' }

function localNow(): string {
  const n = new Date()
  const p = (x: number) => String(x).padStart(2, '0')
  return `${n.getFullYear()}-${p(n.getMonth() + 1)}-${p(n.getDate())}T${p(n.getHours())}:${p(n.getMinutes())}`
}

function fmtAmount(cents: number | null): string {
  if (cents === null) return ''
  return (cents / 100).toLocaleString(undefined, { minimumFractionDigits: 2 })
}

export default function Energy() {
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const [vehicles, setVehicles] = useState<Vehicle[]>([])
  const [vid, setVid] = useState('')
  const [records, setRecords] = useState<EnergyRecord[]>([])
  const [etime, setEtime] = useState(localNow)
  const [etype, setEtype] = useState<(typeof TYPES)[number]>('fuel')
  const [amount, setAmount] = useState('')
  const [quantity, setQuantity] = useState('')
  const [unit, setUnit] = useState('L')
  const [isFull, setIsFull] = useState(false)
  const [notes, setNotes] = useState('')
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
    energyApi.list(vid).then((r) => {
      if (g === genRef.current) setRecords(r)
    }).catch(() => { if (g === genRef.current) setError(t('error.network')) })
  }, [vid, t])

  const resetForm = () => {
    setEtime(localNow()); setAmount(''); setQuantity(''); setIsFull(false); setNotes('')
  }

  const changeType = (k: (typeof TYPES)[number]) => {
    setEtype(k)
    if (UNITS[k]) setUnit(UNITS[k])
  }

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!vid) return
    const g = genRef.current
    let amountCents: number | null = null
    if (amount.trim() !== '') {
      const yuan = Number(amount)
      if (!Number.isFinite(yuan) || yuan < 0) { notify('err', t('error.validation')); return }
      amountCents = Math.round(yuan * 100)
    }
    let qty: number | null = null
    if (quantity.trim() !== '') {
      const q = Number(quantity)
      if (!Number.isFinite(q) || q < 0) { notify('err', t('error.validation')); return }
      qty = q
    }
    try {
      await energyApi.create(vid, {
        energy_time: etime, energy_type: etype,
        amount_cents: amountCents, quantity: qty,
        unit: unit.trim() || null, is_full: isFull,
        notes: notes.trim() || null,
      })
      if (g !== genRef.current) return
      notify('ok', t('notify.saved'))
      resetForm()
      const g2 = genRef.current
      energyApi.list(vid).then((list) => {
        if (g2 === genRef.current) setRecords(list)
      }).catch(() => {})
    } catch (err) {
      if (g !== genRef.current) return
      notify('err', err instanceof ApiError ? err.code : t('error.network'))
    }
  }

  return (
    <div>
      <h1>{t('energy.title')}</h1>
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
          <label>{t('energy.time')}
            <input type="datetime-local" value={etime} max={localNow()}
              onChange={(e) => setEtime(e.target.value)} />
          </label>
          <label>{t('energy.type')}
            <select value={etype} onChange={(e) => changeType(e.target.value as typeof etype)}>
              {TYPES.map((k) => <option key={k} value={k}>{t(`energy.t.${k}`)}</option>)}
            </select>
          </label>
          <label>{t('energy.amount')}
            <input type="number" min="0" step="0.01" value={amount}
              onChange={(e) => setAmount(e.target.value)} placeholder={t('common.optional')} />
          </label>
          <label>{t('energy.quantity')}
            <input type="number" min="0" step="0.01" value={quantity}
              onChange={(e) => setQuantity(e.target.value)} placeholder={t('common.optional')} />
          </label>
          <label>{t('energy.unit')}
            <input value={unit} onChange={(e) => setUnit(e.target.value)} />
          </label>
          <label className="checkbox">
            <input type="checkbox" checked={isFull} onChange={(e) => setIsFull(e.target.checked)} />
            {t('energy.isFull')}
          </label>
          <label>{t('common.notes')}
            <input value={notes} onChange={(e) => setNotes(e.target.value)} />
          </label>
          <div className="wide form-actions">
            <button className="primary" type="submit">{t('energy.add')}</button>
            <span className="hint">{t('energy.autoPrice')}</span>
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
                  <th>{t('energy.time')}</th><th>{t('energy.type')}</th>
                  <th>{t('energy.amount')}</th><th>{t('energy.quantity')}</th>
                  <th>{t('energy.unitPrice')}</th><th>{t('energy.isFull')}</th>
                  <th>{t('common.notes')}</th>
                </tr>
              </thead>
              <tbody>
                {records.map((r) => (
                  <tr key={r.id}>
                    <td>{r.energy_time.replace('T', ' ').slice(0, 16)}</td>
                    <td>{t(`energy.t.${r.energy_type}`)}</td>
                    <td>{fmtAmount(r.amount_cents)}</td>
                    <td>{r.quantity !== null ? `${r.quantity} ${r.unit ?? ''}` : ''}</td>
                    <td>{r.unit_price !== null
                      ? (r.unit_price / 100).toFixed(2) : ''}</td>
                    <td>{r.is_full === 1 ? t('energy.fullMark') : ''}</td>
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
