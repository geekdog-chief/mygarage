import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { vehicleApi, type Vehicle } from '../api'
import { useI18n } from '../i18n'
import { useAuth } from '../Layout'

/** 首页：实用型管理入口。只有当前车辆列表，无装饰、无未实现模块占位。 */
export default function Home() {
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const [vehicles, setVehicles] = useState<Vehicle[]>([])
  const [error, setError] = useState(false)

  useEffect(() => {
    vehicleApi.list().then(setVehicles).catch(() => setError(true))
  }, [])

  return (
    <div>
      <h1>{t('home.title')}</h1>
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
