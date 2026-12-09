import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 开发:后端 ./run_web.sh 起在 8000,前端 5173 通过代理访问 /api。
// 发布:直接输出到 Python 包的静态目录(提交进 git,部署机无需 Node)。
export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: { '/api': 'http://127.0.0.1:8000' },
  },
  build: { outDir: '../webapp/static/dist', emptyOutDir: true },
  // 组件冒烟测试(npm run test:component)跑在 happy-dom 里;
  // 只收 src 下的组件测试,tests/*.test.mjs 归 node --test(npm test)管。
  test: {
    environment: 'happy-dom',
    include: ['src/**/__tests__/**/*.test.mjs'],
  },
})
