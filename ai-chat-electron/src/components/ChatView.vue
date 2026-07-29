<template>
  <main class="chat">
    <header class="chat-header">
      <div class="model-select">
        <svg class="ic" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.7">
          <path d="M12 3v3M12 18v3M3 12h3M18 12h3" />
          <circle cx="12" cy="12" r="4" />
        </svg>
        <select v-model="selectedModel" :disabled="!models.length">
          <option v-for="m in models" :key="m.name" :value="m.name">{{ m.name }}</option>
        </select>
      </div>

      <div class="header-right">
        <div class="theme-switch" title="主题">
          <button
            v-for="t in themes"
            :key="t.value"
            class="swatch"
            :class="{ on: theme === t.value }"
            :style="{ background: t.color }"
            :title="t.label"
            @click="applyTheme(t.value)"
          ></button>
        </div>
        <button class="icon-btn" title="设置" @click="settingsOpen = true">
          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.7">
            <circle cx="12" cy="12" r="3" />
            <path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-2.9 1.2V21a2 2 0 1 1-4 0v-.1A1.7 1.7 0 0 0 7 19.4a1.7 1.7 0 0 0-1.9.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1A1.7 1.7 0 0 0 3.6 14H3a2 2 0 1 1 0-4h.1A1.7 1.7 0 0 0 4.6 7a1.7 1.7 0 0 0-.3-1.9l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1A1.7 1.7 0 0 0 9 3.6V3a2 2 0 1 1 4 0v.1A1.7 1.7 0 0 0 15 4.6a1.7 1.7 0 0 0 1.9-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.9V9a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1Z" />
          </svg>
        </button>
      </div>
    </header>

    <div ref="scrollEl" class="messages">
      <div v-if="!messages.length" class="welcome">
        <div class="welcome-mark">AI</div>
        <h2>开始与 AI 对话</h2>
        <p>选择模型，在下方输入消息即可开始。支持流式回复与多轮会话。</p>
      </div>
      <div class="msg-wrap">
        <MessageItem
          v-for="(m, i) in messages"
          :key="i"
          :role="m.role"
          :content="m.content"
          :loading="m.loading"
          :meta="m.meta"
        />
      </div>
    </div>

    <footer class="input-area">
      <div class="input-box">
        <textarea
          v-model="input"
          placeholder="输入消息，Enter 发送，Shift + Enter 换行"
          @keydown.enter.exact.prevent="onSend"
        ></textarea>
        <button v-if="!streaming" class="send-btn" :disabled="!input.trim()" @click="onSend" title="发送">
          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8">
            <path d="M22 2 11 13" />
            <path d="M22 2 15 22l-4-9-9-4 20-7Z" />
          </svg>
        </button>
        <button v-else class="stop-btn" @click="stopStream" title="停止">
          <span class="stop-sq"></span>
        </button>
      </div>
      <p class="hint">AI 生成内容仅供参考</p>
    </footer>
  </main>
</template>

<script setup>
import { nextTick, ref, watch } from 'vue'
import MessageItem from './MessageItem.vue'
import {
  messages,
  models,
  selectedModel,
  streaming,
  settingsOpen,
  theme,
  sendMessage,
  stopStream,
  applyTheme
} from '../composables/useChat'

const input = ref('')
const scrollEl = ref(null)

const themes = [
  { value: 'default', label: '默认', color: '#e8eaed' },
  { value: 'dark', label: '暗色', color: '#15171c' },
  { value: 'blue', label: '蓝色', color: '#1c5fe0' },
  { value: 'green', label: '绿色', color: '#12a05c' },
  { value: 'sepia', label: '护眼', color: '#b9772f' }
]

async function onSend() {
  const text = input.value
  input.value = ''
  await sendMessage(text)
}

function scrollToBottom() {
  nextTick(() => {
    const el = scrollEl.value
    if (el) el.scrollTop = el.scrollHeight
  })
}
watch(() => messages.value.length, scrollToBottom)
watch(() => messages.value[messages.value.length - 1]?.content, scrollToBottom)
</script>

