<template>
  <div class="overlay" @click.self="$emit('close')">
    <div class="panel">
      <div class="panel-header">
        <h3>设置</h3>
        <button class="close" @click="$emit('close')">
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.9">
            <path d="M18 6 6 18M6 6l12 12" />
          </svg>
        </button>
      </div>

      <div class="panel-body">
        <section>
          <h4>后端服务</h4>
          <label class="field">
            <span>API 地址</span>
            <input v-model="apiBase" placeholder="http://localhost:8000" spellcheck="false" />
          </label>
          <button class="ghost-btn" @click="onSaveApi">应用后端地址</button>
        </section>

        <section>
          <h4>对话参数</h4>
          <div class="row between">
            <span class="row-label">限制历史消息数量</span>
            <button
              class="toggle"
              :class="{ on: form.max_history_enabled }"
              role="switch"
              :aria-checked="form.max_history_enabled"
              @click="form.max_history_enabled = !form.max_history_enabled"
            >
              <span class="knob"></span>
            </button>
          </div>
          <label class="field" :class="{ disabled: !form.max_history_enabled }">
            <span>历史消息数量</span>
            <input type="number" min="1" v-model.number="form.max_history" :disabled="!form.max_history_enabled" />
          </label>

          <div class="slider" :class="{ disabled: false }">
            <div class="slider-head"><span>Temperature</span><b>{{ form.temperature }}</b></div>
            <input type="range" min="0" max="2" step="0.1" v-model.number="form.temperature" />
          </div>
          <div class="slider">
            <div class="slider-head"><span>Top P</span><b>{{ form.top_p }}</b></div>
            <input type="range" min="0" max="1" step="0.05" v-model.number="form.top_p" />
          </div>
          <label class="field">
            <span>Max Tokens</span>
            <input type="number" min="1" v-model.number="form.max_tokens" />
          </label>
          <div class="slider">
            <div class="slider-head"><span>Presence Penalty</span><b>{{ form.presence_penalty }}</b></div>
            <input type="range" min="-2" max="2" step="0.1" v-model.number="form.presence_penalty" />
          </div>
          <div class="slider">
            <div class="slider-head"><span>Frequency Penalty</span><b>{{ form.frequency_penalty }}</b></div>
            <input type="range" min="-2" max="2" step="0.1" v-model.number="form.frequency_penalty" />
          </div>
        </section>

        <section>
          <h4>系统提示词</h4>
          <textarea v-model="form.system_prompt" rows="4" placeholder="设置 AI 的角色或行为（可选）"></textarea>
        </section>
      </div>

      <div class="panel-footer">
        <button class="cancel" @click="$emit('close')">取消</button>
        <button class="primary" @click="onSave">保存设置</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { reactive, ref } from 'vue'
import { settings, changeApiBase, applySettings } from '../composables/useChat'
import { loadApiBase } from '../storage'

defineEmits(['close'])

const apiBase = ref(loadApiBase() || 'http://localhost:8000')
const form = reactive({
  max_history: settings.max_history,
  max_history_enabled: settings.max_history_enabled,
  temperature: settings.temperature,
  top_p: settings.top_p,
  max_tokens: settings.max_tokens,
  presence_penalty: settings.presence_penalty,
  frequency_penalty: settings.frequency_penalty,
  system_prompt: settings.system_prompt
})

