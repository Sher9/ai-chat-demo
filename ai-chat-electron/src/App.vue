<template>
  <div class="app">
    <TitleBar />
    <div class="app-body">
      <Sidebar
        @new="newConversation"
        @select="selectConversation"
        @rename="onRename"
        @delete="onDelete"
      />
      <ChatView />
    </div>
    <SettingsPanel v-if="settingsOpen" @close="settingsOpen = false" />
    <ConfirmModal
      v-if="confirmState.show"
      :title="confirmState.title"
      :message="confirmState.message"
      :input="confirmState.input"
      :value="confirmState.value"
      @confirm="onConfirm"
      @cancel="confirmState.show = false"
    />
    <Toast />
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import TitleBar from './components/TitleBar.vue'
import Sidebar from './components/Sidebar.vue'
import ChatView from './components/ChatView.vue'
import SettingsPanel from './components/SettingsPanel.vue'
import ConfirmModal from './components/ConfirmModal.vue'
import Toast from './components/Toast.vue'
import {
  init,
  newConversation,
  selectConversation,
  renameConversation,
  removeConversation,
  settingsOpen
} from './composables/useChat'

const confirmState = ref({ show: false, title: '', message: '', input: false, value: '', onOk: null })

function onRename({ id, title }) {
  confirmState.value = {
    show: true,
    title: '重命名对话',
    message: '',
    input: true,
    value: title,
    onOk: async (v) => {
      if (v && v.trim()) await renameConversation(id, v.trim())
    }
  }
}

function onDelete(id) {
  confirmState.value = {
    show: true,
    title: '删除对话',
    message: '确定要删除这个对话吗？此操作不可撤销。',
    input: false,
    value: '',
    onOk: async () => {
      await removeConversation(id)
    }
  }
}

async function onConfirm(value) {
  const fn = confirmState.value.onOk
  confirmState.value.show = false
  if (fn) await fn(value)
}

onMounted(init)
</script>

<style scoped>
.app {
  display: flex;
  flex-direction: column;
  height: 100vh;
  width: 100vw;
  overflow: hidden;
  border-radius: 10px;
  box-shadow: var(--shadow-lg);
}
.app-body {
  flex: 1;
  display: flex;
  min-height: 0;
  overflow: hidden;
}
</style>
