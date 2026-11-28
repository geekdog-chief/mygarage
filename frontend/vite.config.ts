import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// 开发模式：Vite 代理 /api 到本地后端。生产模式：后端直接托管 dist，无跨域问题。
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:8790',
    },
  },
})
