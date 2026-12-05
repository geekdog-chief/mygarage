# 横幅与品牌 Logo 本地化（fix3，2026-12-05）

## 覆盖清单（相对仓库根）
- frontend/src/pages/Overview.tsx（hero 换图 + 车辆卡片品牌 logo）
- frontend/src/dashboard-redesign.css（.hero-car-img / .vehicle-logo 新规则）
- frontend/public/assets/hero-car.png（横幅车线稿，923x340）
- frontend/public/brands/buick.png（别克三盾圆标，256x256 白 tile）
- frontend/public/brands/maxus.png（大通徽标，632x256 白 tile）

## 说明
1. hero：替换 ChatGPT 生成的 CSS 画车（.hero-car 已从 DOM 移除，其旧 CSS 规则成死代码，
   审计时可选清理）。新图为深藏青底白色线条车图，用 mix-blend-mode:screen 融合横幅渐变，
   深色底自动消隐。来源 vecteezy 预览图，个人离线使用。
2. 品牌 logo：brandLogo() 按品牌名匹配——buick/别克、maxus/大通，命中显示白底圆角 logo，
   未命中回落原字母 monogram，新增其他品牌车辆不受影响。logo 源 stickpng/1000logos，
   均为官网公开品牌标识，个人离线使用。
3. 纯本机离线铁律保持：三张图全部本地文件，零外链。

## 验收
npm run build → 重启后端 Ctrl+F5：首页横幅换车线稿、两辆车卡片左上角显示 logo。
新增一辆"丰田"测试未命中回落 monogram（可随后删除）。
