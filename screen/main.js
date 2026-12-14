'use strict';
// Electron main process: one window, the bearer token, and every HTTP call.
// The page (renderer) never sees the token; it talks to us through preload.js.

const { app, BrowserWindow, ipcMain, protocol, session, shell } = require('electron');
const fs = require('node:fs');
const path = require('node:path');
const { loadSettings, isSafeLink, brainUrlFor, brainPostUrlFor, isProcessAlive } = require('./settings.js');

const settings = loadSettings(process.env, (p) => fs.readFileSync(p, 'utf8'));
const RENDERER_DIR = path.join(__dirname, 'renderer');
const ORIGIN = 'app://screen';
const MAX_PHOTO_BYTES = 10 * 1024 * 1024;
const LAUNCHER_CHECK_MS = 2000;
const CSP = [
  "default-src 'none'",
  "script-src 'self'",
  "style-src 'self'",
  "img-src 'self' blob: data:",
  "media-src 'self' blob: mediastream:",
  "connect-src 'none'",
  "font-src 'none'",
  "object-src 'none'",
  "frame-src 'none'",
  "base-uri 'none'",
  "form-action 'none'",
].join('; ');
const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
};

// ---- process-wide switches (must run before 'ready') ----
app.setPath('userData', settings.selftest ? `${settings.userDataDir}-selftest` : settings.userDataDir);
app.commandLine.appendSwitch('autoplay-policy', 'no-user-gesture-required');
app.commandLine.appendSwitch('allow-loopback-in-peer-connection');
if (process.env.ASSISTENTE_SCREEN_FAKE_MEDIA === '1') {
  // Development only: Chromium's fake microphone/camera, no permission prompt.
  app.commandLine.appendSwitch('use-fake-device-for-media-stream');
  app.commandLine.appendSwitch('use-fake-ui-for-media-stream');
}
protocol.registerSchemesAsPrivileged([
  { scheme: 'app', privileges: { standard: true, secure: true, supportFetchAPI: true } },
]);

// ---- log ----
function log(text) {
  const line = `${new Date().toISOString()} ${text}\n`;
  if (settings.mock || process.env.ASSISTENTE_SCREEN_VERBOSE === '1') process.stdout.write(line);
  try {
    fs.mkdirSync(path.dirname(settings.logPath), { recursive: true });
    fs.appendFileSync(settings.logPath, line, 'utf8');
  } catch { /* logging must never break the window */ }
}

function isOwnUrl(url) {
  return typeof url === 'string' && (url === ORIGIN || url.startsWith(`${ORIGIN}/`));
}

function fromOwnPage(event) {
  const url = event.senderFrame ? event.senderFrame.url : '';
  if (!isOwnUrl(url)) throw new Error('Pedido recusado: origem desconhecida.');
}

function authHeaders(extra = {}) {
  return settings.token ? { ...extra, Authorization: `Bearer ${settings.token}` } : extra;
}

async function readJson(res, what) {
  if (!res.ok) {
    let detail = '';
    try { detail = (await res.text()).slice(0, 200); } catch { /* ignore */ }
    throw new Error(`${what} respondeu ${res.status}. ${detail}`.trim());
  }
  return res.json();
}

// ---- IPC: the whole surface the page can use ----
function registerIpc() {
  ipcMain.handle('assistente:config', (event) => {
    fromOwnPage(event);
    return { assistantName: settings.assistantName, mock: settings.mock, selftestOpen: settings.selftestOpen };
  });

  ipcMain.handle('assistente:offer', async (event, offer) => {
    fromOwnPage(event);
    if (!offer || typeof offer.sdp !== 'string' || offer.sdp.length > 200000 || offer.type !== 'offer') {
      throw new Error('Oferta WebRTC inválida.');
    }
    const body = { sdp: offer.sdp, type: 'offer' };
    if (typeof offer.pc_id === 'string' && offer.pc_id) body.pc_id = offer.pc_id;
    if (offer.restart_pc === true) body.restart_pc = true;
    const res = await fetch(`${settings.voiceUrl}/api/offer`, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(15000),
    });
    const answer = await readJson(res, 'O servidor de voz');
    return { sdp: String(answer.sdp || ''), type: String(answer.type || ''), pc_id: String(answer.pc_id || '') };
  });

  ipcMain.handle('assistente:photo', async (event, bytes, text) => {
    fromOwnPage(event);
    if (!(bytes instanceof Uint8Array) || bytes.length < 4 || bytes.length > MAX_PHOTO_BYTES) {
      throw new Error('Foto inválida ou grande demais.');
    }
    if (bytes[0] !== 0xff || bytes[1] !== 0xd8) throw new Error('A foto precisa ser JPEG.');
    const form = new FormData();
    form.append('image', new Blob([bytes], { type: 'image/jpeg' }), 'foto.jpg');
    form.append('text', String(text || '').slice(0, 2000));
    const res = await fetch(`${settings.voiceUrl}/api/photo`, {
      method: 'POST', headers: authHeaders(), body: form, signal: AbortSignal.timeout(30000),
    });
    log(`foto enviada: ${res.status}`);
    return { ok: res.ok, status: res.status };
  });

  ipcMain.handle('assistente:brain-get', async (event, p, params) => {
    fromOwnPage(event);
    const url = brainUrlFor(settings.brainUrl, p, params);
    const res = await fetch(url, { headers: authHeaders(), signal: AbortSignal.timeout(10000) });
    return readJson(res, 'O cérebro');
  });

  ipcMain.handle('assistente:brain-post', async (event, p) => {
    fromOwnPage(event);
    const url = brainPostUrlFor(settings.brainUrl, p);
    const res = await fetch(url, { method: 'POST', headers: authHeaders(), signal: AbortSignal.timeout(10000) });
    let body = null;
    try { body = await res.json(); } catch { /* no JSON body */ }
    return { ok: res.ok, status: res.status, body };
  });

  ipcMain.handle('assistente:open-external', async (event, url) => {
    fromOwnPage(event);
    if (!isSafeLink(url)) return false;
    await shell.openExternal(url);
    return true;
  });

  ipcMain.on('assistente:log', (event, text) => {
    try { fromOwnPage(event); } catch { return; }
    log(`[tela] ${String(text).slice(0, 2000)}`);
  });
}

