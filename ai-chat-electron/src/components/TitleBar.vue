<template>
  <div class="titlebar" @dblclick="maximize">
    <div class="tb-left">
      <div class="logo">
        <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.9">
          <path d="M12 3 4 7v5c0 4.4 3.4 8 8 9 4.6-1 8-4.6 8-9V7l-8-4Z" />
          <path d="M9.5 12l1.8 1.8L15 10" />
        </svg>
        <span class="logo-text">AI Chat</span>
      </div>

      <nav class="menu-area" @mouseleave="scheduleClose">
        <div
          v-for="m in menus"
          :key="m.label"
          class="menu-item"
          :class="{ open: openMenu === m.label }"
          @click="toggle(m.label)"
          @mouseenter="onMenuHover(m.label)"
        >
          {{ m.label }}
          <div v-if="openMenu === m.label" class="dropdown" @click.stop>
            <div
              v-for="item in m.items"
              :key="item.label"
              class="dd-item"
              :class="{ 'dd-sep': item.label === '分隔' }"
              @click="runItem(item)"
            >
              <template v-if="item.label !== '分隔'">
                <span>{{ item.label }}</span>
                <span v-if="item.shortcut" class="shortcut">{{ item.shortcut }}</span>
              </template>
            </div>
          </div>
        </div>
      </nav>
    </div>

    <div class="tb-right">
      <div class="win-btn" title="最小化" @click="minimize">
        <svg viewBox="0 0 12 12" width="12" height="12"><rect x="2" y="5.5" width="8" height="1.2" fill="currentColor" /></svg>
      </div>
      <div class="win-btn" title="最大化" @click="maximize">
        <svg viewBox="0 0 12 12" width="12" height="12"><rect x="2" y="2" width="8" height="8" fill="none" stroke="currentColor" stroke-width="1.2" /></svg>
      </div>
      <div class="win-btn close" title="关闭" @click="close">
        <svg viewBox="0 0 12 12" width="12" height="12">
          <path d="M3 3l6 6M9 3l-6 6" stroke="currentColor" stroke-width="1.3" />
        </svg>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'

const openMenu = ref('')

function call(apiFn, ...args) {
  const api = window.electronAPI
  if (api) apiFn(api, ...args)
}

const menus = [
  {
    label: '编辑',
    items: [
      { label: '撤销', role: 'undo', shortcut: 'Ctrl+Z' },
      { label: '重做', role: 'redo', shortcut: 'Ctrl+Y' },
      { label: '分隔' },
      { label: '剪切', role: 'cut', shortcut: 'Ctrl+X' },
      { label: '复制', role: 'copy', shortcut: 'Ctrl+C' },
      { label: '粘贴', role: 'paste', shortcut: 'Ctrl+V' }
    ]
  },
  {
    label: '视图',
    items: [
      { label: '重新加载', role: 'reload', shortcut: 'Ctrl+R' },
      { label: '切换开发者工具', role: 'devtools', shortcut: 'F12' }
    ]
  },
  {
    label: '窗口',
    items: [
      { label: '最小化', action: 'minimize' },
      { label: '最大化', action: 'maximize' },
      { label: '关闭', action: 'close' }
    ]
  },
  {
    label: '帮助',
    items: [
      { label: '关于 AI Chat', action: 'about' }
    ]
  }
]

function toggle(label) { openMenu.value = openMenu.value === label ? '' : label }
function onMenuHover(label) { cancelClose(); if (openMenu.value) openMenu.value = label }

// 离开菜单区后短暂延迟再关闭，给鼠标从菜单项移动到下拉框（或切换相邻菜单项）留出时间，
// 避免“鼠标还没移到下拉框上，下拉框就消失”的问题。
let closeTimer = null
function scheduleClose() {
  cancelClose()
  closeTimer = setTimeout(() => { openMenu.value = '' }, 220)
}
function cancelClose() {
  if (closeTimer) { clearTimeout(closeTimer); closeTimer = null }
}
function closeAll() { cancelClose(); openMenu.value = '' }

function runItem(item) {
  openMenu.value = ''
  if (!item.action && !item.role) return
  if (item.action === 'minimize') minimize()
  else if (item.action === 'maximize') maximize()
  else if (item.action === 'close') close()
  else if (item.role) call((api) => api.menuAction(item.role))
}

function minimize()  { call((api) => api.windowMinimize()) }
function maximize()  { call((api) => api.windowMaximize()) }
function close()     { call((api) => api.windowClose()) }
</script>

<style scoped>
/* ======== 标题栏 ======== */
.titlebar {
  height: 40px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 0 0 12px;
  background: var(--header-bg);
  border-bottom: 1px solid var(--border);
  -webkit-app-region: drag;
  user-select: none;
}

/* ======== 左侧：logo + 菜单 ======== */
.tb-left {
  display: flex;
  align-items: center;
  gap: 14px;
  height: 100%;
  -webkit-app-region: no-drag;
}
.logo {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--primary);
  font-weight: 650;
  font-size: 14px;
}
.logo-text {
  color: var(--text);
  letter-spacing: 0.2px;
}
.menu-area {
  display: flex;
  align-items: center;
  height: 100%;
  -webkit-app-region: no-drag;
}
.menu-item {
  position: relative;
  height: 100%;
  display: flex;
  align-items: center;
  padding: 0 12px;
  font-size: 13px;
  color: var(--text-secondary);
  cursor: default;
  border-radius: 6px;
  -webkit-app-region: no-drag;
  transition: background-color 0.15s var(--ease), color 0.15s var(--ease);
}
.menu-item:hover,
.menu-item.open {
  background: var(--btn-hover);
  color: var(--text);
}

/* ======== 下拉菜单 ======== */
.dropdown {
  position: absolute;
  top: 100%;
  left: 0;
  margin-top: -1px; /* 与上方面板重叠 1px，消除菜单项与下拉框之间的空隙 */
  min-width: 180px;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  box-shadow: var(--shadow-lg);
  padding: 4px;
  z-index: 100;
  -webkit-app-region: no-drag;
}
/* 顶部隐形桥接区：鼠标从菜单项移动到下拉框途中不触发父级 mouseleave 关闭 */
.dropdown::before {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
  top: -8px;
  height: 8px;
}
.dd-item {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  padding: 8px 10px;
  font-size: 13px;
  color: var(--text);
  background: transparent;
  border: none;
  border-radius: 7px;
  cursor: default;
  text-align: left;
  font-family: inherit;
  -webkit-app-region: no-drag;
}
.dd-item:hover {
  background: var(--active-bg);
  color: var(--active-text);
}
.dd-sep {
  height: 1px;
  padding: 0;
  margin: 4px 8px;
  background: var(--border);
  cursor: default;
  pointer-events: none;
}
.shortcut {
  color: var(--text-tertiary);
  font-size: 12px;
}

/* ======== 右侧：窗口控制按钮 ======== */
.tb-right {
  display: flex;
  align-items: center;
  height: 100%;
  -webkit-app-region: no-drag;
}
.win-btn {
  width: 46px;
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--text-secondary);
  -webkit-app-region: no-drag;
  transition: background-color 0.15s var(--ease), color 0.15s var(--ease);
}
.win-btn:hover {
  background: var(--btn-hover);
  color: var(--text);
}
.win-btn.close:hover {
  background: #e5484d;
  color: #fff;
}
</style>
