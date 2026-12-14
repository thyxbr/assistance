import test from 'node:test';
import assert from 'node:assert/strict';
import { initialState, reduce, CAPTIONS } from '../renderer/protocol.mjs';

const REPLY = { type: 'reply', text: 'Hoje é segunda.', project: 'Casa', panel: null, sources: [], pending: null, needs_photo: false, warning: null };

function connected() {
  let s = reduce(initialState(), { type: 'connected' });
  return reduce(s, { type: 'hello', version: 1, assistant: 'Assistente', project: null });
}

test('server messages drive phase and caption', () => {
  let s = connected();
  s = reduce(s, { type: 'state', state: 'listening' });
  assert.equal(s.phase, 'listening');
  s = reduce(s, { type: 'transcript', text: 'que dia é hoje' });
  s = reduce(s, { type: 'state', state: 'thinking' });
  assert.match(s.caption, /que dia é hoje/);
  s = reduce(s, REPLY);
  assert.equal(s.project, 'Casa'); assert.equal(s.caption, 'Hoje é segunda.');
});

test('unknown messages are ignored and disconnect goes offline', () => {
  const s = reduce(initialState(), { type: 'bot-ready' });
  assert.deepEqual(s, initialState());
  assert.equal(reduce(s, { type: 'disconnected' }).phase, 'offline');
  assert.equal(reduce(s, null), s);
  assert.equal(reduce(s, { type: 'state', state: 'dancing' }), s);
});

test('captions per state', () => {
  assert.equal(initialState().caption, 'Conectando ao assistente...');
  let s = connected();
  assert.equal(s.phase, 'idle');
  assert.equal(s.caption, 'Segure a barra de espaço para falar.');
  s = reduce(s, { type: 'state', state: 'listening' });
  assert.equal(s.caption, 'Estou ouvindo.');
  s = reduce(s, REPLY);
  s = reduce(s, { type: 'state', state: 'speaking' });
  assert.equal(s.caption, 'Hoje é segunda.');
  s = reduce(s, { type: 'state', state: 'idle' });
  assert.equal(s.caption, CAPTIONS.idle);
});

test('a transcript arriving while thinking updates the caption', () => {
  let s = reduce(connected(), { type: 'state', state: 'thinking' });
  s = reduce(s, { type: 'transcript', text: 'liga a luz' });
  assert.equal(s.caption, '“liga a luz”');
});

test('a notice shows in the caption and survives the following idle', () => {
  let s = reduce(connected(), { type: 'state', state: 'thinking' });
  s = reduce(s, { type: 'notice', level: 'error', text: 'Não entendi.' });
  assert.equal(s.caption, 'Não entendi.');
  assert.equal(s.captionLevel, 'error');
  s = reduce(s, { type: 'state', state: 'idle' });
  assert.equal(s.caption, 'Não entendi.');
  s = reduce(s, { type: 'state', state: 'listening' });
  assert.equal(s.caption, 'Estou ouvindo.');
  assert.equal(s.captionLevel, 'info');
  s = reduce(s, { type: 'state', state: 'idle' });
  assert.equal(s.caption, CAPTIONS.idle);
});

test('a notice while idle after speaking does not stick to the next reply', () => {
  let s = reduce(connected(), { type: 'state', state: 'thinking' });
  s = reduce(s, { type: 'notice', level: 'info', text: 'Um instante, ainda estou pensando.' });
  s = reduce(s, REPLY);
  s = reduce(s, { type: 'state', state: 'speaking' });
  s = reduce(s, { type: 'state', state: 'idle' });
  assert.equal(s.caption, CAPTIONS.idle);
});

test('mute overrides the phase until unmuted', () => {
  let s = reduce(connected(), { type: 'muted', muted: true });
  assert.equal(s.phase, 'muted');
  assert.equal(s.caption, 'Microfone desligado.');
  s = reduce(s, { type: 'state', state: 'speaking' });
  assert.equal(s.phase, 'muted');
  s = reduce(s, { type: 'muted', muted: false });
  assert.equal(s.phase, 'speaking');
  assert.equal(reduce(reduce(initialState(), { type: 'muted', muted: true }), { type: 'muted', muted: false }).phase, 'offline');
});

