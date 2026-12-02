import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import {
  overviewApi,
  type InsuranceGroup,
  type VehicleOverviewResponse,
} from '../api'
import { useI18n } from '../i18n'
import { daysText } from './Overview'

const GROUP_ORDER: InsuranceGroup[] = ['compulsory', 'commercial', 'unknown']

/** 单车状态详情（spec 车辆状态总览 3.x）：六区展示，各区跳转原始记录页。 */
export default function VehicleOverview() {
  const { id } = useParams<{ id: string }>()
  const { t } = useI18n()
  const [d, setD] = useState<VehicleOverviewResponse | null>(null)
  const [error, setError] = useState(false)

  useEffect(() => {
    if (!id) return
    overviewApi.detail(id).then(setD).catch(() => setError(true))
  }, [id])

  if (error) return <p className="error">{t('error.network')}</p>
  if (!d) return <p className="muted">{t('common.loading')}</p>

  const c = d.card
  const money = (cents: number | null | undefined) =>
    cents == null ? null : (cents / 100).toLocaleString(undefined,
      { minimumFractionDigits: 2 })
  const faultCount = d.open_faults.length

  return (
    <div>
      <p className="muted"><Link to="/">← {t('overview.back')}</Link></p>
      <h1>
        {c.display_name || t('overview.unnamed')}
        {c.plate_no && <span className="muted"> · {c.plate_no}</span>}
        {' '}<span className={`badge st-${c.status}`}>{t(`status.${c.status}`)}</span>
      </h1>

      <div className="card">
        <h2>{t('overview.basic.title')}</h2>
        <p className="muted">
          {t('vehicles.brand')}：{c.brand || t('common.notFilled')}
          {' · '}{t('vehicles.model')}：{c.model || t('common.notFilled')}
          {' · '}{t('vehicles.plateNo')}：{c.plate_no ?? t('common.notFilled')}
        </p>
        <p className="muted">
          {t('overview.odometer')}：
          {c.odometer
            ? `${c.odometer.value.toLocaleString()}（${c.odometer.updated_at}）`
            : t('overview.unknown')}
        </p>
      </div>

      <div className="card">
        <h2>
          {t('overview.insurance.title')}
          {' '}<Link to="/insurance">{t('overview.goto')}</Link>
        </h2>
        {GROUP_ORDER.map((g) => {
          const grp = d.insurance_groups[g]
          return (
            <div key={g}>
              <p>
                <strong>{t(`overview.group.${g}`)}</strong>
                {' '}<span className="muted">[{t(`overview.state.${grp.state}`)}]</span>
              </p>
              {grp.policies.length === 0 ? (
                <p className="muted">{t('common.empty')}</p>
              ) : (
                <ul className="reminder-list">
                  {grp.policies.map((p) => (
                    <li key={p.id} className={p.days < 0 ? 'row-overdue' : ''}>
                      {p.coverage}
                      {p.company && <span className="muted"> · {p.company}</span>}
                      <span className="muted"> · {p.start_date} ~ {p.end_date}</span>
                      {' · '}{daysText(p.days, t)}
                      {p.premium_cents != null &&
                        <span className="muted"> · {money(p.premium_cents)}</span>}
                      {p.basis === 'price' &&
                        <span className="muted"> · {t('overview.basis.price')}</span>}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )
        })}
      </div>

      <div className="card">
        <h2>
          {t('overview.maint.title')}
          {' '}<Link to="/maintenance">{t('overview.goto')}</Link>
        </h2>
        {c.last_maintenance ? (
          <p className="muted">
            {t('overview.maint.last')}：{c.last_maintenance.record_date}
            {c.last_maintenance.item && ` · ${c.last_maintenance.item}`}
            {c.last_maintenance.odometer != null &&
              ` · ${c.last_maintenance.odometer.toLocaleString()}`}
            {c.last_maintenance.amount_cents != null &&
              ` · ${money(c.last_maintenance.amount_cents)}`}
          </p>
        ) : (
          <p className="muted">{t('overview.maint.noRecord')}</p>
        )}
        {d.maintenance_rules.length === 0 ? (
          <p className="muted">{t('overview.state.not_set')}</p>
        ) : (
          <ul className="reminder-list">
            {d.maintenance_rules.map((r) => (
              <li key={r.rule_id} className={r.state === 'overdue' ? 'row-overdue' : ''}>
                {r.item}
                <span className="muted">
                  {' · '}{r.interval_days != null
                    ? t('overview.maint.everyDays').replace('{n}', String(r.interval_days))
                    : t('overview.maint.noDays')}
                  {r.interval_km != null &&
                    ' / ' + t('overview.maint.everyKm').replace('{n}', r.interval_km.toLocaleString())}
                </span>
                {r.state === 'no_anchor' ? (
                  <span className="muted"> · {t('overview.state.no_anchor')}</span>
                ) : (
                  <span className="muted">
                    {r.due_date && <> · {daysText(r.remaining_days, t)}</>}
                    {r.due_odometer != null &&
                      <> · {t('overview.dueOdometer').replace('{n}', r.due_odometer.toLocaleString())}</>}
                    {r.remaining_km != null &&
                      <> · {t('overview.kmLeft').replace('{n}', r.remaining_km.toLocaleString())}</>}
                    {r.state === 'no_data' && <> · {t('overview.state.no_data')}</>}
                  </span>
                )}
                {' '}[{t(`overview.state.${r.state}`)}]
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="card">
        <h2>
          {t('overview.faults.title')}
          {' '}<Link to="/faults">{t('overview.goto')}</Link>
        </h2>
        {faultCount === 0 ? (
          <p className="muted">{t('overview.faults.none')}</p>
        ) : (
          <ul className="reminder-list">
            {d.open_faults.map((f) => (
              <li key={f.id}>
                {f.symptom}
                <span className="muted">
                  {' · '}{f.found_date}
                  {f.severity && ` · ${t(`overview.severity.${f.severity}`)}`}
                  {' · '}{t(`faults.st.${f.status}`)}
                </span>
                {f.notes && <span className="muted"> · {f.notes}</span>}
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="card">
        <h2>
          {t('overview.inspection.title')}
          {' '}<Link to="/inspection">{t('overview.goto')}</Link>
        </h2>
        {d.inspection.latest == null ? (
          <p className="muted">{t('overview.state.none')}</p>
        ) : (
          <p className="muted">
            {t('overview.inspection.last')}：{d.inspection.latest.inspect_date}
            {d.inspection.latest.next_date
              ? <> · {t('overview.inspection.next')}：{d.inspection.latest.next_date}
                  {' · '}{daysText(d.inspection.remaining_days, t)}</>
              : <> · {t('overview.unknown')}</>}
          </p>
        )}
      </div>

      <div className="card">
        <h2>{t('overview.activity')}</h2>
        {d.activity.length === 0 ? (
          <p className="muted">{t('common.empty')}</p>
        ) : (
          <ul className="reminder-list">
            {d.activity.map((a, i) => (
              <li key={`${a.type}-${i}`}>
                <span className="muted">{a.date.slice(0, 10)}</span>
                {' '}<span className="badge">{t(`overview.activityType.${a.type}`)}</span>
                {' '}{a.title}
                {' '}<span className="muted">· <Link to={a.route}>{t('overview.goto')}</Link></span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}
