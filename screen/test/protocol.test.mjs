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