<style scoped>
.chat {
  flex: 1;
  display: flex;
  flex-direction: column;
  height: 100%;
  background: var(--bg);
  min-width: 0;
}
.chat-header {
  height: 58px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 18px;
  border-bottom: 1px solid var(--border);
  background: var(--header-bg);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
}
.model-select {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--text-secondary);
}
.ic {
  color: var(--text-tertiary);
}
.model-select select {
  background: transparent;
  color: var(--text);
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
  padding: 7px 12px;
  font-size: 13.5px;
  cursor: pointer;
  transition: border-color 0.2s var(--ease), background-color 0.2s var(--ease);
  appearance: none;
}
.model-select select:hover {
  border-color: var(--border-strong);
  background: var(--btn-bg);
}
.header-right {
  display: flex;
  align-items: center;
  gap: 12px;
}
.theme-switch {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 8px;
  background: var(--btn-bg);
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
}
.swatch {
  width: 16px;
  height: 16px;
  border-radius: 50%;
  border: 2px solid transparent;
  cursor: pointer;
  padding: 0;
  transition: transform 0.15s var(--ease), border-color 0.15s var(--ease);
}
.swatch:hover {
  transform: scale(1.15);
}
.swatch.on {
  border-color: var(--primary);
  box-shadow: 0 0 0 2px var(--primary-soft);
}
.icon-btn {
  width: 36px;
  height: 36px;
  display: grid;
  place-items: center;
  background: var(--btn-bg);
  color: var(--text-secondary);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  cursor: pointer;
  transition: background-color 0.18s var(--ease), color 0.18s var(--ease);
}
.icon-btn:hover {
  background: var(--btn-hover);
  color: var(--text);
}
.messages {
  flex: 1;
  overflow-y: auto;
  padding: 26px 0;
}
.msg-wrap {
  max-width: 820px;
  margin: 0 auto;
  padding: 0 24px;
  width: 100%;
}
.welcome {
  text-align: center;
  color: var(--text-secondary);
  margin-top: 18vh;
}
.welcome-mark {
  width: 56px;
  height: 56px;
  margin: 0 auto 18px;
  border-radius: 16px;
  display: grid;
  place-items: center;
  font-weight: 700;
  font-size: 20px;
  color: #fff;
  background: linear-gradient(135deg, var(--primary), var(--primary-hover));
  box-shadow: var(--shadow-md);
}
.welcome h2 {
  color: var(--text);
  font-weight: 650;
  margin: 0 0 8px;
}
.welcome p {
  font-size: 14px;
  margin: 0;
}
.input-area {
  flex-shrink: 0;
  padding: 14px 24px 18px;
  background: var(--header-bg);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  border-top: 1px solid var(--border);
}
.input-box {
  max-width: 820px;
  margin: 0 auto;
  display: flex;
  align-items: flex-end;
  gap: 10px;
  background: var(--input-bg);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius);
  padding: 8px 8px 8px 16px;
  box-shadow: var(--shadow-sm);
  transition: border-color 0.18s var(--ease), box-shadow 0.18s var(--ease);
}
.input-box:focus-within {
  border-color: var(--primary);
  box-shadow: 0 0 0 3px var(--primary-soft);
}
.input-box textarea {
  flex: 1;
  resize: none;
  height: 56px;
  max-height: 180px;
  border: none;
  background: transparent;
  color: var(--text);
  padding: 12px 0;
  font-size: 14.5px;
  line-height: 1.5;
  font-family: inherit;
}
.input-box textarea:focus {
  outline: none;
}
.send-btn,
.stop-btn {
  flex-shrink: 0;
  width: 40px;
  height: 40px;
  border: none;
  border-radius: 11px;
  cursor: pointer;
  display: grid;
  place-items: center;
  color: #fff;
  background: var(--primary);
  transition: transform 0.12s var(--ease), background-color 0.18s var(--ease),
    opacity 0.18s var(--ease);
}
.send-btn:hover {
  background: var(--primary-hover);
}
.send-btn:active {
  transform: scale(0.94);
}
.send-btn:disabled {
  background: var(--btn-bg);
  color: var(--text-tertiary);
  cursor: not-allowed;
}
.stop-btn {
  background: #e5484d;
}
.stop-btn:hover {
  background: #d23c41;
}
.stop-btn:active {
  transform: scale(0.94);
}
.stop-sq {
  width: 13px;
  height: 13px;
  border-radius: 3px;
  background: #fff;
}
.hint {
  text-align: center;
  color: var(--text-tertiary);
  font-size: 12px;
  margin: 10px 0 0;
}
</style>
