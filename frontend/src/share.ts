// 分享图生成：纯前端 Canvas 渲染 PNG，离线可用，不依赖后端新增组件。
// 用于对外展示车辆信息（任务书第四节的正确落地形态）。
import { purchaseCostSummary, type Vehicle } from './api'

const COLORS = {
  bg: '#1a1d21', panel: '#24282e', border: '#363c46',
  text: '#e6e8eb', muted: '#8a919c', accent: '#5b8def', ok: '#5aa66f',
}

function yuan(cents: number | null): string {
  return cents === null ? '—' : (cents / 100).toFixed(2)
}

export function renderVehicleCard(
  v: Vehicle,
  t: (k: string) => string,
  labels: Record<string, string>,
): HTMLCanvasElement {
  const W = 960
  const H = 1120
  const canvas = document.createElement('canvas')
  canvas.width = W
  canvas.height = H
  const ctx = canvas.getContext('2d')!

  const font = (size: number, weight = 400) =>
    `${weight} ${size}px "Segoe UI", "Microsoft YaHei", "PingFang SC", sans-serif`

  // 背景与卡片
  ctx.fillStyle = COLORS.bg
  ctx.fillRect(0, 0, W, H)
  ctx.fillStyle = COLORS.panel
  ctx.fillRect(40, 40, W - 80, H - 80)
  ctx.strokeStyle = COLORS.border
  ctx.strokeRect(40, 40, W - 80, H - 80)

  const L = 80, R = W - 80
  let y = 100

  // 头部
  ctx.fillStyle = COLORS.accent
  ctx.font = font(22, 600)
  ctx.fillText('MY GARAGE', L, y)
  ctx.fillStyle = COLORS.muted
  ctx.font = font(14)
  ctx.textAlign = 'right'
  ctx.fillText(`${t('share.generated')}: ${new Date().toLocaleDateString()}`, R, y)
  ctx.textAlign = 'left'
  y += 60

  // 标题
  ctx.fillStyle = COLORS.text
  ctx.font = font(34, 600)
  ctx.fillText(`${v.brand} ${v.model}`, L, y)
  y += 36
  ctx.fillStyle = COLORS.muted
  ctx.font = font(16)
  const meta = [v.year?.toString(), v.trim, v.plate_no ? `${t('vehicles.plateNo')}: ${v.plate_no}` : null]
    .filter(Boolean).join('  ·  ')
  ctx.fillText(meta || ' ', L, y)
  y += 40

  const line = (label: string, value: string) => {
    ctx.fillStyle = COLORS.muted
    ctx.font = font(15)
    ctx.fillText(label, L, y)
    ctx.fillStyle = COLORS.text
    ctx.font = font(15, 500)
    ctx.textAlign = 'right'
    ctx.fillText(value || '—', R, y)
    ctx.textAlign = 'left'
    y += 32
  }

  line(t('vehicles.powerType'), labels.power)
  line(t('vehicles.purchaseDate'), v.purchase_date ?? '')
  line(t('vehicles.purchaseOdometer'), v.purchase_odometer !== null ? `${v.purchase_odometer} km` : '')
  line(t('vehicles.vin'), v.vin ?? '')
  line(t('vehicles.status'), labels.status)
  y += 10

  // 分隔线
  ctx.strokeStyle = COLORS.border
  ctx.beginPath(); ctx.moveTo(L, y); ctx.lineTo(R, y); ctx.stroke()
  y += 36

  // 购车成本
  ctx.fillStyle = COLORS.text
  ctx.font = font(20, 600)
  ctx.fillText(t('vehicles.costSummary'), L, y)
  y += 34

  const rows: Array<[string, number | null]> = [
    [t('vehicles.basePrice'), v.base_price_cents],
    [t('vehicles.purchaseTax'), v.purchase_tax_cents],
    [t('vehicles.registrationFee'), v.registration_fee_cents],
    [t('vehicles.firstYearInsurance'), v.first_year_insurance_cents],
    [t('vehicles.optionsAccessories'), v.options_accessories_cents],
    [t('vehicles.loanInterest'), v.loan_interest_cents],
  ]
  for (const [label, cents] of rows) line(label, yuan(cents))
  y += 10

  const s = purchaseCostSummary(v)
  ctx.fillStyle = s.complete ? COLORS.ok : COLORS.muted
  ctx.font = font(16, 600)
  const summaryText = `${t('vehicles.knownSum')}: ${(s.knownSum / 100).toFixed(2)} · ` +
    `${t('vehicles.unknownCount').replace('{n}', String(s.unknownCount))} · ` +
    (s.complete ? t('vehicles.completeYes') : t('vehicles.completeNo'))
  ctx.fillText(summaryText, L, y)
  y += 50

  // 底部
  ctx.fillStyle = COLORS.muted
  ctx.font = font(13)
  ctx.textAlign = 'center'
  ctx.fillText(t('share.footer'), W / 2, H - 65)
  ctx.textAlign = 'left'

  return canvas
}

export function downloadCanvas(canvas: HTMLCanvasElement, filename: string) {
  const a = document.createElement('a')
  a.href = canvas.toDataURL('image/png')
  a.download = filename
  a.click()
}
