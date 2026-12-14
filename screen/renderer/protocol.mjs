// Estado da tela a partir das mensagens do servidor de voz (protocolo versão 1)
// e de alguns eventos locais. Puro: sem DOM, testado com node --test.
//
// Eventos locais: connected, disconnected, muted {muted}, pending-answered,
// photo-answered, photo-sent, panel-closed. Tipos desconhecidos são ignorados.

export const CAPTIONS = {
  offline: 'Conectando ao assistente...',
  idle: 'Segure a barra de espaço para falar.',
  listening: 'Estou ouvindo.',
  thinking: 'Um instante.',
  muted: 'Microfone desligado.',
};

const SERVER_PHASES = new Set(['idle', 'listening', 'thinking', 'speaking']);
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
  };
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

function visiblePhase(s) {
  if (!s.connected) return 'offline';
  if (s.muted) return 'muted';
  return s.serverPhase;
}

function captionFor(phase, s) {
  if (phase === 'thinking') return s.transcript ? `“${s.transcript}”` : CAPTIONS.thinking;
  if (phase === 'speaking') return s.replyText;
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
      return settle({ ...s, connected: false, serverPhase: 'idle', pending: null, needsPhoto: false, warning: null });
    case 'muted':
      return settle({ ...s, muted: Boolean(event.muted) });
    case 'hello': {
      const next = { ...s, connected: true, project: typeof event.project === 'string' ? event.project : null };
      if (typeof event.assistant === 'string' && event.assistant) next.assistant = event.assistant;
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
