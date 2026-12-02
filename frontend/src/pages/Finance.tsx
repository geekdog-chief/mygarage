import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError, transactionApi, vehicleApi, type Transaction, type Vehicle,
} from '../api'
import { useI18n } from '../i18n'
import { useAuth } from '../Layout'
import { notify } from '../notify'

function localToday(): string {
  const n = new Date()
  const p = (x: number) => String(x).padStart(2, '0')
  return `${n.getFullYear()}-${p(n.getMonth() + 1)}-${p(n.getDate())}`
}

function fmt(cents: number): string {
  return (cents / 100).toLocaleString(undefined, { minimumFractionDigits: 2 })
}

const EXPENSE_CATS = ['purchase', 'energy', 'maintenance', 'repair',
  'insurance', 'inspection', 'misc', 'other']
const INCOME_CATS = ['sale', 'scrap', 'other_income']

interface Summary {
  by_year: { year: string; expense_cents: number; income_cents: number }[]
  by_category: { category: string; expense_cents: number; income_cents: number }[]
  by_vehicle: { vehicle_id: string; expense_cents: number; income_cents: number }[]
  lifecycle: { expense_cents: number; income_cents: number; net_cents: number }
  coverage: {
    txn_count: number; first_date: string | null; last_date: string | null
    incomplete: boolean; missing_purchase_vehicle_ids: string[]
    vehicles_with_unknown_cost_fields: number
  }
}

