import test from 'node:test';
import assert from 'node:assert/strict';
import { loadSettings, isAllowedBrainPath, isAllowedBrainPost, brainPostUrlFor,isSafeLink, brainUrlFor, isProcessAlive } from '../settings.js';

test('settings come from the environment with local defaults', () => {
  const s = loadSettings({ LOCALAPPDATA: 'C:/x' }, () => 'tok\n');
  assert.equal(s.voiceUrl, 'http://127.0.0.1:8766');
  assert.equal(s.brainUrl, 'http://127.0.0.1:8765');
  assert.equal(s.token, 'tok');
  assert.equal(s.assistantName, 'Thyx');
  assert.equal(s.mock, false);
  assert.equal(s.selftest, null);
});

test('token file is read from the data dir', () => {
  const seen = [];
  const s = loadSettings({ LOCALAPPDATA: 'C:/x' }, (p) => { seen.push(p.replace(/\\/g, '/')); return 'abc'; });
  assert.equal(s.token, 'abc');
  assert.equal(seen[0], 'C:/x/Assistente/token');
  assert.equal(s.dataDir.replace(/\\/g, '/'), 'C:/x/Assistente');
  assert.equal(s.userDataDir.replace(/\\/g, '/'), 'C:/x/Assistente/electron-data');
});

test('environment overrides win and the token env skips the file', () => {
  const s = loadSettings({
    LOCALAPPDATA: 'C:/x', ASSISTENTE_DATA_DIR: 'D:/dados', ASSISTENTE_TOKEN: 'envtok',
    ASSISTENTE_VOICE_URL: 'http://127.0.0.1:9000/', ASSISTENTE_URL: 'http://127.0.0.1:9001',
    ASSISTENTE_ASSISTANT_NAME: 'Jarbas', ASSISTENTE_SCREEN_MOCK: '1',
  }, () => { throw new Error('should not read'); });
  assert.equal(s.token, 'envtok');
  assert.equal(s.voiceUrl, 'http://127.0.0.1:9000');
  assert.equal(s.brainUrl, 'http://127.0.0.1:9001');
  assert.equal(s.assistantName, 'Jarbas');
  assert.equal(s.mock, true);
  assert.equal(s.dataDir, 'D:/dados');
});

test('a missing token file gives an empty token, not a crash', () => {
  const s = loadSettings({ LOCALAPPDATA: 'C:/x' }, () => { throw new Error('ENOENT'); });
  assert.equal(s.token, '');
});

test('selftest implies mock mode', () => {
  const s = loadSettings({ LOCALAPPDATA: 'C:/x', ASSISTENTE_SCREEN_SELFTEST: 'C:/tmp/a.png' }, () => 't');
  assert.equal(s.selftest, 'C:/tmp/a.png');
  assert.equal(s.mock, true);
  assert.equal(s.selftestDelayMs, 3000);
});

test('only allowed brain paths and http links pass', () => {
  assert.equal(isAllowedBrainPath('/projects'), true);
  assert.equal(isAllowedBrainPath('/facts'), true);
  assert.equal(isAllowedBrainPath('/usage'), true);
  assert.equal(isAllowedBrainPath('/pending/1'), false);
  assert.equal(isAllowedBrainPath('/projects/../pending/1'), false);
  assert.equal(isAllowedBrainPath(42), false);
  assert.equal(isSafeLink('https://exemplo.com'), true);
  assert.equal(isSafeLink('http://exemplo.com/a?b=1'), true);
  assert.equal(isSafeLink('file:///C:/Windows'), false);
  assert.equal(isSafeLink('javascript:alert(1)'), false);
  assert.equal(isSafeLink('não é link'), false);
});

test('brain urls keep only string query values', () => {
  const url = brainUrlFor('http://127.0.0.1:8765', '/facts', { q: 'fonte 5 V', x: { y: 1 } });
  assert.equal(url, 'http://127.0.0.1:8765/facts?q=fonte+5+V');
  assert.throws(() => brainUrlFor('http://127.0.0.1:8765', '/pending/1', {}));
});

test('launcher pid comes from the environment when it is a positive integer', () => {
  assert.equal(loadSettings({ LOCALAPPDATA: 'C:/x', ASSISTENTE_LAUNCHER_PID: '4242' }, () => 't').launcherPid, 4242);
  assert.equal(loadSettings({ LOCALAPPDATA: 'C:/x' }, () => 't').launcherPid, null);
  assert.equal(loadSettings({ LOCALAPPDATA: 'C:/x', ASSISTENTE_LAUNCHER_PID: 'abc' }, () => 't').launcherPid, null);
  assert.equal(loadSettings({ LOCALAPPDATA: 'C:/x', ASSISTENTE_LAUNCHER_PID: '0' }, () => 't').launcherPid, null);
});

test('isProcessAlive asks with signal 0 and treats EPERM as alive', () => {
  const calls = [];
  assert.equal(isProcessAlive(7, (pid, sig) => { calls.push([pid, sig]); return true; }), true);
  assert.deepEqual(calls, [[7, 0]]);
  const fail = (code) => () => { const e = new Error(code); e.code = code; throw e; };
  assert.equal(isProcessAlive(7, fail('ESRCH')), false);
  assert.equal(isProcessAlive(7, fail('EPERM')), true);
  assert.equal(isProcessAlive(process.pid), true);
});

test('only the listed POST paths are allowed', () => {
  for (const p of ['/routines/3/pause', '/routines/12/resume', '/routines/7/cancel', '/notices/5/dismiss', '/notices/dismiss-all']) assert.ok(isAllowedBrainPost(p), p);
  for (const p of ['/routines', '/routines/3', '/routines/3/delete', '/routines/x/pause', '/routines/3/pause/', '/routines/3/pause?x=1',
    '/notices/5/delivered', '/pending/abc', '/conversations', '/routines/../pending/1', '/maintenance/run', '/routines/3/pause\n', 3, null]) assert.ok(!isAllowedBrainPost(p), String(p));
});

test('the new GET paths are allowed', () => {
  for (const p of ['/routines', '/routines/status', '/notices']) assert.ok(isAllowedBrainPath(p), p);
});

test('brainPostUrlFor refuses paths outside the list', () => {
  assert.equal(brainPostUrlFor('http://127.0.0.1:8765/', '/routines/3/pause'), 'http://127.0.0.1:8765/routines/3/pause');
  assert.throws(() => brainPostUrlFor('http://127.0.0.1:8765', '/pending/1'));
});

test('the default name is Thyx', () => assert.equal(loadSettings({}, () => '').assistantName, 'Thyx'));
