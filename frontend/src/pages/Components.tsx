import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError, componentsApi, maintenanceApi, repairsApi, vehicleApi,
  type ComponentRecord, type MaintenanceRecord, type RepairRecord, type Vehicle,
} from '../api'
import { useI18n } from '../i18n'
import { useAuth } from '../Layout'
import { notify } from '../notify'

function fmtAmount(cents: number | null): string {
  if (cents === null) return ''
  return (cents / 100).toLocaleString(undefined, { minimumFractionDigits: 2 })
}

export default function Components() {
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const [vehicles, setVehicles] = useState<Vehicle[]>([])
  const [vid, setVid] = useState('')
  const [comps, setComps] = useState<ComponentRecord[]>([])
  const [repairs, setRepairs] = useState<RepairRecord[]>([])
  const [maints, setMaints] = useState<MaintenanceRecord[]>([])
  const [name, setName] = useState('')
  const [brand, setBrand] = useState('')
  const [model, setModel] = useState('')
  const [position, setPosition] = useState('')
  const [price, setPrice] = useState('')
  const [channel, setChannel] = useState('')
  const [warranty, setWarranty] = useState('')
  const [notes, setNotes] = useState('')
  const [sourceKind, setSourceKind] = useState<'repair' | 'maintenance'>('repair')
  const [sourceId, setSourceId] = useState('')
  const [error, setError] = useState('')
  // 竞态防护：递增 generation token。切车即递增；异步完成时 token 不匹配
  // 则丢弃结果——可防 A→B→A 切换后旧请求被误认为有效（vidRef 比较做不到）。
  const genRef = useRef(0)

  useEffect(() => {
    vehicleApi.list().then((list) => {
      setVehicles(list)
      if (list.length) setVid(list[0].id)
    }).catch(() => setError(t('error.network')))
  }, [t])

  useEffect(() => {
    if (!vid) return
    const g = genRef.current
    Promise.all([
      componentsApi.list(vid),
      repairsApi.list(vid),
      maintenanceApi.list(vid),
    ]).then(([c, r, m]) => {
      if (g !== genRef.current) return
      setComps(c); setRepairs(r); setMaints(m)
      // 新车辆来源加载完成后再设默认来源；无来源记录则保持为空
      const list = sourceKind === 'repair' ? r : m
      setSourceId(list.length ? list[0].id : '')
    }).catch(() => { if (g === genRef.current) setError(t('error.network')) })
  }, [vid, t])  // eslint-disable-line react-hooks/exhaustive-deps

  const sources = sourceKind === 'repair'
    ? repairs.map((r) => ({ id: r.id, label: `${r.repair_date} · ${r.item}` }))
    : maints.map((m) => ({ id: m.id, label: `${m.record_date} · ${m.item}` }))

  const resetForm = () => {
    setName(''); setBrand(''); setModel(''); setPosition(''); setPrice('')
    setChannel(''); setWarranty(''); setNotes('')
  }

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!vid) return
    const g = genRef.current
    let unitPriceCents: number | null = null
    if (price.trim() !== '') {
      const yuan = Number(price)
      if (!Number.isFinite(yuan) || yuan < 0) { notify('err', t('error.validation')); return }
      unitPriceCents = Math.round(yuan * 100)
    }
    if (!sourceId) { notify('err', t('components.sourceRequired')); return }
    try {
      await componentsApi.create(vid, {
        name: name.trim(), brand: brand.trim() || null, model: model.trim() || null,
        part_position: position.trim() || null, unit_price_cents: unitPriceCents,
        purchase_channel: channel.trim() || null, warranty: warranty.trim() || null,
        notes: notes.trim() || null,
        repair_id: sourceKind === 'repair' ? sourceId : null,
        maintenance_id: sourceKind === 'maintenance' ? sourceId : null,
      })
      if (g !== genRef.current) return
      notify('ok', t('notify.saved'))
      resetForm()
      setSourceId('')
      const g2 = genRef.current
      componentsApi.list(vid).then((list) => {
        if (g2 === genRef.current) setComps(list)
      }).catch(() => {})
    } catch (err) {
      if (g !== genRef.current) return
      notify('err', err instanceof ApiError ? err.code : t('error.network'))
    }
  }

  return (
    <div>
      <h1>{t('components.title')}</h1>
      <div className="card">
        <label>{t('vehicles.title')}
          <select value={vid} onChange={(e) => {
            genRef.current += 1
            setVid(e.target.value)
            resetForm()
            setSourceId('')  // P2-3：旧车来源 ID 不留入新车表单
          }}>
            {vehicles.map((v) => <option key={v.id} value={v.id}>{v.brand} {v.model}</option>)}
          </select>
        </label>
      </div>

      {canEdit && (
        <form className="card form-grid edit-only" onSubmit={submit}>
          <label>{t('components.name')} *
            <input value={name} onChange={(e) => setName(e.target.value)} required />
          </label>
          <label>{t('components.brand')}
            <input value={brand} onChange={(e) => setBrand(e.target.value)} />
          </label>
          <label>{t('components.model')}
            <input value={model} onChange={(e) => setModel(e.target.value)} />
          </label>
          <label>{t('components.position')}
            <input value={position} onChange={(e) => setPosition(e.target.value)} />
          </label>
          <label>{t('components.price')}
            <input type="number" min="0" step="0.01" value={price}
              onChange={(e) => setPrice(e.target.value)} placeholder={t('common.optional')} />
          </label>
          <label>{t('components.channel')}
            <input value={channel} onChange={(e) => setChannel(e.target.value)} />
          </label>
          <label>{t('components.warranty')}
            <input value={warranty} onChange={(e) => setWarranty(e.target.value)} />
          </label>
          <label>{t('common.notes')}
            <input value={notes} onChange={(e) => setNotes(e.target.value)} />
          </label>
          <label>{t('components.sourceKind')}
            <select value={sourceKind} onChange={(e) => {
              const k = e.target.value as 'repair' | 'maintenance'
              setSourceKind(k)
              const list = k === 'repair' ? repairs : maints
              setSourceId(list.length ? list[0].id : '')
            }}>
              <option value="repair">{t('components.viaRepair')}</option>
              <option value="maintenance">{t('components.viaMaintenance')}</option>
            </select>
          </label>
          <label>{t('components.sourceRecord')}
            <select value={sourceId} onChange={(e) => setSourceId(e.target.value)}
              disabled={sources.length === 0}>
              {sources.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
            </select>
          </label>
          {sources.length === 0 && (
            <span className="hint wide">{t('components.noSource')}</span>
          )}
          <div className="wide form-actions">
            <button className="primary" type="submit">{t('components.add')}</button>
            <span className="hint">{t('components.noOrphan')}</span>
          </div>
        </form>
      )}
      {error && <p className="error">{error}</p>}

      <div className="card">
        {comps.length === 0 ? <p className="muted">{t('common.empty')}</p> : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>{t('components.name')}</th><th>{t('components.brand')}</th>
                  <th>{t('components.model')}</th><th>{t('components.position')}</th>
                  <th>{t('components.price')}</th><th>{t('components.channel')}</th>
                  <th>{t('components.warranty')}</th><th>{t('components.source')}</th>
                  <th>{t('common.notes')}</th>
                </tr>
              </thead>
              <tbody>
                {comps.map((c) => (
                  <tr key={c.id}>
                    <td>{c.name}</td>
                    <td>{c.brand ?? ''}</td>
                    <td>{c.model ?? ''}</td>
                    <td>{c.part_position ?? ''}</td>
                    <td>{fmtAmount(c.unit_price_cents)}</td>
                    <td>{c.purchase_channel ?? ''}</td>
                    <td>{c.warranty ?? ''}</td>
                    <td>{c.sources.map((s) => (
                      <div key={s.kind}>
                        {s.date} · {s.item}
                        {s.odometer !== null && s.odometer !== undefined
                          ? ` · ${s.odometer.toLocaleString()} km` : ''}
                      </div>
                    ))}</td>
                    <td>{c.notes ?? ''}</td>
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
