import test from 'node:test';
import assert from 'node:assert/strict';
import { kindLabel, whenLabel, routineRow, noticeRow, noticeTitle, statusLine, limitNotice, usdLabel } from '../renderer/routines.mjs';

// Monday 2026-12-14, 18:00 local
const NOW = new Date(2026, 11, 14, 18, 0, 0);

test('kind labels', () => {
  assert.equal(kindLabel('reminder'), 'Lembrete');
  assert.equal(kindLabel('watch'), 'Vigia');
  assert.equal(kindLabel('task'), 'Tarefa');
  assert.equal(kindLabel('system'), 'Aviso');
  assert.equal(kindLabel('whatever'), 'Aviso');
  assert.equal(kindLabel(undefined), 'Aviso');
});

test('whenLabel says today, tomorrow, yesterday and otherwise the weekday and date', () => {
  assert.equal(whenLabel('2026-12-14T19:30:00', NOW), 'hoje às 19:30');
  assert.equal(whenLabel('2026-12-14T07:05:00', NOW), 'hoje às 07:05');
  assert.equal(whenLabel('2026-12-15T08:00:00', NOW), 'amanhã às 08:00');
  assert.equal(whenLabel('2026-12-13T22:10:00', NOW), 'ontem às 22:10');
  assert.equal(whenLabel('2026-12-18T07:00:00', NOW), 'sex, 18/12 às 07:00');
  assert.equal(whenLabel('2026-12-19T07:00:00', NOW), 'sáb, 19/12 às 07:00');
  assert.equal(whenLabel('2026-12-20T07:00', NOW), 'dom, 20/12 às 07:00');
});

test('whenLabel crosses month and year without breaking', () => {
  const nye = new Date(2026, 11, 31, 23, 0, 0);
  assert.equal(whenLabel('2027-01-01T08:00:00', nye), 'amanhã às 08:00');
  assert.equal(whenLabel('2027-02-03T08:00:00', nye), 'qua, 03/02 às 08:00');
});

test('whenLabel survives garbage', () => {
  for (const v of [null, undefined, '', 'amanhã', 42, {}, '2026-13-45T99:99:99']) assert.equal(whenLabel(v, NOW), '', String(v));
  // an invalid "now" falls back to the real clock instead of throwing
  assert.equal(whenLabel('2000-01-01T08:00:00', 'not a date'), 'sáb, 01/01 às 08:00');
});

const REMINDER = { id: 3, kind: 'reminder', title: 'Treinar', text: 'Hora de treinar.', schedule: 'hoje às 19:30', next_run_at: '2026-12-14T19:30:00', status: 'active', pause_reason: null, last_run_at: null, last_result: null, error_count: 0 };

test('an active routine can be paused or cancelled', () => {
  const r = routineRow(REMINDER, NOW);
  assert.equal(r.title, 'Treinar');
  assert.equal(r.kindLabel, 'Lembrete');
  assert.equal(r.detail, 'Lembrete · hoje às 19:30');
  assert.equal(r.status, 'active');
  assert.deepEqual(r.actions, ['pause', 'cancel']);
  assert.equal(r.note, '');
});

test('a paused routine can be resumed and shows why it stopped', () => {
  const r = routineRow({ ...REMINDER, kind: 'task', status: 'paused', schedule: 'todo dia às 08:00', pause_reason: 'Três erros seguidos.' }, NOW);
  assert.deepEqual(r.actions, ['resume', 'cancel']);
  assert.equal(r.note, 'Três erros seguidos.');
  assert.equal(r.detail, 'Tarefa · todo dia às 08:00');
});

test('paused without a reason says it was paused', () => {
  assert.equal(routineRow({ ...REMINDER, status: 'paused' }, NOW).note, 'Pausada.');
});

test('finished routines have no buttons', () => {
  assert.deepEqual(routineRow({ ...REMINDER, status: 'done' }, NOW).actions, []);
  assert.deepEqual(routineRow({ ...REMINDER, status: 'cancelled' }, NOW).actions, []);
});

test('a repeating routine also shows when it runs next', () => {
  const r = routineRow({ ...REMINDER, schedule: 'todo dia às 08:00', next_run_at: '2026-12-15T08:00:00' }, NOW);
  assert.equal(r.next, 'amanhã às 08:00');
  assert.equal(routineRow(REMINDER, NOW).next, '');
});

