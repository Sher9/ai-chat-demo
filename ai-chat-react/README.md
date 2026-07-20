# ai-chat-react（前端在线问答）

基于 **React + Vite** 的在线问答前端，配合同级目录的 `ai-chat-py` 后端，
调用 **DeepSeek / 智谱 GLM** 等大模型，以 **SSE 流式**返回实现「打字机」效果。

## 功能

- 流式问答：回答逐字蹦出（打字机效果）。
- 多模型供应商：右上角下拉切换 deepseek / glm（列表来自后端 `/chat/providers`）。
- 系统提示词（System Prompt）：可在设置面板自定义 AI 人设。
- 控制参数面板：temperature / max_tokens / top_p / presence_penalty / frequency_penalty。
- 多轮对话：前端维护完整对话历史并回传后端（后端无状态）。
- 历史会话管理：新建 / 列出 / 打开 / 重命名 / 删除会话与单条消息（持久化在后端 MySQL）。
- 暗色 / 亮色主题、Markdown 渲染、消息复制与删除。
- 错误友好提示：未配置 API Key、网络异常、安全护栏拦截等都会在界面顶部提示。

## 目录

```
ai-chat-react/
├── index.html          # 入口 HTML
├── package.json
├── vite.config.js      # 开发服务器 + /api 代理到后端 8000
├── Dockerfile          # 多阶段构建（npm build + nginx 托管）
├── nginx.conf          # 生产用：静态托管 + /api 反向代理到后端（支持 SSE）
└── src/
    ├── main.jsx        # React 挂载入口
    ├── App.jsx         # 主界面（消息列表 + 输入 + 供应商选择 + 设置面板 + 会话侧边栏）
    ├── api.js          # fetch + ReadableStream 解析 SSE 流；会话管理接口
    ├── markdown.js     # Markdown 渲染
    └── styles.css      # 样式
```

## 运行

```bash
# 1) 先启动后端（见 ai-chat-py/README.md 与 .env.example 配置 DEEPSEEK_API_KEY / GLM_API_KEY）
# 2) 安装并启动前端
npm install
npm run dev
```

打开 http://localhost:5173 即可使用。

> 开发模式下，所有 `/api/*` 请求由 Vite 代理转发到 `http://localhost:8000`，
> 因此无需处理跨域。生产部署时由 `nginx.conf` 把前端构建产物挂到 nginx，
> 并把 `/api` 反向代理到后端（见下方 Docker）。

## 接口对接

前端只调用后端 `/chat` 接口（统一前缀 `/api`）：

- `GET /api/chat/providers`：返回可用供应商列表 `[{id, model}]` 与 `default`。
- `POST /api/chat/ask/stream`（经代理去掉 /api 前缀即 `POST /chat/ask/stream`）
  - 请求体：`{ messages, provider?, conversation_id?, system_prompt?, temperature, max_tokens, top_p, presence_penalty, frequency_penalty }`
  - 响应：SSE 流，每行 `data: {"type":"delta"|"done"|"error"|"output_redacted"|"output_blocked", ...}`
- 会话管理：`/api/chat/conversations`（POST/GET）、`/api/chat/conversations/{id}`（GET/PATCH/DELETE）、
  `/api/chat/conversations/{id}/messages/{index}`（DELETE）。

解析逻辑见 `src/api.js`。

## Docker / 生产构建

```bash
# 仅构建前端镜像（多阶段：构建 -> nginx 托管）
docker build -t ai-chat-frontend .

# 或与后端、MySQL 一起由仓库根目录 docker-compose.yml 编排
cd .. && docker compose up --build
```

构建产物在 `dist/`，由 nginx 托管；`nginx.conf` 把 `/api` 代理到后端服务 `backend:8000`，
并关闭缓冲以保证 SSE 流式正常。生产环境访问前端暴露端口（默认 `http://localhost:5173`）即可。
