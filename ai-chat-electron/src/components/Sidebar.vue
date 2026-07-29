<template>
  <aside class="sidebar">
    <div class="brand">
      <div class="brand-mark">AI</div>
      <div class="brand-text">
        <span class="brand-name">AI Chat</span>
        <span class="brand-sub">桌面助手</span>
      </div>
    </div>

    <button class="new-btn" @click="$emit('new')">
      <span class="plus">+</span> 新建对话
    </button>

    <div class="conv-list">
      <div
        v-for="c in conversations"
        :key="c.id"
        class="conv-item"
        :class="{ active: c.id === currentId }"
        @click="$emit('select', c.id)"
      >
        <span class="conv-dot" v-if="c.id === currentId"></span>
        <span class="conv-title" :title="c.title">{{ c.title || '新对话' }}</span>
        <span class="conv-actions" @click.stop>
          <button class="icon" title="重命名" @click="$emit('rename', { id: c.id, title: c.title })">
            <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8">
              <path d="M12 20h9" />
              <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z" />
            </svg>
          </button>
          <button class="icon" title="删除" @click="$emit('delete', c.id)">
            <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8">
              <path d="M3 6h18" />
              <path d="M8 6V4h8v2" />
              <path d="M19 6l-1 14H6L5 6" />
            </svg>
          </button>
        </span>
      </div>
      <p v-if="!conversations.length" class="empty">还没有对话，点击上方新建</p>
    </div>
  </aside>
</template>

<script setup>
import { conversations, currentId } from '../composables/useChat'

defineEmits(['new', 'select', 'rename', 'delete'])
</script>

<style scoped>
.sidebar {
  width: 272px;
  flex-shrink: 0;
  background: var(--sidebar-bg);
  border-right: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  height: 100%;
}
.brand {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 18px 18px 14px;
}
.brand-mark {
  width: 38px;
  height: 38px;
  border-radius: 11px;
  display: grid;
  place-items: center;
  font-weight: 700;
  font-size: 15px;
  color: #fff;
  background: linear-gradient(135deg, var(--primary), var(--primary-hover));
  box-shadow: var(--shadow-sm);
}
.brand-text {
  display: flex;
  flex-direction: column;
  line-height: 1.25;
}
.brand-name {
  font-weight: 650;
  font-size: 15px;
  color: var(--text);
}
.brand-sub {
  font-size: 12px;
  color: var(--text-tertiary);
}
.new-btn {
  margin: 0 14px 14px;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  border: none;
  background: var(--primary);
  color: #fff;
  border-radius: var(--radius-sm);
  padding: 11px;
  cursor: pointer;
  font-size: 14px;
  font-weight: 550;
  box-shadow: var(--shadow-sm);
  transition: transform 0.12s var(--ease), background-color 0.2s var(--ease),
    box-shadow 0.2s var(--ease);
}
.new-btn:hover {
  background: var(--primary-hover);
  box-shadow: var(--shadow-md);
}
.new-btn:active {
  transform: scale(0.98);
}
.plus {
  font-size: 18px;
  line-height: 1;
}
.conv-list {
  flex: 1;
  overflow-y: auto;
  padding: 4px 10px 12px;
}
.conv-item {
  position: relative;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px 10px 14px;
  border-radius: var(--radius-sm);
  cursor: pointer;
  color: var(--text);
  margin-bottom: 4px;
  transition: background-color 0.18s var(--ease), color 0.18s var(--ease);
}
.conv-item:hover {
  background: var(--btn-hover);
}
.conv-item.active {
  background: var(--active-bg);
  color: var(--active-text);
  font-weight: 550;
}
.conv-dot {
  position: absolute;
  left: 4px;
  width: 4px;
  height: 18px;
  border-radius: var(--radius-pill);
  background: var(--primary);
}
.conv-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
  font-size: 14px;
}
.conv-actions {
  display: none;
  gap: 2px;
}
.conv-item:hover .conv-actions {
  display: inline-flex;
}
.icon {
  width: 26px;
  height: 26px;
  display: grid;
  place-items: center;
  border: none;
  background: transparent;
  cursor: pointer;
  color: var(--text-secondary);
  border-radius: 7px;
  transition: background-color 0.15s var(--ease), color 0.15s var(--ease);
}
.icon:hover {
  background: rgba(127, 127, 127, 0.18);
  color: var(--text);
}
.empty {
  color: var(--text-tertiary);
  text-align: center;
  margin-top: 28px;
  font-size: 13px;
  padding: 0 16px;
}
</style>
