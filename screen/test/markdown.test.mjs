import test from 'node:test';
import assert from 'node:assert/strict';
import { parse, parseInline } from '../renderer/markdown.mjs';

const text = (spans) => spans.map((s) => s.text).join('');

test('markdown becomes blocks, never html', () => {
  const blocks = parse('# Opções\n\n- **A**: 5 V\n- B\n\n<script>alert(1)</script>');
  assert.equal(blocks[0].type, 'heading');
  assert.equal(blocks[1].type, 'list'); assert.equal(blocks[1].items.length, 2);
  assert.equal(blocks[2].type, 'paragraph');
  assert.match(JSON.stringify(blocks[2]), /<script>/);   // fica como texto
});

test('only http links survive', () => {
  const [p] = parse('[ok](https://exemplo.com) e [ruim](javascript:alert(1))');
  const links = p.spans.filter(s => s.href);
  assert.deepEqual(links.map(l => l.href), ['https://exemplo.com']);
  assert.equal(text(p.spans), 'ok e ruim');
});

test('headings keep their level and inline marks', () => {
  const blocks = parse('## Título *leve*\n### Outro');
  assert.deepEqual(blocks.map((b) => [b.type, b.level]), [['heading', 2], ['heading', 3]]);
  assert.equal(text(blocks[0].spans), 'Título leve');
  assert.equal(blocks[0].spans.find((s) => s.text === 'leve').italic, true);
});

test('bold, italic and inline code become flagged spans', () => {
  const spans = parseInline('um **forte** e *leve* e `cod <b>` e __outro__ e _mais_');
  assert.equal(spans.find((s) => s.text === 'forte').bold, true);
  assert.equal(spans.find((s) => s.text === 'leve').italic, true);
  assert.equal(spans.find((s) => s.text === 'cod <b>').code, true);
  assert.equal(spans.find((s) => s.text === 'outro').bold, true);
  assert.equal(spans.find((s) => s.text === 'mais').italic, true);
});

test('bold inside a link label and italic inside bold', () => {
  const spans = parseInline('**muito *forte***');
  const inner = spans.find((s) => s.text === 'forte');
  assert.equal(inner.bold, true); assert.equal(inner.italic, true);
});

test('ordered lists, nested continuation and paragraphs', () => {
  const blocks = parse('1. um\n2. dois\n   continua\n\nTexto\nna mesma linha');
  assert.equal(blocks[0].type, 'list');
  assert.equal(blocks[0].ordered, true);
  assert.equal(text(blocks[0].items[1]), 'dois continua');
  assert.equal(blocks[1].type, 'paragraph');
  assert.equal(text(blocks[1].spans), 'Texto na mesma linha');
});

test('fenced code keeps text exactly', () => {
  const blocks = parse('```python\nprint("<oi>")\n  x = 1\n```\ndepois');
  assert.equal(blocks[0].type, 'code');
  assert.equal(blocks[0].lang, 'python');
  assert.equal(blocks[0].text, 'print("<oi>")\n  x = 1');
  assert.equal(blocks[1].type, 'paragraph');
});

test('an unclosed fence runs to the end', () => {
  const [b] = parse('```\nsem fim');
  assert.equal(b.type, 'code'); assert.equal(b.text, 'sem fim');
});

test('simple tables', () => {
  const [t] = parse('| Fonte | Corrente |\n| --- | :---: |\n| A | **2 A** |\n| B | 3 A |');
  assert.equal(t.type, 'table');
  assert.deepEqual(t.header.map(text), ['Fonte', 'Corrente']);
  assert.equal(t.rows.length, 2);
  assert.deepEqual(t.rows[0].map(text), ['A', '2 A']);
  assert.equal(t.rows[0][1][0].bold, true);
});

test('quotes and rules, windows line endings', () => {
  const blocks = parse('> citado\r\n\r\n---\r\nfim');
  assert.deepEqual(blocks.map((b) => b.type), ['paragraph', 'rule', 'paragraph']);
  assert.equal(text(blocks[0].spans), 'citado');
});

test('garbage input is safe', () => {
  assert.deepEqual(parse(''), []);
  assert.deepEqual(parse(null), []);
  const blocks = parse('**sem fim e [link sem url] e `crase');
  assert.equal(text(blocks[0].spans), '**sem fim e [link sem url] e `crase');
  const huge = parse('a'.repeat(50000));
  assert.ok(text(huge[0].spans).length <= 20000);
});
