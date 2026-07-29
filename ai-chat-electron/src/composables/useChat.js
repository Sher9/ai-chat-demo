// 全局聊天状态与逻辑（单例），对应 web 端 App.jsx 中的状态管理。
import { ref, reactive } from 'vue'
import * as api from '../api'
import {
  loadSettings,
  saveSettingsLocal,
  loadTheme,
  saveThemeLocal,
  loadApiBase,
  saveApiBaseLocal
} from '../storage'

export const models = ref([])
export const conversations = ref([])
export const currentId = ref(null)
export const messages = ref([])
export const streaming = ref(false)
export const theme = ref('default')
export const toasts = reactive([])
export const selectedModel = ref('')
export const settingsOpen = ref(false)

export const settings = reactive({
  max_history: 20,
  max_history_enabled: false,
  temperature: 0.7,
  top_p: 0.9,
  max_tokens: 8192,
  presence_penalty: 0,
  frequency_penalty: 0,
  system_prompt: ''
})

let abortCtrl = null
let toastSeq = 0

export function showToast(message, type = 'info') {
  const id = ++toastSeq
  toasts.push({ id, message, type })
  setTimeout(() => {
    const i = toasts.findIndex((t) => t.id === id)
    if (i !== -1) toasts.splice(i, 1)
  }, 3000)
}

export async function init() {
  await api.initApiBase()
  // 若本地已保存过 API 地址，则覆盖主进程默认值
  const saved = loadApiBase()
  if (saved) await api.setApiBase(saved)

  const savedTheme = loadTheme()
  if (savedTheme) {
    theme.value = savedTheme
    document.documentElement.setAttribute('data-theme', savedTheme)
  }
  hydrateSettings(loadSettings())

  try {
    await loadModels()
  } catch (e) {
    showToast('加载模型列表失败：' + e.message, 'error')
  }
  try {
    await loadConversations()
  } catch (e) {
    showToast('加载对话失败：' + e.message, 'error')
  }
}

// 仅用本地存储的值刷新内存状态，不回写后端
function hydrateSettings(s) {
  if (!s) return
  Object.assign(settings, {
    max_history: s.max_history ?? 20,
    max_history_enabled: s.max_history_enabled ?? false,
    temperature: s.temperature ?? 0.7,
    top_p: s.top_p ?? 0.9,
    max_tokens: s.max_tokens ?? 8192,
    presence_penalty: s.presence_penalty ?? 0,
    frequency_penalty: s.frequency_penalty ?? 0,
    system_prompt: s.system_prompt ?? ''
  })
}

export async function loadModels() {
  const data = await api.fetchModels()
  models.value = data.models || []
  if (!selectedModel.value && models.value.length) {
    selectedModel.value = models.value[0].name
  }
}

export async function loadConversations() {
  const data = await api.fetchConversations()
  conversations.value = data.conversations || []
  if (!currentId.value && conversations.value.length) {
    await selectConversation(conversations.value[0].id)
  }
}

export async function selectConversation(id) {
  currentId.value = id
  try {
    const data = await api.fetchMessages(id)
    messages.value = data.messages || []
  } catch (e) {
    showToast('加载消息失败：' + e.message, 'error')
  }
}

export async function newConversation() {
  try {
    const conv = await api.createConversation('新对话')
    conversations.value.unshift(conv)
    currentId.value = conv.id
    messages.value = []
  } catch (e) {
    showToast('创建对话失败：' + e.message, 'error')
  }
}

export async function renameConversation(id, title) {
  try {
    await api.renameConversation(id, title)
    const c = conversations.value.find((x) => x.id === id)
    if (c) c.title = title
  } catch (e) {
    showToast('重命名失败：' + e.message, 'error')
  }
}

export async function removeConversation(id) {
  try {
    await api.deleteConversation(id)
    conversations.value = conversations.value.filter((x) => x.id !== id)
    if (currentId.value === id) {
      currentId.value = null
      messages.value = []
      if (conversations.value.length) await selectConversation(conversations.value[0].id)
    }
  } catch (e) {
    showToast('删除失败：' + e.message, 'error')
  }
}

