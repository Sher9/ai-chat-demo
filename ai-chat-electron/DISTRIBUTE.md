# AI Chat 桌面端 · 打包与分发（部署）说明

> 本文件说明如何把 `ai-chat-electron` 构建成各平台安装包并交付给最终用户。
> 它**不是服务端**，不需要 Docker / 容器——桌面端是分发给用户机器上运行的原生应用，后端由独立的 `ai-chat-py`（可用根目录 `docker-compose.yml` 一鍵起）提供。

---

## 1. 它为什么不需要 Docker

| 组件 | 形态 | 部署方式 |
|---|---|---|
| `ai-chat-py` 后端 | 长期运行的服务 | **Docker / 直接运行**（见根目录 `docker-compose.yml`） |
| `ai-chat-react` Web 端 | 网站 | **Docker**（nginx 镜像，已编排进 compose） |
| `ai-chat-electron` 桌面端 | 用户本机的原生 App | **打包为安装包分发**（NSIS / dmg / AppImage） |

桌面端和 Web 端共用同一个后端 API（`/api/...`）。所以部署架构是：

```
                    ┌─────────────────────────────┐
   用户机器 A ──────▶│ AI Chat 桌面端 (exe/dmg/app) │──┐
                    └─────────────────────────────┘  │
                                                      │  HTTP /api/*  (SSE 流式)
                    ┌─────────────────────────────┐  │
   浏览器 ─────────▶│ ai-chat-react (nginx:80)    │──┤
                    └─────────────────────────────┘  │
                                                      ▼
                                          ┌──────────────────────┐
                                          │ ai-chat-py (FastAPI) │  ← 用 docker-compose 起
                                          │ + MySQL + Redis      │
                                          └──────────────────────┘
```

结论：**只需要在服务器上跑后端（Docker 或裸跑）**，桌面端打包后发给用户双击安装即可，用户填入后端地址就能用。

---

## 2. 前置要求

- **Node.js 18+**（electron 30 需要）；npm 已配置国内镜像（`ELECTRON_MIRROR` 等，见下方「常见坑」）。
- **首次打包需联网下载 Electron 二进制**（约几十 MB），来自 `https://cdn.npmmirror.com/binaries/electron/`。
- **必须已有一个可达的后端**（默认 `http://localhost:8000`，或任意 `http://host:port`）。

```bash
cd ai-chat-electron
npm install
```

---

## 3. 打包命令

```bash
npm run dist:win    # Windows 安装包  -> release/AI Chat Setup *.exe  (NSIS)
npm run dist:mac    # macOS 磁盘镜像  -> release/*.dmg
npm run dist:linux  # Linux 镜像      -> release/*.AppImage

# 仅打目录（不生成安装包，便于调试）
npm run dist        # 等价于 electron-builder --dir
```

产物输出在 `release/` 目录。跨平台打包通常需在对应操作系统上进行（Windows 上打 macOS 包需额外配置，不推荐）。

---

## 4. 分发后：用户怎么连后端

后端地址优先级（见 `electron/main.js` 的 `resolveApiBase()`）：

1. **环境变量** `AI_CHAT_API_BASE`（启动前设置，最高优先级）
2. **配置文件** `dist-electron/config.json`（打包放进 `release/win-unpacked/resources/app/dist-electron/config.json`，或开发态 `ai-chat-electron/dist-electron/config.json`）
3. **应用内设置**：「设置 → 后端服务 → API 地址」填写并应用（运行时持久化）
4. **默认值** `http://localhost:8000`

### 方式 A：打包时固定后端地址（推荐给内网/企业分发）
在打包前于 `dist-electron/config.json` 写入：
```json
{ "apiBase": "http://10.0.0.5:8000" }
```
> 注：打包后该文件位于 `release/win-unpacked/resources/app/dist-electron/config.json`，可直接编辑后重新压缩/分发，无需重新打包。

### 方式 B：启动前用环境变量（适合脚本/批处理）
```powershell
# Windows
$env:AI_CHAT_API_BASE="http://10.0.0.5:8000"; Start-Process "release\AI Chat Setup 1.0.0.exe"
```
```bash
# macOS / Linux
AI_CHAT_API_BASE=http://10.0.0.5:8000 ./release/AI\ Chat-1.0.0.AppImage
```

### 方式 C：用户自行在界面填写
打开客户端 → 「设置 → 后端服务 → API 地址」→ 填入后端地址 → 应用。适合后端地址不固定的场景（如后端也跑在用户本机，用 `docker compose up` 起好后填 `http://localhost:8000`）。

---

## 5. 与根目录 Docker 后端的配合（典型用法）

如果你用根目录 `docker-compose.yml` 在服务器/本机起了后端：

```bash
# 仓库根目录
cp ai-chat-py/.env.example ai-chat-py/.env   # 填入 API Key
docker compose up -d --build
# 后端现在在 http://localhost:8000
```

- **同一台机器**装了桌面端：填 `http://localhost:8000` 即可。
- **另一台机器**访问服务器后端：填 `http://<服务器IP>:8000`（确保服务器防火墙放行 8000；生产建议前置反向代理 + HTTPS）。

---

## 6. 常见坑

### 6.1 打包报 `dial tcp :0` / `ERR_ELECTRON_BUILDER_CANNOT_EXECUTE`
electron-builder 下载 Electron 二进制时走了**无效代理**。若全局 `~/.npmrc` 里写了 `proxy=null` / `https-proxy=null`，会被当成真实代理地址 `http://null` → 解析成空 host + 端口 0。
**修复**：把 `~/.npmrc` 中的 `proxy`/`https-proxy` 改为空值（或注释掉），不要写 `null`：
```
# proxy=
# https-proxy=
```
并在打包前清掉 shell 里的代理变量：
```powershell
Remove-Item Env:HTTP_PROXY, Env:HTTPS_PROXY, Env:ALL_PROXY -ErrorAction SilentlyContinue
npm run dist:win
```
若你的网络必须走代理才能出网，则填真实代理地址，例如 `proxy=http://127.0.0.1:7890`。

### 6.2 安装后空白 / 无法连接后端
- 确认后端已启动且地址可达（浏览器打开 `http://<后端地址>/health` 应返回 200）。
- 桌面端默认 `http://localhost:8000`；若后端在另一台机器，必须按第 4 节改成 IP。
- 确认后端 CORS 允许来源（演示默认 `cors_origins=["*"]`；生产请改为具体域名/IP）。

### 6.3 macOS 打开提示「已损坏」/ 无法验证开发者
未签名公证的 dmg 在 macOS 上会被拦截。开发分发可右键「打开」或执行：
```bash
sudo xattr -rd com.apple.quarantine /Applications/AI\ Chat.app
```
正式发布建议配置 Apple 开发者签名与公证（electron-builder 的 `mac.identity` / `afterSign`）。

---

## 7. 开发模式（非打包）

```bash
npm install
npm run dev        # 同时起 Vite(5172) + Electron 开发窗口，支持热更新
```
开发模式下 `/api` 由 `vite.config.js` 代理到 `http://localhost:8000`（并去掉 `/api` 前缀、关闭 SSE 缓冲）。
