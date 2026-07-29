import { app, BrowserWindow, ipcMain, Menu } from 'electron'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'
import { existsSync, readFileSync } from 'node:fs'

const __dirname = dirname(fileURLToPath(import.meta.url))

// 后端 API 地址：优先读 dist-electron/config.json，其次环境变量，默认本地 8000。
function resolveApiBase() {
  const fromEnv = process.env.AI_CHAT_API_BASE
  if (fromEnv) return fromEnv.replace(/\/$/, '')
  try {
    const cfgPath = join(__dirname, 'config.json')
    if (existsSync(cfgPath)) {
      const cfg = JSON.parse(readFileSync(cfgPath, 'utf-8'))
      if (cfg.apiBase) return cfg.apiBase.replace(/\/$/, '')
    }
  } catch (_) {
    /* ignore */
  }
  return 'http://localhost:8000'
}

let win = null
let apiBase = resolveApiBase()

function createWindow() {
  win = new BrowserWindow({
    width: 1200,
    height: 800,
    minWidth: 900,
    minHeight: 600,
    title: 'AI Chat',
    // 隐藏系统边框与标题栏，使用自绘标题栏（Windows 下 frame:false 才能完全隐藏系统菜单栏）
    frame: false,
    backgroundColor: '#ffffff',
    webPreferences: {
      preload: join(__dirname, existsSync(join(__dirname, 'preload.cjs')) ? 'preload.cjs' : (existsSync(join(__dirname, 'preload.mjs')) ? 'preload.mjs' : 'preload.js')),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false
    }
  })

  // 渲染进程请求的后端地址通过 IPC 下发，避免硬编码。
  ipcMain.handle('get-api-base', () => apiBase)
  ipcMain.on('set-api-base', (_e, v) => {
    if (typeof v === 'string' && v.trim()) apiBase = v.trim().replace(/\/$/, '')
  })

  // 窗口控制：最小化 / 最大化 / 关闭
  ipcMain.on('window-minimize', () => win && win.minimize())
  ipcMain.on('window-maximize', () => {
    if (!win) return
    if (win.isMaximized()) win.unmaximize()
    else win.maximize()
  })
  ipcMain.on('window-close', () => win && win.close())

  // 自绘菜单的标准角色操作（编辑 / 视图）
  ipcMain.on('menu-action', (_e, role) => {
    if (!win) return
    const wc = win.webContents
    switch (role) {
      case 'undo':
        wc.undo()
        break
      case 'redo':
        wc.redo()
        break
      case 'cut':
        wc.cut()
        break
      case 'copy':
        wc.copy()
        break
      case 'paste':
        wc.paste()
        break
      case 'reload':
        win.reload()
        break
      case 'devtools':
        wc.toggleDevTools()
        break
    }
  })

  if (process.env.VITE_DEV_SERVER_URL) {
    win.loadURL(process.env.VITE_DEV_SERVER_URL)
  } else {
    win.loadFile(join(__dirname, '../dist/index.html'))
  }

  // 方便调试：自动打开 DevTools
  win.webContents.openDevTools({ mode: 'detach' })
}

app.whenReady().then(() => {
  // 移除系统默认菜单栏（含 File/Edit/View/Window/Help），改用自绘中文菜单
  Menu.setApplicationMenu(null)
  createWindow()
})

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit()
})

app.on('activate', () => {
  if (BrowserWindow.getAllWindows().length === 0) createWindow()
})
