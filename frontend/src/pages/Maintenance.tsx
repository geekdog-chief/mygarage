import { useCallback, useEffect, useState } from 'react'
import {
  ApiError, attachmentApi, maintenanceApi, readFileAsBase64, rulesApi,
  vehicleApi,
  type MaintenanceRecord, type MaintenanceRule, type Vehicle,
} from '../api'
import { useI18n } from '../i18n'
import { useAuth } from '../Layout'
import { notify } from '../notify'

function fmtAmount(cents: number | null): string {
  if (cents === null) return '' // NULL=未记录，不显示 0
  return (cents / 100).toLocaleString(undefined, { minimumFractionDigits: 2 })
}

function errText(err: unknown, t: (k: string) => string): string {
  return err instanceof ApiError
    ? (t(`error.${err.code}`) !== `error.${err.code}` ? t(`error.${err.code}`) : err.code)
    : t('error.network')
}

export default function Maintenance() {
  const { t } = useI18n()
  const [vehicles, setVehicles] = useState<Vehicle[]>([])
  const [vid, setVid] = useState('')
  const [tab, setTab] = useState<'record' | 'rules'>('record')

  useEffect(() => {
    vehicleApi.list().then((list) => {
      setVehicles(list)
      if (list.length) setVid(list[0].id)
    }).catch(() => notify('err', t('error.network')))
  }, [t])

  return (
    <div>
      <h1>{t('maintenance.title')}</h1>
      <div className="card">
        <label>{t('vehicles.title')}
          <select value={vid} onChange={(e) => setVid(e.target.value)}>
            {vehicles.map((v) => <option key={v.id} value={v.id}>{v.brand} {v.model}</option>)}
          </select>
        </label>
        {' '}
        <button className={tab === 'record' ? 'primary' : ''}
          onClick={() => setTab('record')}>{t('maintenance.tab.record')}</button>
        {' '}
        <button className={tab === 'rules' ? 'primary' : ''}
          onClick={() => setTab('rules')}>{t('maintenance.tab.rules')}</button>
      </div>
      {vid && (tab === 'record'
        ? <RecordTab vid={vid} />
        : <RulesTab vid={vid} />)}
    </div>
  )
}

