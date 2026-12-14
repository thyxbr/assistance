// Tela do assistente: junta a esfera, o áudio, o transporte, a tecla de falar e a legenda.
import { createOrb, PHASE_COLORS, STATE_WORDS } from './orb.mjs';
import { createAudioMeter } from './audio.mjs';
import { createMockTransport, mockBrainGet, mockBrainPost } from './mock-transport.mjs';
import { createTransport } from './transport.mjs';
import { initialState, reduce } from './protocol.mjs';
import { createPtt } from './ptt.mjs';
import { createPanels } from './panels.mjs';
import { kindLabel, noticeTitle } from './routines.mjs';

const $ = (id) => document.getElementById(id);
const api = window.assistente;
const log = (text) => { try { api.log(text); } catch { /* sem log */ } };

const config = await api.config();
let state = initialState();
let assistantName = config.assistantName;

// The announcement card above the caption: gone after 20 s or on click.
const ANNOUNCEMENT_MS = 20000;
let shownAnnouncement = null;
let announcementTimer = null;

function renderAnnouncement() {
  const a = state.announcement;
  if (a === shownAnnouncement) return;
  shownAnnouncement = a;
  clearTimeout(announcementTimer);
  const card = $('ann');
  card.hidden = !a;
  if (!a) return;
  $('ann-kind').textContent = a.missed ? `${kindLabel(a.kind)} perdido` : kindLabel(a.kind);
  const title = noticeTitle(a.kind, a.title);
  $('ann-title').textContent = title;
  $('ann-title').hidden = !title;
  $('ann-text').textContent = a.text;
  announcementTimer = setTimeout(() => dispatch({ type: 'announcement-closed' }), ANNOUNCEMENT_MS);
}

function render() {
  $('name').textContent = state.assistant || assistantName;
  $('st').textContent = STATE_WORDS[state.phase] || '';
  $('pj').textContent = state.project ? `Projeto ${state.project}` : 'Conversa geral';
  renderAnnouncement();
  const badge = $('rotbadge');
  badge.hidden = state.waitingCount <= 0;
  badge.textContent = state.waitingCount > 99 ? '99+' : String(state.waitingCount);
  $('rotbtn').setAttribute('aria-label', state.waitingCount > 0 ? `Rotinas, ${state.waitingCount} esperando você` : 'Rotinas');
  $('cap').textContent = state.caption;
  $('cap').classList.toggle('error', state.captionLevel === 'error');
  // The reply's warning (e.g. Ollama down) shows under the caption, panel or not
  $('warn').textContent = state.warning || '';
  $('warn').hidden = !state.warning;
  document.documentElement.style.setProperty('--now', `rgb(${PHASE_COLORS[state.phase] || PHASE_COLORS.idle})`);
  document.title = state.assistant || assistantName;
}

function dispatch(event) {
  const next = reduce(state, event);
  if (next === state) return;
  const before = state;
  state = next;
  if (before.phase !== state.phase) log(`estado: ${state.phase}`);
  render();
  panels?.onState(before, state);
}
let panels = null;

// ---- áudio e esfera ----
const meter = createAudioMeter();
const orb = createOrb($('orb'), {
  getPhase: () => state.phase,
  getLevels: (p) => meter.currentLevels(p),
  isPanelOpen: () => $('app').classList.contains('open'),
});

// ---- transporte ----
const transport = config.mock
  ? createMockTransport({ assistantName, demo: !config.selftestOpen, announceAfterMs: config.selftestOpen === 'ann' ? 1500 : 30000 })
  : createTransport({ api, log });

function attachStreams() {
  meter.setMicStream(transport.localStream);
  meter.setRemoteStream(transport.remoteStream);
  const audio = $('voice');
  if (audio.srcObject !== transport.remoteStream) {
    audio.srcObject = transport.remoteStream; // sem isso o Chromium não toca nem entrega o áudio remoto
    audio.play().catch(() => { /* toca assim que houver áudio */ });
  }
}

transport.onMessage((msg) => dispatch(msg));
transport.onStatus((s, detail) => {
  if (s === 'connected') {
    attachStreams();
    dispatch({ type: 'connected' });
    if (state.muted) transport.send({ type: 'mute', muted: true }); // a new session starts unmuted on the server
  }
  else if (s === 'track') attachStreams();
  else if (s === 'disconnected') { ptt.release(); dispatch({ type: 'disconnected' }); }
  else if (s === 'error' && detail) dispatch({ type: 'notice', level: 'error', text: detail });
});

// ---- tecla de falar ----
const isTyping = () => {
  const el = document.activeElement;
  return Boolean(el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.isContentEditable));
};
const ptt = createPtt({ send: (m) => transport.send(m), isTyping, isMuted: () => state.muted });

// ---- painel lateral ----
panels = createPanels({
  app: $('app'),
  dispatch,
  getState: () => state,
  transport,
  brainGet: config.mock ? mockBrainGet : (path, params) => api.brainGet(path, params),
  brainPost: config.mock ? mockBrainPost : (path) => api.brainPost(path),
  openExternal: (url) => api.openExternal(url),
  log,
});

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    if (panels.isOpen()) panels.close();
    else if (state.phase === 'speaking') transport.send({ type: 'stop' });
    return;
  }
  ptt.keyDown(e);
});
document.addEventListener('keyup', (e) => ptt.keyUp(e));
window.addEventListener('blur', () => ptt.blur());
document.addEventListener('visibilitychange', () => { if (document.hidden) ptt.blur(); });

const canvas = $('orb');
canvas.addEventListener('pointerdown', (e) => {
  if (e.button !== 0 || !orb.contains(e.offsetX, e.offsetY)) return;
  canvas.setPointerCapture(e.pointerId);
  ptt.pointerDown();
});
for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) canvas.addEventListener(type, () => ptt.pointerUp());

$('ann').addEventListener('click', () => dispatch({ type: 'announcement-closed' }));

// ---- mudo ----
$('mic').addEventListener('click', () => {
  const muted = !state.muted;
  if (muted) ptt.release();
  transport.setMicEnabled(!muted);
  transport.send({ type: 'mute', muted });
  $('mic').setAttribute('aria-pressed', String(muted));
  $('cut').toggleAttribute('hidden', !muted);
  dispatch({ type: 'muted', muted });
});

// ---- início ----
$('note').hidden = !config.mock;
render();
await meter.resume();
transport.connect();
