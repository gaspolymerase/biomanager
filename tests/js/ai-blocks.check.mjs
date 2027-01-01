// Run by tests/test_ai_blocks.py: the AI panel's blocks (packages/biofamily-ai, ui/ai-blocks.js)
// drawn in a DOM and used: a table sorts, filters and shows all; a job ticked
// off goes to the box; bars and a plate say their values.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { JSDOM } from 'jsdom';

const dom = new JSDOM('<!doctype html><body></body>', { runScripts: 'outside-only' });
const { window } = dom;
window.eval(readFileSync(new URL('../../packages/biofamily-ai/biofamily_ai/ui/ai-blocks.js', import.meta.url), 'utf8'));
const B = window.BioAiBlocks;
const doc = window.document;

const said = [], copied = [], chips = [];
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const ctx = {
  t: (s, v) => (v ? s.replace(/%\((\w+)\)s/g, (m, k) => (k in v ? v[k] : m)) : s),
  esc,
  chip: (ref, label, href) => {
    const c = doc.createElement('button');
    c.className = 'ai-chip';
    c.textContent = label || (ref && ref.label) || 'Open';
    c.dataset.here = '';
    chips.push({ ref, label, href });
    return c;
  },
  say: (s) => said.push(s),
  copy: (s) => copied.push(s),
};
const draw = (b) => { const n = B.render(b, ctx); doc.body.appendChild(n); return n; };
const cellsOf = (n, col) => [...n.querySelectorAll('tbody tr')].map((tr) => tr.children[col].textContent);

// A table: numbers right, statuses as labels, records as chips; sorts by a column.
const rows = Array.from({ length: 14 }, (_, i) => ({
  mouse: { label: `#${i + 1}`, ref: { kind: 'mouse', id: i + 1 }, href: `/colony?q=${i + 1}` },
  age: 20 - i, status: i === 3 ? 'sick' : 'stock', sex: i % 2 ? 'M' : 'F',
}));
const t = draw({ type: 'table', title: 'Mice', count: 14, href: '/colony?view=mice', more: 0, columns: [
  { key: 'mouse', label: 'Mouse', kind: 'record' }, { key: 'sex', label: 'Sex', kind: 'sex' },
  { key: 'age', label: 'Age (weeks)', kind: 'number' }, { key: 'status', label: 'Status', kind: 'status' }], rows });
assert.equal(t.dataset.type, 'table');
assert.equal(t.querySelectorAll('tbody tr').length, 10, 'ten rows, then Show all');
assert.ok(t.querySelector('td.ai-num'), 'a number column is set right');
assert.equal(t.querySelector('tbody tr:nth-child(4) .ai-pill').dataset.tone, 'bad', 'sick is said in red');
assert.equal(t.querySelector('tbody tr:nth-child(1) .ai-pill').dataset.tone, 'ok');
assert.equal(t.querySelector('tbody tr:nth-child(1) td:nth-child(2)').textContent, '♀');
assert.equal(chips[0].href, '/colony?q=1', 'a record cell is the panel\'s chip, with where it opens');
t.querySelector('.ai-block-more').click();
assert.equal(t.querySelectorAll('tbody tr').length, 14, 'Show all shows all');
// Sorting by age: a number column sorts high to low first, then low to high.
const ageHead = t.querySelectorAll('th button')[2];
ageHead.click();
assert.deepEqual(cellsOf(t, 2).slice(0, 3), ['20', '19', '18']);
assert.equal(t.querySelectorAll('th')[2].getAttribute('aria-sort'), 'descending');
ageHead.click();
assert.deepEqual(cellsOf(t, 2).slice(0, 3), ['7', '8', '9']);
// Records sort by their number, not as words (#2 before #10).
t.querySelectorAll('th button')[0].click();
assert.deepEqual(cellsOf(t, 0).slice(0, 3), ['#1', '#2', '#3']);
// The filter keeps the rows that say it.
const filter = t.querySelector('.ai-block-filter');
filter.value = 'sick';
filter.dispatchEvent(new window.Event('input'));
assert.equal(t.querySelectorAll('tbody tr').length, 1);
filter.value = 'nothing like it';
filter.dispatchEvent(new window.Event('input'));
assert.match(t.querySelector('.ai-block-foot').textContent, /Nothing matches/);
filter.value = '';
filter.dispatchEvent(new window.Event('input'));
// Copy: the rows as CSV, in their order on screen.
t.querySelector('.ai-block-tools .ai-block-btn').click();
assert.equal(copied[0].split('\n')[0], 'Mouse,Sex,Age (weeks),Status');
assert.equal(copied[0].split('\n')[1], '#1,F,20,stock');
assert.equal(t.querySelectorAll('.ai-block-tools .ai-block-btn')[1].dataset.href, '/colony?view=mice');
// The title folds it.
t.querySelector('.ai-block-title').click();
assert.ok(t.classList.contains('ai-block-shut'));
assert.equal(t.querySelector('.ai-block-title').getAttribute('aria-expanded'), 'false');

