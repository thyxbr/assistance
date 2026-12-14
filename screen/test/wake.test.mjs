import test from 'node:test';
import assert from 'node:assert/strict';
import { calibrationView, wakePanelInfo, INTRO } from '../renderer/wake.mjs';
import { initialState, reduce } from '../renderer/protocol.mjs';

const cal = (extra) => ({ status: 'listening', step: 1, total: 5, heard: null, ok: null, recognizedBefore: null, recognizedAfter: null, variants: null, text: null, ...extra });

test('no calibration shows the instructions and nothing to cancel', () => {
  for (const v of [null, undefined, 3, 'x', {}]) {
    const view = calibrationView(v);
    assert.equal(view.title, 'Calibrar o nome');
    assert.deepEqual(view.lines, [INTRO]);
    assert.equal(view.progress, 0);
    assert.equal(view.canCancel, false);
    assert.equal(view.done, false);
  }
  assert.equal(INTRO, 'Fale só o nome, 5 vezes, com uma pausa entre elas.');
});

test('listening shows the step and can be cancelled', () => {
  const v = calibrationView(cal({ step: 2 }));
  assert.equal(v.title, '2 de 5');
  assert.equal(v.lines[0], INTRO);
  assert.match(v.lines.join(' '), /ouvindo/i);
  assert.equal(v.progress, 0.2);
  assert.equal(v.canCancel, true);
  assert.equal(v.done, false);
});

test('step zero is treated as the first one', () => {
  assert.equal(calibrationView(cal({ step: 0 })).title, '1 de 5');
});

test('heard shows how it was written and whether it was recognised', () => {
  const ok = calibrationView(cal({ status: 'heard', step: 3, heard: 'Tics', ok: true }));
  assert.equal(ok.title, '3 de 5');
  assert.ok(ok.lines.some((l) => l.includes('“Tics”')));
  assert.ok(ok.lines.some((l) => /reconheci/i.test(l) && !/não/i.test(l)));
  assert.equal(ok.progress, 0.6);
  assert.equal(ok.canCancel, true);
  const bad = calibrationView(cal({ status: 'heard', step: 1, heard: 'Fix', ok: false }));
  assert.ok(bad.lines.some((l) => l.includes('“Fix”')));
  assert.ok(bad.lines.some((l) => /não reconheci/i.test(l)));
  const nothing = calibrationView(cal({ status: 'heard', step: 1, heard: null, ok: false }));
  assert.ok(nothing.lines.some((l) => /não entendi/i.test(l)));
});

test('done uses the text from the server and lists the learned spellings', () => {
  const v = calibrationView(cal({ status: 'done', step: 5, text: 'Agora reconheço 5 de 5.', variants: ['Tics', 'Thix'], recognizedBefore: 2, recognizedAfter: 5 }));
  assert.equal(v.done, true);
  assert.equal(v.progress, 1);
  assert.equal(v.canCancel, false);
  assert.equal(v.lines[0], 'Agora reconheço 5 de 5.');
  assert.ok(v.lines.some((l) => l.includes('Tics') && l.includes('Thix')));
});

test('done without a text builds one from the counts, or says nothing false', () => {
  const v = calibrationView(cal({ status: 'done', recognizedBefore: 2, recognizedAfter: 5 }));
  assert.match(v.lines[0], /2 de 5/);
  assert.match(v.lines[0], /5 de 5/);
  const none = calibrationView(cal({ status: 'done' }));
  assert.equal(none.done, true);
  assert.ok(none.lines.length >= 1);
});

test('cancelled and error end the flow', () => {
  const c = calibrationView(cal({ status: 'cancelled', step: 2 }));
  assert.equal(c.done, true);
  assert.equal(c.canCancel, false);
  assert.match(c.title, /cancelada/i);
  const e = calibrationView(cal({ status: 'error', text: 'O Whisper não respondeu.' }));
  assert.equal(e.done, true);
  assert.ok(e.lines.includes('O Whisper não respondeu.'));
  assert.ok(calibrationView(cal({ status: 'error' })).lines.length >= 1);
});

test('odd values never throw and the progress stays between 0 and 1', () => {
  for (const c of [cal({ step: 99, total: 5 }), cal({ step: -4 }), cal({ total: 0 }), cal({ status: 'nope' }), { status: 'heard', heard: 5, step: 'x' }]) {
    const v = calibrationView(c);
    assert.ok(v.progress >= 0 && v.progress <= 1);
    assert.equal(typeof v.title, 'string');
    assert.ok(Array.isArray(v.lines) && v.lines.every((l) => typeof l === 'string'));
  }
});

const W = (extra) => ({ enabled: true, state: 'waiting', name: 'Thyx', calibrated: false, learned: [], ...extra });
const CTX = { muted: false, connected: true, version: 2 };

test('panel info when the name is on', () => {
  const p = wakePanelInfo(W(), CTX);
  assert.match(p.status, /ligado/);
  assert.equal(p.toggleLabel, 'Desligar');
  assert.equal(p.canToggle, true);
  assert.equal(p.canCalibrate, true);
  assert.deepEqual(p.learned, []);
  assert.equal(p.calibratedLine, 'Ainda não calibrado.');
});

test('panel info when the name is off', () => {
  const p = wakePanelInfo(W({ enabled: false, state: 'off' }), CTX);
  assert.match(p.status, /desligado/);
  assert.equal(p.toggleLabel, 'Ligar');
});

test('muted says the microphone is off and blocks calibration but not the toggle', () => {
  const p = wakePanelInfo(W({ state: 'off' }), { ...CTX, muted: true });
  assert.ok(p.notes.some((n) => /microfone está desligado/i.test(n)));
  assert.equal(p.canCalibrate, false);
  assert.equal(p.canToggle, true);
});

test('enabled but off without mute means the speech recogniser is down', () => {
  const p = wakePanelInfo(W({ state: 'off' }), CTX);
  assert.ok(p.notes.some((n) => /reconhecimento de voz/i.test(n)));
  assert.equal(p.canCalibrate, false);
});

test('an old server or no connection blocks the buttons', () => {
  const old = wakePanelInfo(W({ enabled: false, state: 'off' }), { ...CTX, version: 1 });
  assert.equal(old.canToggle, false);
  assert.equal(old.canCalibrate, false);
  assert.ok(old.notes.some((n) => /ainda não/i.test(n)));
  const off = wakePanelInfo(W(), { ...CTX, connected: false });
  assert.equal(off.canToggle, false);
  assert.equal(off.canCalibrate, false);
});

test('learned spellings and the calibrated flag show up', () => {
  const p = wakePanelInfo(W({ calibrated: true, learned: ['Tics', 'Thix'] }), CTX);
  assert.deepEqual(p.learned, ['Tics', 'Thix']);
  assert.equal(p.calibratedLine, 'Já calibrado. Pode calibrar de novo quando quiser.');
  assert.doesNotThrow(() => wakePanelInfo(null, null));
  assert.doesNotThrow(() => wakePanelInfo({ learned: 'x' }, {}));
});

test('the reducer remembers the server version for the panel', () => {
  let s = reduce(reduce(initialState(), { type: 'connected' }), { type: 'hello', version: 2, assistant: 'Thyx', project: null });
  assert.equal(s.serverVersion, 2);
  s = reduce(s, { type: 'hello', version: 1, assistant: 'Thyx', project: null });
  assert.equal(s.serverVersion, 1);
  s = reduce(s, { type: 'hello', assistant: 'Thyx', project: null });
  assert.equal(s.serverVersion, 1);
  assert.equal(initialState().serverVersion, 1);
});
