import { contextBridge, ipcRenderer } from 'electron'

// 仅向渲染进程暴露最小、安全的接口。
contextBridge.exposeInMainWorld('electronAPI', {
  platform: process.platform,
  getApiBase: () => ipcRenderer.invoke('get-api-base'),
  setApiBase: (v) => ipcRenderer.send('set-api-base', v),
  // 窗口控制（自绘标题栏使用）
  windowMinimize: () => ipcRenderer.send('window-minimize'),
  windowMaximize: () => ipcRenderer.send('window-maximize'),
  windowClose: () => ipcRenderer.send('window-close'),
  // 自绘菜单角色操作（撤销/复制/重加载等）
  menuAction: (role) => ipcRenderer.send('menu-action', role)
})
