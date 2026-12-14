'use strict';
// Pure settings helpers for the Electron main process. No Electron imports here,
// so the logic is testable with `node --test screen/test`.

const path = require('node:path');

const ALLOWED_BRAIN_PATHS = ['/projects', '/facts', '/usage', '/routines', '/routines/status', '/notices'];

function stripSlash(url) {
  return String(url).replace(/\/+$/, '');
}

function httpUrlOr(value, fallback) {
  if (!value) return fallback;
  try {
    const u = new URL(value);
    if (u.protocol === 'http:' || u.protocol === 'https:') return stripSlash(value);
  } catch { /* fall through */ }
  return fallback;
}

/**
 * Build the screen settings from an environment object.
 * readFile(path) -> string is used only when ASSISTENTE_TOKEN is not set.
 */
function loadSettings(env, readFile) {
  const localAppData = env.LOCALAPPDATA || '';
  const dataDir = env.ASSISTENTE_DATA_DIR || path.join(localAppData, 'Assistente');
  let token = (env.ASSISTENTE_TOKEN || '').trim();
  if (!token) {
    try {
      token = String(readFile(path.join(dataDir, 'token'))).trim();
    } catch {
      token = '';
    }
  }
  const selftest = env.ASSISTENTE_SCREEN_SELFTEST || null;
  const delay = Number.parseInt(env.ASSISTENTE_SCREEN_SELFTEST_DELAY_MS || '', 10);
  const launcherPid = /^\d+$/.test(env.ASSISTENTE_LAUNCHER_PID || '') ? Number(env.ASSISTENTE_LAUNCHER_PID) : 0;
  return {
    voiceUrl: httpUrlOr(env.ASSISTENTE_VOICE_URL, 'http://127.0.0.1:8766'),
    brainUrl: httpUrlOr(env.ASSISTENTE_URL, 'http://127.0.0.1:8765'),
    token,
    dataDir,
    userDataDir: path.join(dataDir, 'electron-data'),
    logPath: path.join(dataDir, 'logs', 'screen.log'),
    assistantName: (env.ASSISTENTE_ASSISTANT_NAME || '').trim() || 'Thyx',
    mock: env.ASSISTENTE_SCREEN_MOCK === '1' || Boolean(selftest),
    selftest,
    // development only: which panel or scene the selftest opens before the screenshot (rot, wak, cal, ann)
    selftestOpen: selftest && /^(rot|wak|cal|ann)$/.test(env.ASSISTENTE_SCREEN_SELFTEST_OPEN || '') ? env.ASSISTENTE_SCREEN_SELFTEST_OPEN : null,
    selftestDelayMs: Number.isFinite(delay) && delay >= 0 ? delay : 3000,
    // assistente-tela's process: when it is gone (its terminal was closed), the window closes too
    launcherPid: launcherPid > 0 ? launcherPid : null,
  };
}

function isAllowedBrainPath(p) {
  return typeof p === 'string' && ALLOWED_BRAIN_PATHS.includes(p);
}

// POST is limited to a closed list: pause/resume/cancel a routine, dismiss notices.
const BRAIN_POST_RE = /^\/(?:routines\/\d{1,9}\/(?:pause|resume|cancel)|notices\/\d{1,9}\/dismiss|notices\/dismiss-all)$/;

function isAllowedBrainPost(p) {
  return typeof p === 'string' && p.length < 64 && BRAIN_POST_RE.test(p);
}

function brainPostUrlFor(brainUrl, p) {
  if (!isAllowedBrainPost(p)) throw new Error('Caminho do cérebro não permitido.');
  return stripSlash(brainUrl) + p;
}

function isSafeLink(url) {
  if (typeof url !== 'string') return false;
  try {
    const u = new URL(url);
    return u.protocol === 'http:' || u.protocol === 'https:';
  } catch {
    return false;
  }
}

/** URL for a read-only brain GET; only string query values are kept. */
function brainUrlFor(brainUrl, p, params) {
  if (!isAllowedBrainPath(p)) throw new Error('Caminho do cérebro não permitido.');
  const query = new URLSearchParams();
  for (const [k, v] of Object.entries(params || {})) {
    if (typeof v === 'string') query.append(k, v.slice(0, 500));
  }
  const qs = query.toString();
  return stripSlash(brainUrl) + p + (qs ? '?' + qs : '');
}

/** True while the process exists. Signal 0 only checks; EPERM means it exists but is not ours. */
function isProcessAlive(pid, kill = process.kill.bind(process)) {
  try {
    kill(pid, 0);
    return true;
  } catch (err) {
    return Boolean(err && err.code === 'EPERM');
  }
}

module.exports = { loadSettings, isAllowedBrainPath, isAllowedBrainPost, brainPostUrlFor, isSafeLink, brainUrlFor, isProcessAlive };
