import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import {
  ApiError, COST_FIELDS, attachmentApi, readFileAsBase64, vehicleApi, type Vehicle,
} from '../api'
import { useI18n } from '../i18n'
import { notify } from '../notify'
import { useAuth, useIsMobile } from '../Layout'

const COST_LABELS: Record<string, string> = {
  base_price_cents: 'vehicles.basePrice',
  purchase_tax_cents: 'vehicles.purchaseTax',
  registration_fee_cents: 'vehicles.registrationFee',
  first_year_insurance_cents: 'vehicles.firstYearInsurance',
  options_accessories_cents: 'vehicles.optionsAccessories',
  loan_interest_cents: 'vehicles.loanInterest',
}

interface FormState {
  brand: string; model: string; year: string; trim: string
  plate_no: string; vin: string; power_type: string
  purchase_date: string; purchase_odometer: string; notes: string
  costs: Record<string, string>
}

const EMPTY: FormState = {
  brand: '', model: '', year: '', trim: '', plate_no: '', vin: '',
  power_type: 'gasoline', purchase_date: '', purchase_odometer: '', notes: '',
  costs: Object.fromEntries(COST_FIELDS.map((f) => [f, ''])),
}

function toInt(v: string): number | null | undefined {
  if (v.trim() === '') return null
  const n = Number(v)
  if (!Number.isInteger(n)) return undefined
  return n
}

// 空字符串 -> null；非法或负数 -> undefined（触发校验错误）
function toCents(v: string): number | null | undefined {
  if (v.trim() === '') return null
  const n = Number(v)
  if (!Number.isFinite(n) || n < 0) return undefined
  return Math.round(n * 100)
}

