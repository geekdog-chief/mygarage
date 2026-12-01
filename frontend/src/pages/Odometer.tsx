import { useCallback, useEffect, useState } from 'react'
import {
  ApiError, attachmentApi, odometerApi, readFileAsBase64, vehicleApi,
  type OdometerLog, type Vehicle,
} from '../api'
import { useI18n } from '../i18n'
import { useAuth } from '../Layout'
import { notify } from '../notify'

const SOURCES = ['manual', 'dashboard_photo', 'app_screenshot', 'import']
const STALE_THRESHOLD_DAYS = 180

export default function Odometer() {
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const [vehicles, setVehicles] = useState<Vehicle[]>([])
  const [vid, setVid] = useState('')
  const [logs, setLogs] = useState<OdometerLog[]>([])
  const [current, setCurrent] = useState<OdometerLog | null>(null)
  const [staleDays, setStaleDays] = useState<number | null>(null)
  const [date, setDate] = useState(() => new Date().toISOString().slice(0, 10))
  const [value, setValue] = useState('')
  const [source, setSource] = useState('manual')
  const [notes, setNotes] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    vehicleApi.list().then((list) => {
      setVehicles(list)
      if (list.length) setVid(list[0].id)
    }).catch(() => setError(t('error.network')))
  }, [t])

  const load = useCallback(() => {
    if (!vid) return
    odometerApi.list(vid).then(setLogs).catch(() => setError(t('error.network')))
    odometerApi.current(vid).then((r) => {
      setCurrent(r.current); setStaleDays(r.stale_days)
    }).catch(() => {})
  }, [vid, t])
  useEffect(load, [load])

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!vid) return
    const odo = Number(value)
    if (!Number.isInteger(odo) || odo < 0) {
      notify('err', t('error.validation')); return
    }
    try {
      await odometerApi.create(vid, {
        record_date: date, odometer: odo, source, notes: notes || null,
      })
      notify('ok', t('notify.saved'))
      setValue(''); setNotes('')
      load()
    } catch (err) {
      notify('err', err instanceof ApiError
        ? (t(`error.${err.code}`) !== `error.${err.code}` ? t(`error.${err.code}`) : err.code)
        : t('error.network'))
    }
  }

  return (
    <div>
      <h1>{t('odometer.title')}</h1>
      <div className="card">
        <label>{t('vehicles.title')}
          <select value={vid} onChange={(e) => setVid(e.target.value)}>
            {vehicles.map((v) => <option key={v.id} value={v.id}>{v.brand} {v.model}</option>)}
          </select>
        </label>
        {current ? (
          <p>
            <strong>{t('odometer.current')}：{current.odometer.toLocaleString()} km</strong>
            <span className="muted">（{current.record_date}）</span>
            {staleDays !== null && staleDays > STALE_THRESHOLD_DAYS && (
              <span className="error"> · {t('odometer.staleHint').replace('{n}', String(staleDays))}</span>
            )}
          </p>
        ) : (
          <p className="muted">{t('odometer.noData')}</p>
        )}
      </div>

      {canEdit && (
        <form className="card form-grid edit-only" onSubmit={submit}>
          <label>{t('odometer.recordDate')}
            <input type="date" value={date} max={date} onChange={(e) => setDate(e.target.value)} />
          </label>
          <label>{t('odometer.value')}
            <input type="number" min="0" value={value} onChange={(e) => setValue(e.target.value)} />
          </label>
          <label>{t('odometer.source')}
            <select value={source} onChange={(e) => setSource(e.target.value)}>
              {SOURCES.map((s) => <option key={s} value={s}>{t(`odometer.src.${s}`)}</option>)}
            </select>
          </label>
          <label>{t('common.notes')}
            <input value={notes} onChange={(e) => setNotes(e.target.value)} />
          </label>
          <div className="wide form-actions">
            <button className="primary" type="submit">{t('odometer.add')}</button>
            <span className="hint">{t('odometer.appendOnly')}</span>
          </div>
        </form>
      )}
      {error && <p className="error">{error}</p>}

      <div className="card">
        {logs.length === 0 ? <p className="muted">{t('common.empty')}</p> : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>{t('odometer.recordDate')}</th><th>{t('odometer.value')}</th>
                  <th>{t('odometer.source')}</th><th>{t('common.notes')}</th>
                </tr>
              </thead>
              <tbody>
                {logs.map((l) => (
                  <tr key={l.id}>
                    <td>{l.record_date}</td>
                    <td>{l.odometer.toLocaleString()} km</td>
                    <td>{t(`odometer.src.${l.source}`)}</td>
                    <td>{l.notes ?? ''}</td>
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
