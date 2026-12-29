// Run by tests/test_page_scripts.py: a dialog leaves the way it came (app/static/dialogs.js).
// jsdom has no showModal and no animations, so both are stood in for: showModal marks the
// dialog open, close() shuts it and sends "close", and animate() hands back an animation
// the check finishes when it chooses. What is checked is the order of things: every way a
// dialog closes waits for its leaving, its "close" comes after it, and opening it again on
// the way out turns the leaving round instead.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { JSDOM } = require('jsdom');
const SOURCE = readFileSync(new URL('../../app/static/dialogs.js', import.meta.url), 'utf8');

const dom = new JSDOM('<!doctype html><body></body>', { runScripts: 'outside-only', pretendToBeVisual: true });
const w = dom.window;
const P = w.HTMLDialogElement.prototype;
P.showModal = function () { this.setAttribute('open', ''); this.modal = true; };
P.show = function () { this.setAttribute('open', ''); this.modal = false; };
P.close = function () {
  if (!this.hasAttribute('open')) return;
  this.removeAttribute('open');
  this.modal = false;
  this.dispatchEvent(new w.Event('close'));
};
// jsdom knows :modal but never matches it.
const matches = w.Element.prototype.matches;
w.Element.prototype.matches = function (selector) {
  return selector === ':modal' ? Boolean(this.modal) : matches.call(this, selector);
};
if (!('returnValue' in P)) Object.defineProperty(P, 'returnValue', { value: '', writable: true });
const played = [];
w.Element.prototype.animate = function (frames, timing) {
  let finish;
  const anim = {
    frames, timing, reversed: false, cancelled: false,
    finished: new Promise((resolve) => { finish = resolve; }),
    reverse() { this.reversed = true; },
    cancel() { this.cancelled = true; },
    end() { finish(this); },
  };
  played.push(anim);
  return anim;
};
w.t = (text) => text;
w.eval(SOURCE);

const doc = w.document;
const tick = () => new Promise((resolve) => setTimeout(resolve, 0));
function dialog(html = '') {
  const d = doc.createElement('dialog');
  d.innerHTML = html;
  doc.body.appendChild(d);
  d.closes = 0;
  d.addEventListener('close', () => { d.closes += 1; });
  d.showModal();
  played.length = 0;
  return d;
}
const leaving = () => played.find((a) => !a.timing.pseudoElement);

// close(): it stays open while it leaves, its returnValue already set; "close" once it has gone.
let d = dialog();
d.close('done');
assert.equal(d.open, true, 'still on screen while it leaves');
assert.equal(d.returnValue, 'done', 'the returnValue is set at once');
assert.ok(d.hasAttribute('data-leaving'));
assert.equal(d.closes, 0, 'no "close" before it has gone');
d.close();
assert.equal(played.filter((a) => !a.timing.pseudoElement).length, 1, 'a second close() while leaving plays nothing more');
leaving().end();
await tick();
assert.equal(d.open, false);
assert.equal(d.closes, 1);
assert.ok(!d.hasAttribute('data-leaving'));
assert.ok(played.every((a) => a.cancelled), 'its animations are let go once it has closed');

// Opened again on the way out: the leaving plays backwards, and it never closes.
d = dialog();
d.close();
const first = leaving();
d.showModal();
assert.ok(first.reversed, 'it turns round from where it is');
assert.ok(!d.hasAttribute('data-leaving'));
first.end();
await tick();
assert.equal(d.open, true, 'still open: it was opened again');
assert.equal(d.closes, 0);

// <form method="dialog">: the button's value is the returnValue, after the leaving.
d = dialog('<form method="dialog"><button value="yes">OK</button></form>');
d.querySelector('button').click();
assert.equal(d.open, true);
assert.equal(d.returnValue, 'yes');
leaving().end();
await tick();
assert.equal(d.open, false);
assert.equal(d.closes, 1);

// A page that sends the form itself keeps it: nothing leaves.
d = dialog('<form method="dialog"><button>OK</button></form>');
d.querySelector('form').addEventListener('submit', (e) => e.preventDefault());
d.querySelector('button').click();
assert.equal(played.length, 0, 'a submit the page took over is left to the page');
assert.equal(d.open, true);

// Esc ("cancel"): leaves, unless a page script keeps the dialog open.
d = dialog();
const esc = new w.Event('cancel', { cancelable: true });
d.dispatchEvent(esc);
assert.ok(esc.defaultPrevented, 'the browser is kept from shutting it at once');
assert.ok(d.hasAttribute('data-leaving'));
leaving().end();
await tick();
assert.equal(d.closes, 1);
d = dialog();
d.addEventListener('cancel', (e) => e.preventDefault());
d.dispatchEvent(new w.Event('cancel', { cancelable: true }));
assert.equal(played.length, 0, 'kept open by the page: it stays');

// BioDialog: answered once the dialog has gone, and only then taken out of the page.
const answer = w.BioDialog.confirm('Delete reagent #7?', { danger: true });
await tick();   // questions wait their turn in a queue
const asked = doc.querySelector('dialog.bio-dialog');
played.length = 0;
assert.ok(asked);
asked.querySelector('button[type="submit"]').click();
assert.ok(asked.isConnected, 'still in the page while it leaves');
leaving().end();
assert.equal(await answer, true);
await tick();
assert.ok(!asked.isConnected, 'taken out once it has gone');

// A sheet let go mid-drag (the gesture itself needs a touch screen; its numbers don't).
const M = w.BioMotion;
// Apple's projection: a flick of 1000 px/s comes to rest about 499 px on.
assert.ok(Math.abs(M.projected(1000) - 499) < 0.01);
assert.equal(M.projected(0), 0);
// Pulled past its place, it gives less and less, and never as much as the pull.
assert.ok(M.rubberband(100, 500) < 100);
assert.ok(M.rubberband(400, 500) - M.rubberband(300, 500) < M.rubberband(100, 500));
// A spring with damping 1 gets there without passing it, ending exactly there...
const settle = M.spring(120, 0, 0, 0.3, 1);
assert.equal(settle[settle.length - 1], 0);
assert.ok(settle.every((y) => y >= -0.5), 'no overshoot at damping 1');
assert.ok(settle.length < 60, 'settled within a second');
// ...and set going at the finger's speed it carries on that way first.
const thrown = M.spring(100, 500, 3000, 0.3, 1);
assert.ok(thrown[1] - thrown[0] > 3000 / 60 * 0.8, 'the first frame moves at about the release speed');
// With less damping, a spring passes its target and comes back.
assert.ok(M.spring(100, 0, 0, 0.3, 0.5).some((y) => y < -1));

// Slow motion (/design): every scripted duration five times as long, in
// this tab, until it is turned off.
assert.equal(M.ms(100), 100);
assert.equal(M.lasts([0, 1, 2, 3, 4, 5, 6]), 100);
assert.equal(M.slow(true), true);
assert.equal(w.document.documentElement.style.getPropertyValue('--motion-scale'), '5');
assert.equal(M.ms(100), 500);
assert.equal(M.slow(false), false);
assert.equal(M.ms(100), 100);

console.log('dialog leaving: ok');
