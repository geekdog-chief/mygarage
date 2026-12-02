import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import {
  ApiError, attachmentApi, odometerApi, purchaseCostSummary, vehicleApi, type Vehicle,
} from '../api'
import { useI18n } from '../i18n'
import { useAuth } from '../Layout'
import type { Depreciation } from '../api'
import { notify } from '../notify'
import { downloadCanvas, renderVehicleCard } from '../share'

function yuan(cents: number | null): string {
  if (cents === null) return '—'
  return (cents / 100).toFixed(2)
}

const COST_ROWS: Array<[keyof Vehicle, string]> = [
  ['base_price_cents', 'vehicles.basePrice'],
  ['purchase_tax_cents', 'vehicles.purchaseTax'],
  ['registration_fee_cents', 'vehicles.registrationFee'],
  ['first_year_insurance_cents', 'vehicles.firstYearInsurance'],
  ['options_accessories_cents', 'vehicles.optionsAccessories'],
  ['loan_interest_cents', 'vehicles.loanInterest'],
]

export default function VehicleDetail() {
  const { id } = useParams()
  const nav = useNavigate()
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const [vehicle, setVehicle] = useState<Vehicle | null>(null)
  const [currentOdo, setCurrentOdo] = useState<number | null>(null)
  const [dep, setDep] = useState<Depreciation | null>(null)
  const [error, setError] = useState<string>('')

  const load = useCallback(() => {
    if (!id) return
    vehicleApi.get(id).then(setVehicle).catch((e: ApiError) => setError(e.code))
    fetch(`/api/vehicles/${id}/depreciation`).then((r) =>
      r.ok ? r.json().then(setDep) : setDep(null)).catch(() => setDep(null))
    odometerApi.current(id).then((r) => {
      setCurrentOdo(r.current ? r.current.odometer : null)
    }).catch(() => {})
  }, [id])
  useEffect(load, [load])

  if (error) return <p className="error">{error}</p>
  if (!vehicle) return <p>{t('common.loading')}</p>

  const summary = purchaseCostSummary(vehicle)

  const run = async (fn: () => Promise<unknown>, okMsg: string) => {
    try {
      await fn()
      notify('ok', okMsg)
      load()
    } catch (e) {
      notify('err', e instanceof ApiError ? t(`error.${e.code}`) !== `error.${e.code}` ? t(`error.${e.code}`) : e.code : t('error.network'))
    }
  }

  const exportCard = () => {
    try {
      const canvas = renderVehicleCard(vehicle!, t, {
        power: t(`power.${vehicle!.power_type}`),
        status: t(`status.${vehicle!.status}`),
      })
      downloadCanvas(canvas, `mygarage-${vehicle!.brand}-${vehicle!.model}.png`)
    } catch {
      notify('err', t('error.unknown'))
    }
  }

  const doDelete = () => {
    if (!window.confirm(t('vehicles.deleteConfirm'))) return
    run(async () => { await vehicleApi.remove(vehicle.id); nav('/vehicles') }, t('notify.deleted'))
  }
  const doStatus = (status: string) => run(() => vehicleApi.setStatus(vehicle.id, status), t('notify.statusChanged'))
  const doUnlinkPhoto = () => {
    if (!window.confirm(t('vehicles.unlinkConfirm'))) return
    run(() => vehicleApi.update(vehicle.id, { photo_attachment_id: null }), t('notify.unlinked'))
  }

  return (
    <div>
      <div className="page-head">
        <h1>{t('vehicles.detail')}</h1>
        <div className="head-actions">
          <button onClick={exportCard}>{t('share.export')}</button>
          {canEdit && (
            <>
            <Link to={`/vehicles/${vehicle.id}/edit`}><button>{t('common.edit')}</button></Link>
            {vehicle.status === 'active'
              ? <button onClick={() => doStatus('removed')}>{t('vehicles.archive')}</button>
              : <button onClick={() => doStatus('active')}>{t('vehicles.restore')}</button>}
            {vehicle.photo_attachment_id && (
              <button onClick={doUnlinkPhoto}>{t('vehicles.unlinkPhoto')}</button>
            )}
            <button className="danger" onClick={doDelete}>{t('vehicles.deleteForever')}</button>
            </>
          )}
        </div>
      </div>

      {vehicle.photo_attachment_id && (
        <div className="card">
          <img className="vehicle-photo" src={attachmentApi.fileUrl(vehicle.photo_attachment_id)} alt="vehicle" />
        </div>
      )}

      <div className="card">
        <table className="kv">
          <tbody>
            <tr><th>{t('vehicles.brand')}</th><td>{vehicle.brand}</td></tr>
            <tr><th>{t('vehicles.model')}</th><td>{vehicle.model}</td></tr>
            <tr><th>{t('vehicles.year')}</th><td>{vehicle.year ?? t('common.notFilled')}</td></tr>
            <tr><th>{t('vehicles.trim')}</th><td>{vehicle.trim ?? t('common.notFilled')}</td></tr>
            <tr><th>{t('vehicles.plateNo')}</th><td>{vehicle.plate_no ?? t('common.notFilled')}</td></tr>
            <tr><th>{t('vehicles.vin')}</th><td>{vehicle.vin ?? t('common.notFilled')}</td></tr>
            <tr><th>{t('vehicles.powerType')}</th><td>{t(`power.${vehicle.power_type}`)}</td></tr>
            <tr><th>{t('vehicles.purchaseDate')}</th><td>{vehicle.purchase_date ?? t('common.notFilled')}</td></tr>
            <tr><th>{t('vehicles.purchaseOdometer')}</th><td>{vehicle.purchase_odometer ?? t('common.notFilled')}</td></tr>
            <tr><th>{t('odometer.current')}</th><td>{currentOdo !== null ? `${currentOdo.toLocaleString()} km` : t('common.notFilled')}</td></tr>
            <tr><th>{t('vehicles.createdAt')}</th><td>{vehicle.created_at}</td></tr>
            {(vehicle.status === 'sold' || vehicle.status === 'scrapped') && (
              <tr><th>{t('vehicles.disposedAt')}</th><td>{vehicle.disposed_at ?? t('common.notFilled')}</td></tr>
            )}
            <tr><th>{t('common.notes')}</th><td>{vehicle.notes ?? t('common.notFilled')}</td></tr>
          </tbody>
        </table>
      </div>

      <div className="card">
        <h2>{t('vehicles.costSummary')}</h2>
        <table className="kv">
          <tbody>
            {COST_ROWS.map(([field, label]) => (
              <tr key={field}>
                <th>{t(label)}</th>
                <td title={t('error.notFilledNote')}>{yuan(vehicle[field] as number | null)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className={summary.complete ? 'ok' : 'muted'}>
          {t('vehicles.knownSum')}：{yuan(summary.knownSum)} 元 ·{' '}
          {t('vehicles.unknownCount').replace('{n}', String(summary.unknownCount))} ·{' '}
          {summary.complete ? t('vehicles.completeYes') : t('vehicles.completeNo')}
        </p>
      </div>
      <div className="card">
        <h2>{t('depreciation.title')}</h2>
        {dep ? (
          <table className="kv"><tbody>
            <tr><th>{t('depreciation.cost')}</th><td>{yuan(dep.purchase_cost_cents)} 元</td></tr>
            <tr><th>{t('depreciation.depreciated')}</th>
              <td>{yuan(dep.depreciated_cents)} 元（{t('depreciation.held')} {dep.held_months}/{dep.useful_months} {t('depreciation.months')}）</td></tr>
            <tr><th>{t('depreciation.value')}</th><td>{yuan(dep.estimated_value_cents)} 元</td></tr>
            <tr><th>{t('depreciation.monthly')}</th><td>{yuan(dep.monthly_depreciation_cents)} 元</td></tr>
          </tbody></table>
        ) : (
          <p className="muted">{t('depreciation.insufficient')}</p>
        )}
      </div>
    </div>
  )
}