test('hello sets assistant and project; project null means general', () => {
  let s = reduce(initialState(), { type: 'connected' });
  s = reduce(s, { type: 'hello', version: 1, assistant: 'Jarbas', project: 'Inglês' });
  assert.equal(s.assistant, 'Jarbas');
  assert.equal(s.project, 'Inglês');
  s = reduce(s, { ...REPLY, project: null });
  assert.equal(s.project, null);
});

test('reply with details opens the panel; panel close message closes it', () => {
  let s = connected();
  s = reduce(s, {
    ...REPLY,
    panel: { title: 'Fontes', markdown: '# A' },
    sources: [{ title: 'Loja', url: 'https://exemplo.com' }],
    pending: { id: 'p1', description: 'Guardar' },
    needs_photo: true,
    warning: 'Limite perto do fim.',
  });
  assert.equal(s.panelOpen, true);
  assert.deepEqual(s.panel, { title: 'Fontes', markdown: '# A' });
  assert.equal(s.sources.length, 1);
  assert.deepEqual(s.pending, { id: 'p1', description: 'Guardar' });
  assert.equal(s.needsPhoto, true);
  assert.equal(s.warning, 'Limite perto do fim.');
  s = reduce(s, { type: 'panel', action: 'close' });
  assert.equal(s.panelOpen, false);
  assert.equal(s.pending, null);
  assert.equal(s.needsPhoto, false);
});

test('a plain reply keeps the details already shown', () => {
  let s = reduce(connected(), { ...REPLY, panel: { title: 'T', markdown: 'x' } });
  s = reduce(s, REPLY);
  assert.equal(s.panelOpen, true);
  assert.equal(s.panel.title, 'T');
});

test('server limits are enforced on the screen too', () => {
  const sources = Array.from({ length: 15 }, (_, i) => ({ title: `F${i}`, url: `https://x.com/${i}` }));
  const s = reduce(connected(), { ...REPLY, panel: { title: 'T', markdown: 'a'.repeat(30000) }, sources });
  assert.equal(s.panel.markdown.length, 20000);
  assert.equal(s.sources.length, 10);
});

test('malformed fields do not break the state', () => {
  const s = reduce(connected(), { type: 'reply', text: 42, panel: 'x', sources: 'y', pending: { id: 3 } });
  assert.equal(s.caption, '42');
  assert.equal(s.panel, null);
  assert.deepEqual(s.sources, []);
  assert.equal(s.pending, null);
});

test('sending a photo forgets the old transcript', () => {
  let s = reduce(connected(), { type: 'transcript', text: 'pergunta velha' });
  s = reduce(s, { type: 'photo-sent' });
  s = reduce(s, { type: 'state', state: 'thinking' });
  assert.equal(s.caption, 'Um instante.');
});

test('local events clear the pending card, the photo request and the panel', () => {
  let s = reduce(connected(), { ...REPLY, pending: { id: 'p1', description: 'd' }, needs_photo: true });
  s = reduce(s, { type: 'pending-answered' });
  assert.equal(s.pending, null);
  s = reduce(s, { type: 'photo-answered' });
  assert.equal(s.needsPhoto, false);
  s = reduce(s, { type: 'panel-closed' });
  assert.equal(s.panelOpen, false);
});

test('a warning without details shows outside the panel and clears on the next question', () => {
  let s = reduce(connected(), { type: 'state', state: 'thinking' });
  s = reduce(s, { ...REPLY, warning: 'O Ollama não respondeu. Por enquanto, busco memórias só por palavra.' });
  assert.equal(s.panelOpen, false);
  assert.equal(s.warning, 'O Ollama não respondeu. Por enquanto, busco memórias só por palavra.');
  s = reduce(s, { type: 'state', state: 'speaking' });
  s = reduce(s, { type: 'state', state: 'idle' });
  assert.match(s.warning, /Ollama/);
  s = reduce(s, { type: 'state', state: 'listening' });
  assert.equal(s.warning, null);
  s = reduce(s, REPLY);
  assert.equal(s.warning, null);
  assert.equal(initialState().warning, null);
});

// ---- protocol version 2: wake name, announcements, waiting count ----
const WAKE = { type: 'wake', enabled: true, state: 'waiting', name: 'Thyx', calibrated: false };
const SLEEP_CAPTION = 'Diga “Thyx” para me chamar, ou segure a barra de espaço.';

