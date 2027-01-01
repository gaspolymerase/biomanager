// Run by tests/test_page_scripts.py: the AI panel's parts shared with BioAnalyst
// (packages/biofamily-ai ui/): a proposal's card (ai-proposal.js) and the files
// waiting in the composer (ai-attach.js), drawn in a DOM and used.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { JSDOM } from 'jsdom';

const UI = '../../packages/biofamily-ai/biofamily_ai/ui/';
const dom = new JSDOM('<!doctype html><body></body>', { runScripts: 'outside-only' });
const { window } = dom;
for (const name of ['ai-proposal.js', 'ai-attach.js']) {
  window.eval(readFileSync(new URL(UI + name, import.meta.url), 'utf8'));
}
const doc = window.document;
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const t = (s, v) => (v ? s.replace(/%\((\w+)\)s/g, (m, k) => (k in v ? v[k] : m)) : s);

// ---- a proposal: its changes, what can't be applied, and the person's buttons
const P = window.BioAiProposal;
const acted = [], chipped = [];
const ctx = { t, esc, cannot: "It can't be applied as it is.", review: 'Open it',
              chips: (holder, refs) => { chipped.push(refs); holder.appendChild(doc.createElement('button')); },
              act: (card, ev, what) => acted.push([ev.id, what]) };
const card = P.render(doc.createElement('div'), {
  id: 7, status: 'pending', summary: 'Wean <b>3</b> pups',
  changes: [{ summary: 'Wean #15', ok: true, warnings: ['late'] }, { summary: 'Move #16', ok: true }],
  will_change: [{ kind: 'mouse', id: 15 }], review_url: '/review/7' }, ctx);
assert.equal(card.dataset.status, 'pending');
assert.match(card.querySelector('h3').textContent, /Proposal #7/);
assert.equal(card.querySelector('p').innerHTML, 'Wean &lt;b&gt;3&lt;/b&gt; pups', 'the summary is escaped');
assert.equal(card.querySelectorAll('.ai-changes li').length, 2);
assert.match(card.querySelector('.ai-changes li').textContent, /⚠Wean #15late/);
assert.deepEqual(chipped, [[{ kind: 'mouse', id: 15 }]], 'what it will change is chipped');
assert.equal(card.querySelector('.ai-review').getAttribute('href'), '/review/7');
card.querySelector('[data-do="approve"]').click();
card.querySelector('[data-do="discard"]').click();
assert.deepEqual(acted, [[7, 'approve'], [7, 'discard']]);
// One that can't be applied has no Approve, and says so.
const bad = P.render(doc.createElement('div'), { id: 8, status: 'invalid', summary: 'x', errors: ['no'],
  changes: [{ summary: 'Move #99', ok: false, errors: [{ message: 'No such mouse' }] }] }, ctx);
assert.equal(bad.querySelector('[data-do="approve"]'), null);
assert.match(bad.textContent, /It can't be applied as it is\./);
assert.match(bad.querySelector('.ai-err').textContent, /No such mouse/);
// Decided: no buttons but Reload; replaced: it says so and offers nothing.
const done = P.render(doc.createElement('div'), { id: 9, status: 'approved', summary: 'x' }, ctx);
assert.match(done.querySelector('h3').textContent, /Approved/);
assert.deepEqual([...done.querySelectorAll('[data-do]')].map((b) => b.dataset.do), ['reload']);
P.supersede(card, t);
assert.equal(card.dataset.status, 'superseded');
assert.equal(card.querySelector('.ai-card-actions'), null);
assert.match(card.querySelector('h3').textContent, /Replaced by a newer one/);
// An app can name its own step.
assert.match(P.render(doc.createElement('div'), { id: 3, status: 'pending', summary: '' },
  Object.assign({}, ctx, { title: (ev) => 'Review step ' + ev.id })).querySelector('h3').textContent, /^Review step 3/);
// An app can leave a button out and name another: a step review has no Discard.
const step = P.render(doc.createElement('div'), { id: 4, status: 'pending', summary: '' },
  Object.assign({}, ctx, { can: (what) => what !== 'discard', reviseLabel: 'Open the gate review' }));
assert.equal(step.querySelector('[data-do="discard"]'), null);
assert.equal(step.querySelector('[data-do="revise"]').textContent, 'Open the gate review');
assert.equal(P.render(doc.createElement('div'), { id: 5, status: 'pending', summary: '' },
  Object.assign({}, ctx, { can: (what) => what === 'revise' })).querySelectorAll('[data-do]').length, 1);

// ---- files in the composer: each drawn, removed, taken with the message, put back
const A = window.BioAiAttach;
assert.equal(A.sizeText(2048), '2 KB');
assert.equal(A.sizeText(3 * 1048576), '3.0 MB');
assert.ok(A.isPhoto({ type: '', name: 'IMG_1.HEIC' }));
const box = doc.createElement('div');
doc.body.appendChild(box);
const errors = [];
const names = (list) => Array.from(list, (f) => f.name);
const tray = A.tray({ box, t, esc, max: 2, fileMax: 10, error: (e) => errors.push(e) });
const file = (name, size) => ({ name, size, type: 'text/csv' });
tray.add([file('a.csv', 4), file('b.csv', 20), file('c.csv', 1)]);
assert.deepEqual(errors, ['Attach at most 2 files to one message.']);
assert.ok(tray.busy(), 'a file is made ready before it can go');
await new Promise((r) => setTimeout(r, 0));
assert.match(errors[1], /^b\.csv is over .* MB\.$/);
assert.deepEqual(names(tray.list()), ['a.csv']);
assert.equal(box.hidden, false);
assert.match(box.textContent, /a\.csv/);
box.querySelector('[data-remove]').click();
assert.equal(tray.list().length, 0);
assert.equal(box.hidden, true);
tray.add([file('d.csv', 5)]);
await new Promise((r) => setTimeout(r, 0));
const taken = tray.take();
assert.deepEqual(names(taken), ['d.csv']);
assert.equal(tray.list().length, 0);
tray.put(taken);
assert.deepEqual(names(tray.list()), ['d.csv'], 'not sent: back in the composer');

console.log('ai-shared: ok');
