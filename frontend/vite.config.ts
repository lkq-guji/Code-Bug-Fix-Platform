import vue from '@vitejs/plugin-vue'
import { defineConfig, loadEnv } from 'vite'

// 两种启动方式共用代理，便于通过同源地址访问接口和交互文档。
export default defineConfig(({ mode }) => {
  // 按当前模式读取前端公开配置，缺省时连接本机 FastAPI。
  const env = loadEnv(mode, process.cwd(), 'VITE_')
  const target = env.VITE_API_TARGET || 'http://127.0.0.1:8000'
  // 保留用户访问页面时的 Host，后端才能按浏览器的 Origin 验证同源写请求。
  const upstream = { target, changeOrigin: false }
  const proxy = { '/api/': upstream, '/docs': upstream, '/openapi.json': upstream }
  return {
    plugins: [vue()], // 编译 Vue 单文件组件
    // 开发与构建预览仅监听本机，端口被占用时直接报错，保持联调地址固定。
    server: { host: '127.0.0.1', port: 5173, strictPort: true, proxy },
    preview: { host: '127.0.0.1', port: 4173, strictPort: true, proxy },
  }
})
