import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { vehicleApi, type Vehicle } from '../api'
import { useAuth } from '../Layout'
import { useI18n } from '../i18n'

export default function Vehicles() {
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const [vehicles, setVehicles] = useState<Vehicle[]>([])
  const [showArchived, setShowArchived] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const load = () => {
    setLoading(true)
    setError('')
    vehicleApi.list(showArchived)
      .then(setVehicles)
      .catch(() => setError(t('error.network')))
      .finally(() => setLoading(false))
  }
  useEffect(load, [showArchived])

  return (
    <div>
      <div className="page-head">
        <h1>{t('vehicles.title')}</h1>
        <div className="head-actions">
          <button onClick={() => setShowArchived(!showArchived)}>
            {showArchived ? t('vehicles.hideArchived') : t('vehicles.includeArchived')}
          </button>
          {canEdit && <Link className="btn primary edit-only" to="/vehicles/new">{t('vehicles.add')}</Link>}
        </div>
      </div>
      {error ? <p className="error">{error}</p> : loading ? <p>{t('common.loading')}</p> : vehicles.length === 0 ? (
        <p className="muted">{t('common.empty')}</p>
      ) : (
        <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th>{t('vehicles.brand')}</th><th>{t('vehicles.model')}</th>
              <th>{t('vehicles.year')}</th><th>{t('vehicles.powerType')}</th>
              <th>{t('vehicles.plateNo')}</th><th>{t('vehicles.status')}</th>
              <th>{t('common.actions')}</th>
            </tr>
          </thead>
          <tbody>
            {vehicles.map((v) => (
              <tr key={v.id}>
                <td>{v.brand}</td>
                <td><Link to={`/vehicles/${v.id}`}>{v.model}</Link></td>
                <td>{v.year ?? t('common.notFilled')}</td>
                <td>{t(`power.${v.power_type}`)}</td>
                <td>{v.plate_no ?? t('common.notFilled')}</td>
                <td><span className={`badge st-${v.status}`}>{t(`status.${v.status}`)}</span></td>
                <td>
                  <Link to={`/vehicles/${v.id}`}>{t('common.view')}</Link>
                  {canEdit && <> <Link className="edit-only" to={`/vehicles/${v.id}/edit`}>{t('common.edit')}</Link></>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      )}
    </div>
  )
}
