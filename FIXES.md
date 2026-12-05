# UI 改版整改包（Kimi 实施，2026-12-05）

基线：GitHub efefd3357d664c4e5a6586b739b6730914cfbbfd + ChatGPT 首轮改版 zip

## 覆盖清单（相对仓库根）
- frontend/src/Layout.tsx            （ChatGPT 原版，未改）
- frontend/src/pages/Overview.tsx    （修复 React 命名空间 + 提醒全量 + 卡片明细加回）
- frontend/src/main.tsx              （新增 import './dashboard-redesign.css'，zip 缺失已补）
- frontend/src/dashboard-redesign.css（新增：移动端语言切换修复 + .vehicle-detail-lines）

## 相对 ChatGPT 原版的修复点
1. Overview.tsx: React.CSSProperties 未导入命名空间（tsc 报错）→ 改具名导入 CSSProperties。
2. main.tsx: zip 内无任何文件引用 dashboard-redesign.css 且 README 所列 main.tsx 缺失，
   按原版说明覆盖会导致新样式完全不加载 → 补 main.tsx 引入。
3. dashboard-redesign.css @media 768px: .sidebar-bottom 被 display:none 藏掉语言切换 →
   改为仅藏 language-label/sidebar-version，保留 .lang-switch（用户裁决：保留切换）。
4. Overview.tsx: data.alerts.slice(0,6) 静默截断 → 全量显示。
5. VehicleCard: 加回保养 next 剩余天数/公里、保险交强险/商业险/未知到期天数、
   年检剩余天数（逾期标红），新增 .vehicle-detail-lines 样式（用户裁决：加回原显示）。

## 验收闸（必须在你的机器执行）
frontend 目录：npm ci && npm run typecheck && npm run build
重点回归：中英切换（含移动端 768px 以下）、无车/单车/多车、提醒为空/有提醒、
归档车辆、写授权状态、提醒轮询与桌面通知。

## 未决
- 提醒面板不再截断后，提醒多时面板变长，为原版全量行为，接受。
- ChatGPT 审计未走（首轮改版尚未过审计流程），建议本轮修复后送审。
