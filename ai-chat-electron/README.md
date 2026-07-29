# AI Chat 桌面端 (Electron + Vue3)

与 `ai-chat-react` web 端功能完全一致的桌面客户端，基于 **Electron + Vue3 + Vite** 开发。

## 功能

- 多模型对话（顶部切换模型）
- SSE 流式输出（边生成边显示，支持「停止」）
- 多会话管理：新建 / 切换 / 重命名 / 删除
- 对话参数设置：历史长度、Temperature、Top P、Max Tokens、Penalty、系统提示词
- 主题切换：默认 / 暗色 / 蓝色 / 绿色 / 护眼
- 后端地址可配置（默认 `http://localhost:8000`）

## 与 web 端的关系

UI 与交互逻辑移植自 `ai-chat-react`，后端接口（`/api/...`）与原 Python 后端（`ai-chat-py`）保持一致。
桌面端通过 Electron 预加载脚本从主进程获取后端地址，也可在「设置」中修改并持久化。

## 运行前准备

需要先启动后端服务（FastAPI，默认 `http://localhost:8000`）：

```bash
# 在 ai-chat-py 目录
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000
# 或直接 python main.py
```

## 开发

```bash
npm install
npm run dev        # 启动 Vite + Electron 开发模式（带热更新）
```

## 打包

```bash
npm run dist:win    # 生成 Windows 安装包 (release/)
npm run dist:mac    # 生成 macOS dmg
npm run dist:linux  # 生成 Linux AppImage
# 或跨平台：npm run build
```

## 目录结构

```
ai-chat-electron/
├── electron/
│   ├── main.js        # Electron 主进程（窗口、IPC、后端地址下发）
│   └── preload.js     # 预加载脚本（安全暴露接口给渲染进程）
├── src/
│   ├── api.js         # 后端接口封装（含 SSE 流式解析）
│   ├── markdown.js    # 零依赖 Markdown 渲染
│   ├── storage.js     # localStorage 持久化
│   ├── composables/
│   │   └── useChat.js # 全局聊天状态与逻辑
│   ├── components/    # Vue 组件（Sidebar / ChatView / MessageItem / SettingsPanel / ConfirmModal / Toast）
│   ├── App.vue
│   ├── main.js
│   └── styles.css     # 主题变量与全局样式
├── index.html
├── vite.config.js
└── package.json
```

## 自定义后端地址

1. 运行时：打开「设置 → 后端服务 → API 地址」填写并应用；
2. 打包后：在 `dist-electron/config.json` 写入 `{ "apiBase": "http://你的地址:端口" }`；
3. 启动前通过环境变量：`AI_CHAT_API_BASE=http://host:port npm run dev`。
