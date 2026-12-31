// Run by tests/test_page_scripts.py: something deleted from its toast's Undo
// (BiomanagerShell.removeLater, app/static/shell.js) leaves the page at once
// and the lab only once the toast goes, or the page does; Undo puts it back
// and nothing is sent; a deletion the server refuses comes back.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { JSDOM } = require('jsdom');
const SOURCE = readFileSync(new URL('../../app/static/shell.js', import.meta.url), 'utf8');

const dom = new JSDOM('<!doctype html><body></body>', { runScripts: 'outside-only', pretendToBeVisual: true });
const w = dom.window;
w.t = (text) => text;
w.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} });
w.eval(SOURCE);
const S = w.BiomanagerShell;
const tick = () => new Promise((resolve) => setTimeout(resolve, 0));

function deletion(fails) {
  const said = { hidden: 0, shown: 0, sent: [] };
  S.removeLater('Deleted it.', {
    hide: () => { said.hidden += 1; },
    show: () => { said.shown += 1; },
    send: (leaving) => { said.sent.push(leaving); return fails ? Promise.reject(new Error('Not yours.')) : Promise.resolve(); },
  });
  return said;
}
const lastToast = () => [...w.document.querySelectorAll('.toast')].pop();

// Undo: back on the page, and the server never hears of it.
let d = deletion();
assert.equal(d.hidden, 1);
assert.deepEqual(d.sent, []);
lastToast().querySelector('.toast-action').click();
await tick();
assert.equal(d.shown, 1);
w.dispatchEvent(new w.Event('pagehide'));
await tick();
assert.deepEqual(d.sent, [], 'undone, it is never sent, even as the page goes');

// The page left while the toast is up: sent, as a request that outlives it.
d = deletion();
w.dispatchEvent(new w.Event('pagehide'));
await tick();
assert.deepEqual(d.sent, [true]);
w.dispatchEvent(new w.Event('pagehide'));
await tick();
assert.deepEqual(d.sent, [true], 'once only');

// Refused by the server: it comes back, with the reason.
d = deletion(true);
w.dispatchEvent(new w.Event('pagehide'));
await tick(); await tick();
assert.equal(d.shown, 1);
assert.ok(lastToast().textContent.includes('Not yours.'));

console.log('remove later: ok');
