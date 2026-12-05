# fix5：品牌 logo 路径修正（2026-12-05）

## 根因
backend/app/main.py 只显式挂载了 /assets 静态目录，其余非 /api 路径全部回落到 SPA index.html。
/brands/xxx.png 因此返回 HTML → 浏览器裂图。hero 图在 /assets 下所以正常。

## 修复（零后端改动）
logo 移至 public/assets/brands/，brandLogo() 引用改为 /assets/brands/xxx.png，
走既有 /assets 挂载，立即生效。

## 操作
1. 合并 frontend（src/pages/Overview.tsx 更新 + public/assets/brands/ 两个新文件）
2. cd frontend && npm run build
3. xcopy public dist /e /y   （保险，防漏拷）
4. 重启后端 bat，Ctrl+F5
（frontend/public/brands/ 旧目录可删，已无用）
