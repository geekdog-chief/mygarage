# fix4：横幅车图重做 + 破图排查（2026-12-05）

## 覆盖清单
- frontend/src/dashboard-redesign.css（.hero-car-img 去掉 mix-blend，真透明定位）
- frontend/public/assets/hero-car.png（替换：白色轿车真透明底 580x189）
（Overview.tsx 与 fix3 相同， brands 两张 logo 不变，一并放入方便整体覆盖）

## fix3 破图排查（先做这个）
logo 裂图 = 文件没进 dist。逐项检查：
1. 仓库里 frontend\public\brands\buick.png 和 maxus.png 存在？
   不存在 = zip 合并时 public 文件夹没落位，重新合并（把 frontend 整个文件夹合并进仓库根）。
2. 存在 → 跑 npm run build。
3. build 后 frontend\dist\brands\ 下应有同名文件。没有 = build 没跑或报错。
4. 浏览器 Ctrl+F5（旧缓存的 index.html 可能引用旧资产清单）。

## fix4 说明
白色轿车图来自 vecteezy 透明底 PNG，真 alpha，不靠任何 CSS 混合，
上一版深蓝底整块露出的问题根因是 .hero-art 的 opacity 造成混合隔离，已绕开。