export default function VehicleForm({ mode }: { mode: 'new' | 'edit' }) {
  const { id } = useParams()
  const nav = useNavigate()
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const isMobile = useIsMobile()
  const [form, setForm] = useState<FormState>(EMPTY)
  const [photoId, setPhotoId] = useState<string | null>(null)
  const [fields, setFields] = useState<Record<string, string>>({})
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (mode === 'edit' && id) {
      vehicleApi.get(id).then((v: Vehicle) => {
        setForm({
          brand: v.brand, model: v.model,
          year: v.year?.toString() ?? '', trim: v.trim ?? '',
          plate_no: v.plate_no ?? '', vin: v.vin ?? '',
          power_type: v.power_type, purchase_date: v.purchase_date ?? '',
          purchase_odometer: v.purchase_odometer?.toString() ?? '',
          notes: v.notes ?? '',
          costs: Object.fromEntries(
            COST_FIELDS.map((f) => [f, v[f] === null ? '' : (v[f]! / 100).toString()]),
          ),
        })
        setPhotoId(v.photo_attachment_id)
      }).catch(() => notify('err', t('error.network')))
    }
  }, [mode, id])  // eslint-disable-line react-hooks/exhaustive-deps

  const set = (k: keyof FormState) =>
    (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) =>
      setForm({ ...form, [k]: e.target.value })

  const setCost = (f: string) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm({ ...form, costs: { ...form.costs, [f]: e.target.value } })

  const uploadPhoto = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    try {
      const att = await attachmentApi.upload(
        file.name, 'vehicles', file.type || null, await readFileAsBase64(file))
      setPhotoId(att.id)
    } catch {
      notify('err', t('error.network'))
    }
  }

  const submit = async (ev: React.FormEvent) => {
    ev.preventDefault()
    if (submitting) return
    setFields({})
    const year = toInt(form.year)
    const odo = toInt(form.purchase_odometer)
    const invalid: Record<string, string> = {}
    if (year === undefined) invalid.year = 'invalid'
    if (odo === undefined) invalid.purchase_odometer = 'invalid'
    const costValues: Record<string, number | null> = {}
    for (const f of COST_FIELDS) {
      const c = toCents(form.costs[f])
      if (c === undefined) invalid[f] = 'invalid'
      else costValues[f] = c
    }
    if (Object.keys(invalid).length) return setFields(invalid)

    setSubmitting(true)
    try {
      const body = {
        brand: form.brand, model: form.model, power_type: form.power_type,
        year, trim: form.trim || null, plate_no: form.plate_no || null,
        vin: form.vin || null, purchase_date: form.purchase_date || null,
        purchase_odometer: odo, ...costValues,
        photo_attachment_id: photoId, notes: form.notes || null,
      }
      const saved = mode === 'new' ? await vehicleApi.create(body) : await vehicleApi.update(id!, body)
      notify('ok', t('notify.saved'))
      nav(`/vehicles/${saved.id}`)
    } catch (e) {
      if (e instanceof ApiError) {
        if (e.fields) setFields(e.fields)
        else notify('err', t(`error.${e.code}`) !== `error.${e.code}` ? t(`error.${e.code}`) : e.code)
      } else notify('err', t('error.network'))
    } finally {
      setSubmitting(false)
    }
  }

  const err = (k: string) => (fields[k] ? <span className="error"> {fields[k]}</span> : null)

  // 移动端只读：无论是否设密码，手机端一律不渲染编辑表单（PC 端行为不变）
  if (isMobile) {
    return (
      <div>
        <h1>{mode === 'new' ? t('vehicles.add') : t('vehicles.edit')}</h1>
        <div className="card">
          <p className="muted">{t('mobile.readonly')}</p>
          <Link to="/vehicles"><button>{t('common.back')}</button></Link>
        </div>
      </div>
    )
  }

  // 编辑权限收口：直链访问新增/编辑页面时无权限则拦截（安全边界在后端，此为体验层）
  if (!canEdit) {
    return (
      <div>
        <h1>{mode === 'new' ? t('vehicles.add') : t('vehicles.edit')}</h1>
        <div className="card">
          <p className="error">{t('error.unauthorized')}</p>
          <Link to="/vehicles"><button>{t('common.back')}</button></Link>
        </div>
      </div>
    )
  }

  return (
    <div>
      <h1>{mode === 'new' ? t('vehicles.add') : t('vehicles.edit')}</h1>
      <form className="card form-grid" onSubmit={submit}>
        <label>{t('vehicles.brand')} *<input value={form.brand} onChange={set('brand')} />{err('brand')}</label>
        <label>{t('vehicles.model')} *<input value={form.model} onChange={set('model')} />{err('model')}</label>
        <label>{t('vehicles.year')}<input type="number" value={form.year} onChange={set('year')} />{err('year')}</label>
        <label>{t('vehicles.trim')}<input value={form.trim} onChange={set('trim')} /></label>
        <label>{t('vehicles.plateNo')}<input value={form.plate_no} onChange={set('plate_no')} /></label>
        <label>{t('vehicles.vin')}<input value={form.vin} onChange={set('vin')} />{err('vin')}</label>
        <label>{t('vehicles.powerType')}
          <select value={form.power_type} onChange={set('power_type')}>
            {['gasoline', 'diesel', 'ev', 'phev', 'hybrid', 'other'].map((p) => (
              <option key={p} value={p}>{t(`power.${p}`)}</option>
            ))}
          </select>
        </label>
        <label>{t('vehicles.purchaseDate')}<input type="date" value={form.purchase_date} onChange={set('purchase_date')} />{err('purchase_date')}</label>
        <label>{t('vehicles.purchaseOdometer')}<input type="number" value={form.purchase_odometer} onChange={set('purchase_odometer')} />{err('purchase_odometer')}</label>

        {COST_FIELDS.map((f) => (
          <label key={f}>{t(COST_LABELS[f])}
            {f === 'base_price_cents' && <span className="hint">{t('vehicles.basePriceHint')}</span>}
            <input type="number" step="0.01" min="0" value={form.costs[f]} onChange={setCost(f)} />{err(f)}
          </label>
        ))}

        <label>{t('vehicles.photo')}<span className="hint">{t('vehicles.photoUploadFirst')}</span>
          <input type="file" accept="image/*" onChange={uploadPhoto} />
          {photoId && <span className="ok">✓ {photoId.slice(0, 8)}…</span>}
        </label>
        <label className="wide">{t('common.notes')}<textarea rows={3} value={form.notes} onChange={set('notes')} /></label>
        <div className="wide form-actions">
          <button className="primary" type="submit" disabled={submitting}>{t('common.save')}</button>
          <Link to={mode === 'edit' && id ? `/vehicles/${id}` : '/vehicles'}><button type="button" disabled={submitting}>{t('common.cancel')}</button></Link>
        </div>
      </form>
    </div>
  )
}
