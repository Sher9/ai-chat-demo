// Vite 配置（CommonJS，兼容 Node 12）。
// 开发服务器默认端口 5173（与后端 core/config.frontend_origin 对应）。
// server.proxy 把以 /api 开头的请求转发到后端 FastAPI（http://localhost:8000），
// 并去掉 /api 前缀。这样前端直接 fetch('/api/chat/ask/stream') 即可，避免开发环境跨域问题，
// 也无需在前端写死后端地址。
const react = require("@vitejs/plugin-react");

module.exports = {
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://localhost:8000",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
};
