import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { remindersApi, vehicleApi, type Reminder, type Vehicle } from '../api'
import { useI18n } from '../i18n'
import { useAuth } from '../Layout'
import { dueText } from './Reminders'

/** 首页：当前车辆列表 + 待处理提醒（spec 十八章）。无装饰、无未实现模块占位。 */
export default function Home() {
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const [vehicles, setVehicles] = useState<Vehicle[]>([])
  const [reminders, setReminders] = useState<Reminder[]>([])
  const [error, setError] = useState(false)

  useEffect(() => {
    vehicleApi.list().then(setVehicles).catch(() => setError(true))
    remindersApi.list().then(setReminders).catch(() => {})
  }, [])

  const actionable = reminders.filter((r) => r.status !== 'snoozed')

  return (
    <div>
      <h1>{t('home.title')}</h1>
      <div className="card">
        <h2>{t('home.reminders')}（{actionable.length}）</h2>
        {actionable.length === 0 ? (
          <p className="muted">{t('reminders.empty')}</p>
        ) : (
          <ul className="reminder-list">
            {actionable.slice(0, 5).map((r) => (
              <li key={r.id} className={r.overdue ? 'row-overdue' : ''}>
                <span className={`badge src-${r.source_type}`}>
                  {t(`reminders.src.${r.source_type}`)}
                </span>{' '}
                {r.item_label} · {dueText(r, t)}
              </li>
            ))}
          </ul>
        )}
        {reminders.length > 0 && <p><Link to="/reminders">{t('reminders.manage')}</Link></p>}
      </div>
      <div className="card">
        <h2>{t('home.currentVehicles')}（{vehicles.length}）</h2>
        {error ? <p className="error">{t('error.network')}</p> : vehicles.length === 0 ? (
          <p className="muted">
            {t('home.noVehicles')}
            {canEdit && <> · <Link to="/vehicles/new">{t('vehicles.add')}</Link></>}
          </p>
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr><th>{t('vehicles.brand')}</th><th>{t('vehicles.model')}</th><th>{t('vehicles.plateNo')}</th><th>{t('vehicles.status')}</th></tr>
              </thead>
              <tbody>
                {vehicles.map((v) => (
                  <tr key={v.id}>
                    <td>{v.brand}</td>
                    <td><Link to={`/vehicles/${v.id}`}>{v.model}</Link></td>
                    <td>{v.plate_no ?? t('common.notFilled')}</td>
                    <td><span className={`badge st-${v.status}`}>{t(`status.${v.status}`)}</span></td>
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
