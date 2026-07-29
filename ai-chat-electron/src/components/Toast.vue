<template>
  <div class="toast-wrap">
    <div v-for="t in toasts" :key="t.id" class="toast" :class="t.type">
      <span class="dot"></span>
      <span class="msg">{{ t.message }}</span>
    </div>
  </div>
</template>

<script setup>
import { toasts } from '../composables/useChat'
</script>

<style scoped>
.toast-wrap {
  position: fixed;
  top: 18px;
  left: 50%;
  transform: translateX(-50%);
  display: flex;
  flex-direction: column;
  gap: 10px;
  z-index: 80;
  pointer-events: none;
}
.toast {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 11px 18px;
  border-radius: var(--radius-pill);
  font-size: 13.5px;
  font-weight: 500;
  color: #fff;
  box-shadow: var(--shadow-md);
  background: #2a2e37;
  animation: toast-in 0.26s var(--ease);
}
@keyframes toast-in {
  from {
    opacity: 0;
    transform: translateY(-10px);
  }
}
.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #fff;
  flex-shrink: 0;
}
.toast.success {
  background: #1f9d57;
}
.toast.error {
  background: #e5484d;
}
.toast.info {
  background: #2f6bff;
}
.toast.success .dot {
  background: #b9f3cf;
}
.toast.error .dot {
  background: #ffd0d2;
}
.toast.info .dot {
  background: #cfe0ff;
}
</style>
