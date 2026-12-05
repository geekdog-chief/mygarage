# Dashboard 信息层级修正（fix2，2026-12-05）

基线：UI美化 branch 已合入的 ChatGPT 改版 + Kimi fix1。

## 覆盖清单（相对仓库根）
- frontend/src/pages/Overview.tsx   （车辆网格按在用车数量挂 cols-N 类）
- frontend/src/dashboard-redesign.css（信息层级修正，41 处规则调整）

## 改动内容（用户裁决：2026-12-05）
1. 车辆网格自适应：cols-1/2/3/4 按 active.length 取列数，两辆车时两张卡片横贯主区域。
2. 卡片排版放大：标题 22px、里程 27px、三行状态 14px、到期日明细 13px（原 10px 级）。
3. 统计层压缩：KPI 卡 105px→84px 高、数字 27→22px；状态环 132→112px。
4. 下栏比例 1.55:1 → 1.25:0.75，提醒条目行高 59→48px。
保险到期日/交强险/商业险/年检剩余天数现为卡片主信息层级。

## 验收
npm run typecheck && npm run build → 启动后端 Ctrl+F5。
重点看：两辆车时卡片尺寸与字级、提醒多时的下栏、无车空状态。