export default function Finance() {
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const today = localToday()
  const [vehicles, setVehicles] = useState<Vehicle[]>([])
  const [vid, setVid] = useState('')
  const [txns, setTxns] = useState<Transaction[]>([])
  const [summary, setSummary] = useState<Summary | null>(null)
  const [date, setDate] = useState(today)
  const [direction, setDirection] = useState<'expense' | 'income'>('expense')
  const [category, setCategory] = useState('misc')
  const [amount, setAmount] = useState('')
  const [notes, setNotes] = useState('')
  const [error, setError] = useState('')
  const genRef = useRef(0)

  const cats = direction === 'expense' ? EXPENSE_CATS : INCOME_CATS

  useEffect(() => {
    vehicleApi.list(true).then((list) => {
      setVehicles(list)
      if (list.length) setVid(list[0].id)
    }).catch(() => setError(t('error.network')))
  }, [t])

  const load = useCallback(() => {
    const g = genRef.current
    transactionApi.list(vid || undefined).then((x) => {
      if (g === genRef.current) setTxns(x)
    }).catch(() => { if (g === genRef.current) setError(t('error.network')) })
    transactionApi.summary().then((s) => {
      if (g === genRef.current) setSummary(s)
    }).catch(() => {})
  }, [vid, t])
  useEffect(load, [load])

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!vid) return
    const g = genRef.current
    const yuan = Number(amount)
    if (!Number.isFinite(yuan) || yuan <= 0) { notify('err', t('error.validation')); return }
    try {
      await transactionApi.create({
        vehicle_id: vid, txn_date: date, direction, category,
        amount_cents: Math.round(yuan * 100), notes: notes.trim() || null,
      })
      if (g !== genRef.current) return
      notify('ok', t('notify.saved'))
      setAmount(''); setNotes('')
      load()
    } catch (err) {
      if (g !== genRef.current) return
      notify('err', err instanceof ApiError ? err.code : t('error.network'))
    }
  }

  return (
    <div>
      <h1>{t('finance.title')}</h1>

      {summary && (
        <div className="card">
          <h3>{t('finance.lifecycle')}</h3>
          <p>{t('finance.totalExpense')}: {fmt(summary.lifecycle.expense_cents)}　
             {t('finance.totalIncome')}: {fmt(summary.lifecycle.income_cents)}　
             <strong>{t('finance.netCost')}: {fmt(summary.lifecycle.net_cents)}</strong></p>
          <p className="hint">{t('finance.coverage')} {summary.coverage.txn_count} 笔
            （{summary.coverage.first_date ?? '-'} ~ {summary.coverage.last_date ?? '-'}）
            {t('finance.coverageNote')}</p>
          {summary.coverage.incomplete && (
            <p className="error">{t('finance.incompleteHint').replace('{n}', String(summary.coverage.missing_purchase_vehicle_ids.length + summary.coverage.vehicles_with_unknown_cost_fields))}</p>
          )}
        </div>
      )}

      {summary && summary.by_year.length > 0 && (
        <div className="card">
          <h3>{t('finance.byYear')}</h3>
          <div className="table-scroll"><table>
            <thead><tr><th>{t('finance.year')}</th><th>{t('finance.expense')}</th><th>{t('finance.income')}</th></tr></thead>
            <tbody>{summary.by_year.map((y) => (
              <tr key={y.year}><td>{y.year}</td>
                <td>{fmt(y.expense_cents)}</td><td>{fmt(y.income_cents)}</td></tr>
            ))}</tbody>
          </table></div>
        </div>
      )}

      {summary && summary.by_category.length > 0 && (
        <div className="card">
          <h3>{t('finance.byCategory')}</h3>
          <div className="table-scroll"><table>
            <thead><tr><th>{t('finance.category')}</th><th>{t('finance.expense')}</th><th>{t('finance.income')}</th></tr></thead>
            <tbody>{summary.by_category.map((c) => (
              <tr key={c.category}><td>{t(`finance.cat.${c.category}`)}</td>
                <td>{c.expense_cents ? fmt(c.expense_cents) : ''}</td>
                <td>{c.income_cents ? fmt(c.income_cents) : ''}</td></tr>
            ))}</tbody>
          </table></div>
        </div>
      )}

      <div className="card">
        <label>{t('vehicles.title')}
          <select value={vid} onChange={(e) => { genRef.current += 1; setVid(e.target.value) }}>
            {vehicles.map((v) => (
              <option key={v.id} value={v.id}>{v.brand} {v.model}</option>
            ))}
          </select>
        </label>
      </div>

      {canEdit && (
        <form className="card form-grid edit-only" onSubmit={submit}>
          <label>{t('finance.date')}
            <input type="date" value={date} max={today} onChange={(e) => setDate(e.target.value)} />
          </label>
          <label>{t('finance.direction')}
            <select value={direction} onChange={(e) => {
              const d = e.target.value as 'expense' | 'income'
              setDirection(d)
              setCategory(d === 'expense' ? 'misc' : 'other_income')
            }}>
              <option value="expense">{t('finance.expense')}</option>
              <option value="income">{t('finance.income')}</option>
            </select>
          </label>
          <label>{t('finance.category')}
            <select value={category} onChange={(e) => setCategory(e.target.value)}>
              {cats.map((c) => <option key={c} value={c}>{t(`finance.cat.${c}`)}</option>)}
            </select>
          </label>
          <label>{t('finance.amount')}
            <input type="number" min="0" step="0.01" value={amount}
              onChange={(e) => setAmount(e.target.value)} required />
          </label>
          <label>{t('common.notes')}
            <input value={notes} onChange={(e) => setNotes(e.target.value)} />
          </label>
          <div className="wide form-actions">
            <button className="primary" type="submit">{t('finance.add')}</button>
            <span className="hint">{t('finance.autoNote')}</span>
          </div>
        </form>
      )}
      {error && <p className="error">{error}</p>}

      <div className="card">
        <h3>{t('finance.txnList')}</h3>
        {txns.length === 0 ? <p className="muted">{t('common.empty')}</p> : (
          <div className="table-scroll"><table>
            <thead><tr><th>{t('finance.date')}</th><th>{t('finance.category')}</th>
              <th>{t('finance.direction')}</th><th>{t('finance.amount')}</th><th>{t('common.notes')}</th></tr></thead>
            <tbody>{txns.map((x) => (
              <tr key={x.id} className={x.direction === 'income' ? 'row-income' : ''}>
                <td>{x.txn_date}</td>
                <td>{t(`finance.cat.${x.category}`)}{x.ref_table ? ' 🔗' : ''}</td>
                <td>{x.direction === 'expense' ? t('finance.expense') : t('finance.income')}</td>
                <td>{fmt(x.amount_cents)}</td>
                <td>{x.notes ?? ''}</td>
              </tr>
            ))}</tbody>
          </table></div>
        )}
      </div>
    </div>
  )
}
