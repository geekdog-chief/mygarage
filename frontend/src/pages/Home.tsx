import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { attachmentApi, remindersApi, transactionApi, vehicleApi, type Attachment, type Reminder, type Vehicle } from '../api'
import { useI18n } from '../i18n'
import { useAuth } from '../Layout'
import { dueText } from './Reminders'

/** 首页四要素（spec 十八章）：当前车辆、年度支出、待处理提醒、最近记录。 */
export default function Home() {
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const [vehicles, setVehicles] = useState<Vehicle[]>([])
  const [reminders, setReminders] = useState<Reminder[]>([])
  const [yearExpense, setYearExpense] = useState<number | null>(null)
  const [recentAttachments, setRecentAttachments] = useState<Attachment[]>([])
  const [error, setError] = useState(false)

  useEffect(() => {
    vehicleApi.list().then(setVehicles).catch(() => setError(true))
    remindersApi.list().then(setReminders).catch(() => {})
    transactionApi.summary().then((s) => {
      const y = new Date().getFullYear()
      const row = s.by_year.find((r) => Number(r.year) === y)
      setYearExpense(row ? row.expense_cents : 0)
    }).catch(() => {})
    attachmentApi.list().then((list) =>
      setRecentAttachments(list.slice(0, 5))).catch(() => {})
  }, [])

  const actionable = reminders.filter((r) => r.status !== 'snoozed')
  const recentVehicles = [...vehicles]
    .sort((a, b) => (b.created_at ?? '').localeCompare(a.created_at ?? ''))
    .slice(0, 5)

  return (
    <div>
      <h1>{t('home.title')}</h1>
      <div className="card">
        <h2>{t('home.yearSpend')}</h2>
        {yearExpense === null ? <p className="muted">{t('common.loading')}</p> : (
          <p className="big-number">
            {(yearExpense / 100).toLocaleString(undefined, { minimumFractionDigits: 2 })}
          </p>
        )}
      </div>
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
      <div className="card">
        <h2>{t('home.recentVehicles')}</h2>
        {recentVehicles.length === 0 ? <p className="muted">{t('common.empty')}</p> : (
          <ul className="reminder-list">
            {recentVehicles.map((v) => (
              <li key={v.id}>
                <Link to={`/vehicles/${v.id}`}>{v.brand} {v.model}</Link>
                <span className="muted"> · {v.created_at?.slice(0, 10) ?? ''}</span>
              </li>
            ))}
          </ul>
        )}
        <h2>{t('home.recentAttachments')}</h2>
        {recentAttachments.length === 0 ? <p className="muted">{t('common.empty')}</p> : (
          <ul className="reminder-list">
            {recentAttachments.map((a) => (
              <li key={a.id}>
                <Link to="/attachments">{a.original_name}</Link>
                <span className="muted"> · {a.created_at.slice(0, 10)}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}
