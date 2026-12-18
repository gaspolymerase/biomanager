import { fileIo as fs, picker } from '@kit.CoreFileKit';
import { http } from '@kit.NetworkKit';
import { preferences } from '@kit.ArkData';
import { util } from '@kit.ArkTS';
import { i18n } from '@kit.LocalizationKit';
import { deviceInfo } from '@kit.BasicServicesKit';
import * as Server from './Server';

/**
 * This phone's copy of the facility, for working where there is no signal
 * (the server's side is app/sync.py). The same store as the Android app's
 * OfflineStore.java and the iPhone's OfflineStore.swift.
 *
 * While the lab's server answers, the app keeps what its person needs (the
 * server's snapshot) and catches up from the change feed: when the app comes
 * forward, when the network comes back and every 15 minutes while it is open.
 * When the server can't be reached, the web view shows the offline screens the
 * app carries (app/static/offline/, copied into rawfile at each build), which
 * read this copy and add what is done to a queue; the queue goes to the lab,
 * in order, as soon as it answers again.
 *
 * The phone signs in to sync as one of its person's devices: once they are
 * signed in through the app's page, it asks the server for a device token of
 * its own (POST /api/devices/this-app). Everything is in the app's own files,
 * which HarmonyOS encrypts (el2: readable once the phone is unlocked).
 *
 * A lab on this phone (Server.isLocal(): no server at all) is kept here too:
 * the offline screens are its screens (app/static/offline/lab.js), and hand
 * the whole lab back to keep after each change ("save", files/lab/lab.json).
 * Its Export sheets and Back up go where its person saves them (the system's
 * save dialog), and Restore reads a backup they pick. Nothing is sent anywhere.
 *
 * Plain TypeScript, not ArkTS: it is JSON all the way through.
 */
const PREFS = 'biomanager-offline';
const FINISHED = new Set(['applied', 'merged', 'held', 'refused']);
const TABLES: Record<string, string> = {
  mice: 'mice', mouse_cages: 'cages', litters: 'litters', mouse_weights: 'weights',
  tasks: 'tasks', mouse_racks: 'racks', stock_units: 'stock_units', tanks: 'tanks',
};

type Json = any;

/** What the page is to be told (window.BMStoreReply), and whether to go back to the lab. */
export class StoreReply {
  script: string = '';
  goOnline: boolean = false;
  /** The offline screens' Change server: the app's setup screen. */
  changeServer: boolean = false;
}

let syncing = false;
let nextRegistration = 0;

// ------------------------------------------------------------ where it lives
/** Each server's copy is kept apart, by its address. */
function keyOf(server: string | null): string {
  if (!server) return 'lab';
  let h = 0;
  for (let i = 0; i < server.length; i++) h = (Math.imul(31, h) + server.charCodeAt(i)) | 0;
  return (h >>> 0).toString(16);
}

function key(): string {
  return keyOf(Server.saved());
}

function folderOf(k: string): string {
  return Server.appContext().filesDir + '/offline/' + k;
}

function folder(): string {
  return folderOf(key());
}

function prefs(): preferences.Preferences {
  return preferences.getPreferencesSync(Server.appContext(), { name: PREFS });
}

export function token(): string | null {
  const value = prefs().getSync('token-' + key(), '') as string;
  return value ? value : null;
}

function setToken(value: string | null, device: string | null): void {
  const p = prefs();
  if (value === null) p.deleteSync('token-' + key()); else p.putSync('token-' + key(), value);
  if (device) p.putSync('device-' + key(), device);
  p.flush();
}

function read(name: string, dir: string = folder()): Json {
  const file = dir + '/' + name + '.json';
  try {
    if (!fs.accessSync(file)) return null;
    return JSON.parse(fs.readTextSync(file));
  } catch (e) {
    return null;
  }
}

