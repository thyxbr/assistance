import test from 'node:test';
import assert from 'node:assert/strict';
import { fitSize, MAX_SIDE } from '../renderer/camera.mjs';

test('photos keep their shape with the longest side at most 1568 px', () => {
  assert.equal(MAX_SIDE, 1568);
  assert.deepEqual(fitSize(1920, 1080), { width: 1568, height: 882 });
  assert.deepEqual(fitSize(1080, 1920), { width: 882, height: 1568 });
  assert.deepEqual(fitSize(640, 480), { width: 640, height: 480 });
  assert.deepEqual(fitSize(0, 0), { width: 0, height: 0 });
});