// A small table: no filter, no Show all.
const small = draw({ type: 'table', title: 'Groups', columns: [{ key: 'g', label: 'Group', kind: 'text' }], rows: [{ g: 'A' }] });
assert.equal(small.querySelector('.ai-block-filter'), null);
assert.equal(small.querySelector('.ai-block-more'), null);

// Everything is escaped.
const evil = draw({ type: 'table', title: '<b>x</b>', columns: [{ key: 'a', label: '<i>', kind: 'text' }], rows: [{ a: '<img src=x>' }] });
assert.equal(evil.querySelector('img'), null);
assert.equal(evil.querySelector('td').textContent, '<img src=x>');
assert.match(evil.querySelector('.ai-block-title').innerHTML, /&lt;b&gt;x&lt;\/b&gt;/);

// A checklist: ticking a job puts what was done in the box for the AI.
const c = draw({ type: 'checklist', title: "What's due", count: 2, groups: [
  { label: 'Overdue', tone: 'bad', items: [{ text: 'Wean cage 108', note: 'sam', say: 'Done: Wean cage 108', ref: { kind: 'cage', id: 8 } }] },
  { label: 'Today', tone: 'warn', items: [{ text: 'Weigh #15', say: 'Done: Weigh #15' }] }] });
assert.equal(c.querySelector('.ai-check-group').dataset.tone, 'bad');
const box = c.querySelector('input[type=checkbox]');
box.checked = true;
box.dispatchEvent(new window.Event('change'));
assert.deepEqual(said, ['Done: Wean cage 108']);
assert.ok(c.querySelector('.ai-check').classList.contains('ai-check-done'));

// Numbers, a record's card, bars, a plate, a family, a timeline.
const s = draw({ type: 'stats', items: [{ label: 'Per group', value: 12, tone: 'ok' }, { label: 'Power', value: '83%' }] });
assert.deepEqual([...s.querySelectorAll('.ai-stat b')].map((b) => b.textContent), ['12', '83%']);
assert.equal(s.querySelector('.ai-block-head'), null, 'no title, no head');
const r = draw({ type: 'record', title: 'Mouse #15', ref: { kind: 'mouse', id: 15 }, href: '/colony?q=15',
  fields: [{ label: 'Status', value: 'stock', kind: 'status' }, { label: 'Cage', value: '106', kind: 'text' }],
  chips: [{ label: '#16', ref: { kind: 'mouse', id: 16 } }], chips_label: 'Mice' });
assert.equal(r.querySelectorAll('dt').length, 2);
assert.equal(r.querySelector('dd .ai-pill').textContent, 'stock');
assert.equal(r.querySelector('.ai-block-chips .ai-chip').textContent, '#16');
const bars = draw({ type: 'bars', title: 'Spent', unit: '$', prefix: true, items: [{ label: 'Jan', value: 400 }, { label: 'Feb', value: 1600 }] });
assert.equal(bars.querySelectorAll('.ai-bar-track i')[1].style.width, '100%');
assert.equal(bars.querySelectorAll('.ai-bar-track i')[0].style.width, '25%');
assert.equal(bars.querySelectorAll('.ai-bar-value')[1].textContent, '$1,600');
assert.equal(bars.querySelector('.ai-bar').title, 'Jan: $400');
const odds = draw({ type: 'bars', unit: '%', items: [{ label: 'wt × hom', value: 50 }] });
assert.equal(odds.querySelector('.ai-bar-value').textContent, '50%');
const p = draw({ type: 'plate', title: 'OD450', rows: 8, cols: 12, unit: 'OD', wells: { A1: 0.1, H12: 1.1 } });
assert.equal(p.querySelectorAll('.ai-well').length, 96);
const a1 = p.querySelector('[data-name="A1"]'), h12 = p.querySelector('[data-name="H12"]');
assert.equal(a1.style.getPropertyValue('--fill'), '0.12');
assert.equal(h12.style.getPropertyValue('--fill'), '1.00');
h12.dispatchEvent(new window.Event('mouseenter'));
assert.equal(p.querySelector('.ai-plate-tip').textContent, 'H12: 1.1 OD');
p.querySelector('[data-name="B2"]').dispatchEvent(new window.Event('mouseenter'));
assert.equal(p.querySelector('.ai-plate-tip').textContent, 'B2: empty');
const fam = draw({ type: 'family', title: "#15's family", groups: [{ label: 'Parents', items: [{ label: '#4', ref: { kind: 'mouse', id: 4 }, note: 'mother' }] }] });
assert.equal(fam.querySelector('.ai-family-item small').textContent, 'mother');
const tl = draw({ type: 'timeline', title: 'History', items: [{ when: '2026-12-14 10:00', who: 'jordan', text: 'create' }] });
assert.match(tl.querySelector('li').textContent, /jordan/);

// Unknown blocks draw nothing; tones from the lab's words.
assert.equal(B.render({ type: 'video' }, ctx), null);
assert.equal(B.tone('Overdue'), 'bad');
assert.equal(B.tone('low'), 'warn');
assert.equal(B.tone('Breeder'), 'info');
assert.equal(B.tone('PV-Cre/+'), '');
console.log('ai-blocks: ok');
