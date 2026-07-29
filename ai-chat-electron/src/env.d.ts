// 渲染进程通过 preload 注入的 Electron API 类型声明
export interface ElectronAPI {
  platform: string
  getApiBase: () => Promise<string>
  setApiBase: (v: string) => void
  windowMinimize: () => void
  windowMaximize: () => void
  windowClose: () => void
  menuAction: (role: string) => void
}

declare global {
  interface Window {
    electronAPI: ElectronAPI
  }
}

export {}