export function stopStream() {
  if (abortCtrl) abortCtrl.abort()
  streaming.value = false
}

export async function sendMessage(text) {
  const content = (text || '').trim()
  if (!content || streaming.value) return

  // 没有当前对话则先创建
  if (!currentId.value) {
    await newConversation()
    if (!currentId.value) return
  }

  const userMsg = { role: 'user', content }
  const assistantMsg = { role: 'assistant', content: '', loading: true, meta: null }

  // 完整历史（不含当前空 assistant），发给模型做上下文；与 web 端一致：
  // 过滤掉 content 为空的消息，否则后端 content 需 >=1 字符会 422。
  const history = messages.value
    .filter((m) => (m.content ?? '').trim() !== '')
    .map((m) => ({ role: m.role, content: m.content }))

  messages.value.push(userMsg, assistantMsg)
  // 关键：从响应式数组里取回代理引用再修改。
  // 直接改外层 assistantMsg（原始对象）会绕过 Vue 的 set 拦截，导致流式期间不触发重渲染，
  // 只能等 streaming 置 false 时一次性刷新——表现为“全部返回完才渲染”。
  const assistantMsgProxy = messages.value[messages.value.length - 1]

  const opts = {}
  if (settings.max_history_enabled) opts.max_history = settings.max_history
  if (settings.temperature != null) opts.temperature = settings.temperature
  if (settings.top_p != null) opts.top_p = settings.top_p
  // 下限钳制：保证输出长度足够，避免 localStorage 残留的旧小值（如 2048）导致长回答被截断。
  // 用户在设置面板主动设置更大的值（≤后端上限 200000）仍被尊重。
  opts.max_tokens = Math.max(Number(settings.max_tokens) || 0, 8192)
  if (settings.presence_penalty != null) opts.presence_penalty = settings.presence_penalty
  if (settings.frequency_penalty != null) opts.frequency_penalty = settings.frequency_penalty
  if (settings.system_prompt) opts.system_prompt = settings.system_prompt

  streaming.value = true
  abortCtrl = new AbortController()

  try {
    await api.chatStream({
      conversation_id: currentId.value,
      model: selectedModel.value,
      messages: [...history, { role: 'user', content }],
      params: opts,
      signal: abortCtrl,
      onToken: (tok) => {
        assistantMsgProxy.content += tok
      },
      onError: (err) => {
        assistantMsgProxy.content += `\n\n[错误] ${err.message}`
        showToast('对话出错：' + err.message, 'error')
      },
      onDone: (_, meta) => {
        assistantMsgProxy.loading = false
        if (meta) assistantMsgProxy.meta = meta
      }
    })
  } catch (e) {
    if (e.name !== 'AbortError') {
      assistantMsg.content += `\n\n[错误] ${e.message}`
      showToast('对话出错：' + e.message, 'error')
    }
    assistantMsg.loading = false
  } finally {
    streaming.value = false
    abortCtrl = null
    // 标题若为默认，用首条用户消息更新
    const conv = conversations.value.find((x) => x.id === currentId.value)
    if (conv && (conv.title === '新对话' || !conv.title)) {
      conv.title = content.slice(0, 20)
    }
  }
}

export async function applyTheme(t) {
  theme.value = t
  saveThemeLocal(t)
  document.documentElement.setAttribute('data-theme', t)
  try {
    await api.saveTheme(t)
  } catch (e) {
    showToast('同步主题失败：' + e.message, 'error')
  }
}

export async function applySettings(s) {
  Object.assign(settings, s)
  saveSettingsLocal({ ...settings })
  try {
    await api.saveSettings({ ...settings })
    showToast('设置已保存', 'success')
  } catch (e) {
    showToast('保存设置失败：' + e.message, 'error')
  }
}

export async function changeApiBase(v) {
  await api.setApiBase(v)
  saveApiBaseLocal(v)
  showToast('后端地址已更新，正在重新加载…', 'success')
  await loadModels()
  await loadConversations()
}
