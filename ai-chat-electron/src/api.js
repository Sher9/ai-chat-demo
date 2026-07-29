// 后端 API 封装，与 web 端 api.js 保持一致：
// - dev：页面运行在 vite dev server(5172)，请求相对 /api/chat/...，由 vite 代理去掉
//        /api 前缀转发到后端(8000)，即与 web 端完全一致的 /api/* 契约。
// - prod：页面为本地 file:// 没有代理，直接请求后端真实路径 /chat/...（base 取自主进程下发的 apiBase）。
// 两种方式最终都命中后端 routers/chat.py 的 /chat/* 路由，无需改动服务端。
import { ref } from 'vue'

const apiBase = ref('') // 由 initApiBase() 异步填充

export async function initApiBase() {
  if (apiBase.value) return apiBase.value
  try {
    if (window.electronAPI?.getApiBase) {
      apiBase.value = await window.electronAPI.getApiBase()
    }
  } catch (_) {
    /* ignore */
  }
  if (!apiBase.value) apiBase.value = 'http://localhost:8000'
  return apiBase.value
}

export function getApiBase() {
  return apiBase.value || 'http://localhost:8000'
}

export function setApiBase(v) {
  apiBase.value = (v || '').replace(/\/$/, '') || 'http://localhost:8000'
  if (window.electronAPI?.setApiBase) {
    try {
      window.electronAPI.setApiBase(apiBase.value)
    } catch (_) {
      /* ignore */
    }
  }
}

const base = () => apiBase.value || 'http://localhost:8000'

// 统一构造请求地址：
// dev / prod 统一直连后端（如 http://localhost:8000/chat/providers）。
// 为什么 dev 也不走 /api 代理：vite 的 dev 代理（http-proxy）会缓冲 SSE 响应体，
// 导致流式回答"很久才一次性返回"。后端 CORS 为 "*"，渲染进程跨域直连无碍。
function buildUrl(path) {
  return `${base()}${path}`
}

async function parseError(res) {
  let detail = ''
  try {
    const data = await res.json()
    detail = data.detail || ''
  } catch (_) {
    /* ignore */
  }
  return `${res.status} ${res.statusText}${detail ? ' - ' + detail : ''}`
}

// 模型（供应商）列表：对齐 web 端 GET /api/chat/providers
export async function fetchModels() {
  const r = await fetch(buildUrl('/chat/providers'))
  if (!r.ok) throw new Error(await parseError(r))
  const data = await r.json()
  const providers = data.providers || []
  return {
    models: providers.map((p) => ({
      name: p.id,
      label: p.id,
      provider: p.id,
      model: p.model,
      context_tokens: p.context_tokens
    }))
  }
}

// SSE 流式对话：对齐 web 端 POST /api/chat/ask/stream。
// payload: { conversation_id, model, messages, params, onToken, onDone, onError, signal }
export async function chatStream({ conversation_id, model, messages, params, onToken, onDone, onError, signal }) {
  const body = {
    messages: messages || [],
    provider: model || '',
    conversation_id: conversation_id || '',
    ...(params || {})
  }
  const ctrl = signal || new AbortController()
  const r = await fetch(buildUrl('/chat/ask/stream'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal: ctrl.signal
  })
  if (!r.ok) {
    const err = new Error(await parseError(r))
    onError?.(err)
    return
  }

  const reader = r.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let convId = conversation_id

  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })

    let idx
    while ((idx = buffer.indexOf('\n\n')) !== -1) {
      const raw = buffer.slice(0, idx)
      buffer = buffer.slice(idx + 2)
      const line = raw.startsWith('data:') ? raw.slice(5).trim() : raw.trim()
      if (!line) continue
      try {
        const data = JSON.parse(line)
        if (data.type === 'delta') {
          onToken?.(data.content ?? '')
        } else if (data.type === 'done') {
          if (data.conversation_id) convId = data.conversation_id
          // 透传 done 元数据（provider / model / usage 等），供 UI 在回答下方展示
          onDone?.(convId, {
            provider: data.provider,
            model: data.model,
            cached: data.cached,
            compressed: data.compressed,
            resumed: data.resumed,
            partial: data.partial,
            redacted: data.redacted,
            usage: data.usage || null
          })
        } else if (data.type === 'error') {
          onError?.(new Error(data.message || '服务错误'))
        }
      } catch (_) {
        /* 忽略无法解析的分片 */
      }
    }
  }
  onDone?.(convId)
}

// 会话列表：对齐 web 端 GET /api/chat/conversations（返回裸数组）
export async function fetchConversations() {
  const r = await fetch(buildUrl('/chat/conversations'))
  if (!r.ok) throw new Error(await parseError(r))
  const list = await r.json()
  return { conversations: Array.isArray(list) ? list : [] }
}

// 创建会话：对齐 web 端 POST /api/chat/conversations {title, provider}
export async function createConversation(title = '新对话', provider = '') {
  const r = await fetch(buildUrl('/chat/conversations'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title, provider })
  })
  if (!r.ok) throw new Error(await parseError(r))
  return r.json()
}

// 消息：对齐 web 端 GET /api/chat/conversations/{id}（响应含 messages）
export async function fetchMessages(conversationId) {
  const r = await fetch(buildUrl(`/chat/conversations/${conversationId}`))
  if (!r.ok) throw new Error(await parseError(r))
  const conv = await r.json()
  return { messages: conv.messages || [] }
}

export async function renameConversation(id, title) {
  const r = await fetch(buildUrl(`/chat/conversations/${id}`), {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title })
  })
  if (!r.ok) throw new Error(await parseError(r))
  return r.json()
}

export async function deleteConversation(id) {
  const r = await fetch(buildUrl(`/chat/conversations/${id}`), { method: 'DELETE' })
  if (!r.ok) throw new Error(await parseError(r))
  return true
}

// 设置 / 主题：与 web 端一致，纯前端（localStorage），不请求后端（后端无该接口）。
export async function fetchSettings() {
  return {}
}
export async function saveSettings(settings) {
  return settings
}
export async function fetchTheme() {
  return 'default'
}
export async function saveTheme(theme) {
  return theme
}
