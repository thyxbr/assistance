// Estado da tela a partir das mensagens do servidor de voz (protocolo versões 1 e 2)
// e de alguns eventos locais. Puro: sem DOM, testado com node --test.
//
// Eventos locais: connected, disconnected, muted {muted}, pending-answered,
// photo-answered, photo-sent, panel-closed, announcement-closed, calibration-closed.
// Tipos desconhecidos são ignorados. Um servidor versão 1 nunca manda "wake":
// o estado do nome fica "off" e a tela se comporta como na etapa 2.

export const CAPTIONS = {
  offline: 'Conectando ao assistente...',
  idle: 'Segure a barra de espaço para falar.',
  sleeping: (name) => `Diga “${name || 'Thyx'}” para me chamar, ou segure a barra de espaço.`,
  listening: 'Estou ouvindo.',
  conversation: 'Pode continuar falando. Diga “encerrar” para terminar.',
  thinking: 'Um instante.',
  muted: 'Microfone desligado.',
};

const SERVER_PHASES = new Set(['idle', 'listening', 'thinking', 'speaking']);
const WAKE_STATES = new Set(['off', 'waiting', 'hearing']);
const CALIBRATION_STATUSES = new Set(['listening', 'heard', 'done', 'cancelled', 'error']);
const NOTICE_KINDS = new Set(['reminder', 'watch', 'task', 'system']);
const MAX_WAITING = 999;
const MAX_MARKDOWN = 20000;
const MAX_SOURCES = 10;

export function initialState() {
  return {
    connected: false,
    muted: false,
    serverPhase: 'idle',
    phase: 'offline',
    caption: CAPTIONS.offline,
    captionLevel: 'info',
    stickyNotice: false,
    assistant: null,
    project: null,
    transcript: '',
    replyText: '',
    panel: null,
    sources: [],
    pending: null,
    needsPhoto: false,
    warning: null,
    panelOpen: false,
    wake: offWake(),
    calibration: null,
    announcement: null,
    waitingCount: 0,
    serverVersion: 1, // from hello; a version 1 server does not know the wake name
  };
}

function offWake() {
  return { enabled: false, state: 'off', name: '', calibrated: false, conversation: false, learned: [] };
}

const str = (v) => (typeof v === 'string' ? v : v === null || v === undefined ? '' : String(v));

function cleanPanel(p) {
  if (!p || typeof p !== 'object' || typeof p.markdown !== 'string') return null;
  return { title: str(p.title).slice(0, 200), markdown: p.markdown.slice(0, MAX_MARKDOWN) };
}

function cleanSources(list) {
  if (!Array.isArray(list)) return [];
  return list
    .filter((s) => s && typeof s === 'object' && typeof s.url === 'string')
    .slice(0, MAX_SOURCES)
    .map((s) => ({ title: str(s.title).slice(0, 300) || s.url, url: s.url.slice(0, 2000) }));
}

function cleanPending(p) {
  if (!p || typeof p !== 'object' || typeof p.id !== 'string' || !p.id) return null;
  return { id: p.id, description: str(p.description).slice(0, 1000) };
}

function cleanWake(m, previous) {
  if (!m || typeof m !== 'object' || !WAKE_STATES.has(m.state)) return null;
  return {
    enabled: m.enabled === true,
    state: m.state,
    name: str(m.name).slice(0, 40),
    calibrated: m.calibrated === true,
    conversation: m.conversation === true,
    learned: previous.learned,
  };
}

const int = (v, fallback, min, max) => (
  typeof v === 'number' && Number.isFinite(v) ? Math.min(max, Math.max(min, Math.trunc(v))) : fallback
);
const strOrNull = (v, max) => (typeof v === 'string' ? v.slice(0, max) : null);

function cleanCalibration(m) {
  if (!m || typeof m !== 'object' || !CALIBRATION_STATUSES.has(m.status)) return null;
  const count = (v) => (typeof v === 'number' && Number.isFinite(v) ? Math.max(0, Math.min(99, Math.trunc(v))) : null);
  return {
    status: m.status,
    step: int(m.step, 0, 0, 99),
    total: typeof m.total === 'number' && m.total >= 1 ? int(m.total, 5, 1, 99) : 5,
    heard: strOrNull(m.heard, 100),
    ok: typeof m.ok === 'boolean' ? m.ok : null,
    recognizedBefore: count(m.recognized_before),
    recognizedAfter: count(m.recognized_after),
    variants: Array.isArray(m.variants) ? m.variants.filter((v) => typeof v === 'string').slice(0, 20).map((v) => v.slice(0, 40)) : null,
    text: strOrNull(m.text, 500),
  };
}

function cleanAnnouncement(m) {
  const text = typeof m.text === 'string' ? m.text.trim().slice(0, 2000) : '';
  if (!text) return null;
  return {
    id: int(m.id, 0, 0, Number.MAX_SAFE_INTEGER),
    kind: NOTICE_KINDS.has(m.kind) ? m.kind : 'system',
    title: str(m.title).slice(0, 200),
    text,
    spoken: m.spoken === true,
    missed: m.missed === true,
  };
}

function visiblePhase(s) {
  if (!s.connected) return 'offline';
  if (s.muted) return 'muted';
  if (s.serverPhase !== 'idle') return s.serverPhase;
  if (s.wake.state === 'waiting') return 'sleeping';
  if (s.wake.state === 'hearing') return 'hearing';
  return 'idle';
}