function RecordTab({ vid }: { vid: string }) {
  const { t } = useI18n()
  const { canEdit } = useAuth()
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
  const [editing, setEditing] = useState<string | null>(null)
  const [eDate, setEDate] = useState('')
  const [eOdo, setEOdo] = useState('')
  const [eItem, setEItem] = useState('')
  const [eAmount, setEAmount] = useState('')
  const [eNotes, setENotes] = useState('')

  const load = useCallback(() => {
    maintenanceApi.list(vid).then(setRecords).catch(() => setError(t('error.network')))
  }, [vid, t])
  useEffect(load, [load])

  const parseOdo = (s: string): number | null | false => {
    if (s.trim() === '') return null
    const v = Number(s)
    return Number.isInteger(v) && v >= 0 ? v : false
  }
  const parseAmount = (s: string): number | null | false => {
    if (s.trim() === '') return null
    const yuan = Number(s)
    return Number.isFinite(yuan) && yuan >= 0 ? Math.round(yuan * 100) : false
  }

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!item.trim()) {
      notify('err', t('error.validation')); return
    }
    const odometer = parseOdo(odo)
    const amountCents = parseAmount(amount)
    if (odometer === false || amountCents === false) {
      notify('err', t('error.validation')); return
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
      notify('err', errText(err, t))
    }
  }

  const startEdit = (r: MaintenanceRecord) => {
    setEditing(r.id)
    setEDate(r.record_date)
    setEOdo(r.odometer !== null ? String(r.odometer) : '')
    setEItem(r.item)
    setEAmount(r.amount_cents !== null ? (r.amount_cents / 100).toString() : '')
    setENotes(r.notes ?? '')
  }

  const saveEdit = async (rid: string) => {
    if (!eItem.trim()) { notify('err', t('error.validation')); return }
    const odometer = parseOdo(eOdo)
    const amountCents = parseAmount(eAmount)
    if (odometer === false || amountCents === false) {
      notify('err', t('error.validation')); return
    }
    try {
      await maintenanceApi.update(vid, rid, {
        record_date: eDate, odometer, item: eItem.trim(),
        amount_cents: amountCents, notes: eNotes.trim() || null,
      })
      notify('ok', t('notify.saved'))
      setEditing(null)
      load()
    } catch (err) {
      notify('err', errText(err, t))
    }
  }

  return (
    <div>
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
                  {canEdit && <th></th>}
                </tr>
              </thead>
              <tbody>
                {records.map((r) => editing === r.id ? (
                  <tr key={r.id}>
                    <td><input type="date" value={eDate} max={today}
                      onChange={(e) => setEDate(e.target.value)} /></td>
                    <td><input value={eItem} onChange={(e) => setEItem(e.target.value)} /></td>
                    <td><input type="number" min="0" value={eOdo}
                      onChange={(e) => setEOdo(e.target.value)} /></td>
                    <td><input type="number" min="0" step="0.01" value={eAmount}
                      onChange={(e) => setEAmount(e.target.value)} /></td>
                    <td><input value={eNotes} onChange={(e) => setENotes(e.target.value)} /></td>
                    <td>
                      <button className="primary" onClick={() => saveEdit(r.id)}>{t('common.save')}</button>{' '}
                      <button onClick={() => setEditing(null)}>{t('common.cancel')}</button>
                    </td>
                  </tr>
                ) : (
                  <tr key={r.id}>
                    <td>{r.record_date}{r.edited_at && <span className="muted"> *</span>}</td>
                    <td>{r.item}</td>
                    <td>{r.odometer !== null ? `${r.odometer.toLocaleString()} km` : ''}</td>
                    <td>{fmtAmount(r.amount_cents)}</td>
                    <td>{r.notes ?? ''}</td>
                    {canEdit && (
                      <td><button onClick={() => startEdit(r)}>{t('common.edit')}</button></td>
                    )}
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

function RulesTab({ vid }: { vid: string }) {
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const [rules, setRules] = useState<MaintenanceRule[]>([])
  const [item, setItem] = useState('')
  const [days, setDays] = useState('')
  const [km, setKm] = useState('')
  const [lead, setLead] = useState('30')
  const [editing, setEditing] = useState<string | null>(null)
  const [eItem, setEItem] = useState('')
  const [eDays, setEDays] = useState('')
  const [eKm, setEKm] = useState('')
  const [eLead, setELead] = useState('')

  const load = useCallback(() => {
    rulesApi.list(vid).then(setRules).catch(() => notify('err', t('error.network')))
  }, [vid, t])
  useEffect(load, [load])

  const parseIntOrNull = (s: string): number | null =>
    s.trim() === '' ? null : Number(s)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    const d = parseIntOrNull(days)
    const k = parseIntOrNull(km)
    const l = parseIntOrNull(lead)
    if (!item.trim() || (d === null && k === null) ||
        (d !== null && (!Number.isInteger(d) || d <= 0)) ||
        (k !== null && (!Number.isInteger(k) || k <= 0)) ||
        (l !== null && (!Number.isInteger(l) || l < 0))) {
      notify('err', t('error.validation')); return
    }
    try {
      await rulesApi.create(vid, {
        item: item.trim(), interval_days: d, interval_km: k,
        lead_days: l ?? 30,
      })
      notify('ok', t('notify.saved'))
      setItem(''); setDays(''); setKm('')
      load()
    } catch (err) {
      notify('err', errText(err, t))
    }
  }

  const startEdit = (r: MaintenanceRule) => {
    setEditing(r.id)
    setEItem(r.item)
    setEDays(r.interval_days !== null ? String(r.interval_days) : '')
    setEKm(r.interval_km !== null ? String(r.interval_km) : '')
    setELead(r.lead_days !== null ? String(r.lead_days) : '')
  }

  const saveEdit = async (ruleId: string) => {
    const d = parseIntOrNull(eDays)
    const k = parseIntOrNull(eKm)
    const l = parseIntOrNull(eLead)
    if (!eItem.trim() || (d === null && k === null) ||
        (d !== null && (!Number.isInteger(d) || d <= 0)) ||
        (k !== null && (!Number.isInteger(k) || k <= 0)) ||
        (l !== null && (!Number.isInteger(l) || l < 0))) {
      notify('err', t('error.validation')); return
    }
    try {
      await rulesApi.update(vid, ruleId, {
        item: eItem.trim(), interval_days: d, interval_km: k,
        lead_days: l ?? 30,
      })
      notify('ok', t('notify.saved'))
      setEditing(null)
      load()
    } catch (err) {
      notify('err', errText(err, t))
    }
  }

  const remove = async (ruleId: string) => {
    if (!window.confirm(t('maintenance.rules.confirmDelete'))) return
    try {
      await rulesApi.remove(vid, ruleId)
      notify('ok', t('notify.saved'))
      load()
    } catch (err) {
      notify('err', errText(err, t))
    }
  }

  return (
    <div>
      {canEdit && (
        <form className="card form-grid edit-only" onSubmit={submit}>
          <label>{t('maintenance.rules.item')}
            <input value={item} onChange={(e) => setItem(e.target.value)} required />
          </label>
          <label>{t('maintenance.rules.days')}
            <input type="number" min="1" value={days} onChange={(e) => setDays(e.target.value)}
              placeholder={t('common.optional')} />
          </label>
          <label>{t('maintenance.rules.km')}
            <input type="number" min="1" value={km} onChange={(e) => setKm(e.target.value)}
              placeholder={t('common.optional')} />
          </label>
          <label>{t('maintenance.rules.lead')}
            <input type="number" min="0" value={lead} onChange={(e) => setLead(e.target.value)} />
          </label>
          <div className="wide form-actions">
            <button className="primary" type="submit">{t('maintenance.rules.add')}</button>
            <span className="hint">{t('maintenance.rules.hint')}</span>
          </div>
        </form>
      )}

      <div className="card">
        {rules.length === 0 ? <p className="muted">{t('maintenance.rules.empty')}</p> : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>{t('maintenance.rules.item')}</th>
                  <th>{t('maintenance.rules.days')}</th>
                  <th>{t('maintenance.rules.km')}</th>
                  <th>{t('maintenance.rules.lead')}</th>
                  {canEdit && <th></th>}
                </tr>
              </thead>
              <tbody>
                {rules.map((r) => editing === r.id ? (
                  <tr key={r.id}>
                    <td><input value={eItem} onChange={(e) => setEItem(e.target.value)} /></td>
                    <td><input type="number" min="1" value={eDays} onChange={(e) => setEDays(e.target.value)} /></td>
                    <td><input type="number" min="1" value={eKm} onChange={(e) => setEKm(e.target.value)} /></td>
                    <td><input type="number" min="0" value={eLead} onChange={(e) => setELead(e.target.value)} /></td>
                    <td>
                      <button className="primary" onClick={() => saveEdit(r.id)}>{t('common.save')}</button>{' '}
                      <button onClick={() => setEditing(null)}>{t('common.cancel')}</button>
                    </td>
                  </tr>
                ) : (
                  <tr key={r.id}>
                    <td>{r.item}</td>
                    <td>{r.interval_days !== null ? t('maintenance.rules.everyDays').replace('{n}', String(r.interval_days)) : '—'}</td>
                    <td>{r.interval_km !== null ? t('maintenance.rules.everyKm').replace('{n}', r.interval_km.toLocaleString()) : '—'}</td>
                    <td>{r.lead_days ?? 30}</td>
                    {canEdit && (
                      <td>
                        <button onClick={() => startEdit(r)}>{t('common.edit')}</button>{' '}
                        <button onClick={() => remove(r.id)}>{t('common.delete')}</button>
                      </td>
                    )}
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
