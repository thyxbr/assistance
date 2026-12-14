// Texto e linhas do painel Rotinas. Puro: sem DOM, testado com node --test.
// Os horários vêm do servidor como "AAAA-MM-DDTHH:MM:SS" no relógio do PC (sem fuso).

const KIND_LABELS = { reminder: 'Lembrete', watch: 'Vigia', task: 'Tarefa', system: 'Aviso' };
const WEEKDAYS = ['dom', 'seg', 'ter', 'qua', 'qui', 'sex', 'sáb'];
const MAX_TEXT = 2000;

const isObj = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);
const text = (v, max = MAX_TEXT) => (typeof v === 'string' ? v.slice(0, max) : '');
const two = (n) => String(n).padStart(2, '0');

export function kindLabel(kind) {
  return KIND_LABELS[kind] || 'Aviso';
}

/** Parses "AAAA-MM-DDTHH:MM[:SS]" as local time; null when it is not a real date. */
function parseLocal(iso) {
  const m = typeof iso === 'string' && /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/.exec(iso);
  if (!m) return null;
  const [y, mo, d, h, mi] = m.slice(1, 6).map(Number);
  const date = new Date(y, mo - 1, d, h, mi, 0);
  const real = date.getFullYear() === y && date.getMonth() === mo - 1 && date.getDate() === d && date.getHours() === h && date.getMinutes() === mi;
  return real ? date : null;
}

const dayNumber = (d) => Math.round(new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime() / 86400000);

/** "hoje às 19:30", "amanhã às 08:00", "ontem às 22:10", "sex, 18/12 às 07:00"; '' when invalid. */
export function whenLabel(isoLocal, now = new Date()) {
  const when = parseLocal(isoLocal);
  if (!when) return '';
  const ref = now instanceof Date && !Number.isNaN(now.getTime()) ? now : new Date();
  const hour = `${two(when.getHours())}:${two(when.getMinutes())}`;
  const diff = dayNumber(when) - dayNumber(ref);
  if (diff === 0) return `hoje às ${hour}`;
  if (diff === 1) return `amanhã às ${hour}`;
  if (diff === -1) return `ontem às ${hour}`;
  return `${WEEKDAYS[when.getDay()]}, ${two(when.getDate())}/${two(when.getMonth() + 1)} às ${hour}`;
}

/** One routine as a row: {id, kind, kindLabel, title, detail, next, note, status, actions}. */
export function routineRow(routine, now = new Date()) {
  const r = isObj(routine) ? routine : {};
  const status = ['active', 'paused', 'done', 'cancelled'].includes(r.status) ? r.status : '';
  const schedule = text(r.schedule, 200);
  const label = kindLabel(r.kind);
  const actions = status === 'active' ? ['pause', 'cancel'] : status === 'paused' ? ['resume', 'cancel'] : [];
  const next = status === 'active' && schedule && !/^(hoje|amanhã)\b/.test(schedule) ? whenLabel(r.next_run_at, now) : '';
  let note = '';
  if (status === 'paused') note = text(r.pause_reason, 300) || 'Pausada.';
  else if (status === 'done') note = 'Concluída.';
  else if (status === 'cancelled') note = 'Cancelada.';
  return {
    id: Number.isInteger(r.id) ? r.id : null,
    kind: r.kind,
    kindLabel: label,
    title: text(r.title, 200) || text(r.text, 200),
    detail: schedule ? `${label} · ${schedule}` : label,
    next,
    note,
    status,
    actions,
  };
}

/** A notice's title, or '' when it only repeats the kind ("Lembrete" for a reminder). */
export function noticeTitle(kind, title) {
  const t = text(title, 200);
  return t.trim().toLowerCase() === kindLabel(kind).toLowerCase() ? '' : t;
}

/** One waiting notice as a row: {id, kindLabel, title, text, when, flag, status}. flag is "perdido" for missed ones. */
export function noticeRow(notice, now = new Date()) {
  const n = isObj(notice) ? notice : {};
  return {
    id: Number.isInteger(n.id) ? n.id : null,
    kindLabel: kindLabel(n.kind),
    title: noticeTitle(n.kind, n.title),
    text: text(n.text),
    when: whenLabel(n.due_at, now),
    flag: n.missed === true ? 'perdido' : '',
    status: text(n.status, 20),
  };
}

/** "US$ 0,12" (comma decimals); '' for anything that is not a number. */
export function usdLabel(value) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '';
  return `US$ ${Math.max(0, value).toFixed(2).replace('.', ',')}`;
}

/** Footer line: quiet hours and spending today. '' when the server sent nothing usable. */
export function statusLine(status) {
  if (!isObj(status)) return '';
  const parts = [];
  const q = status.quiet_hours;
  if (isObj(q)) {
    if (q.enabled === true && typeof q.start === 'string' && typeof q.end === 'string') parts.push(`Silêncio das ${text(q.start, 5)} às ${text(q.end, 5)}`);
    else if (q.enabled === false) parts.push('Sem horário de silêncio');
  }
  const spent = usdLabel(status.spent_today_usd);
  const limit = usdLabel(status.daily_limit_usd);
  if (spent && limit) parts.push(`Hoje: ${spent} de ${limit}`);
  return parts.join(' · ');
}

export function limitNotice(status) {
  return isObj(status) && status.limit_reached === true ? 'Limite de hoje atingido. Só os lembretes continuam.' : '';
}
