import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import electron from 'vite-plugin-electron/simple'
import { fileURLToPath, URL } from 'node:url'

// 开发模式：vite 跑在 5172，Electron 通过 loadURL 加载热更新页面；
// 生产模式：vite 产物在 dist/，Electron 通过 loadFile 加载本地文件。
// vite-plugin-electron 负责把 electron/main.js 与 electron/preload.js
// 编译到 dist-electron/，并在 dev 时自动拉起 Electron。
export default defineConfig({
  plugins: [
    vue(),
    electron({
      main: {
        entry: 'electron/main.js',
        vite: {
          build: {
            outDir: 'dist-electron',
            rollupOptions: { external: ['electron'] }
          }
        }
      },
      preload: {
        input: 'electron/preload.js',
        vite: {
          build: {
            outDir: 'dist-electron',
            emptyOutDir: false,
            rollupOptions: {
              external: ['electron'],
              output: {
                entryFileNames: 'preload.cjs',
                format: 'cjs'
              }
            }
          }
        }
      }
    })
  ],
  base: './',
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url))
    }
  },
  server: {
    port: 5172,
    strictPort: true,
    // 与 web 端一致：把 /api 开头的请求转发到后端 FastAPI(8000) 并去掉 /api 前缀，
    // 这样前端直接 fetch('/api/chat/ask/stream') 即可命中后端的 /chat/ask/stream，
    // 避免开发环境跨域，也无需在前端写死后端地址。
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
        // 修复 SSE/流式响应被代理缓冲（表现为"很久才返回、且一次性返回"）：
        // 收到响应头立即 flush，并关闭上下游缓冲，保证后端 StreamingResponse 逐块转发。
        configure: (proxy) => {
          proxy.on('proxyRes', (proxyRes, _req, res) => {
            const ct = (proxyRes.headers['content-type'] || '').toLowerCase()
            const isStream = ct.includes('text/event-stream') ||
              ct.includes('application/x-ndjson') ||
              ct.includes('stream')
            if (isStream) {
              proxyRes.headers['cache-control'] = 'no-cache, no-transform'
              proxyRes.headers['x-accel-buffering'] = 'no'
              if (typeof res.flushHeaders === 'function') res.flushHeaders()
            }
          })
        }
      }
    }
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true
  }
})
