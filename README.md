# ai-chat

一个用于**演示 FastAPI 常见能力与接入大模型（LLM）聊天**的全栈示例工程。

- **后端** `ai-chat-py`：基于 FastAPI 的四层架构（`routers → services → repositories → models`），演示流式响应、SSE、WebSocket、依赖注入、统一异常处理、CORS、全局中间件、后台任务、异步并发、tenacity 重试、结构化日志等能力，并接入多家 OpenAI 兼容大模型（DeepSeek / 智谱 GLM）实现流式聊天。
- **Web 前端** `ai-chat-react`：基于 React + Vite 的在线问答界面，支持「打字机」流式回答、多模型切换、系统提示词与控制参数、多轮对话与历史会话管理。
- **桌面端** `ai-chat-electron`：基于 Electron + Vue3 的桌面客户端，UI 与交互移植自 Web 端，功能完全一致，可独立打包成 Windows / macOS / Linux 安装包，后端地址可在设置中配置。

> 本项目**不含 RAG（检索增强生成）**，聚焦于 FastAPI 工程能力与 LLM 聊天接入本身。

---

## 目录

- [1. 功能特性](#1-功能特性)
- [2. 项目结构](#2-项目结构)
- [3. 本地运行](#3-本地运行)
  - [3.1 后端](#31-后端)
  - [3.2 Web 前端（React）](#32-web-前端react)
  - [3.3 桌面端（Electron）](#33-桌面端electron)
  - [桌面端打包与分发（独立文档）](#桌面端打包与分发独立文档)
- [4. 后端接口一览](#4-后端接口一览)
- [5. Docker 部署](#5-docker-部署)
- [6. 环境变量](#6-环境变量)
- [7. 常见问题](#7-常见问题)
- [8. 记忆分层与高级能力设计](#8-记忆分层与高级能力设计)

---

## 1. 功能特性

**后端（FastAPI）**
- 四层分层架构，依赖方向清晰、可单测。
- 多模型统一接入：DeepSeek / 智谱 GLM 等 OpenAI 兼容接口，**统一入参**（`provider` 字段切换）；**切换模型共享同一套会话历史**。
- 记忆分层设计：
  - 运行时短期记忆（内存）：每个会话在内存维护完整消息列表，流式过程中实时追加模型片段，**对话结束才落库**（读写分离，减少 IO 阻塞）。
  - 持久化长期记忆：Redis（会话级问答缓存）+ MySQL（会话归档），二者皆不可用时自动降级。
  - 摘要压缩记忆：上下文超长（超模型窗口，如 GLM 128k / DeepSeek 64k）时自动用模型把早期历史压成摘要，避免超限报错、减少 token 消耗；摘要失败则退化为硬截断。
  - 并发安全（每会话一把锁，同时仅一路流式）、过期清理（TTL 自动卸载内存会话）、上下文严格按 `system → 历史 user/assistant → 当前 user` 拼接。
- 流式问答：SSE 逐 token 推送；**流式体验优化**——预缓存 SSE 块（攒块下发）、推送节流、首包加速、断流续传（记录已生成文本，重连只推未返回片段）。
- 异常中断处理：捕获客户端断开，立即停止第三方模型请求（停止计费）并保存已生成片段，避免丢失。
- 独立 System Prompt 模块：全局默认角色 + 预设 Agent 人设（程序员 / 翻译官 / 老师 / 摘要官…）+ **单会话自定义提示词**（不同 Agent 人设，按会话持久化）。
- 用量与限流：当前提问 / 模型输出 token 计数与统计、单会话上下文上限保护、**单 IP / 单会话 QPS 限流**。
- 第三方接口熔断：连续失败自动切换备用 Key（如 `DEEPSEEK_API_KEYS=k1,k2`）；**无备用 Key 时首次失败即直接返回友好提示（不重试、不无限重试、不烧 token）**。
- 问答缓存：基于 Redis 按会话缓存「近 20 轮」问答；命中相同/相似问题直接返回缓存，**不调用大模型**（省 token、降延迟）；超过 20 轮自动淘汰最早对话。Redis 不可用时自动降级为「不缓存」。
- 历史会话管理：基于 MySQL 持久化（新建 / 列出 / 重命名 / 删除会话与消息，支持会话级 system prompt）。
- 安全防护栏：前置输入校验（敏感词 / 注入 / PII）、后置输出校验（拦截 / 脱敏）、参数限流、审计落库。
- 其它 FastAPI 能力演示：路径/查询参数、pydantic 校验、统一异常、CORS、原始 ASGI 中间件（请求 ID / 耗时 / 结构化日志）、`BackgroundTasks` 后台任务、WebSocket 实时对话、httpx / requests / asyncio.gather 并发抓取。
- 健康探活端点 `/health`。

**前端（React + Vite）**
- 「打字机」流式回答（SSE）。
- 多模型供应商切换（列表来自后端 `/chat/providers`）。
- 可自定义的 System Prompt 与生成控制参数（temperature / max_tokens / top_p / 惩罚项）。
- 多轮对话、会话历史管理、Markdown 渲染、暗色/亮色主题、消息复制与删除。

---

## 2. 项目结构

```
ai-chat/
├── README.md                 # 本文件（整体说明）
├── docker-compose.yml        # 一键编排 前端 + 后端 + MySQL + Redis
├── ai-chat-py/               # 后端（FastAPI）
│   ├── main.py               # 应用入口：CORS / 中间件 / 异常处理器 / 路由装配（python main.py 或 uvicorn 启动）
│   ├── core/                 # 横切关注点：config / logging / exceptions / middleware / deps / db / guardrails
│   │                         #   / tokenizer（token 计数）/ system_prompts（人设模块）
│   │                         #   / ratelimit（QPS 限流）/ circuit_breaker（熔断）
│   │                         #   / memory（记忆分层）/ stream_writer（SSE 节流发射器）
│   ├── models/schemas.py     # pydantic 请求/响应模型
│   ├── repositories/         # 数据访问层（item_repo）
│   ├── services/             # 业务逻辑层（llm / chat / fetch / task / cache）
│   ├── routers/              # 路由层（basic / chat / fetch / items / tasks / ws）
│   ├── init.sql              # 建库建表脚本（启动时会自动建表，也可手动 source）
│   ├── requirements.txt
│   ├── Dockerfile / .dockerignore
│   └── .env.example
├── ai-chat-react/            # Web 前端（React + Vite）
│   ├── index.html
│   ├── vite.config.js        # 开发服务器 + /api 代理到后端 8000
│   ├── src/                  # main.jsx / App.jsx / api.js / markdown.js / styles.css
│   ├── Dockerfile / .dockerignore / nginx.conf
│   └── package.json
└── ai-chat-electron/         # 桌面端（Electron + Vue3）
    ├── electron/             # 主进程 main.js / preload.js（窗口、IPC、后端地址下发）
    ├── src/                  # Vue 组件 / api.js / markdown.js / useChat.js / storage.js
    ├── vite.config.js
    ├── dist-electron/        # 构建后的主进程产物（由打包脚本生成）
    └── package.json
```

---

## 3. 本地运行

### 3.1 后端

```bash
cd ai-chat-py
python -m venv venv && venv\Scripts\activate      # Windows；Linux/macOS: source venv/bin/activate
pip install -r requirements.txt

# 配置大模型 API Key（二选一）
# 方式 A：复制 .env.example 为 .env 并填入
# 方式 B：启动前 export 同名环境变量（DEEPSEEK_API_KEY / GLM_API_KEY ...）

# 本地开发（热重载）
python main.py                          # 等价于 uvicorn main:app --reload --port 8000
# 或显式用 uvicorn
uvicorn main:app --reload --port 8000
```

- Swagger UI：<http://127.0.0.1:8000/docs>
- ReDoc：<http://127.0.0.1:8000/redoc>
- 健康探活：<http://127.0.0.1:8000/health>

> 会话持久化需要 MySQL（默认 `127.0.0.1:3306`，库名 `ai_chat`）。启动时会自动建库建表；若数据库不可用，会话相关接口会优雅降级（仅告警，不阻断主流程），但聊天/流式等核心能力不受影响。
> 抓取类接口需要可访问外网；其余接口均为本地能力，无需外网。

### 3.2 前端

```bash
cd ai-chat-react
npm install
npm run dev
```

打开 <http://localhost:5173> 即可使用。开发模式下所有 `/api/*` 由 Vite 代理转发到后端 `http://localhost:8000`，无需处理跨域。

### 3.3 桌面端（Electron）

桌面端与 Web 端功能一致，但需要先有一个运行中的后端（默认 `http://localhost:8000`）。

```bash
cd ai-chat-electron
npm install
npm run dev        # 启动 Vite + Electron 开发模式（带热更新）
```

打包为各平台安装包（产物在 `release/`）：

```bash
npm run dist:win    # Windows (NSIS)
npm run dist:mac    # macOS (dmg)
npm run dist:linux  # Linux (AppImage)
```

> 后端地址默认 `http://localhost:8000`，可在「设置 → 后端服务 → API 地址」中修改并持久化；打包后也可在 `dist-electron/config.json` 写入 `{ "apiBase": "http://你的地址:端口" }`，或通过环境变量 `AI_CHAT_API_BASE=http://host:port` 启动。
> 详见 `ai-chat-electron/README.md`。

### 桌面端打包与分发（独立文档）

桌面端是分发给用户机器运行的原生应用，**不进 Docker**（容器只服务于后端与 Web 端）。打包命令、分发后如何连接后端、以及常见坑（如 `dial tcp :0` 代理问题）单独写在 **[`ai-chat-electron/DISTRIBUTE.md`](ai-chat-electron/DISTRIBUTE.md)**。

---

## 4. 后端接口一览

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | 欢迎 / 首页 |
| GET | `/health` | 健康探活 |
| GET | `/hello/{name}` | 路径参数演示 |
| GET | `/user?age=` | 查询参数演示 |
| GET | `/me`（需 `x-user-id` 头） | 依赖注入 + 鉴权演示 |
| POST | `/fetch/httpx` | httpx 异步抓取 |
| POST | `/fetch/requests` | requests（线程池）抓取 |
| POST | `/fetch/batch` | asyncio.gather 并发抓取 |
| POST | `/items` | pydantic 校验 + 业务异常 |
| GET | `/items` | 商品列表 |
| POST | `/chat/ask` | 在线问答（非流式 JSON，多供应商） |
| POST | `/chat/ask/stream` | 在线问答（SSE 流式，打字机效果） |
| GET | `/chat/providers` | 已注册模型供应商列表（含上下文窗口） |
| GET | `/chat/personas` | 预设 Agent 人设列表（需求 #4） |
| GET | `/chat/memory/stats` | 内存记忆运行状态（活跃会话数 / TTL） |
| POST | `/chat/conversations` | 新建会话（可带 system_prompt 人设） |
| GET | `/chat/conversations` | 会话列表 |
| GET | `/chat/conversations/{id}` | 会话详情 |
| PATCH | `/chat/conversations/{id}` | 重命名会话 |
| PATCH | `/chat/conversations/{id}/system-prompt` | 更新会话级 system prompt（人设） |
| DELETE | `/chat/conversations/{id}` | 删除会话 |
| DELETE | `/chat/conversations/{id}/messages/{index}` | 删除会话内某条消息 |
| POST | `/tasks` | `BackgroundTasks` 后台任务 |
| GET | `/tasks/{task_id}` | 轮询任务状态 |
| WS | `/ws/chat` | WebSocket 实时对话（mock LLM 流式） |

### 4.1 问答接口（`/chat/ask`、`/chat/ask/stream`）请求字段

`POST` 体（`ChatRequest`）关键字段：

| 字段 | 说明 |
|---|---|
| `messages` | 完整对话历史（含本轮用户提问）。**切换模型时仍复用同一份历史**（需求 #1）。 |
| `provider` | 模型供应商：`deepseek` / `glm`（不传用 `DEFAULT_PROVIDER`）。 |
| `conversation_id` | 会话 ID；带上则把问答写入该会话（内存记忆 + MySQL 持久化）。 |
| `system_prompt` | 系统提示词（最高优先级，覆盖默认人设 / 会话人设）。 |
| `persona` | 预设人设 id（如 `coder` / `translator` / `teacher`），见 `/chat/personas`。 |
| `resume_from` | 断流续传：已渲染字符数，重连后只推未返回片段（需求 #7）。 |
| `temperature` / `max_tokens` / `top_p` / `presence_penalty` / `frequency_penalty` | 生成控制参数。 |

流式接口返回 `data: {type:"delta", content}` 增量事件，结束以 `data: {type:"done", provider, model, cached, compressed, usage:{prompt_tokens,completion_tokens,total_tokens}, ...}` 收尾；异常以 `data: {type:"error", message}` 返回。`usage` 即「当前提问 / 输出 token 统计」（需求 #5）。

---

## 5. Docker 部署

仓库为每个子项目提供 `Dockerfile`，并在根目录提供 `docker-compose.yml` 一键编排：**Web 前端（nginx）+ 后端（FastAPI）+ MySQL + Redis（问答缓存）**。

### 5.1 部署步骤

```bash
# 1) 在仓库根目录，先准备后端环境变量（API Key 等）。
#    docker-compose 通过 env_file 读取 ai-chat-py/.env，文件不存在会直接报错。
cp ai-chat-py/.env.example ai-chat-py/.env
# 编辑 ai-chat-py/.env，至少填入 DEEPSEEK_API_KEY / GLM_API_KEY 等真实值。

# 2) 构建并后台启动
docker compose up -d --build

# 查看启动日志
docker compose logs -f backend        # 后端日志（含建库建表、模型注册信息）
docker compose logs -f frontend       # 前端（nginx）日志

# 停止并移除容器（数据卷 mysql_data 保留）
docker compose down
# 停止并删除数据卷（慎用，会清空 MySQL 数据）
docker compose down -v
```

### 5.2 启动后访问地址

| 服务 | 地址 | 说明 |
|---|---|---|
| Web 前端 | <http://localhost:5173> | nginx 托管的前端页面（Docker 内监听 80，映射到宿主机 5173） |
| 后端 API | <http://localhost:8000> | FastAPI；Swagger 文档 <http://localhost:8000/docs> |
| 后端健康检查 | <http://localhost:8000/health> | 探活端点 |
| MySQL | `127.0.0.1:3306` | 账号 `root` / 密码 `123456`，库名 `ai_chat`（数据持久化在卷 `mysql_data`） |
| Redis | `127.0.0.1:6379` | 问答缓存（无密码） |

> 桌面端（Electron）在 Docker 部署场景下同样可用：把「设置 → 后端服务 → API 地址」填为 `http://<宿主机IP>:8000` 即可（例如同一台机器填 `http://localhost:8000`）。

### 5.3 关键说明

- **`.env` 必填**：`docker-compose.yml` 的 `backend` 服务使用 `env_file: ./ai-chat-py/.env` 注入密钥；未创建该文件时 `docker compose up` 会直接失败。API Key 等敏感信息只通过 `.env` 注入，不会进入镜像。
- **容器网络互通**：`docker-compose.yml` 已把后端 `DB_HOST=db`、`REDIS_HOST=redis`，分别指向 MySQL / Redis 服务名（容器网络内解析），无需手动改 IP。
- **前端反向代理**：前端镜像用 nginx 托管构建产物，并把 `/api` 代理到后端（服务名 `backend:8000`，去掉 `/api` 前缀）；WebSocket 路径 `/ws` 也做了 `Upgrade` 代理；**SSE 流式已关闭 nginx 缓冲与缓存**（`proxy_buffering off`），保证「打字机」逐 token 实时推送。
- **优雅降级**：MySQL / Redis 不可用时核心聊天能力不受影响——MySQL 不可用则会话持久化降级（仅告警），Redis 不可用则问答缓存降级为「不缓存」，每次仍正常调用大模型。
- **手动初始化数据库（可选）**：启动时 `main.py` 的 `lifespan` 已自动 `CREATE DATABASE / TABLE IF NOT EXISTS`，无需手动建表；如需手动执行可 `source ai-chat-py/init.sql`。

### 5.4 单独构建镜像

```bash
docker build -t ai-chat-backend  ./ai-chat-py
docker build -t ai-chat-frontend ./ai-chat-react
```

### 5.5 生产部署注意

- **多实例限制**：后端「运行时短期记忆」是**单进程内存单例**，多 worker（`uvicorn --workers N`）或多副本会各自持有独立内存，导致会话状态不一致。单实例部署足够演示与中小流量；如需横向扩展，需把 `core/memory` 换成 Redis / 共享存储（接口已隔离，便于替换）。
- **CORS 收紧**：演示环境 `cors_origins=["*"]` 全放行；生产请在 `core/config.py` 改为具体前端域名。
- **密钥与暴露面**：示例 MySQL / Redis 无强密码、且把 3306 / 6379 映射到了宿主机。生产建议不为数据库端口做宿主机映射（仅在 compose 网络内互通），或使用强密码 /  secrets 管理。

---

## 6. 环境变量

后端通过 `core/config.py` 读取环境变量（也可在 `.env` 中配置，启动前自动加载）。常用项：

| 变量 | 说明 | 默认 |
|---|---|---|
| `DEFAULT_PROVIDER` | 默认模型供应商 | `deepseek` |
| `DEEPSEEK_API_KEY` / `DEEPSEEK_BASE_URL` / `DEEPSEEK_MODEL` | DeepSeek 配置 | 见 `.env.example` |
| `GLM_API_KEY` / `GLM_BASE_URL` / `GLM_MODEL` | 智谱 GLM 配置 | 见 `.env.example` |
| `DB_HOST` / `DB_PORT` / `DB_USER` / `DB_PASSWORD` / `DB_NAME` | MySQL 连接 | `127.0.0.1:3306` / `ai_chat` |
| `REDIS_ENABLED` / `REDIS_HOST` / `REDIS_PORT` / `REDIS_DB` / `REDIS_PASSWORD` | Redis 缓存连接 | `true` / `127.0.0.1:6379` / `0` |
| `CACHE_MAX_TURNS` | 每会话最多缓存的问答轮次 | `20` |
| `CACHE_SIMILARITY_THRESHOLD` | 相似问题命中缓存的相似度阈值（0~1） | `0.85` |
| `DEEPSEEK_API_KEYS` / `GLM_API_KEYS` | 主 + 备用 Key（逗号分隔，熔断时自动切换，需求 #6） | 见 `.env.example` |
| `DEEPSEEK_CONTEXT_TOKENS` / `GLM_CONTEXT_TOKENS` | 各模型上下文窗口（token，压缩/超限保护用） | `64000` / `128000` |
| `CB_FAILURE_THRESHOLD` | 单 Key 连续失败多少次后熔断 | `5` |
| `CB_COOLDOWN_SECONDS` | 熔断冷却时长（秒） | `30` |
| `MEMORY_TTL_SECONDS` | 内存会话无活动清理时间 | `1800` |
| `SUMMARY_COMPRESSION_ENABLED` | 是否启用摘要压缩记忆 | `true` |
| `SUMMARY_KEEP_RECENT_TURNS` | 压缩时保留最近轮数（不压缩） | `12` |
| `SUMMARY_MODEL_PROVIDER` | 生成摘要用的供应商（空=复用当前） | `""` |
| `MAX_CONTEXT_TOKENS` | 上下文 token 预算软上限 | `48000` |
| `SESSION_MAX_CONTEXT_TOKENS` | 单会话上下文硬上限（强制截断，防爆窗口） | `60000` |
| `TOKENIZER` | token 计数方式：`heuristic` / `tiktoken` | `heuristic` |
| `QPS_PER_IP` | 单 IP 每秒最大请求数 | `10` |
| `QPS_PER_SESSION` | 单会话每秒最大请求数 | `3` |
| `STREAM_PUSH_INTERVAL_MS` | SSE 块推送间隔（毫秒，节流） | `16` |
| `STREAM_MIN_CHUNK_CHARS` | 攒够多少字符推一块（预缓存块） | `3` |
| `STREAM_FIRST_PACKET_FAST` | 首包加速（第一块立即推） | `true` |
| `GUARDRAIL_ENABLED` | 安全护栏总开关 | `true` |

完整示例见 `ai-chat-py/.env.example`。

---

## 7. 常见问题

**Q：聊天接口返回 502 / 提示未配置 API Key？**
A：需要配置对应供应商的 `DEEPSEEK_API_KEY` 或 `GLM_API_KEY`（复制 `.env.example` 为 `.env` 填入，或 `export` 同名环境变量）。

**Q：没有 MySQL 能跑吗？**
A：能。启动时若连不上数据库，会话持久化会降级为不可用（仅告警），但流式问答、WebSocket、抓取等核心能力不受影响。

**Q：没有 Redis 能跑吗？问答缓存会怎样？**
A：能。Redis 未启用或连不通时，问答缓存自动降级为「不缓存」（仅告警），每次提问都会正常调用大模型；核心能力完全不受影响。

**Q：问答缓存是如何「命中」的？会不会误命中？**
A：按会话（conversation_id）缓存最近 20 轮问答。新问题时与缓存里的历史问题做字符级相似度比较（difflib，阈值 `CACHE_SIMILARITY_THRESHOLD`，默认 0.85），完全相同或足够相似即命中、直接返回缓存答案、跳过大模型调用；超过 20 轮则自动淘汰最早的对话。这是轻量演示方案，无需额外 embedding 服务。命中时接口会返回 `cached: true`（流式接口在 `done` 事件中带 `cached` 字段）。

**Q：前端怎么连后端？**
A：开发模式由 Vite 代理（见 `vite.config.js`）；生产/Docker 模式由 nginx 把 `/api` 代理到后端（见 `nginx.conf`），前端代码统一使用相对路径 `/api/...`，无需写死后端地址。

**Q：为什么中间件用原始 ASGI 而不是 `BaseHTTPMiddleware`？**
A：避免与 `TestClient`（anyio portal）在测试 async 端点时死锁；原始 ASGI 中间件更轻量且无此问题。

**Q：怎么新增一个模型供应商？**
A：① 在 `ai-chat-py/core/config.py` 加一段 `<provider>_api_key / _base_url / _model` 配置（多 Key 用 `<provider>_api_keys`）；② 在 `ai-chat-py/core/deps.py` 的 `chat_services` 注册表加一行。业务代码无需改动。

**Q：切换 DeepSeek / GLM 会丢失历史吗？**
A：不会。历史统一保存在后端（内存记忆 + MySQL），按 `conversation_id` 复用同一套消息；请求只需改 `provider` 字段即可换模型继续对话，无需前端维护多份历史（需求 #1）。

**Q：上下文太长会怎样？会自动压缩吗？**
A：会。编译上下文时若 token 总量超过预算（取 `MAX_CONTEXT_TOKENS` / `SESSION_MAX_CONTEXT_TOKENS` / 模型窗口上限的最小值），自动用模型把「最早的历史」压成一条摘要放回流最前面；摘要调用失败（如无 Key）则退化为硬截断最早消息，避免超限报错或超额扣费（需求 #2.3）。

**Q：流式过程中关掉页面 / 断网会怎样？**
A：服务端会捕获连接关闭，立即停止对第三方模型的请求（不再消耗 token），并把已生成的片段保存到会话（MySQL + Redis 缓存），不会丢失（需求 #3）。重连时前端带上 `resume_from`（已渲染字符数），服务端只补推「未返回片段」（需求 #7）。

**Q：单会话同时发多条消息会乱吗？**
A：不会。每个会话有一把异步锁，同一时刻仅允许一路流式生成；其余并发请求会收到「该会话正在生成中」的提示（需求 #2.4 并发安全）。

**Q：怎么配置单 IP / 单会话限流，或熔断备用 Key？**
A：限流见 `QPS_PER_IP` / `QPS_PER_SESSION`（需求 #5）；熔断见 `CB_FAILURE_THRESHOLD` / `CB_COOLDOWN_SECONDS`，并为供应商配置 `DEEPSEEK_API_KEYS=k1,k2` 等备用 Key——连续失败达到阈值会熔断该 Key 并自动切到下一个健康 Key。**若只配了一个 Key（无备用）**：首次调用失败即直接返回友好提示「服务暂时不可用，请稍后重试」，不再反复重试烧 token（需求 #6）。

**Q：如何自定义某个会话的 AI 人设？**
A：全局默认人设在 `core/config.py` 的 `system_prompt`；预设人设见 `/chat/personas`（程序员 / 翻译官 / 老师 / 摘要官）；单会话人设可在建会话时传 `system_prompt`，或随时 `PATCH /chat/conversations/{id}/system-prompt` 修改（需求 #4）。

---

## 8. 记忆分层与高级能力设计

本节对应需求 #1~#7，说明后端关键设计。

### 8.1 多模型共享历史（#1）
所有供应商共用同一套 `ChatRequest`（`provider` 字段切换），历史统一保存在后端：
- 内存短期记忆（`core/memory.SessionMemory.messages`，仅 user/assistant）按 `conversation_id` 维护；
- 同一会话切换模型只改 `provider`，历史消息原样复用，下一轮用新模型续写。
- 入参统一：前端不必为每个模型维护独立历史。

### 8.2 记忆分层（#2）
| 层 | 介质 | 职责 |
|---|---|---|
| 运行时短期记忆 | 内存（`SessionMemory`） | 完整消息列表；流式**实时追加**模型片段；结束/中断才落库（读写分离） |
| 持久化长期记忆 | MySQL（会话归档）+ Redis（会话级问答缓存） | 落库存档、相似问题命中缓存跳过大模型 |
| 摘要压缩记忆 | 模型调用（可选） | 上下文超长自动压缩早期历史为摘要，避免超限 |

开发注意点（#2.4）：
- **读写分离**：流式过程只读写内存；对话结束（`finalize_assistant`）才把新消息切片 `append_messages` 落库。
- **并发安全**：每会话一把 `asyncio.Lock`，同时仅一路流式；并发请求返回「会话正在生成中」。
- **过期清理**：后台定时任务按 `MEMORY_TTL_SECONDS` 卸载无活动内存会话（已落库，下次访问从 DB 重建）。
- **拼接顺序**：严格 `system → 历史 user/assistant 交替 → 当前 user`（`SessionMemory.prepare_context`）。

### 8.3 异常中断（#3）
- 流式生成器周期性探测 `request.is_disconnected()`；客户端断开时 FastAPI 关闭生成器，退出 `async for` 即关闭与第三方的 httpx 连接，**立即停止计费**。
- 断开前已生成的片段通过 `finalize_assistant(partial=True)` 保存到 MySQL + Redis，不丢失。

### 8.4 System Prompt 模块（#4）
- `core/system_prompts`：全局默认（`config.system_prompt`）+ 预设人设注册表（`PERSONAS`）+ 单会话自定义（存 `conversations.system_prompt`，可 `PATCH` 修改）。
- 解析优先级：请求 `system_prompt` > 会话人设 > 预设人设 > 全局默认；最终再拼接安全护栏指令。

### 8.5 Token 计数与限流（#5）
- `core/tokenizer`：启发式（CJK 按字计、其余 4 字符≈1 token；可切 `tiktoken` 精确计数）。
- 统计：请求返回 `usage.prompt_tokens / completion_tokens / total_tokens`。
- 上限：编译上下文时预算 = `min(MAX_CONTEXT_TOKENS, SESSION_MAX_CONTEXT_TOKENS, 模型窗口 - max_tokens - 余量)`，超出触发压缩/截断。
- 限流：`core/ratelimit` 按 `ip:<ip>` / `session:<id>` 滑动窗口限流（QPS）。

### 8.6 第三方接口熔断（#6）
- `core/circuit_breaker.KeyCircuitBreaker`：每个供应商持一组 Key（主 + 备用）。
- **有备用 Key**：连续失败 ≥ `CB_FAILURE_THRESHOLD` 触发该 Key 熔断冷却；`acquire()` 自动切到下一个健康 Key（与 `chat_service` 的网络层短重试互补）。
- **无备用 Key（仅主 Key / 未配置多 Key）**：首次失败即直接熔断该 Key，`stream_chat` 立即把 `ChatAPIError` 转成友好提示 `CircuitOpenError`（文案：`服务暂时不可用，请稍后重试（模型接口异常）`）；底层网络重试也设为 `max_retries=0`（fail-fast），**不再对同一挂掉的 Key 反复重试、不烧 token、不无限重试**。
- 全部 Key 熔断时 `acquire()` 抛 `CircuitOpenError` → 路由转友好提示。

### 8.7 流式体验优化（#7）
- `core/stream_writer.StreamEmitter`：把零散增量**攒成块**（预缓存）再下发，按 `STREAM_PUSH_INTERVAL_MS` **节流**，首块 `STREAM_FIRST_PACKET_FAST` **立即推**（首字加速）。
- **断流续传**：`SessionMemory.last_answer` 记录最近一轮完整/部分文本；重连请求带 `resume_from`，服务端只回推 `last_answer[resume_from:]` 后发 `done`。

> 说明：内存记忆为「单进程单例」，演示与单实例部署足够；多实例（多 worker / 多副本）需把短期记忆改为 Redis/共享存储（接口已隔离在 `core/memory`，便于替换）。
