import test from 'node:test';
import assert from 'node:assert/strict';
import { PHASE_COLORS, STATE_WORDS, PHASE_LOOK, phaseTarget, lookFor } from '../renderer/orb.mjs';
import { initialState, reduce } from '../renderer/protocol.mjs';

const PHASES = ['offline', 'idle', 'sleeping', 'hearing', 'listening', 'thinking', 'speaking', 'muted'];

test('every phase the protocol can produce has a colour and a word', () => {
  for (const p of PHASES) {
    assert.equal(PHASE_COLORS[p].length, 3, p);
    assert.ok(PHASE_COLORS[p].every((v) => v >= 0 && v <= 255), p);
    assert.ok(STATE_WORDS[p], p);
  }
  // and the reducer really produces the new ones
  let s = reduce(reduce(initialState(), { type: 'connected' }), { type: 'wake', enabled: true, state: 'waiting', name: 'Thyx', calibrated: false });
  assert.ok(PHASE_COLORS[s.phase] && STATE_WORDS[s.phase]);
  s = reduce(s, { type: 'wake', enabled: true, state: 'hearing', name: 'Thyx', calibrated: false });
  assert.ok(PHASE_COLORS[s.phase] && STATE_WORDS[s.phase]);
});

test('the words on top are the agreed ones', () => {
  assert.equal(STATE_WORDS.sleeping, 'dormindo');
  assert.equal(STATE_WORDS.hearing, 'ouvindo o nome');
  assert.equal(STATE_WORDS.listening, 'ouvindo');
});

test('sleeping is smaller and dimmer than idle, hearing sits between it and listening', () => {
  const sleeping = lookFor('sleeping'), hearing = lookFor('hearing'), idle = lookFor('idle'), listening = lookFor('listening');
  assert.ok(sleeping.size < hearing.size && hearing.size < listening.size);
  assert.ok(sleeping.glow < idle.glow && sleeping.glow < hearing.glow);
  assert.deepEqual(listening, { size: 1, glow: 1 });
  assert.deepEqual(lookFor('nonsense'), { size: 1, glow: 1 });
  assert.ok(PHASE_LOOK.sleeping);
});

test('sleeping breathes slowly, and not at all with reduced motion', () => {
  const lv = { amp: 0.8, bands: [1, 1, 1] };
  const a = phaseTarget('sleeping', 0, false, lv), b = phaseTarget('sleeping', 1.6, false, lv);
  assert.notEqual(a.amp, b.amp);
  assert.ok(a.amp < 0.1 && b.amp < 0.1, 'it ignores the microphone while sleeping');
  const still1 = phaseTarget('sleeping', 0, true, lv), still2 = phaseTarget('sleeping', 1.6, true, lv);
  assert.equal(still1.amp, still2.amp);
  assert.equal(still1.size, still2.size);
});

test('hearing reacts only lightly to the microphone', () => {
  const loud = { amp: 0.8, bands: [0.9, 0.9, 0.9] };
  const h = phaseTarget('hearing', 0, false, loud), l = phaseTarget('listening', 0, false, loud);
  assert.ok(h.amp > 0.05 && h.amp < l.amp);
  assert.ok(h.bands[0] < l.bands[0]);
});
