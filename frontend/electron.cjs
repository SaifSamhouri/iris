const { app, BrowserWindow, session } = require('electron')
const { spawn, execSync } = require('child_process')
const path = require('path')
const fs = require('fs')
const http = require('http')

console.log('Electron starting, isPackaged:', app.isPackaged)

let mainWindow
let serverProcess
let irisProcess

const HOME = app.getPath('home')
// Python backend location: IRIS_PATH env var, else the repo root in dev,
// else ~/Desktop/IrisOS for the packaged app (whose __dirname is inside app.asar).
const IRIS_PATH = process.env.IRIS_PATH
  || (app.isPackaged ? path.join(HOME, 'Desktop', 'IrisOS') : path.resolve(__dirname, '..'))
const PYTHON = path.join(IRIS_PATH, 'venv', 'bin', 'python3')
const VENV_BIN = path.join(IRIS_PATH, 'venv', 'bin')

function getShellEnv() {
  try {
    const raw = execSync(`zsh -l -c 'printenv'`, { encoding: 'utf8', timeout: 5000 })
    const env = {}
    for (const line of raw.split('\n')) {
      const idx = line.indexOf('=')
      if (idx > 0) {
        env[line.slice(0, idx)] = line.slice(idx + 1)
      }
    }
    return env
  } catch (e) {
    console.warn('[Iris] Could not load shell env, using fallback:', e.message)
    return {
      ...process.env,
      PATH: `${VENV_BIN}:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin`,
    }
  }
}

function buildEnv() {
  const shellEnv = getShellEnv()
  return {
    ...shellEnv,
    PYTHONUNBUFFERED: '1',
    VIRTUAL_ENV: path.join(IRIS_PATH, 'venv'),
    PATH: `${VENV_BIN}:${shellEnv.PATH || '/usr/local/bin:/usr/bin:/bin'}`,
    PYTHONPATH: IRIS_PATH,
    HOME: HOME,
  }
}

function waitForServer(maxAttempts = 40) {
  return new Promise((resolve, reject) => {
    let attempts = 0
    const check = () => {
      attempts++
      // Ignore self-signed cert errors when health-checking
      const req = http.get('http://localhost:8000/status', () => {
        console.log(`[Iris] Server ready after ${attempts} attempt(s)`)
        resolve()
      })
      req.on('error', () => {
        if (attempts >= maxAttempts) {
          reject(new Error('Server never came up after 20 seconds'))
        } else {
          setTimeout(check, 500)
        }
      })
      req.end()
    }
    setTimeout(check, 1000)
  })
}

function startPythonProcesses() {
  if (!fs.existsSync(PYTHON)) {
    console.error(`[Iris] Python not found at: ${PYTHON}`)
    return
  }

  const env = buildEnv()

  console.log('[Iris] Starting server.py...')
  serverProcess = spawn(PYTHON, ['server.py'], { cwd: IRIS_PATH, stdio: 'pipe', env })
  serverProcess.stdout.on('data', d => console.log('[Server]', d.toString().trim()))
  serverProcess.stderr.on('data', d => console.log('[Server ERR]', d.toString().trim()))
  serverProcess.on('error', err => console.error('[Server spawn error]', err))
  serverProcess.on('exit', code => console.log('[Server] exited:', code))

  waitForServer()
    .then(() => {
      console.log('[Iris] Starting main.py...')
      irisProcess = spawn(PYTHON, ['main.py'], { cwd: IRIS_PATH, stdio: 'pipe', env })
      irisProcess.stdout.on('data', d => console.log('[Brain]', d.toString().trim()))
      irisProcess.stderr.on('data', d => console.log('[Brain ERR]', d.toString().trim()))
      irisProcess.on('error', err => console.error('[Brain spawn error]', err))
      irisProcess.on('exit', code => console.log('[Brain] exited:', code))
    })
    .catch(err => console.error('[Iris]', err.message))
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1200,
    height: 800,
    backgroundColor: '#000000',
    titleBarStyle: 'hiddenInset',
    webPreferences: {
      nodeIntegration: false,
      contextIsolation: true,
      webSecurity: false  // allows wss:// with self-signed cert
    }
  })

  mainWindow.webContents.session.setPermissionRequestHandler((webContents, permission, callback) => {
    callback(['media', 'microphone', 'audioCapture'].includes(permission))
  })
  session.defaultSession.setPermissionCheckHandler((webContents, permission) => {
    return ['media', 'microphone', 'audioCapture'].includes(permission)
  })

  // Allow self-signed cert in renderer
  mainWindow.webContents.session.setCertificateVerifyProc((request, callback) => {
    callback(0) // 0 = trust all certs
  })

  const indexPath = path.join(__dirname, 'dist', 'index.html')
  console.log('[Iris] Loading:', indexPath, '| exists:', fs.existsSync(indexPath))

  mainWindow.loadFile(indexPath)
    .then(() => console.log('[Iris] Window loaded OK'))
    .catch(err => {
      console.error('[Iris] loadFile failed:', err)
      mainWindow.loadURL(
        `data:text/html,<body style="background:#000;color:#fff;padding:40px;font-family:monospace">` +
        `<h2>Iris failed to load</h2><p>Expected: ${indexPath}</p></body>`
      )
    })

  if (process.env.IRIS_DEVTOOLS === '1') {
    mainWindow.webContents.openDevTools({ mode: 'detach' })
  }
  mainWindow.on('closed', () => { mainWindow = null })
}

function killProcesses() {
  if (serverProcess) { serverProcess.kill('SIGTERM'); serverProcess = null }
  if (irisProcess)   { irisProcess.kill('SIGTERM');   irisProcess = null }
}

app.setName('Iris')
app.commandLine.appendSwitch('enable-features', 'WebRTCAudioProcessing')

app.whenReady().then(() => {
  startPythonProcesses()
  createWindow()
  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow()
  })
})

app.on('window-all-closed', () => {
  killProcesses()
  if (process.platform !== 'darwin') app.quit()
})

app.on('before-quit', killProcesses)
process.on('SIGINT',  () => { killProcesses(); app.quit() })
process.on('SIGTERM', () => { killProcesses(); app.quit() })