/** Written whole or not at all: to a part file, synced, then renamed over the old. Throws when it can't. */
function keep(name: string, value: Json, dir: string): void {
  try {
    fs.mkdirSync(dir, true);
  } catch (e) {
    // already there
  }
  const part = dir + '/' + name + '.part';
  const file = fs.openSync(part, fs.OpenMode.CREATE | fs.OpenMode.TRUNC | fs.OpenMode.WRITE_ONLY);
  try {
    fs.writeSync(file.fd, JSON.stringify(value));
    fs.fsyncSync(file.fd);
  } finally {
    fs.closeSync(file);
  }
  fs.renameSync(part, dir + '/' + name + '.json');
}

function write(name: string, value: Json, dir: string = folder()): void {
  try {
    keep(name, value, dir);
  } catch (e) {
    // A full disk: the copy stays as it was.
  }
}

// ------------------------------------------------------------ a lab on this phone
function labFolder(): string {
  return Server.appContext().filesDir + '/lab';
}

/** The phone's own lab, or null before it is made (the screens make it). */
function localLab(): Json {
  const value = read('lab', labFolder());
  return value && typeof value === 'object' && !Array.isArray(value) ? value : null;
}

export function hasLocalLab(): boolean {
  return localLab() !== null;
}

function saveLab(lab: Json): void {
  if (!lab || typeof lab !== 'object' || lab.kind !== 'biomanager-phone-lab') throw new Error('not a phone lab');
  keep('lab', lab, labFolder());
}

/** Export sheets and Back up: the files, where its person saves them. How many were saved. */
async function saveFiles(files: Json): Promise<number> {
  const list: Json[] = Array.isArray(files) ? files.filter((f: Json) => f && typeof f.name === 'string') : [];
  if (list.length === 0) return 0;
  const chooser = new picker.DocumentViewPicker(Server.appContext());
  const chosen: string[] = await chooser.save({ newFileNames: list.map((f: Json) => String(f.name)) });
  let saved = 0;
  for (let i = 0; i < chosen.length && i < list.length; i++) {
    const file = fs.openSync(chosen[i], fs.OpenMode.READ_WRITE | fs.OpenMode.CREATE | fs.OpenMode.TRUNC);
    try {
      fs.writeSync(file.fd, String(list[i].text ?? ''));
      saved++;
    } finally {
      fs.closeSync(file);
    }
  }
  return saved;
}

/** Restore: the text of the backup its person picks, or null when they pick none. */
async function pickBackup(): Promise<string | null> {
  const chooser = new picker.DocumentViewPicker(Server.appContext());
  const chosen: string[] = await chooser.select({ maxSelectNumber: 1 });
  if (chosen.length === 0) return null;
  const file = fs.openSync(chosen[0], fs.OpenMode.READ_ONLY);
  try {
    const size = fs.statSync(file.fd).size;
    if (size > 64 * 1024 * 1024) throw new Error('This file is too big to be a backup.');
    const buffer = new ArrayBuffer(size);
    fs.readSync(file.fd, buffer);
    return util.TextDecoder.create('utf-8').decodeToString(new Uint8Array(buffer));
  } finally {
    fs.closeSync(file);
  }
}

export function snapshot(): Json {
  const value = read('snapshot');
  return value && typeof value === 'object' && !Array.isArray(value) ? value : null;
}

function queue(): Json[] {
  const value = read('queue');
  return Array.isArray(value) ? value : [];
}

/** How many changes made here wait for the lab. */
export function waiting(): number {
  return queue().length;
}

function state(): Json {
  const value = read('state');
  return value && typeof value === 'object' && !Array.isArray(value) ? value : {};
}

function setState(name: string, value: Json): void {
  const s = state();
  s[name] = value;
  write('state', s);
}

export function hasCopy(): boolean {
  return snapshot() !== null;
}

// ------------------------------------------------------------ what the screens do
function add(op: Json): number {
  const id = op && typeof op.op === 'string' ? op.op : '';
  if (!id || !op.action) throw new Error('a change is {op, action, …}');
  const q = queue();
  if (q.some((o: Json) => o && o.op === id)) return q.length;
  q.push(op);
  write('queue', q);
  return q.length;
}