test('idle with the name on shows sleeping and the caption names the assistant', () => {
  const s = reduce(connected(), WAKE);
  assert.equal(s.phase, 'sleeping');
  assert.equal(s.caption, SLEEP_CAPTION);
  assert.equal(CAPTIONS.sleeping('Thyx'), SLEEP_CAPTION);
  assert.deepEqual(s.wake, { enabled: true, state: 'waiting', name: 'Thyx', calibrated: false, conversation: false, learned: [] });
});

test('hearing does not change the caption', () => {
  const a = reduce(connected(), WAKE);
  const b = reduce(a, { ...WAKE, state: 'hearing' });
  assert.equal(b.phase, 'hearing');
  assert.equal(b.caption, a.caption);
  assert.equal(reduce(b, WAKE).phase, 'sleeping');
});

test('in a conversation the caption says to go on or say encerrar', () => {
  let s = reduce(connected(), WAKE);
  s = reduce(s, { type: 'state', state: 'listening' });
  s = reduce(s, { ...WAKE, state: 'hearing', conversation: true });
  assert.equal(s.phase, 'listening');
  assert.equal(s.caption, CAPTIONS.conversation);
  assert.match(CAPTIONS.conversation, /encerrar/);
  s = reduce(s, { type: 'state', state: 'idle' });
  s = reduce(s, { ...WAKE, conversation: false });
  assert.equal(s.phase, 'sleeping');
  assert.equal(s.caption, SLEEP_CAPTION);
});

test('wake off is the plain idle of stage 2', () => {
  const s = reduce(reduce(connected(), WAKE), { ...WAKE, enabled: false, state: 'off' });
  assert.equal(s.phase, 'idle');
  assert.equal(s.caption, CAPTIONS.idle);
});

test('server listening wins over the wake state', () => {
  let s = reduce(connected(), WAKE);
  s = reduce(s, { type: 'state', state: 'listening' });
  assert.equal(s.phase, 'listening');
  assert.equal(s.caption, 'Estou ouvindo.');
  s = reduce(s, { type: 'state', state: 'thinking' });
  assert.equal(s.phase, 'thinking');
  s = reduce(s, { type: 'state', state: 'idle' });
  assert.equal(s.phase, 'sleeping');
  assert.equal(s.caption, SLEEP_CAPTION);
});

test('a wake change while the server is busy keeps the busy phase', () => {
  let s = reduce(connected(), { type: 'state', state: 'speaking' });
  s = reduce(s, { ...WAKE, state: 'hearing' });
  assert.equal(s.phase, 'speaking');
});

test('muted wins over everything', () => {
  let s = reduce(reduce(connected(), WAKE), { type: 'muted', muted: true });
  assert.equal(s.phase, 'muted');
  s = reduce(s, { ...WAKE, state: 'hearing' });
  assert.equal(s.phase, 'muted');
  assert.equal(s.caption, CAPTIONS.muted);
  s = reduce(s, { type: 'muted', muted: false });
  assert.equal(s.phase, 'hearing');
});

test('malformed wake messages are ignored', () => {
  const s = reduce(connected(), WAKE);
  assert.equal(reduce(s, { type: 'wake', state: 'dancing', enabled: true }), s);
  assert.equal(reduce(s, { type: 'wake', enabled: true }), s);
  const odd = reduce(s, { type: 'wake', enabled: 'yes', state: 'waiting', name: { x: 1 }, calibrated: 'sim' });
  assert.equal(odd.wake.enabled, false);
  assert.equal(odd.wake.calibrated, false);
  assert.equal(typeof odd.wake.name, 'string');
});

test('a version 1 server still works and disconnect puts wake back to off', () => {
  const s = connected();
  assert.equal(s.phase, 'idle');
  assert.equal(s.caption, CAPTIONS.idle);
  assert.equal(s.wake.state, 'off');
  let w = reduce(s, WAKE);
  w = reduce(w, { type: 'disconnected' });
  assert.equal(w.wake.state, 'off');
  assert.equal(w.phase, 'offline');
  assert.equal(reduce(w, { type: 'connected' }).phase, 'idle');
});

