import { useCallback, useEffect, useState } from 'react'
import {
  ApiError, attachmentApi, faultsApi, readFileAsBase64, vehicleApi,
  type FaultRecord, type Vehicle,
} from '../api'
import { useI18n } from '../i18n'
import { useAuth } from '../Layout'
import { notify } from '../notify'

function localToday(): string {
  const n = new Date()
  const p = (x: number) => String(x).padStart(2, '0')
  return `${n.getFullYear()}-${p(n.getMonth() + 1)}-${p(n.getDate())}`
}

const SEVERITIES = ['low', 'medium', 'high', 'critical'] as const
const STATUSES = ['pending', 'suspended', 'scheduled', 'repairing', 'resolved', 'wontfix'] as const

export default function Faults() {
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const today = localToday()
  const [vehicles, setVehicles] = useState<Vehicle[]>([])
  const [vid, setVid] = useState('')
  const [faults, setFaults] = useState<FaultRecord[]>([])
  const [date, setDate] = useState(today)
  const [odo, setOdo] = useState('')
  const [symptom, setSymptom] = useState('')
  const [diag, setDiag] = useState('')
  const [severity, setSeverity] = useState<(typeof SEVERITIES)[number]>('medium')
  const [affects, setAffects] = useState(false)
  const [expected, setExpected] = useState('')
  const [notes, setNotes] = useState('')
  const [attachmentId, setAttachmentId] = useState<string | null>(null)
  const [attachmentName, setAttachmentName] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    vehicleApi.list().then((list) => {
      setVehicles(list)
      if (list.length) setVid(list[0].id)
    }).catch(() => setError(t('error.network')))
  }, [t])

  const load = useCallback(() => {
    if (!vid) return
    faultsApi.list(vid).then(setFaults).catch(() => setError(t('error.network')))
  }, [vid, t])
  useEffect(load, [load])

  const safetyRelevant = (f: FaultRecord) =>
    f.severity === 'high' || f.severity === 'critical' || f.affects_driving === 1

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!vid) return
    let odometer: number | null = null
    if (odo.trim() !== '') {
      const v = Number(odo)
      if (!Number.isInteger(v) || v < 0) { notify('err', t('error.validation')); return }
      odometer = v
    }
    try {
      await faultsApi.create(vid, {
        found_date: date, odometer, symptom: symptom.trim(),
        initial_diagnosis: diag.trim() || null, severity,
        affects_driving: affects,
        expected_date: expected || null,
        notes: notes.trim() || null, attachment_id: attachmentId,
      })
      notify('ok', t('notify.saved'))
      setOdo(''); setSymptom(''); setDiag(''); setExpected('')
      setNotes(''); setAttachmentId(null); setAttachmentName(''); setAffects(false)
      load()
    } catch (err) {
      notify('err', err instanceof ApiError ? err.code : t('error.network'))
    }
  }

  const setExpectedFor = async (fid: string, value: string) => {
    try {
      await faultsApi.setExpected(vid, fid, faults.find((f) => f.id === fid)?.status ?? 'pending', value === '' ? null : value)
      load()
    } catch {
      notify('err', t('error.network'))
    }
  }

  const setStatus = async (fid: string, status: string) => {
    try {
      await faultsApi.setStatus(vid, fid, status)
      load()
    } catch {
      notify('err', t('error.network'))
    }
  }

  return (
    <div>
      <h1>{t('faults.title')}</h1>
      <div className="card">
        <label>{t('vehicles.title')}
          <select value={vid} onChange={(e) => {
            setVid(e.target.value); setAttachmentId(null); setAttachmentName('')
          }}>
            {vehicles.map((v) => <option key={v.id} value={v.id}>{v.brand} {v.model}</option>)}
          </select>
        </label>
      </div>

      {canEdit && (
        <form className="card form-grid edit-only" onSubmit={submit}>
          <label>{t('faults.foundDate')}
            <input type="date" value={date} max={today} onChange={(e) => setDate(e.target.value)} />
          </label>
          <label>{t('faults.symptom')} *
            <input value={symptom} onChange={(e) => setSymptom(e.target.value)} required />
          </label>
          <label>{t('faults.odometer')}
            <input type="number" min="0" value={odo} onChange={(e) => setOdo(e.target.value)}
              placeholder={t('common.optional')} />
          </label>
          <label>{t('faults.diagnosis')}
            <input value={diag} onChange={(e) => setDiag(e.target.value)} />
          </label>
          <label>{t('faults.severity')}
            <select value={severity} onChange={(e) => setSeverity(e.target.value as typeof severity)}>
              {SEVERITIES.map((s) => <option key={s} value={s}>{t(`faults.sev.${s}`)}</option>)}
            </select>
          </label>
          <label>{t('faults.expected')}
            <input type="date" value={expected} onChange={(e) => setExpected(e.target.value)} />
          </label>
          <label className="checkbox">
            <input type="checkbox" checked={affects} onChange={(e) => setAffects(e.target.checked)} />
            {t('faults.affectsDriving')}
          </label>
          <label>{t('faults.evidence')}
            <input type="file" onChange={async (e) => {
              const f = e.target.files?.[0]
              e.target.value = ''
              if (!f) return
              try {
                const b64 = await readFileAsBase64(f)
                const att = await attachmentApi.upload(f.name, 'faults', f.type || null, b64)
                setAttachmentId(att.id); setAttachmentName(f.name)
              } catch { notify('err', t('error.network')) }
            }} />
          </label>
          {attachmentName && <span className="hint">{t('faults.attached')}: {attachmentName}</span>}
          <label>{t('common.notes')}
            <input value={notes} onChange={(e) => setNotes(e.target.value)} />
          </label>
          {(severity === 'high' || severity === 'critical' || affects) && (
            <div className="wide hint warning-banner">{t('faults.safetyWarning')}</div>
          )}
          <div className="wide form-actions">
            <button className="primary" type="submit">{t('faults.add')}</button>
          </div>
        </form>
      )}
      {error && <p className="error">{error}</p>}

      <div className="card">
        {faults.length === 0 ? <p className="muted">{t('common.empty')}</p> : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>{t('faults.foundDate')}</th><th>{t('faults.symptom')}</th>
                  <th>{t('faults.severity')}</th><th>{t('faults.status')}</th>
                  <th>{t('faults.expected')}</th><th>{t('common.notes')}</th>
                </tr>
              </thead>
              <tbody>
                {faults.map((f) => (
                  <tr key={f.id} className={safetyRelevant(f) ? 'row-safety' : ''}>
                    <td>{f.found_date}</td>
                    <td>
                      {f.symptom}
                      {f.affects_driving === 1 && <span className="tag">{t('faults.affectsDriving')}</span>}
                    </td>
                    <td>{t(`faults.sev.${f.severity}`)}</td>
                    <td>
                      {canEdit ? (
                        <select value={f.status} onChange={(e) => setStatus(f.id, e.target.value)}>
                          {STATUSES.map((s) => <option key={s} value={s}>{t(`faults.st.${s}`)}</option>)}
                        </select>
                      ) : t(`faults.st.${f.status}`)}
                    </td>
                    <td>
                      {canEdit ? (
                        <span className="inline-edit">
                          <input type="date" value={f.expected_date ?? ''}
                            onChange={(e) => setExpectedFor(f.id, e.target.value)} />
                        </span>
                      ) : (f.expected_date ?? '')}
                    </td>
                    <td>{f.notes ?? ''}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {faults.some((f) => f.status === 'suspended' && safetyRelevant(f)) && (
          <p className="warning-banner">{t('faults.suspendedWarning')}</p>
        )}
      </div>
    </div>
  )
}
