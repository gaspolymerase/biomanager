// Run by tests/test_page_scripts.py: the offline screens (app/static/offline/) in a phone
// app offer Change server, so a phone that keeps the facility can follow a lab whose server
// moved to a new address: on the Sent tab, with the address its changes go to, and when
// Try again still can't reach the lab. The desktop's relay (no phone bridge) joins its lab
// elsewhere and shows neither. In a DOM (jsdom, tests/js/package.json), with a stand-in for
// the phone's bridge (window.BMNative, answered through window.BMStoreReply).
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { JSDOM } = require('jsdom');
const read = (name) => readFileSync(new URL(`../../app/${name}`, import.meta.url), 'utf8');
const HTML = read('static/offline/index.html').replace('<script src="offline.js"></script>', '');
const SCRIPT = read('static/offline/offline.js');
const ZH = JSON.parse(read('translations/zh/js-offline.json'));
const SERVER = 'https://biomanager.example.edu';

const settle = () => new Promise((resolve) => setTimeout(resolve, 30));

function copy() {
  return { cursor: 41, taken: new Date().toISOString(), cages: [], mice: [], tasks: [], racks: [] };
}

// The screens as a phone app opens them: every call the page makes, and the app's answers.
async function phone(words = { lang: 'en', words: {} }, snapshot = copy()) {
  const dom = new JSDOM(HTML, { runScripts: 'outside-only', url: 'file:///app/offline/index.html' });
  const w = dom.window;
  const calls = [];
  const answers = {
    strings: words,
    load: { snapshot, queue: [{ op: 'a1', made_at: '2026-12-03T09:14:05Z', action: 'mouse_weight' }],
            status: { waiting: 1, server: SERVER } },
    status: { online: false, store: {} },
    change_server: {},
  };
  w.BMNative = {
    post(message) {
      const call = JSON.parse(message);
      calls.push(call.name);
      setTimeout(() => w.BMStoreReply(call.id, call.name in answers, answers[call.name] || { error: 'unknown call' }));
    },
  };
  w.eval(SCRIPT);
  await settle();
  return { w, doc: w.document, calls, close: () => w.close() };
}

// On the Sent tab: the address what waits goes to, and Change server, which asks the app.
{
  const p = await phone();
  p.doc.querySelector('[data-tab="sent"]').click();
  await settle();
  const main = p.doc.getElementById('main');
  assert.ok(main.textContent.includes(SERVER), main.innerHTML);
  const button = main.querySelector('button[data-change-server]');
  assert.ok(button, 'Change server on the Sent tab');
  assert.equal(button.textContent, 'Change server');
  assert.ok(!p.calls.includes('change_server'));
  button.click();
  await settle();
  assert.equal(p.calls.filter((c) => c === 'change_server').length, 1);
  p.close();
}

// Try again while the old address still doesn't answer: the note says so and offers
// Change server, since a lab that moved never answers there again.
{
  const p = await phone();
  p.doc.getElementById('retry').click();
  await settle();
  const note = p.doc.getElementById('online-note');
  assert.equal(note.hidden, false);
  assert.ok(note.textContent.includes("The lab's server still can't be reached."), note.textContent);
  const link = note.querySelector('a[data-change-server]');
  assert.ok(link, 'Change server in the note');
  link.click();
  await settle();
  assert.ok(p.calls.includes('change_server'));
  assert.ok(!p.calls.includes('sync'), 'nothing was sent to the old address');
  p.close();
}

// In Chinese, as the phone's language says.
{
  const p = await phone({ lang: 'zh', words: ZH });
  p.doc.querySelector('[data-tab="sent"]').click();
  await settle();
  assert.equal(p.doc.querySelector('#main button[data-change-server]').textContent, ZH['Change server']);
  p.close();
}

// A mouse's status is one of the colony's words (models.MOUSE_STATUS_OPTIONS), shown in the
// phone's language on its cage's page and in Find, as the rest of the app shows it; a status
// of the lab's own stays as it was written.
{
  const snap = copy();
  snap.cages = [{ id: 7, cage_id: '201', purpose: 'Breeding', owner: 'sam', rack: null }];
  snap.mice = [{ id: 1, number: 1, sex: 'M', status: 'breeder', cage: 7 },
               { id: 2, number: 2, sex: 'F', status: 'on loan', cage: 7 }];
  const p = await phone({ lang: 'zh', words: ZH }, snap);
  p.w.location.hash = 'cage/7';
  await settle();
  const page = p.doc.getElementById('main').textContent;
  assert.ok(page.includes(ZH.breeder), page);
  assert.ok(!/\bbreeder\b/.test(page), page);
  assert.ok(page.includes('on loan'), page);
  p.w.location.hash = '';
  const find = p.doc.getElementById('find');
  find.value = '1';
  find.dispatchEvent(new p.w.Event('input'));
  await settle();
  const found = p.doc.getElementById('main').textContent;
  assert.ok(found.includes(ZH.breeder) && !/\bbreeder\b/.test(found), found);
  p.close();
}

// The desktop's relay serves the same screens with no phone bridge: no Change server there.
{
  const dom = new JSDOM(HTML, { runScripts: 'outside-only', url: 'http://127.0.0.1:5005/_offline/' });
  const w = dom.window;
  const replies = {
    '/_offline/strings.json': { lang: 'en', words: {} },
    '/_relay/store': { snapshot: copy(), queue: [], status: {} },
    '/_relay/status': { online: false, store: {} },
  };
  w.fetch = async (url) => ({ ok: true, json: async () => replies[url] });
  w.eval(SCRIPT);
  await settle();
  w.document.querySelector('[data-tab="sent"]').click();
  w.document.getElementById('retry').click();
  await settle();
  assert.ok(w.document.getElementById('online-note').textContent.includes("still can't be reached"));
  assert.equal(w.document.querySelector('[data-change-server]'), null);
  w.close();
}

console.log('offline screens: ok');