function captionFor(phase, s) {
  if (phase === 'thinking') return s.transcript ? `“${s.transcript}”` : CAPTIONS.thinking;
  if (phase === 'speaking') return s.replyText;
  if (phase === 'listening' && s.wake.conversation) return CAPTIONS.conversation;
  if (phase === 'sleeping' || phase === 'hearing') return CAPTIONS.sleeping(s.wake.name || s.assistant);
  return CAPTIONS[phase] ?? '';
}

/** Recompute phase and caption after a change of connection, mute or server state. */
function settle(s, keepNotice = false) {
  const phase = visiblePhase(s);
  if (keepNotice && s.stickyNotice) return { ...s, phase };
  return { ...s, phase, caption: captionFor(phase, s), captionLevel: 'info', stickyNotice: false };
}

export function reduce(state, event) {
  if (!event || typeof event !== 'object' || typeof event.type !== 'string') return state;
  const s = state;
  switch (event.type) {
    case 'connected':
      return settle({ ...s, connected: true, serverPhase: 'idle' });
    case 'disconnected':
      return settle({
        ...s, connected: false, serverPhase: 'idle', pending: null, needsPhoto: false, warning: null,
        wake: { ...offWake(), learned: s.wake.learned }, calibration: null,
      });
    case 'muted':
      return settle({ ...s, muted: Boolean(event.muted) });
    case 'hello': {
      const next = { ...s, connected: true, project: typeof event.project === 'string' ? event.project : null };
      if (typeof event.assistant === 'string' && event.assistant) next.assistant = event.assistant;
      next.serverVersion = Number.isInteger(event.version) && event.version >= 1 ? Math.min(event.version, 99) : 1;
      return settle({ ...next, serverPhase: 'idle' });
    }
    case 'state': {
      if (!SERVER_PHASES.has(event.state)) return state;
      let next = { ...s, serverPhase: event.state };
      if (event.state === 'listening') next = { ...next, transcript: '', warning: null };
      return settle(next, event.state === 'idle');
    }
    case 'transcript': {
      const next = { ...s, transcript: str(event.text).slice(0, 2000) };
      return next.phase === 'thinking' ? { ...next, caption: captionFor('thinking', next) } : next;
    }
    case 'reply': {
      const text = str(event.text);
      const panel = cleanPanel(event.panel);
      const sources = cleanSources(event.sources);
      const pending = cleanPending(event.pending);
      const needsPhoto = event.needs_photo === true;
      const hasDetails = Boolean(panel || sources.length || pending || needsPhoto);
      const next = {
        ...s,
        replyText: text,
        project: typeof event.project === 'string' ? event.project : null,
        pending,
        needsPhoto,
        warning: typeof event.warning === 'string' && event.warning ? event.warning : null,
        stickyNotice: false,
      };
      if (hasDetails) Object.assign(next, { panel, sources, panelOpen: true });
      if (text && next.phase !== 'muted') Object.assign(next, { caption: text, captionLevel: 'info' });
      return next;
    }
    case 'notice': {
      const text = str(event.text);
      if (!text) return state;
      return { ...s, caption: text, captionLevel: event.level === 'error' ? 'error' : 'info', stickyNotice: true };
    }
    case 'wake': {
      const wake = cleanWake(event, s.wake);
      if (!wake) return state;
      return settle({ ...s, wake }, true);
    }
    case 'calibration': {
      const calibration = cleanCalibration(event);
      if (!calibration) return state;
      const next = { ...s, calibration };
      if (calibration.status === 'done' && calibration.variants) {
        next.wake = { ...s.wake, learned: calibration.variants };
      }
      return next;
    }
    case 'calibration-closed':
      return s.calibration ? { ...s, calibration: null } : state;
    case 'announcement': {
      const announcement = cleanAnnouncement(event);
      if (!announcement) return state;
      const panel = cleanPanel(event.panel);
      const next = { ...s, announcement, replyText: announcement.text };
      if (panel) Object.assign(next, { panel, sources: [], panelOpen: true });
      if (next.phase !== 'muted') Object.assign(next, { caption: announcement.text, captionLevel: 'info', stickyNotice: true });
      return next;
    }
    case 'announcement-closed':
      if (!s.announcement) return state;
      // the card is gone: the caption goes back to normal if it still shows the announcement
      return s.stickyNotice && s.caption === s.announcement.text
        ? settle({ ...s, announcement: null, stickyNotice: false })
        : { ...s, announcement: null };
    case 'waiting': {
      if (typeof event.count !== 'number' || !Number.isFinite(event.count)) return state;
      const waitingCount = Math.min(MAX_WAITING, Math.max(0, Math.trunc(event.count)));
      return waitingCount === s.waitingCount ? state : { ...s, waitingCount };
    }
    case 'panel':
      if (event.action !== 'close') return state;
      return { ...s, panelOpen: false, pending: null, needsPhoto: false };
    case 'panel-closed':
      return { ...s, panelOpen: false, pending: null, needsPhoto: false };
    case 'pending-answered':
      return { ...s, pending: null };
    case 'photo-answered':
      return { ...s, needsPhoto: false };
    case 'photo-sent':
      return { ...s, transcript: '' };
    default:
      return state;
  }
}
