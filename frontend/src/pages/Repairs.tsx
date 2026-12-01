import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError, attachmentApi, faultsApi, repairsApi, readFileAsBase64, vehicleApi,
  type FaultRecord, type RepairRecord, type Vehicle,
} from '../api'
import { useI18n } from '../i18n'
import { useAuth } from '../Layout'
import { notify } from '../notify'

function localToday(): string {
  const n = new Date()
  const p = (x: number) => String(x).padStart(2, '0')
  return `${n.getFullYear()}-${p(n.getMonth() + 1)}-${p(n.getDate())}`
}

function fmtAmount(cents: number | null): string {
  if (cents === null) return ''
  return (cents / 100).toLocaleString(undefined, { minimumFractionDigits: 2 })
}

export default function Repairs() {
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const today = localToday()
  const [vehicles, setVehicles] = useState<Vehicle[]>([])
  const [vid, setVid] = useState('')
  const [repairs, setRepairs] = useState<RepairRecord[]>([])
  const [faults, setFaults] = useState<FaultRecord[]>([])
  const [date, setDate] = useState(today)
  const [odo, setOdo] = useState('')
  const [item, setItem] = useState('')
  const [amount, setAmount] = useState('')
  const [result, setResult] = useState('')
  const [resolved, setResolved] = useState(true)
  const [recurred, setRecurred] = useState(false)
  const [selFaults, setSelFaults] = useState<Set<string>>(new Set())
  const [notes, setNotes] = useState('')
  const [attachmentId, setAttachmentId] = useState<string | null>(null)
  const [attachmentName, setAttachmentName] = useState('')
  const [error, setError] = useState('')
  // 竞态防护：递增 generation token。A→B→A 场景下 vid 会回到旧值，
  // 仅靠车辆 ID 判断会失效；token 单调递增可确保旧请求必然失效。
  const genRef = useRef(0)

  useEffect(() => {
    vehicleApi.list().then((list) => {
      setVehicles(list)
      if (list.length) setVid(list[0].id)
    }).catch(() => setError(t('error.network')))
  }, [t])

  // 车辆切换竞态保护：旧请求返回时 cancelled=true，结果直接丢弃，
  // 避免旧车辆数据覆盖新车辆。
  useEffect(() => {
    if (!vid) return
    const g = genRef.current
    repairsApi.list(vid).then((r) => {
      if (g === genRef.current) setRepairs(r)
    }).catch(() => { if (g === genRef.current) setError(t('error.network')) })
    faultsApi.list(vid).then((f) => {
      if (g === genRef.current) setFaults(f)
    }).catch(() => {})
  }, [vid, t])

  const load = useCallback(() => {
    const g = genRef.current
    repairsApi.list(vid).then((r) => {
      if (g === genRef.current) setRepairs(r)
    }).catch(() => { if (g === genRef.current) setError(t('error.network')) })
    faultsApi.list(vid).then((f) => {
      if (g === genRef.current) setFaults(f)
    }).catch(() => {})
  }, [vid, t])

  const toggleFault = (fid: string) => {
    setSelFaults((prev) => {
      const next = new Set(prev)
      if (next.has(fid)) next.delete(fid); else next.add(fid)
      return next
    })
  }

  const resetForm = () => {
    setDate(today)  // 切车时日期一并重置为当天（本地日期）
    setOdo(''); setItem(''); setAmount(''); setResult(''); setNotes('')
    setResolved(true); setRecurred(false); setSelFaults(new Set())
    setAttachmentId(null); setAttachmentName('')
  }

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!vid) return
    const g = genRef.current  // 竞态标记：仅当无切换发生才刷新与重置
    let odometer: number | null = null
    if (odo.trim() !== '') {
      const v = Number(odo)
      if (!Number.isInteger(v) || v < 0) { notify('err', t('error.validation')); return }
      odometer = v
    }
    let amountCents: number | null = null
    if (amount.trim() !== '') {
      const yuan = Number(amount)
      if (!Number.isFinite(yuan) || yuan < 0) { notify('err', t('error.validation')); return }
      amountCents = Math.round(yuan * 100)
    }
    try {
      await repairsApi.create(vid, {
        repair_date: date, odometer, item: item.trim(),
        amount_cents: amountCents, result: result.trim() || null,
        resolved, recurred, fault_ids: [...selFaults],
        notes: notes.trim() || null, attachment_id: attachmentId,
      })
      if (g !== genRef.current) return  // 提交期间已切车：不刷新不重置
      notify('ok', t('notify.saved'))
      resetForm()
      load()
    } catch (err) {
      if (g !== genRef.current) return  // 切车后不显示旧车错误提示
      notify('err', err instanceof ApiError ? err.code : t('error.network'))
    }
  }

  return (
    <div>
      <h1>{t('repairs.title')}</h1>
      <div className="card">
        <label>{t('vehicles.title')}
          <select value={vid} onChange={(e) => {
            genRef.current += 1
            setVid(e.target.value); resetForm()
          }}>
            {vehicles.map((v) => <option key={v.id} value={v.id}>{v.brand} {v.model}</option>)}
          </select>
        </label>
      </div>

      {canEdit && (
        <form className="card form-grid edit-only" onSubmit={submit}>
          <label>{t('repairs.date')}
            <input type="date" value={date} max={today} onChange={(e) => setDate(e.target.value)} />
          </label>
          <label>{t('repairs.item')} *
            <input value={item} onChange={(e) => setItem(e.target.value)} required />
          </label>
          <label>{t('repairs.odometer')}
            <input type="number" min="0" value={odo} onChange={(e) => setOdo(e.target.value)}
              placeholder={t('common.optional')} />
          </label>
          <label>{t('repairs.amount')}
            <input type="number" min="0" step="0.01" value={amount}
              onChange={(e) => setAmount(e.target.value)} placeholder={t('common.optional')} />
          </label>
          <label>{t('repairs.result')}
            <input value={result} onChange={(e) => setResult(e.target.value)} />
          </label>
          <label className="checkbox">
            <input type="checkbox" checked={resolved} onChange={(e) => setResolved(e.target.checked)} />
            {t('repairs.resolved')}
          </label>
          <label className="checkbox">
            <input type="checkbox" checked={recurred} onChange={(e) => setRecurred(e.target.checked)} />
            {t('repairs.recurred')}
          </label>
          <label>{t('repairs.receipt')}
            <input type="file" onChange={async (e) => {
              const f = e.target.files?.[0]
              e.target.value = ''
              if (!f) return
              const g = genRef.current
              try {
                const b64 = await readFileAsBase64(f)
                const att = await attachmentApi.upload(f.name, 'repairs', f.type || null, b64)
                if (g !== genRef.current) {
                  // 上传期间已切车：附件成孤儿，尝试清理（后端引用守卫兜底）
                  attachmentApi.remove(att.id).catch(() => {})
                  return
                }
                setAttachmentId(att.id); setAttachmentName(f.name)
              } catch {
                if (g === genRef.current) notify('err', t('error.network'))
              }
            }} />
          </label>
          {attachmentName && <span className="hint">{t('repairs.attached')}: {attachmentName}</span>}
          <label>{t('common.notes')}
            <input value={notes} onChange={(e) => setNotes(e.target.value)} />
          </label>
          {faults.length > 0 && (
            <fieldset className="wide fault-picker">
              <legend>{t('repairs.linkedFaults')}</legend>
              {faults.map((f) => (
                <label key={f.id} className="checkbox">
                  <input type="checkbox" checked={selFaults.has(f.id)}
                    onChange={() => toggleFault(f.id)} />
                  {f.found_date} · {f.symptom}
                </label>
              ))}
            </fieldset>
          )}
          <div className="wide form-actions">
            <button className="primary" type="submit">{t('repairs.add')}</button>
          </div>
        </form>
      )}
      {error && <p className="error">{error}</p>}

      <div className="card">
        {repairs.length === 0 ? <p className="muted">{t('common.empty')}</p> : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>{t('repairs.date')}</th><th>{t('repairs.item')}</th>
                  <th>{t('repairs.amount')}</th><th>{t('repairs.result')}</th>
                  <th>{t('repairs.flags')}</th><th>{t('repairs.linkedFaults')}</th>
                  <th>{t('common.notes')}</th>
                </tr>
              </thead>
              <tbody>
                {repairs.map((r) => (
                  <tr key={r.id} className={r.recurred === 1 ? 'row-safety' : ''}>
                    <td>{r.repair_date}</td>
                    <td>{r.item}</td>
                    <td>{fmtAmount(r.amount_cents)}</td>
                    <td>{r.result ?? ''}</td>
                    <td>
                      {r.resolved === 1 ? t('repairs.resolved') : t('repairs.unresolved')}
                      {r.recurred === 1 && <span className="tag">{t('repairs.recurred')}</span>}
                    </td>
                    <td>{r.fault_ids.length
                      ? r.fault_ids.map((fid) => {
                          const f = faults.find((x) => x.id === fid)
                          return f ? <div key={fid}>{f.symptom}</div> : null
                        })
                      : ''}</td>
                    <td>{r.notes ?? ''}</td>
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
