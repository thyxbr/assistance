// Markdown pequeno e seguro: vira uma lista de blocos, nunca HTML.
// A página monta os elementos com textContent (panels.mjs), então '<script>' continua sendo texto.
//
// Blocos: {type:'heading', level, spans} | {type:'paragraph', spans} | {type:'list', ordered, items:[spans]}
//         | {type:'code', lang, text} | {type:'table', header:[spans], rows:[[spans]]} | {type:'rule'}
// Spans:  {text, bold?, italic?, code?, href?}  (href só http/https)

const MAX_CHARS = 20000;
const MAX_BLOCKS = 2000;

const INLINE = new RegExp([
  '(?<ticks>`+)(?<codeText>.+?)\\k<ticks>',
  '\\[(?<label>[^\\]]+)\\]\\((?<url>(?:[^()\\s]|\\([^()\\s]*\\))+)\\)',
  '\\*\\*(?<b1>.+?)\\*\\*(?!\\*)',
  '(?<![\\p{L}\\p{N}_])__(?<b2>.+?)__(?![\\p{L}\\p{N}_])',
  '\\*(?<i1>[^*\\s](?:[^*]*?[^*\\s])?)\\*(?!\\*)',
  '(?<![\\p{L}\\p{N}_])_(?<i2>[^_\\s](?:[^_]*?[^_\\s])?)_(?![\\p{L}\\p{N}_])',
].join('|'), 'gu');

export function safeHref(url) {
  try {
    const u = new URL(url);
    return u.protocol === 'http:' || u.protocol === 'https:' ? url : null;
  } catch {
    return null;
  }
}

function span(text, marks) {
  const s = { text };
  if (marks.bold) s.bold = true;
  if (marks.italic) s.italic = true;
  if (marks.code) s.code = true;
  if (marks.href) s.href = marks.href;
  return s;
}

export function parseInline(text, marks = {}) {
  const out = [];
  const src = String(text ?? '');
  let last = 0;
  INLINE.lastIndex = 0;
  const matches = [...src.matchAll(INLINE)];
  for (const m of matches) {
    if (m.index > last) out.push(span(src.slice(last, m.index), marks));
    const g = m.groups;
    if (g.ticks !== undefined) {
      out.push(span(g.codeText, { ...marks, code: true }));
    } else if (g.label !== undefined) {
      const href = safeHref(g.url);
      out.push(...parseInline(g.label, href ? { ...marks, href } : marks));
    } else if (g.b1 !== undefined || g.b2 !== undefined) {
      out.push(...parseInline(g.b1 ?? g.b2, { ...marks, bold: true }));
    } else {
      out.push(...parseInline(g.i1 ?? g.i2, { ...marks, italic: true }));
    }
    last = m.index + m[0].length;
  }
  if (last < src.length) out.push(span(src.slice(last), marks));
  return out.filter((s) => s.text !== '');
}

const FENCE = /^\s*(```|~~~)\s*([\w+-]*)\s*$/;
const HEADING = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/;
const ITEM = /^\s{0,3}([-*+]|\d{1,9}[.)])\s+(.*)$/;
const RULE = /^\s{0,3}([-*_])(\s*\1){2,}\s*$/;
const QUOTE = /^\s{0,3}>\s?(.*)$/;
const TABLE_SEP = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;

function splitRow(line) {
  let s = line.trim();
  if (s.startsWith('|')) s = s.slice(1);
  if (s.endsWith('|') && !s.endsWith('\\|')) s = s.slice(0, -1);
  return s.split(/(?<!\\)\|/).map((c) => parseInline(c.trim().replace(/\\\|/g, '|')));
}

export function parse(markdown) {
  if (typeof markdown !== 'string' || !markdown) return [];
  const lines = markdown.slice(0, MAX_CHARS).replace(/\r\n?/g, '\n').split('\n');
  const blocks = [];
  let para = null;
  let list = null;

  const flush = () => {
    if (para) blocks.push({ type: 'paragraph', spans: parseInline(para.join(' ')) });
    if (list) blocks.push({ type: 'list', ordered: list.ordered, items: list.items.map((t) => parseInline(t)) });
    para = null; list = null;
  };

  for (let i = 0; i < lines.length && blocks.length < MAX_BLOCKS; i++) {
    const line = lines[i];
    if (!line.trim()) { flush(); continue; }

    const fence = line.match(FENCE);
    if (fence) {
      flush();
      const body = [];
      i++;
      while (i < lines.length && !/^\s*(```|~~~)\s*$/.test(lines[i])) body.push(lines[i++]);
      blocks.push({ type: 'code', lang: fence[2] || '', text: body.join('\n') });
      continue;
    }

    const heading = line.match(HEADING);
    if (heading) {
      flush();
      blocks.push({ type: 'heading', level: heading[1].length, spans: parseInline(heading[2]) });
      continue;
    }

    if (RULE.test(line)) { flush(); blocks.push({ type: 'rule' }); continue; }

    if (line.includes('|') && i + 1 < lines.length && TABLE_SEP.test(lines[i + 1]) && lines[i + 1].includes('-')) {
      flush();
      const header = splitRow(line);
      const rows = [];
      i += 2;
      while (i < lines.length && lines[i].includes('|') && lines[i].trim()) rows.push(splitRow(lines[i++]));
      i--;
      blocks.push({ type: 'table', header, rows });
      continue;
    }

    const item = line.match(ITEM);
    if (item) {
      const ordered = /\d/.test(item[1]);
      if (para || (list && list.ordered !== ordered)) flush();
      if (!list) list = { ordered, items: [] };
      list.items.push(item[2].trim());
      continue;
    }
    if (list && /^\s{2,}\S/.test(line)) {
      list.items[list.items.length - 1] += ` ${line.trim()}`;
      continue;
    }

    const quote = line.match(QUOTE);
    const textLine = (quote ? quote[1] : line).trim();
    if (list) flush();
    if (!para) para = [];
    para.push(textLine);
  }
  flush();
  return blocks;
}
