import test from 'node:test';
import assert from 'node:assert/strict';
import { rms, bands, smooth, toLevel } from '../renderer/levels.mjs';

test('silence is zero and a full-scale tone is loud', () => {
  assert.equal(rms(new Float32Array(256)), 0);
  assert.ok(rms(Float32Array.from({ length: 256 }, (_, i) => Math.sin(i))) > 0.5);
});

test('empty input is silence', () => {
  assert.equal(rms(new Float32Array(0)), 0);
  assert.deepEqual(bands(new Uint8Array(0), 3), [0, 0, 0]);
});

test('bands split low, mid and high', () => {
  const data = new Uint8Array(96); data.fill(255, 0, 32);
  const [low, mid, high] = bands(data, 3);
  assert.ok(low > 0.9 && mid === 0 && high === 0);
});

test('bands stay between 0 and 1 and honour the count', () => {
  const data = new Uint8Array(100).fill(128);
  const out = bands(data, 4);
  assert.equal(out.length, 4);
  for (const b of out) assert.ok(b > 0.49 && b < 0.51);
});

test('smooth moves part of the way', () => {
  assert.equal(smooth(0, 1, 0.25), 0.25);
  assert.equal(smooth(1, 1, 0.5), 1);
  assert.equal(smooth(0.5, 0, 1), 0);
});

test('toLevel maps speech-like rms into 0..1', () => {
  assert.equal(toLevel(0), 0);
  assert.ok(toLevel(0.05) > 0.2);
  assert.equal(toLevel(5), 1);
});