export function status(): Json {
  const snap = snapshot();
  const s = state();
  return {
    waiting: queue().length,
    taken: snap ? (snap.taken || '') : '',
    cursor: snap && snap.cursor !== undefined ? snap.cursor : null,
    has_copy: snap !== null,
    last_sync: s.last_sync || '',
    error: s.error || '',
    held: s.held || 0,
    refused: Array.isArray(s.refused) ? s.refused : [],
    online: Boolean(s.online),
    server: Server.saved() ?? '',
  };
}

/** The bundle's words in the phone's language (rawfile/js-offline.json). */
function strings(): Json {
  const zh = i18n.System.getSystemLanguage().startsWith('zh');
  const out: Json = { lang: zh ? 'zh' : 'en', words: {} };
  if (!zh) return out;
  try {
    const bytes = Server.appContext().resourceManager.getRawFileContentSync('js-offline.json');
    out.words = JSON.parse(util.TextDecoder.create('utf-8').decodeToString(bytes));
  } catch (e) {
    // English, then
  }
  return out;
}

/**
 * What the offline screens ask of this phone's copy (window.BMNative.post),
 * as the script that answers them (window.BMStoreReply).
 */
export async function answer(message: string): Promise<StoreReply | null> {
  const reply = new StoreReply();
  let id = -1;
  let ok = true;
  let value: Json = {};
  try {
    const call = JSON.parse(message);
    id = typeof call.id === 'number' ? call.id : -1;
    const local = Server.isLocal();
    switch (call.name) {
      case 'load':
        value = local ? { snapshot: localLab(), queue: [], status: { local: true } }
                      : { snapshot: snapshot(), queue: queue(), status: status() };
        break;
      case 'save':
        if (!local) throw new Error('not a lab on this phone');
        saveLab(call.arg);
        value = { ok: true };
        break;
      case 'export':
        value = { ok: true, saved: await saveFiles(call.arg && call.arg.files) };
        break;
      case 'restore': {
        const text = await pickBackup();
        value = text === null ? { cancelled: true } : { text };
        break;
      }
      case 'add':
        if (local) throw new Error('a lab on this phone keeps no queue');
        value = { ok: true, waiting: add(call.arg) };
        break;
      case 'sync':
        value = local ? { ok: true, status: { local: true } } : { ok: true, status: await sync() };
        break;
      case 'status':
        value = local ? { online: false, store: { local: true } } : { online: await reachable(), store: status() };
        break;
      case 'strings':
        value = strings();
        break;
      case 'online':
        reply.goOnline = true;
        break;
      case 'change_server':
        // A lab that moved to a new address is followed from the offline screens too.
        reply.changeServer = true;
        break;
      default:
        ok = false;
        value = { error: 'unknown call' };
    }
  } catch (e) {
    ok = false;
    value = { error: String((e as Error).message || e) };
  }
  if (id < 0) return null;
  reply.script = 'window.BMStoreReply(' + id + ', ' + ok + ', ' + JSON.stringify(value) + ')';
  return reply;
}

// ------------------------------------------------------------ talking to the server
async function call(method: http.RequestMethod, path: string, body: Json, timeoutSeconds: number): Promise<Json> {
  const t = token();
  const server = Server.saved();
  if (!t || !server) throw new Error("This phone hasn't signed in to sync yet.");
  const request = http.createHttp();
  try {
    const answer = await request.request(server + path, {
      method,
      header: {
        'Authorization': 'Bearer ' + t,
        'Accept': 'application/json',
        'Content-Type': 'application/json',
        'X-BioManager-Version': Server.version(),
      },
      extraData: body === null ? undefined : JSON.stringify(body),
      connectTimeout: 15000,
      readTimeout: timeoutSeconds * 1000,
      usingCache: false,
      expectDataType: http.HttpDataType.STRING,
    });
    if (answer.responseCode === 401) {
      setToken(null, null);
      throw new Error('This phone was signed out of the lab.');
    }
    if (answer.responseCode < 200 || answer.responseCode >= 300) {
      throw new Error('The server answered ' + answer.responseCode + '.');
    }
    return JSON.parse(String(answer.result));
  } finally {
    request.destroy();
  }
}

