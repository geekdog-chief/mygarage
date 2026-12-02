import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  overviewApi,
  type OverallState,
  type OverviewResponse,
  type OverviewVehicleCard,
  type TierState,
} from '../api'
import { useI18n } from '../i18n'
import { useAuth } from '../Layout'

/** 剩余天数文本：负数=已过期，正数=剩余，null=未知（绝不渲染成正常）。 */
export function daysText(days: number | null, t: (k: string) => string): string {
  if (days === null) return t('overview.unknown')
  if (days < 0) return t('overview.daysExpired').replace('{n}', String(-days))
  if (days === 0) return t('overview.daysToday')
  return t('overview.daysLeft').replace('{n}', String(days))
}

const TIER_CLASS: Record<TierState, string> = {
  none: 'muted',
  unknown: 'muted',
  not_set: 'muted',
  no_anchor: 'muted',
  no_data: 'muted',
  ok: 'ok',
  due_90: '',
  due_30: '',
  overdue: 'row-overdue',
}

/** 全局首页（spec 车辆状态总览 2.x）：异常分级 + 全车辆状态卡片，只展示车辆。 */
export default function Overview() {
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const [data, setData] = useState<OverviewResponse | null>(null)
  const [error, setError] = useState(false)

  useEffect(() => {
    overviewApi.list().then(setData).catch(() => setError(true))
  }, [])

  if (error) return <p className="error">{t('error.network')}</p>
  if (!data) return <p className="muted">{t('common.loading')}</p>

  const active = data.vehicles.filter((v) => v.status === 'active')
  const disposed = data.vehicles.filter((v) => v.status !== 'active')

  return (
    <div>
      <h1>{t('overview.title')}</h1>

      <div className="card">
        <h2>{t('overview.alerts')}（{data.alerts.length}）</h2>
        {data.alerts.length === 0 ? (
          <p className="muted">{t('overview.alerts.empty')}</p>
        ) : (
          <ul className="reminder-list">
            {data.alerts.map((a, i) => (
              <li key={`${a.vehicle_id}-${a.kind}-${a.label}-${i}`}
                  className={a.priority <= 2 ? 'row-overdue' : ''}>
                <span className="badge">{t(`overview.alert.${a.kind}`)}</span>{' '}
                <Link to={`/overview/${a.vehicle_id}`}>{a.vehicle_name}</Link>
                {a.kind === 'fault_open'
                  ? <> · {t('overview.alert.faultCount').replace('{n}', String(a.count ?? 0))}</>
                  : a.kind.startsWith('inspection_')
                    ? null
                    : <> · {a.label}</>}
                {a.days !== null && <span className="muted"> · {daysText(a.days, t)}</span>}
                <span className="muted"> · <Link to={a.route}>{t('overview.goto')}</Link></span>
              </li>
            ))}
          </ul>
        )}
      </div>

      {data.vehicles.length === 0 ? (
        <div className="card">
          <p className="muted">
            {t('overview.noVehicles')}
            {canEdit && <> · <Link to="/vehicles/new">{t('vehicles.add')}</Link></>}
          </p>
        </div>
      ) : (
        <>
          <h2>{t('overview.vehicles.active')}（{active.length}）</h2>
          {active.map((v) => (
            <VehicleCard key={v.id} v={v} t={t} />
          ))}
          {disposed.length > 0 && (
            <>
              <h2>{t('overview.vehicles.disposed')}（{disposed.length}）</h2>
              {disposed.map((v) => (
                <VehicleCard key={v.id} v={v} t={t} />
              ))}
            </>
          )}
        </>
      )}
    </div>
  )
}

function VehicleCard({ v, t }: { v: OverviewVehicleCard; t: (k: string) => string }) {
  const m = v.maintenance
  const ins = v.insurance
  const insp = v.inspection
  return (
    <div className="card">
      <p>
        <Link to={`/overview/${v.id}`}><strong>{v.display_name || t('overview.unnamed')}</strong></Link>
        {v.plate_no && <span className="muted"> · {v.plate_no}</span>}
        {' '}<span className={`badge st-${v.status}`}>{t(`status.${v.status}`)}</span>
        {' '}<span className={`badge ${v.overall === 'ok' ? 'ok' : v.overall === 'attention' ? 'danger' : ''}`}>
          {t(`overview.overall.${v.overall as OverallState}`)}
        </span>
      </p>
      <p className="muted">
        {t('overview.odometer')}：
        {v.odometer
          ? `${v.odometer.value.toLocaleString()}（${v.odometer.updated_at}）`
          : t('overview.unknown')}
        {' · '}{t('overview.faults.open')}：
        {v.open_fault_count > 0 ? v.open_fault_count : t('overview.faults.none')}
      </p>
      <p className="muted">
        {t('overview.maint.title')}：
        <span className={TIER_CLASS[m.state as TierState]}>
          {t(`overview.state.${m.state as TierState}`)}
        </span>
        {m.next?.remaining_days != null &&
          <span className="muted"> · {daysText(m.next.remaining_days, t)}</span>}
        {m.next?.remaining_km != null &&
          <span className="muted"> · {t('overview.kmLeft').replace('{n}', m.next.remaining_km.toLocaleString())}</span>}
      </p>
      <p className="muted">
        {t('overview.insurance.title')}：
        <span className={TIER_CLASS[ins.state as TierState]}>
          {t(`overview.state.${ins.state as TierState}`)}
        </span>
        {(['compulsory', 'commercial'] as const).map((g) => {
          const e = ins.earliest[g]
          if (!e) return <span key={g}> · {t(`overview.group.${g}`)}{t('overview.notRecorded')}</span>
          return (
            <span key={g} className={e.days < 0 ? 'row-overdue' : 'muted'}>
              {' · '}{t(`overview.group.${g}`)} {daysText(e.days, t)}
            </span>
          )
        })}
        {ins.earliest.unknown &&
          <span className="muted"> · {t('overview.group.unknown')} {daysText(ins.earliest.unknown.days, t)}</span>}
        {' · '}{t('overview.inspection.title')}：
        <span className={TIER_CLASS[insp.state as TierState]}>
          {t(`overview.state.${insp.state as TierState}`)}
        </span>
        {insp.remaining_days != null &&
          <span className="muted"> · {daysText(insp.remaining_days, t)}</span>}
      </p>
    </div>
  )
}