test('malformed routines do not break', () => {
  for (const bad of [null, undefined, 5, 'x', [], {}, { id: 'a' }, { id: 1, kind: 7, title: null, schedule: {}, status: 'weird' }]) {
    const r = routineRow(bad, NOW);
    assert.equal(typeof r.title, 'string');
    assert.equal(typeof r.detail, 'string');
    assert.ok(Array.isArray(r.actions));
    assert.deepEqual(r.actions, []);
  }
});

const NOTICE = { id: 9, routine_id: 3, kind: 'reminder', title: 'Treinar', text: 'Hora de treinar.', panel: null, due_at: '2026-12-14T17:30:00', missed: false, status: 'waiting' };

test('a waiting notice shows text, time and no flag', () => {
  const n = noticeRow(NOTICE, NOW);
  assert.equal(n.id, 9);
  assert.equal(n.kindLabel, 'Lembrete');
  assert.equal(n.title, 'Treinar');
  assert.equal(n.text, 'Hora de treinar.');
  assert.equal(n.when, 'hoje às 17:30');
  assert.equal(n.flag, '');
});

test('a title that only repeats the kind is hidden', () => {
  assert.equal(noticeRow({ ...NOTICE, title: 'Lembrete' }, NOW).title, '');
  assert.equal(noticeRow({ ...NOTICE, title: ' lembrete ' }, NOW).title, '');
  assert.equal(noticeTitle('reminder', 'Lembrete'), '');
  assert.equal(noticeTitle('reminder', 'Beber água'), 'Beber água');
  assert.equal(noticeTitle('system', 'Aviso'), '');
  assert.equal(noticeTitle('watch', 'Lembrete'), 'Lembrete');
  assert.equal(noticeTitle('task', 5), '');
});

test('a missed notice is flagged as perdido', () => {
  const n = noticeRow({ ...NOTICE, missed: true, due_at: '2026-12-13T22:00:00' }, NOW);
  assert.equal(n.flag, 'perdido');
  assert.equal(n.when, 'ontem às 22:00');
});

test('malformed notices do not break', () => {
  for (const bad of [null, undefined, 3, 'x', {}, { id: 'z', text: 5, due_at: 7 }]) {
    const n = noticeRow(bad, NOW);
    assert.equal(typeof n.text, 'string');
    assert.equal(typeof n.when, 'string');
    assert.equal(n.flag, '');
  }
  assert.equal(noticeRow({ id: 1, text: 'sem título', kind: 'system' }, NOW).title, '');
});

const STATUS = { quiet_hours: { enabled: true, start: '22:00', end: '07:00', now_quiet: false }, spent_today_usd: 0.12, daily_limit_usd: 1, limit_reached: false, active: 2, waiting: 1 };

test('statusLine summarises quiet hours and today spending', () => {
  assert.equal(statusLine(STATUS), 'Silêncio das 22:00 às 07:00 · Hoje: US$ 0,12 de US$ 1,00');
});

test('statusLine without quiet hours', () => {
  assert.equal(statusLine({ ...STATUS, quiet_hours: { enabled: false, start: '22:00', end: '07:00', now_quiet: false } }),
    'Sem horário de silêncio · Hoje: US$ 0,12 de US$ 1,00');
});

test('statusLine survives garbage and partial data', () => {
  for (const bad of [null, undefined, 7, 'x', {}, { quiet_hours: 3 }]) assert.equal(typeof statusLine(bad), 'string');
  assert.equal(statusLine(null), '');
  assert.equal(statusLine({ spent_today_usd: 'a', daily_limit_usd: null }), '');
  assert.equal(statusLine({ spent_today_usd: 0.5, daily_limit_usd: 2 }), 'Hoje: US$ 0,50 de US$ 2,00');
});

test('limit notice only when the limit is reached', () => {
  assert.equal(limitNotice(STATUS), '');
  assert.equal(limitNotice({ ...STATUS, limit_reached: true }), 'Limite de hoje atingido. Só os lembretes continuam.');
  assert.equal(limitNotice(null), '');
});

test('usdLabel uses a comma and two decimals', () => {
  assert.equal(usdLabel(0.1234), 'US$ 0,12');
  assert.equal(usdLabel(1), 'US$ 1,00');
  assert.equal(usdLabel(12.5), 'US$ 12,50');
  assert.equal(usdLabel('x'), '');
  assert.equal(usdLabel(-1), 'US$ 0,00');
});
