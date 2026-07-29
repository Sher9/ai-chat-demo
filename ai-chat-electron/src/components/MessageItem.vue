<template>
  <div class="msg" :class="role">
    <div class="avatar" :class="role">
      <svg v-if="role === 'assistant'" viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.8">
        <path d="M12 3l1.8 4.6L18 9.4l-4.2 1.8L12 16l-1.8-4.8L6 9.4l4.2-1.8Z" />
        <circle cx="18.5" cy="17.5" r="1.6" />
      </svg>
      <span v-else>我</span>
    </div>
    <div class="bubble" :class="role">
      <div v-if="role === 'assistant'" class="markdown" :class="{ loading }" v-html="rendered"></div>
      <div v-else class="plain">{{ content }}</div>
      <span v-if="loading" class="cursor"></span>
      <div v-if="role === 'assistant' && meta" class="meta-line">
        <span class="meta-text">{{ meta.provider }} · {{ meta.model }}</span>
        <span v-if="totalTokens != null" class="meta-text">· {{ totalTokens }} tokens</span>
        <span v-if="meta.cached" class="badge">缓存命中</span>
        <span v-if="meta.compressed" class="badge">已压缩</span>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onUnmounted } from 'vue'
import { renderMarkdown } from '../markdown'

const props = defineProps({
  role: { type: String, required: true },
  content: { type: String, default: '' },
  loading: { type: Boolean, default: false },
  meta: { type: Object, default: null }
})

const totalTokens = computed(() => props.meta?.usage?.total_tokens ?? null)

// 流式期间也实时渲染 markdown：用 requestAnimationFrame 把渲染限频到“每帧最多一次”，
// 把一帧内到达的多条 token 合并到同一次渲染，避免每条 token 都重建整段 DOM 造成的停顿。
const rendered = ref(renderMarkdown(props.content))
let rafId = null

function renderNow() {
  rafId = null
  rendered.value = renderMarkdown(props.content)
}

function scheduleRender() {
  if (rafId != null) return // 已排队，等下一帧即可（合并突发 token）
  rafId = requestAnimationFrame(renderNow)
}

watch(
  () => props.content,
  () => {
    if (props.loading) scheduleRender()
    else renderNow()
  }
)

// 回答完成（loading 置 false）时立即出最终排版
watch(
  () => props.loading,
  (v) => {
    if (!v) renderNow()
  }
)

onUnmounted(() => {
  if (rafId != null) cancelAnimationFrame(rafId)
})
</script>

<style scoped>
.msg {
  display: flex;
  gap: 12px;
  margin-bottom: 22px;
  align-items: flex-start;
}
.msg.user {
  flex-direction: row-reverse;
}
.avatar {
  width: 36px;
  height: 36px;
  border-radius: 11px;
  flex-shrink: 0;
  display: grid;
  place-items: center;
  font-size: 13px;
  font-weight: 600;
  color: #fff;
  background: linear-gradient(135deg, var(--primary), var(--primary-hover));
  box-shadow: var(--shadow-sm);
}
.avatar.user {
  background: var(--btn-hover);
  color: var(--text);
}
.bubble {
  max-width: 78%;
  background: var(--bubble-bg);
  border: 1px solid var(--border);
  border-radius: 4px 16px 16px 16px;
  padding: 12px 15px;
  color: var(--text);
  line-height: 1.65;
  font-size: 14.5px;
  box-shadow: var(--shadow-sm);
}
.msg.user .bubble {
  background: var(--user-bubble);
  border-color: transparent;
  border-radius: 16px 4px 16px 16px;
  color: var(--user-text);
}
.plain {
  white-space: pre-wrap;
  word-break: break-word;
}
.cursor {
  display: inline-block;
  width: 7px;
  height: 15px;
  margin-left: 2px;
  vertical-align: text-bottom;
  background: var(--primary);
  border-radius: 2px;
  animation: blink 1.05s steps(2, start) infinite;
}
.msg.user .cursor {
  background: #fff;
}
@keyframes blink {
  50% {
    opacity: 0;
  }
}
.meta-line {
  margin-top: 8px;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
  font-size: 11.5px;
  color: var(--text-tertiary);
}
.meta-text {
  white-space: nowrap;
}
.badge {
  font-size: 10.5px;
  padding: 1px 6px;
  border-radius: 999px;
  background: var(--btn-bg);
  border: 1px solid var(--border);
  color: var(--text-secondary);
  white-space: nowrap;
}
</style>