/** Whether the lab's server answers just now. */
export async function reachable(): Promise<boolean> {
  const server = Server.saved();
  if (!server) return false;
  const request = http.createHttp();
  try {
    const answer = await request.request(server + '/healthz', {
      method: http.RequestMethod.GET, connectTimeout: 6000, readTimeout: 6000, usingCache: false,
      expectDataType: http.HttpDataType.STRING,
    });
    return answer.responseCode === 200 && String(answer.result).trim() === 'ok';
  } catch (e) {
    return false;
  } finally {
    request.destroy();
  }
}

/** Send what waits, in order; then catch up with the lab. */
export async function sync(): Promise<Json> {
  if (syncing || token() === null) return status();
  syncing = true;
  try {
    await push();
    await catchUp();
    setState('online', true);
    setState('error', '');
    setState('last_sync', now());
  } catch (e) {
    setState('online', false);
    setState('error', String((e as Error).message || e));
  } finally {
    syncing = false;
  }
  return status();
}

async function push(): Promise<void> {
  const waiting = queue();
  if (waiting.length === 0) return;
  const sent = waiting.slice(0, 200);
  const answer = await call(http.RequestMethod.POST, '/api/sync/push', { ops: sent }, 300);
  const results: Json[] = Array.isArray(answer.results) ? answer.results : [];
  const done = new Set<string>();
  const ids: Json = {};
  const refused: Json[] = Array.isArray(state().refused) ? state().refused : [];
  for (const r of results) {
    if (FINISHED.has(r.result)) done.add(r.op);
    if (r.result === 'refused') refused.push({ op: r.op, message: r.message || '' });
    if (r.ids && typeof r.ids === 'object') Object.assign(ids, r.ids);
  }
  // Later changes naming what an applied one made now name the real record.
  const remaining = queue().filter((op: Json) => !done.has(op.op)).map((op: Json) => rename(op, ids));
  write('queue', remaining);
  setState('refused', refused.slice(-50));
  setState('held', answer.held || 0);
}

function rename(value: Json, ids: Json): Json {
  if (typeof value === 'string' && Object.prototype.hasOwnProperty.call(ids, value)) return ids[value];
  if (Array.isArray(value)) return value.map((v: Json) => rename(v, ids));
  if (value && typeof value === 'object') {
    const out: Json = {};
    for (const k of Object.keys(value)) out[k] = rename(value[k], ids);
    return out;
  }
  return value;
}

async function catchUp(): Promise<void> {
  const snap = snapshot();
  if (snap && Number.isInteger(snap.cursor)) {
    const cursor: number = snap.cursor;
    const answer = await call(http.RequestMethod.GET, '/api/sync/changes?since=' + cursor, null, 60);
    if (!answer.reset) {
      const changes = answer.changes || {};
      for (const name of Object.keys(changes)) {
        const rows = new Map<number, Json>();
        for (const row of (Array.isArray(snap[name]) ? snap[name] : [])) rows.set(row.id, row);
        for (const row of changes[name]) rows.set(row.id, row);
        snap[name] = Array.from(rows.values());
      }
      for (const g of (Array.isArray(answer.gone) ? answer.gone : [])) {
        const name = TABLES[g.table];
        if (!name || !Array.isArray(snap[name])) continue;
        snap[name] = snap[name].filter((row: Json) => row.id !== g.id);
      }
      snap.cursor = Number.isInteger(answer.cursor) ? answer.cursor : cursor;
      snap.taken = now();
      write('snapshot', snap);
      return;
    }
  }
  const fresh = await call(http.RequestMethod.GET, '/api/sync/snapshot', null, 300);
  if (fresh.ok) write('snapshot', fresh);
}

