import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { remindersApi, type Reminder, type ReminderSource } from '../api'
import { useI18n } from '../i18n'
import { useAuth } from '../Layout'
import { notify } from '../notify'

const SOURCE_ROUTE: Record<ReminderSource, string> = {
  maintenance: '/maintenance',
  fault: '/faults',
  insurance: '/insurance',
  inspection: '/inspection',
}

export function dueText(r: Reminder, t: (k: string) => string): string {
  if (r.due_date) {
    const days = Math.ceil(
      (new Date(r.due_date + 'T00:00:00').getTime() - Date.now()) / 86400000)
    if (r.overdue || days <= 0) return `${t('reminders.overdue')} (${r.due_date})`
    const inDays = t('reminders.inDays').replace('{days}', String(days))
    return `${r.due_date} · ${inDays}`
  }
  if (r.due_odometer != null) {
    return `${t('reminders.dueOdometer')}: ${r.due_odometer.toLocaleString()} km`
  }
  return t('common.notFilled')
}

/** 提醒列表页：四类到期项 + 已读/延后/已完成状态机（spec 十七章）。 */
export default function Reminders() {
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const [list, setList] = useState<Reminder[]>([])
  const [error, setError] = useState(false)
  const [snoozeFor, setSnoozeFor] = useState<string | null>(null)
  const [snoozeDate, setSnoozeDate] = useState('')

  const refresh = () =>
    remindersApi.list().then(setList).catch(() => setError(true))

  useEffect(() => { refresh() }, [])  // eslint-disable-line react-hooks/exhaustive-deps

  const act = async (id: string, body: { status: string; snooze_until?: string }) => {
    try {
      await remindersApi.update(id, body)
      setSnoozeFor(null)
      notify('ok', t('notify.saved'))
      refresh()
    } catch {
      notify('err', t('error.unknown'))
    }
  }

  return (
    <div>
      <h1>{t('reminders.title')}</h1>
      <div className="card">
        {error ? <p className="error">{t('error.network')}</p>
          : list.length === 0 ? <p className="muted">{t('reminders.empty')}</p>
          : (
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>{t('reminders.type')}</th>
                    <th>{t('reminders.item')}</th>
                    <th>{t('reminders.due')}</th>
                    <th>{t('reminders.status')}</th>
                    {canEdit && <th>{t('common.actions')}</th>}
                  </tr>
                </thead>
                <tbody>
                  {list.map((r) => (
                    <tr key={r.id} className={r.overdue ? 'row-overdue' : ''}>
                      <td><span className={`badge src-${r.source_type}`}>
                        {t(`reminders.src.${r.source_type}`)}
                      </span></td>
                      <td><Link to={SOURCE_ROUTE[r.source_type]}>{r.item_label}</Link></td>
                      <td>{dueText(r, t)}</td>
                      <td><span className={`badge rm-${r.status}`}>
                        {t(`reminders.st.${r.status}`)}
                        {r.status === 'snoozed' && r.snooze_until ? ` → ${r.snooze_until}` : ''}
                      </span></td>
                      {canEdit && (
                        <td className="row-actions">
                          {r.status !== 'read' && (
                            <button onClick={() => act(r.id, { status: 'read' })}>
                              {t('reminders.markRead')}
                            </button>
                          )}
                          {snoozeFor === r.id ? (
                            <span className="snooze-form">
                              <input type="date" value={snoozeDate}
                                min={new Date().toISOString().slice(0, 10)}
                                onChange={(e) => setSnoozeDate(e.target.value)} />
                              <button disabled={!snoozeDate}
                                onClick={() => act(r.id, { status: 'snoozed', snooze_until: snoozeDate })}>
                                {t('common.save')}
                              </button>
                              <button onClick={() => setSnoozeFor(null)}>
                                {t('common.cancel')}
                              </button>
                            </span>
                          ) : (
                            <button onClick={() => {
                              setSnoozeFor(r.id)
                              setSnoozeDate(new Date(Date.now() + 7 * 86400000)
                                .toISOString().slice(0, 10))
                            }}>
                              {t('reminders.snooze')}
                            </button>
                          )}
                          <button onClick={() => act(r.id, { status: 'done' })}>
                            {t('reminders.done')}
                          </button>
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