const ANN = { type: 'announcement', id: 7, kind: 'reminder', title: 'Beber água', text: 'Hora de beber água.', panel: null, spoken: true, missed: false };

test('an announcement shows its text and keeps it through the next idle', () => {
  let s = reduce(reduce(connected(), WAKE), ANN);
  assert.equal(s.caption, 'Hora de beber água.');
  assert.deepEqual(s.announcement, { id: 7, kind: 'reminder', title: 'Beber água', text: 'Hora de beber água.', spoken: true, missed: false });
  assert.equal(s.panelOpen, false);
  s = reduce(s, { ...WAKE, state: 'hearing' });
  assert.equal(s.caption, 'Hora de beber água.');
  s = reduce(s, { type: 'announcement-closed' });
  assert.equal(s.announcement, null);
  assert.equal(s.caption, SLEEP_CAPTION);
});

test('an announcement with a panel opens the reply panel', () => {
  const s = reduce(connected(), { ...ANN, kind: 'task', panel: { title: 'Resumo', markdown: '# Oi' } });
  assert.equal(s.panelOpen, true);
  assert.deepEqual(s.panel, { title: 'Resumo', markdown: '# Oi' });
});

test('an announcement does not override the muted caption, and bad ones are ignored', () => {
  const s = reduce(reduce(connected(), { type: 'muted', muted: true }), ANN);
  assert.equal(s.caption, CAPTIONS.muted);
  assert.equal(s.announcement.title, 'Beber água');
  const c = connected();
  assert.equal(reduce(c, { type: 'announcement', text: '' }), c);
  assert.equal(reduce(c, { type: 'announcement', text: 7 }), c);
  const odd = reduce(c, { type: 'announcement', text: 'x', kind: 'zzz', title: null, id: 'a' });
  assert.equal(odd.announcement.kind, 'system');
  assert.equal(odd.announcement.title, '');
});

test('waiting count is kept and clamped', () => {
  const s = reduce(connected(), { type: 'waiting', count: 3 });
  assert.equal(s.waitingCount, 3);
  assert.equal(reduce(s, { type: 'waiting', count: -3 }).waitingCount, 0);
  assert.equal(reduce(s, { type: 'waiting', count: 99999 }).waitingCount, 999);
  assert.equal(reduce(s, { type: 'waiting', count: 'x' }), s);
  assert.equal(reduce(s, { type: 'waiting', count: 2.7 }).waitingCount, 2);
  assert.equal(initialState().waitingCount, 0);
});

test('calibration messages are cleaned and closed by a local event', () => {
  let s = reduce(connected(), { type: 'calibration', status: 'heard', step: 2, total: 5, heard: 'Tics', ok: true, recognized_before: null, recognized_after: null, variants: null, text: null });
  assert.equal(s.calibration.status, 'heard');
  assert.equal(s.calibration.step, 2);
  assert.equal(s.calibration.heard, 'Tics');
  assert.equal(s.calibration.ok, true);
  s = reduce(s, { type: 'calibration', status: 'done', step: 5, total: 5, recognized_before: 2, recognized_after: 5, variants: ['Tics', 'Thix'], text: 'Agora reconheço 5 de 5.' });
  assert.deepEqual(s.calibration.variants, ['Tics', 'Thix']);
  assert.deepEqual(s.wake.learned, ['Tics', 'Thix']);
  assert.equal(s.calibration.text, 'Agora reconheço 5 de 5.');
  s = reduce(s, { type: 'calibration-closed' });
  assert.equal(s.calibration, null);
  const c = connected();
  assert.equal(reduce(c, { type: 'calibration', status: 'weird' }), c);
  const odd = reduce(c, { type: 'calibration', status: 'listening', step: 'x', total: -1, variants: 'a', heard: 5 });
  assert.equal(odd.calibration.step, 0);
  assert.equal(odd.calibration.total, 5);
  assert.equal(odd.calibration.variants, null);
  assert.equal(odd.calibration.heard, null);
});

test('disconnecting drops a calibration in progress', () => {
  let s = reduce(connected(), { type: 'calibration', status: 'listening', step: 1, total: 5 });
  s = reduce(s, { type: 'disconnected' });
  assert.equal(s.calibration, null);
});