// ------------------------------------------------------------ the lab at a new address
/**
 * Change server, to `to`, while changes wait. When it is the same lab (it
 * knows this phone's device token, as this very device: its /api/devices/me),
 * the copy, what waits and the token move to it. Otherwise nothing moves and
 * this answers false: what waits stays on this phone for the old address. The
 * token is shown only to the address its person typed, after it answered as
 * BioManager. As the Android app's OfflineStore.follow and the iPhone's.
 */
export async function follow(to: string): Promise<boolean> {
  const from = key();
  const dest = keyOf(to);
  const t = token();
  if (from === dest) return true;
  if (t === null) return false;
  // A server error is asked again once: a lab server may answer a device's first
  // request after five quiet minutes with one (lab_devices.authenticate).
  for (let attempt = 0; attempt < 2; attempt++) {
    const request = http.createHttp();
    try {
      const answer = await request.request(to + '/api/devices/me', {
        method: http.RequestMethod.GET,
        header: { 'Authorization': 'Bearer ' + t, 'Accept': 'application/json' },
        connectTimeout: 15000,
        readTimeout: 15000,
        usingCache: false,
        expectDataType: http.HttpDataType.STRING,
      });
      if (answer.responseCode >= 500) continue;
      if (answer.responseCode !== 200) return false;
      const said = String(JSON.parse(String(answer.result)).device || '');
      const device = prefs().getSync('device-' + from, '') as string;
      if (!said || (device && device !== said)) return false;
    } catch (e) {
      return false;
    } finally {
      request.destroy();
    }
    move(from, dest);
    return true;
  }
  return false;
}

function move(from: string, to: string): void {
  const source = folderOf(from);
  const target = folderOf(to);
  // Anything a copy kept for the new address still had waiting goes first.
  const waitingThere = read('queue', target);
  const waitingHere = read('queue', source);
  const all: Json[] = (Array.isArray(waitingThere) ? waitingThere : []).concat(Array.isArray(waitingHere) ? waitingHere : []);
  try {
    if (fs.accessSync(target)) fs.rmdirSync(target);
    fs.renameSync(source, target);
  } catch (e) {
    // Nothing kept here yet: what waits is written there below.
  }
  write('queue', all, target);
  const p = prefs();
  const t = p.getSync('token-' + from, '') as string;
  const device = p.getSync('device-' + from, '') as string;
  if (t) p.putSync('token-' + to, t);
  if (device) p.putSync('device-' + to, device);
  p.deleteSync('token-' + from);
  p.deleteSync('device-' + from);
  p.flush();
}

// ------------------------------------------------------------ signing in to sync
/**
 * Once its person is signed in through the app's page, the phone asks for a
 * device token of its own, with the page's sign-in (its cookie).
 */
export async function registerIfNeeded(cookie: string, userAgent: string): Promise<void> {
  const server = Server.saved();
  if (token() !== null || !server || !cookie) return;
  if (Date.now() < nextRegistration) return;
  nextRegistration = Date.now() + 60000;
  const body: Json = {
    name: deviceInfo.marketName || deviceInfo.productModel || 'HarmonyOS phone',
    platform: 'harmony',
    app_version: Server.version(),
  };
  const before = prefs().getSync('device-' + key(), '') as string;
  if (before) body.replaces = before;
  const request = http.createHttp();
  try {
    const answer = await request.request(server + '/api/devices/this-app', {
      method: http.RequestMethod.POST,
      header: { 'Cookie': cookie, 'User-Agent': userAgent, 'Origin': server, 'Content-Type': 'application/json' },
      extraData: JSON.stringify(body),
      connectTimeout: 15000,
      readTimeout: 30000,
      usingCache: false,
      expectDataType: http.HttpDataType.STRING,
    });
    if (answer.responseCode !== 200) return;
    const joined = JSON.parse(String(answer.result));
    if (!joined.token) return;
    setToken(joined.token, joined.device || null);
    await sync();
  } catch (e) {
    // Not signed in yet, or no signal: asked again on a later page.
  } finally {
    request.destroy();
  }
}

// ------------------------------------------------------------ helpers
function now(): string {
  return new Date().toISOString().replace(/\.\d{3}Z$/, 'Z');
}