// ---- serving the page from app://screen/ (no file:// and no network) ----
function registerProtocol() {
  protocol.handle('app', async (request) => {
    const url = new URL(request.url);
    if (url.host !== 'screen') return new Response('', { status: 404 });
    const rel = decodeURIComponent(url.pathname === '/' ? '/index.html' : url.pathname);
    const file = path.normalize(path.join(RENDERER_DIR, rel));
    if (!file.startsWith(RENDERER_DIR + path.sep)) return new Response('', { status: 404 });
    try {
      const data = await fs.promises.readFile(file);
      const type = MIME[path.extname(file).toLowerCase()] || 'application/octet-stream';
      return new Response(data, {
        headers: { 'Content-Type': type, 'Content-Security-Policy': CSP, 'Cache-Control': 'no-store' },
      });
    } catch {
      return new Response('', { status: 404 });
    }
  });
}

function lockDownSessions() {
  const ses = session.defaultSession;
  ses.setPermissionRequestHandler((webContents, permission, callback, details) => {
    const url = (details && details.requestingUrl) || webContents.getURL();
    callback(permission === 'media' && isOwnUrl(url));
  });
  ses.setPermissionCheckHandler((webContents, permission, requestingOrigin) => {
    return permission === 'media' && isOwnUrl(requestingOrigin);
  });
}

app.on('web-contents-created', (_event, contents) => {
  contents.on('will-navigate', (e) => e.preventDefault());
  contents.on('will-redirect', (e) => e.preventDefault());
  contents.on('will-attach-webview', (e) => e.preventDefault());
  contents.setWindowOpenHandler(() => ({ action: 'deny' }));
});

let win = null;

function createWindow() {
  win = new BrowserWindow({
    width: 1280,
    height: 800,
    minWidth: 720,
    minHeight: 520,
    show: false,
    backgroundColor: '#07110f',
    title: settings.assistantName,
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      webSecurity: true,
      spellcheck: false,
      backgroundThrottling: !settings.selftest,
    },
  });
  win.removeMenu();
  const wc = win.webContents;

  wc.on('before-input-event', (event, input) => {
    if (input.type === 'keyDown' && input.key === 'F11') {
      win.setFullScreen(!win.isFullScreen());
      event.preventDefault();
    }
  });
  wc.on('render-process-gone', (_e, details) => {
    log(`a página parou: ${details.reason}`);
    if (settings.selftest) app.exit(1);
  });
  wc.on('console-message', (event) => {
    if (event.level === 'error' || settings.mock) log(`[console] ${event.message}`);
  });

  if (settings.selftest) {
    wc.setAudioMuted(true);
    wc.once('did-finish-load', () => {
      if (settings.selftestOpen && settings.selftestOpen !== 'ann') {
        // click the panel's button (and "Calibrar" for cal) so the screenshot shows that screen
        const button = settings.selftestOpen === 'cal' ? 'wak' : settings.selftestOpen;
        const extra = settings.selftestOpen === 'cal' ? "setTimeout(() => document.getElementById('calibrate')?.click(), 600);" : '';
        setTimeout(() => {
          wc.executeJavaScript(`document.querySelector('[data-p="${button}"]')?.click(); ${extra}`).catch(() => {});
        }, 1200);
      }
      setTimeout(async () => {
        try {
          const image = await wc.capturePage();
          fs.mkdirSync(path.dirname(path.resolve(settings.selftest)), { recursive: true });
          fs.writeFileSync(settings.selftest, image.toPNG());
          log(`autoteste: captura salva em ${settings.selftest}`);
          app.exit(0);
        } catch (err) {
          log(`autoteste falhou: ${err && err.message}`);
          app.exit(1);
        }
      }, settings.selftestDelayMs);
    });
    setTimeout(() => { log('autoteste: tempo esgotado'); app.exit(1); }, settings.selftestDelayMs + 30000).unref();
    win.once('ready-to-show', () => win.showInactive());
  } else {
    win.once('ready-to-show', () => win.show());
  }

  win.on('closed', () => { win = null; });
  win.loadURL(`${ORIGIN}/index.html`);
}

// Closing assistente-tela's terminal kills the servers but not this window: close it too.
function watchLauncher() {
  if (!settings.launcherPid) return;
  setInterval(() => {
    if (isProcessAlive(settings.launcherPid)) return;
    log(`o assistente-tela (processo ${settings.launcherPid}) fechou; fechando a janela`);
    app.quit();
  }, LAUNCHER_CHECK_MS).unref();
}

if (!settings.selftest && !app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (!win) return;
    if (win.isMinimized()) win.restore();
    win.focus();
  });
  app.whenReady().then(() => {
    log(`tela aberta (modo ${settings.mock ? 'simulado' : 'real'}, voz em ${settings.voiceUrl})`);
    if (!settings.mock && !settings.token) log('aviso: token não encontrado; o servidor de voz vai recusar a conexão');
    registerProtocol();
    lockDownSessions();
    registerIpc();
    createWindow();
    watchLauncher();
  });
  app.on('window-all-closed', () => app.quit());
}