async function onSaveApi() {
  await changeApiBase(apiBase.value.trim())
}
async function onSave() {
  await applySettings({ ...form })
}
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
  z-index: 50;
  animation: fade 0.18s var(--ease);
}
@keyframes fade {
  from {
    opacity: 0;
  }
}
.panel {
  width: 470px;
  max-width: 92vw;
  max-height: 86vh;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 18px;
  display: flex;
  flex-direction: column;
  box-shadow: var(--shadow-lg);
  animation: pop 0.22s var(--ease);
}
@keyframes pop {
  from {
    opacity: 0;
    transform: translateY(10px) scale(0.98);
  }
}
.panel-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 20px;
  border-bottom: 1px solid var(--border);
}
.panel-header h3 {
  margin: 0;
  color: var(--text);
  font-size: 16px;
  font-weight: 650;
}
.close {
  width: 32px;
  height: 32px;
  display: grid;
  place-items: center;
  border: none;
  background: transparent;
  color: var(--text-secondary);
  border-radius: 9px;
  cursor: pointer;
  transition: background-color 0.15s var(--ease), color 0.15s var(--ease);
}
.close:hover {
  background: var(--btn-hover);
  color: var(--text);
}
.panel-body {
  padding: 18px 20px;
  overflow-y: auto;
}
section {
  margin-bottom: 22px;
}
section:last-child {
  margin-bottom: 0;
}
section h4 {
  margin: 0 0 12px;
  color: var(--text);
  font-size: 13px;
  font-weight: 650;
  letter-spacing: 0.02em;
  text-transform: uppercase;
  color: var(--text-tertiary);
}
.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 12px;
  color: var(--text-secondary);
  font-size: 13px;
}
.field.disabled {
  opacity: 0.45;
}
.field input,
textarea {
  background: var(--input-bg);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  padding: 9px 11px;
  color: var(--text);
  font-size: 14px;
  font-family: inherit;
  transition: border-color 0.18s var(--ease), box-shadow 0.18s var(--ease);
}
.field input:focus,
textarea:focus {
  outline: none;
  border-color: var(--primary);
  box-shadow: 0 0 0 3px var(--primary-soft);
}
textarea {
  width: 100%;
  resize: vertical;
}
.ghost-btn {
  background: var(--btn-bg);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: var(--radius-sm);
  padding: 9px 14px;
  cursor: pointer;
  font-size: 13.5px;
  transition: background-color 0.18s var(--ease);
}
.ghost-btn:hover {
  background: var(--btn-hover);
}
.row {
  display: flex;
  align-items: center;
}
.row.between {
  justify-content: space-between;
  margin-bottom: 12px;
}
.row-label {
  font-size: 13.5px;
  color: var(--text);
}
.toggle {
  width: 44px;
  height: 25px;
  border-radius: var(--radius-pill);
  border: none;
  background: var(--border-strong);
  position: relative;
  cursor: pointer;
  transition: background-color 0.2s var(--ease);
  flex-shrink: 0;
}
.toggle.on {
  background: var(--primary);
}
.knob {
  position: absolute;
  top: 3px;
  left: 3px;
  width: 19px;
  height: 19px;
  border-radius: 50%;
  background: #fff;
  box-shadow: var(--shadow-sm);
  transition: transform 0.2s var(--ease);
}
.toggle.on .knob {
  transform: translateX(19px);
}
.slider {
  margin-bottom: 14px;
}
.slider-head {
  display: flex;
  justify-content: space-between;
  font-size: 13px;
  color: var(--text-secondary);
  margin-bottom: 6px;
}
.slider-head b {
  color: var(--text);
  font-weight: 600;
}
input[type='range'] {
  -webkit-appearance: none;
  appearance: none;
  width: 100%;
  height: 6px;
  border-radius: var(--radius-pill);
  background: var(--border-strong);
  outline: none;
  cursor: pointer;
}
input[type='range']::-webkit-slider-thumb {
  -webkit-appearance: none;
  appearance: none;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: var(--primary);
  border: 3px solid var(--bg);
  box-shadow: var(--shadow-sm);
  transition: transform 0.12s var(--ease);
}
input[type='range']::-webkit-slider-thumb:hover {
  transform: scale(1.12);
}
input[type='range']::-moz-range-thumb {
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: var(--primary);
  border: 3px solid var(--bg);
}
.panel-footer {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  padding: 15px 20px;
  border-top: 1px solid var(--border);
}
.cancel {
  background: var(--btn-bg);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: var(--radius-sm);
  padding: 9px 18px;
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
  padding: 9px 18px;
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
