import { useEffect, useState, type CSSProperties } from 'react'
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

const TIER_CLASS: Record<TierState, string> = {
  none: 'state-muted', unknown: 'state-muted', not_set: 'state-muted',
  no_anchor: 'state-muted', no_data: 'state-muted', ok: 'state-good',
  due_90: 'state-warn', due_30: 'state-warn', overdue: 'state-bad',
}

export function daysText(days: number | null, t: (k: string) => string): string {
  if (days === null) return t('overview.unknown')
  if (days < 0) return t('overview.daysExpired').replace('{n}', String(-days))
  if (days === 0) return t('overview.daysToday')
  return t('overview.daysLeft').replace('{n}', String(days))
}

export default function Overview() {
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const [data, setData] = useState<OverviewResponse | null>(null)
  const [error, setError] = useState(false)

  useEffect(() => { overviewApi.list().then(setData).catch(() => setError(true)) }, [])

  if (error) return <div className="dashboard-message error">{t('error.network')}</div>
  if (!data) return <div className="dashboard-message muted">{t('common.loading')}</div>

  const active = data.vehicles.filter((v) => v.status === 'active')
  const archived = data.vehicles.filter((v) => v.status !== 'active')
  const openFaults = data.vehicles.reduce((sum, v) => sum + v.open_fault_count, 0)
  const criticalAlerts = data.alerts.filter((a) => a.priority <= 2).length
  const overallGood = active.filter((v) => v.overall === 'ok').length

  return (
    <div className="dashboard">
      <section className="dashboard-hero">
        <div className="hero-copy">
          <div className="eyebrow">{t('common.appName')} <span> / </span> {t('overview.title')}</div>
          <h1>{t('overview.title')}</h1>
          <p>{data.today}</p>
        </div>
        <div className="hero-art" aria-hidden="true">
          <div className="hero-orbit orbit-one" />
          <div className="hero-orbit orbit-two" />
          <img className="hero-car-img" src="/assets/hero-car.png" alt="" />
          <div className="hero-road" />
        </div>
        <div className="hero-index"><span>01</span><i /></div>
      </section>

      <section className="dashboard-kpis" aria-label="Vehicle summary">
        <div className="kpi-card">
          <span className="kpi-icon kpi-blue">▣</span>
          <div><span className="kpi-label">{t('home.currentVehicles')}</span>
            <strong>{active.length}</strong><small>{t('overview.vehicles.active')}</small></div>
          <span className="kpi-arrow">↗</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-icon kpi-amber">◷</span>
          <div><span className="kpi-label">{t('home.reminders')}</span>
            <strong>{data.alerts.length}</strong><small>{criticalAlerts > 0 ? `${criticalAlerts} · ${t('overview.alerts')}` : t('overview.alerts')}</small></div>
          <span className="kpi-arrow">↗</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-icon kpi-red">!</span>
          <div><span className="kpi-label">{t('overview.faults.open')}</span>
            <strong>{openFaults}</strong><small>{t('overview.faults.title')}</small></div>
          <span className="kpi-arrow">↗</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-icon kpi-green">✓</span>
          <div><span className="kpi-label">{t('overview.overall.ok')}</span>
            <strong>{overallGood}<em> / {active.length}</em></strong><small>{t('overview.vehicles.active')}</small></div>
          <span className="kpi-arrow">↗</span>
        </div>
      </section>

      <section className="dashboard-section">
        <div className="section-heading">
          <div><span className="section-kicker">YOUR GARAGE</span><h2>{t('overview.vehicles.active')} <span>{active.length}</span></h2></div>
          <Link className="section-link" to="/vehicles">{t('overview.goto')} <span>↗</span></Link>
        </div>
        {data.vehicles.length === 0 ? (
          <div className="empty-state">
            <div className="empty-mark">MG</div><p>{t('overview.noVehicles')}</p>
            {canEdit && <Link className="button-primary" to="/vehicles/new">{t('vehicles.add')} ↗</Link>}
          </div>
        ) : (
          <div className={`vehicle-grid cols-${Math.min(active.length, 4)}`}>
            {active.map((v) => <VehicleCard key={v.id} v={v} t={t} />)}
          </div>
        )}
      </section>

      <section className="dashboard-lower">
        <div className="dashboard-panel alert-panel">
          <div className="panel-heading">
            <div><span className="section-kicker">ATTENTION</span><h2>{t('overview.alerts')} <span className="panel-count">{data.alerts.length}</span></h2></div>
            <Link className="section-link" to="/reminders">{t('overview.goto')} ↗</Link>
          </div>
          {data.alerts.length === 0 ? (
            <div className="panel-empty"><span className="empty-check">✓</span><p>{t('overview.alerts.empty')}</p></div>
          ) : (
            <ul className="dashboard-alert-list">
              {data.alerts.map((a, i) => (
                <li key={`${a.vehicle_id}-${a.kind}-${a.label}-${i}`} className={a.priority <= 2 ? 'alert-critical' : ''}>
                  <span className="alert-marker" />
                  <div className="alert-copy">
                    <strong>{t(`overview.alert.${a.kind}`)}</strong>
                    <span><Link to={`/overview/${a.vehicle_id}`}>{a.vehicle_name}</Link>
                      {a.kind === 'fault_open' ? ` · ${t('overview.alert.faultCount').replace('{n}', String(a.count ?? 0))}` : a.label ? ` · ${a.label}` : ''}</span>
                  </div>
                  <div className="alert-due">{a.days !== null ? daysText(a.days, t) : t('overview.unknown')}
                    <Link to={a.route}>↗</Link></div>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="dashboard-panel status-panel">
          <div className="panel-heading">
            <div><span className="section-kicker">FLEET STATUS</span><h2>{t('overview.title')}</h2></div>
          </div>
          <div className="status-summary">
            <div className="status-ring" style={{ '--status-pct': `${active.length ? overallGood / active.length * 100 : 0}%` } as CSSProperties}>
              <div><strong>{active.length ? Math.round(overallGood / active.length * 100) : 0}<small>%</small></strong><span>{t('overview.overall.ok')}</span></div>
            </div>
            <div className="status-legend">
              <div><i className="legend-good" /><span>{t('overview.overall.ok')}</span><strong>{overallGood}</strong></div>
              <div><i className="legend-warn" /><span>{t('overview.overall.attention')}</span><strong>{active.filter(v => v.overall !== 'ok').length}</strong></div>
              <div><i className="legend-muted" /><span>{t('overview.vehicles.disposed')}</span><strong>{archived.length}</strong></div>
            </div>
          </div>
          <p className="status-footnote">{t('overview.unknown')}：{t('error.notFilledNote')}</p>
        </div>
      </section>

      {archived.length > 0 && (
        <section className="dashboard-section archived-section">
          <div className="section-heading">
            <div><span className="section-kicker">ARCHIVE</span><h2>{t('overview.vehicles.disposed')} <span>{archived.length}</span></h2></div>
            <Link className="section-link" to="/vehicles">{t('overview.goto')} ↗</Link>
          </div>
          <div className="vehicle-grid">{archived.map(v => <VehicleCard key={v.id} v={v} t={t} />)}</div>
        </section>
      )}
    </div>
  )
}

function brandLogo(brand: string | null): string | null {
  const b = (brand || '').toLowerCase()
  if (/buick|别克/.test(b)) return '/assets/brands/buick.png'
  if (/maxus|大通/.test(b)) return '/assets/brands/maxus.png'
  return null
}

function VehicleCard({ v, t }: { v: OverviewVehicleCard; t: (k: string) => string }) {
  const m = v.maintenance
  const ins = v.insurance
  const insp = v.inspection
  const overallClass = v.overall === 'ok' ? 'good' : v.overall === 'attention' ? 'bad' : 'warn'
  return (
    <article className="vehicle-card">
      <div className="vehicle-card-top">
        {brandLogo(v.brand) ? (
          <img className="vehicle-logo" src={brandLogo(v.brand)!} alt={v.brand} />
        ) : (
          <div className="vehicle-monogram">{(v.brand || v.display_name || 'V').slice(0, 1).toUpperCase()}</div>
        )}
        <span className={`vehicle-state state-${overallClass}`}>{t(`overview.overall.${v.overall as OverallState}`)}</span>
      </div>
      <div className="vehicle-title">
        <div><h3>{v.display_name || t('overview.unnamed')}</h3><p>{v.brand} {v.model}</p></div>
        <Link to={`/overview/${v.id}`} aria-label={`${v.display_name} details`}>↗</Link>
      </div>
      <div className="vehicle-mileage">
        <span>{t('overview.odometer')}</span>
        <strong>{v.odometer ? v.odometer.value.toLocaleString() : t('overview.unknown')} <small>{v.odometer ? 'km' : ''}</small></strong>
        {v.plate_no && <span className="vehicle-plate">{v.plate_no}</span>}
      </div>
      <div className="vehicle-health-lines">
        <div><span>{t('overview.maint.title')}</span><strong className={TIER_CLASS[m.state as TierState]}>{t(`overview.state.${m.state as TierState}`)}</strong></div>
        <div><span>{t('overview.insurance.title')}</span><strong className={TIER_CLASS[ins.state as TierState]}>{t(`overview.state.${ins.state as TierState}`)}</strong></div>
        <div><span>{t('overview.inspection.title')}</span><strong className={TIER_CLASS[insp.state as TierState]}>{t(`overview.state.${insp.state as TierState}`)}</strong></div>
      </div>
      <div className="vehicle-detail-lines">
        <div>
          <span>{t('overview.maint.title')}</span>
          <span>
            {m.next?.remaining_days != null && daysText(m.next.remaining_days, t)}
            {m.next?.remaining_days != null && m.next.remaining_km != null && ' · '}
            {m.next?.remaining_km != null && t('overview.kmLeft').replace('{n}', m.next.remaining_km.toLocaleString())}
            {m.next?.remaining_days == null && m.next?.remaining_km == null && t('overview.unknown')}
          </span>
        </div>
        <div>
          <span>{t('overview.insurance.title')}</span>
          <span>
            {(['compulsory', 'commercial'] as const).map((g) => {
              const e = ins.earliest[g]
              return (
                <span key={g} className={e && e.days < 0 ? 'state-bad' : ''}>
                  {t(`overview.group.${g}`)}{e ? daysText(e.days, t) : t('overview.notRecorded')}{' '}
                </span>
              )
            })}
            {ins.earliest.unknown &&
              <span>{t('overview.group.unknown')} {daysText(ins.earliest.unknown.days, t)}</span>}
          </span>
        </div>
        <div>
          <span>{t('overview.inspection.title')}</span>
          <span className={insp.remaining_days != null && insp.remaining_days < 0 ? 'state-bad' : ''}>
            {insp.remaining_days != null ? daysText(insp.remaining_days, t) : t('overview.unknown')}
          </span>
        </div>
      </div>
      <div className="vehicle-card-bottom">
        <span>{t('overview.faults.open')}</span>
        <strong className={v.open_fault_count ? 'state-bad' : 'state-good'}>{v.open_fault_count}</strong>
        <Link to={`/overview/${v.id}`}>{t('overview.goto')} ↗</Link>
      </div>
    </article>
  )
}
