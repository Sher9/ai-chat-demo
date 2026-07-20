# FastAPI + LLM 聊天综合演示（四层分层架构）

一个用清晰**四层架构**组织的 FastAPI 示例工程，演示如何把常见 Python 异步 / 网络 / 可观测性 / Web 能力组合进一套分层代码，并**接入多家大模型（LLM）实现流式聊天**。

- 分层：`routers → services → repositories → models`，横向关注点放在 `core`
- 演示能力：流式响应 `StreamingResponse`、SSE、WebSocket、依赖注入、统一异常处理、CORS、全局中间件、后台任务 `BackgroundTasks`、异步并发、tenacity 重试、结构化日志、安全防护栏（输入/输出校验 + 限流 + 审计）

> 本项目**不含 RAG（检索增强生成）**，专注于 FastAPI 工程能力与 LLM 聊天接入。

---

## 目录

- [1. 技术栈](#1-技术栈)
- [2. 目录结构](#2-目录结构)
- [3. 运行](#3-运行)
- [4. 接口总览](#4-接口总览)
- [5. 核心能力演示](#5-核心能力演示)
- [6. Docker](#6-docker)
- [7. 用到的库与落点](#7-用到的库与落点)
- [8. 常见问题](#8-常见问题)

---

## 1. 技术栈

| 库 | 角色 |
|---|---|
| **FastAPI** | Web 框架、路由、依赖注入、OpenAPI |
| **uvicorn** | ASGI 服务器 |
| **httpx** | 异步 HTTP 客户端（抓取 / 多供应商流式问答 SSE） |
| **requests** | 同步 HTTP 客户端（经线程池执行） |
| **pydantic** | 数据模型 / 请求校验 / 结构化输出 |
| **tenacity** | LLM / 网络调用的指数退避重试 |
| **pymysql** | MySQL 驱动（会话持久化 / 护栏审计落库） |
| **anyio** | `to_thread` 把同步阻塞调用丢进线程池 |
| **loguru + structlog** | 结构化（JSON）日志 + 控制台输出 |

---

## 2. 目录结构

```
ai-chat-py/
├── main.py                 # 应用入口：CORS / 中间件 / 异常处理器 / 路由装配
├── core/                   # 横切关注点（不属任何业务层）
│   ├── config.py           # 配置（pydantic Settings，支持 .env / 环境变量）
│   ├── logging.py          # loguru + structlog 集成
│   ├── exceptions.py       # 自定义异常 + 全局异常处理器
│   ├── middleware.py       # 原始 ASGI 中间件（全局拦截请求）
│   ├── deps.py             # 依赖注入：单例仓储/服务、当前用户
│   ├── db.py               # MySQL 连接与建库建表、护栏审计落库
│   ├── guardrails.py       # 安全防护栏（输入/输出校验 + 限流 + 审计）
│   ├── conversation_store.py # 会话的 MySQL 持久化与 CRUD
│   ├── tokenizer.py        # token 计数（启发式 / tiktoken）
│   ├── system_prompts.py   # system prompt 模块（全局默认 + 预设人设 + 解析）
│   ├── ratelimit.py        # QPS / 并发限流（滑动窗口）
│   ├── circuit_breaker.py  # 第三方接口熔断（多 Key 自动切换）
│   ├── memory.py           # 记忆分层（运行时短期记忆 + 压缩 + 续传）
│   └── stream_writer.py    # SSE 节流发射器（预缓存块 / 首包加速）
├── models/
│   └── schemas.py          # pydantic 请求/响应模型
├── repositories/           # 数据访问层（mock 存储）
│   └── item_repo.py        # 商品内存存储
├── services/               # 业务逻辑层
│   ├── llm_service.py      # 模拟 LLM（tenacity 重试 + 流式生成，供 WebSocket 演示）
│   ├── chat_service.py     # 多供应商 OpenAI 兼容流式问答
│   ├── fetch_service.py    # httpx / requests / asyncio.gather 抓取
│   ├── task_service.py     # 后台任务进度（配合 BackgroundTasks）
│   └── cache_service.py    # 基于 Redis 的问答缓存（近 20 轮，相似命中跳过大模型）
├── routers/                # 路由层（只做参数解析与编排，不含业务）
│   ├── basic.py            # /、/health、/hello、/user、/me（鉴权 DI 演示）
│   ├── fetch.py            # /fetch/httpx、/fetch/requests、/fetch/batch
│   ├── items.py            # /items
│   ├── tasks.py            # /tasks（BackgroundTasks）
│   ├── ws.py               # /ws/chat（WebSocket）
│   └── chat.py             # /chat/*（流式问答 + 会话管理）
├── dev.py                  # 本地启动入口
├── requirements.txt
├── Dockerfile / .dockerignore
└── .env.example
```

**依赖方向**：`routers → services → repositories → models`，`core` 被各层按需引用，不允许反向依赖。

---

## 3. 运行

```bash
python -m venv venv && venv\Scripts\activate
pip install -r requirements.txt
# 启动服务，等价于 uvicorn main:app --reload --port 8000
python dev.py
# 或
venv\Scripts\python.exe dev.py
```

- Swagger UI：<http://127.0.0.1:8000/docs>
- ReDoc：<http://127.0.0.1:8000/redoc>
- 健康探活：<http://127.0.0.1:8000/health>

> 抓取类接口需要可访问外网；WebSocket / 任务 / 基础接口均为本地能力，无需外网。
> 会话持久化需要 MySQL；数据库不可用时优雅降级（仅告警），不影响聊天等核心能力。

---

## 4. 接口总览

| 方法 | 路径 | 能力演示 |
|---|---|---|
| GET | `/` | 欢迎 / 首页 |
| GET | `/health` | 健康探活 |
| GET | `/hello/{name}` | 路径参数 |
| GET | `/user?age=` | 查询参数 |
| GET | `/me`（需 `x-user-id` 头） | **依赖注入 + 鉴权** |
| POST | `/fetch/httpx` | httpx 异步抓取 |
| POST | `/fetch/requests` | requests（线程池）抓取 |
| POST | `/fetch/batch` | asyncio.gather 并发抓取 |
| POST | `/items` | pydantic 校验 + 异常 |
| GET | `/items` | 列表 |
| POST | `/chat/ask` | **在线问答（非流式 JSON，支持多供应商）** |
| POST | `/chat/ask/stream` | **在线问答（SSE 流式，打字机效果，支持多供应商）** |
| GET | `/chat/providers` | 列出已注册模型供应商及其模型名（前端下拉用） |
| GET | `/chat/personas` | 预设 Agent 人设列表 |
| GET | `/chat/memory/stats` | 内存记忆运行状态 |
| POST/GET/PATCH/DELETE | `/chat/conversations*` | 会话管理（持久化到 MySQL，支持人设） |
| POST | `/tasks` | **BackgroundTasks** 后台任务 |
| GET | `/tasks/{task_id}` | 轮询任务状态 |
| WS | `/ws/chat` | **WebSocket** 实时对话 |

---

## 5. 核心能力演示

### 5.1 四层分层架构

每一层只做自己该做的事，路由层不含业务逻辑：

```text
routers/chat.py        → 解析请求，调用 service，返回响应
services/chat_service.py → 与具体大模型供应商对接（OpenAI 兼容协议）
repositories/...        → 只负责数据读写
models/schemas.py      → 只负责数据形态（pydantic）
```

### 5.2 流式响应 & SSE

`/chat/ask/stream` 把模型增量包成 `data: {"type":"delta"|"done"|"error", ...}` 以 SSE 推给前端，前端据此实现「打字机」效果。

### 5.3 安全防护栏

`core/guardrails.py` 提供：
- 前置输入校验 `scan_input()`：敏感词 / 注入意图 / PII 隐私，命中直接阻断。
- 后置输出校验 `scan_output()`：违规内容拦截、PII 自动脱敏。
- 参数限流 `rate_check_and_incr()`：单用户每日调用量（配合会话轮次限制）。
- 日志审计 `audit()`：所有拦截/拒绝全量落库（优雅降级）。

### 5.4 后台任务 BackgroundTasks

`/tasks` 立即返回任务 ID，真正的耗时处理放到 `BackgroundTasks` 里在响应之后执行；客户端用 `GET /tasks/{id}` 轮询进度。

### 5.5 依赖注入

- `Depends(get_chat_services)` 等工厂依赖：注入有状态的服务/仓储（单例）。
- `Depends(FetchService)`：无状态服务由 FastAPI 直接实例化。
- `Depends(get_current_user)`：**鉴权依赖**，缺失 `x-user-id` 头时抛 `401`。

### 5.6 全局中间件

`core/middleware.py` 用**原始 ASGI 中间件**（非 `BaseHTTPMiddleware`，避免与 TestClient 死锁）拦截所有 HTTP 请求：生成/透传 `x-request-id`、统计耗时并写回响应头、输出结构化日志。WebSocket 请求直接透传。

### 5.7 多供应商在线问答（SSE 流式）

`/chat/ask/stream` 对接真实大模型（当前已接入 **DeepSeek** 与 **智谱 GLM**），以 **SSE** 流式返回。配套前端在同级目录 `ai-chat-react`（React + Vite）。

设计要点（可扩展）：
- 二者都走 **OpenAI 兼容协议**（`/chat/completions` + SSE），共用同一套流式解析逻辑（`services/chat_service.py` 的 `ChatService`），区别只在 base_url / model / api_key。
- 供应商由请求体 `provider` 字段选择（如 `"deepseek"` / `"glm"`），不传则用 `core/config.default_provider`。
- 供应商实例集中在 `core/deps.chat_services` 注册表；**新增一个供应商只需：① 在 `core/config` 加一段配置 ② 在 `chat_services` 注册一行**，业务代码无需改动。
- 控制参数（system_prompt / temperature / max_tokens / top_p / 惩罚项）由请求体传入，缺省取 `core/config`。
- 需要先配置对应 API Key：复制 `.env.example` 为 `.env` 并填入（或在启动前 `export` 同名环境变量）。

### 5.8 记忆分层 / 熔断 / 限流 / 断流续传

- **记忆分层**（`core/memory.py`）：运行时短期记忆在内存维护完整消息列表，流式实时追加，结束才落库（读写分离）；上下文超长时自动用模型把早期历史压缩为摘要（`SUMMARY_COMPRESSION_ENABLED`）。切换模型（`provider`）复用同一套历史。
- **第三方接口熔断**（`core/circuit_breaker.py`）：每个供应商支持主 + 备用 Key（`DEEPSEEK_API_KEYS=k1,k2`），连续失败达到 `CB_FAILURE_THRESHOLD` 熔断并自动切换；**无备用 Key 时首次失败即直接返回友好提示（fail-fast，不反复重试烧 token）**。
- **QPS / 并发限流**（`core/ratelimit.py`）：按 `ip:<ip>` / `session:<id>` 滑动窗口限流（见 `QPS_PER_IP` / `QPS_PER_SESSION`）。
- **异常中断 / 断流续传**：流式过程探测客户端断开即停止第三方模型请求并保存片段；重连带 `resume_from` 只补推未返回片段（`core/stream_writer.py` 负责 SSE 预缓存块 + 节流 + 首包加速）。
- 详见根目录 README 第 8 节。

```bash
# 1) 配置 key（二选一）
export DEEPSEEK_API_KEY=sk-xxxx        # DeepSeek
export GLM_API_KEY=your-glm-key        # 智谱 GLM（可选，启用 glm 时需要）
# 或复制 .env.example 为 .env 后填入
# 2) 启动后端
python dev.py
# 3) 另开终端启动前端
cd ../ai-chat-react && npm install && npm run dev
```

---

## 6. Docker

仓库已提供 `Dockerfile` 与 `.dockerignore`，并可由根目录 `docker-compose.yml` 与前端、MySQL 一起编排：

```bash
# 构建后端镜像
docker build -t ai-chat-backend .

# 或一键编排（前端 + 后端 + MySQL）：在仓库根目录执行
docker compose up --build
```

生产启动命令（`CMD`）：

```
uvicorn main:app --host 0.0.0.0 --port 8000
```

> 容器网络内通过环境变量 `DB_HOST` 指向 MySQL 服务（见根目录 `docker-compose.yml`）。

---

## 7. 用到的库与落点

| 库 | 落点 |
|---|---|
| httpx | `services/fetch_service.py`（异步抓取 + tenacity 重试）、`services/chat_service.py`（多供应商流式问答 SSE） |
| requests | `services/fetch_service.py`（经 `anyio.to_thread` 线程池） |
| pydantic | `models/schemas.py` + 各路由 `response_model` |
| tenacity | `services/llm_service.py`、`services/fetch_service.py`、`services/chat_service.py`（指数退避） |
| asyncio | `fetch_batch`（gather）、`stream_generate`（逐 token） |
| anyio | `fetch_service.fetch_requests`（to_thread 丢线程池） |
| pymysql | `core/db.py`、`core/conversation_store.py` |
| loguru + structlog | `core/logging.py`（JSON 结构化日志 → loguru 输出） |

---

## 8. 常见问题

**Q：为什么中间件用原始 ASGI 而不是 BaseHTTPMiddleware？**
A：`BaseHTTPMiddleware` 在 `TestClient`（anyio portal）下会与 async 端点死锁；原始 ASGI 中间件更轻量且无此问题，同样能全局拦截请求。

**Q：WebSocket 在 TestClient 里会卡住？**
A：这是 TestClient 的已知限制（portal 重入）。请用真实 uvicorn 服务 + websockets 客户端测试。

**Q：怎么把 mock LLM 换成真实模型？**
A：聊天主路径已接入真实大模型（见 `services/chat_service.py`）；`services/llm_service.py` 仅作 WebSocket 演示用的 mock，替换其内部 `generate` / `stream_generate` 即可对接其它模型。

**Q：后台任务进度会丢吗？**
A：任务状态存在进程内存（`task_service` 单例），重启进程即丢失。生产可换成 Redis / 数据库 + Celery / ARQ。

**Q：怎么把会话存储从 MySQL 换成别的？**
A：只需替换 `core/conversation_store.py` 的 `ConversationStore` 实现，保持接口不变，路由层无需改动。
