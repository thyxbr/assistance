import test from 'node:test';
import assert from 'node:assert/strict';
import { createPtt } from '../renderer/ptt.mjs';

function setup({ typing = false, muted = false } = {}) {
  const sent = [];
  const state = { typing, muted };
  const ptt = createPtt({ send: (m) => sent.push(m), isTyping: () => state.typing, isMuted: () => state.muted });
  return { sent, ptt, state };
}
const space = (repeat = false) => {
  const e = { code: 'Space', key: ' ', repeat, prevented: false };
  e.preventDefault = () => { e.prevented = true; };
  return e;
};

test('space sends down once and up on release or blur', () => {
  const sent = []; const ptt = createPtt({ send: m => sent.push(m.state), isTyping: () => false });
  ptt.keyDown({ code: 'Space', repeat: false }); ptt.keyDown({ code: 'Space', repeat: true }); ptt.blur();
  assert.deepEqual(sent, ['down', 'up']);
});

test('space while typing in a field is left alone', () => {
  const sent = []; const ptt = createPtt({ send: m => sent.push(m), isTyping: () => true });
  ptt.keyDown({ code: 'Space', repeat: false }); assert.equal(sent.length, 0);
});

test('messages follow the contract and the page does not scroll', () => {
  const { sent, ptt } = setup();
  const down = space();
  ptt.keyDown(down);
  const up = space();
  ptt.keyUp(up);
  assert.deepEqual(sent, [{ type: 'ptt', state: 'down' }, { type: 'ptt', state: 'up' }]);
  assert.equal(down.prevented, true);
  assert.equal(up.prevented, true);
  const rep = space(true);
  ptt.keyDown(rep);
  assert.equal(rep.prevented, true);
});

test('other keys are ignored', () => {
  const { sent, ptt } = setup();
  ptt.keyDown({ code: 'KeyA', repeat: false });
  ptt.keyUp({ code: 'KeyA' });
  assert.equal(sent.length, 0);
});

test('keyup without keydown or a second blur sends nothing', () => {
  const { sent, ptt } = setup();
  ptt.keyUp(space());
  ptt.blur();
  ptt.keyDown(space()); ptt.blur(); ptt.blur(); ptt.keyUp(space());
  assert.deepEqual(sent.map((m) => m.state), ['down', 'up']);
});

test('pointer hold on the orb works like the key', () => {
  const { sent, ptt } = setup();
  ptt.pointerDown(); ptt.pointerDown(); ptt.pointerUp(); ptt.pointerUp();
  assert.deepEqual(sent.map((m) => m.state), ['down', 'up']);
});

test('key and pointer together still give one down and one up', () => {
  const { sent, ptt } = setup();
  ptt.keyDown(space()); ptt.pointerDown(); ptt.pointerUp(); ptt.keyUp(space());
  assert.deepEqual(sent.map((m) => m.state), ['down', 'up']);
});

test('nothing while muted, and muting while held releases', () => {
  const { sent, ptt, state } = setup({ muted: true });
  ptt.keyDown(space()); ptt.pointerDown();
  assert.equal(sent.length, 0);
  ptt.keyUp(space()); ptt.pointerUp();
  state.muted = false;
  ptt.keyDown(space());
  ptt.release();
  ptt.keyUp(space());
  assert.deepEqual(sent.map((m) => m.state), ['down', 'up']);
  assert.equal(ptt.isDown(), false);
});
