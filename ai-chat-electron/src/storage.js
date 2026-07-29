// 本地持久化：主题、设置、API 地址。桌面端使用 localStorage 即可。
const SETTINGS_KEY = 'ai-chat-settings'
const THEME_KEY = 'ai-chat-theme'
const API_KEY = 'ai-chat-api-base'

export function loadSettings() {
  try {
    return JSON.parse(localStorage.getItem(SETTINGS_KEY)) || {}
  } catch (_) {
    return {}
  }
}

export function saveSettingsLocal(settings) {
  localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings))
}

export function loadTheme() {
  return localStorage.getItem(THEME_KEY) || 'default'
}

export function saveThemeLocal(theme) {
  localStorage.setItem(THEME_KEY, theme)
}

export function loadApiBase() {
  return localStorage.getItem(API_KEY) || ''
}

export function saveApiBaseLocal(v) {
  localStorage.setItem(API_KEY, v)
}
