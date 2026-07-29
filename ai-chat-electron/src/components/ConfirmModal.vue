<template>
  <div class="overlay" @click.self="$emit('cancel')">
    <div class="modal">
      <div class="icon" :class="input ? 'edit' : 'warn'">
        <svg v-if="input" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8">
          <path d="M12 20h9" />
          <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z" />
        </svg>
        <svg v-else viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8">
          <path d="M12 9v4M12 17h.01" />
          <path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z" />
        </svg>
      </div>
      <h3>{{ title }}</h3>
      <p v-if="message">{{ message }}</p>
      <input
        v-if="input"
        v-model="text"
        class="rename-input"
        placeholder="输入名称"
        @keydown.enter="$emit('confirm', text)"
      />
      <div class="actions">
        <button class="cancel" @click="$emit('cancel')">取消</button>
        <button class="primary" @click="$emit('confirm', text)">确定</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, watch } from 'vue'

const props = defineProps({
  title: { type: String, default: '' },
  message: { type: String, default: '' },
  input: { type: Boolean, default: false },
  value: { type: String, default: '' }
})
defineEmits(['confirm', 'cancel'])

const text = ref(props.value)
watch(() => props.value, (v) => (text.value = v))
</script>

<style scoped>
.overlay {
  position: fixed;
  inset: 0;
  background: rgba(15, 18, 25, 0.42);
  backdrop-filter: blur(3px);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 60;
  animation: fade 0.18s var(--ease);
}
@keyframes fade {
  from {
    opacity: 0;
  }
}
.modal {
  width: 380px;
  max-width: 90vw;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 16px;
  padding: 24px;
  box-shadow: var(--shadow-lg);
  text-align: center;
  animation: pop 0.22s var(--ease);
}
@keyframes pop {
  from {
    opacity: 0;
    transform: translateY(10px) scale(0.97);
  }
}
.icon {
  width: 46px;
  height: 46px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  margin: 0 auto 14px;
}
.icon.warn {
  color: #e5484d;
  background: rgba(229, 72, 77, 0.12);
}
.icon.edit {
  color: var(--primary);
  background: var(--primary-soft);
}
.modal h3 {
  margin: 0 0 8px;
  color: var(--text);
  font-size: 16px;
  font-weight: 650;
}
.modal p {
  color: var(--text-secondary);
  font-size: 14px;
  margin: 0 0 16px;
  line-height: 1.55;
}
.rename-input {
  width: 100%;
  box-sizing: border-box;
  background: var(--input-bg);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  padding: 10px 12px;
  color: var(--text);
  font-size: 14px;
  margin-bottom: 18px;
  font-family: inherit;
}
.rename-input:focus {
  outline: none;
  border-color: var(--primary);
  box-shadow: 0 0 0 3px var(--primary-soft);
}
.actions {
  display: flex;
  justify-content: center;
  gap: 10px;
}
.cancel {
  background: var(--btn-bg);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: var(--radius-sm);
  padding: 9px 20px;
  cursor: pointer;
  font-size: 14px;
  transition: background-color 0.18s var(--ease);
}
.cancel:hover {
  background: var(--btn-hover);
}
.primary {
  background: var(--primary);
  border: none;
  color: #fff;
  border-radius: var(--radius-sm);
  padding: 9px 20px;
  cursor: pointer;
  font-size: 14px;
  font-weight: 550;
  transition: background-color 0.18s var(--ease), transform 0.12s var(--ease);
}
.primary:hover {
  background: var(--primary-hover);
}
.primary:active {
  transform: scale(0.97);
}
</style>
