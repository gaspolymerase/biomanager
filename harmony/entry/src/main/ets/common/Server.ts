import { preferences } from '@kit.ArkData';
import { http } from '@kit.NetworkKit';
import { url } from '@kit.ArkTS';
import { common } from '@kit.AbilityKit';
import { bundleManager } from '@kit.AbilityKit';

/**
 * The lab server this phone opens: remembered once it has answered as
 * BioManager (as android/…/Server.java and ios/BioManager/Server.swift).
 *
 * Plain TypeScript, not ArkTS: the app's pages (.ets) call it with strings.
 */
const PREFS = 'biomanager';
const KEY = 'server';

let context: common.Context | null = null;

/** Called once, by EntryAbility, before any page asks. */
export function init(ctx: common.Context): void {
  context = ctx;
}

export function appContext(): common.Context {
  if (context === null) throw new Error('Server.init was not called');
  return context;
}

function prefs(name: string = PREFS): preferences.Preferences {
  return preferences.getPreferencesSync(appContext(), { name });
}

/** The saved address, e.g. "https://biomanager.example.edu", or null. */
export function saved(): string | null {
  const value = prefs().getSync(KEY, '') as string;
  return value ? value : null;
}

export function save(address: string): void {
  const p = prefs();
  p.putSync(KEY, address);
  p.flush();
}

/**
 * The privacy notice the person agreed to, by the date it was last changed:
 * a new date asks again. AppGallery wants it agreed before the app does
 * anything.
 */
const PRIVACY = 'privacy';
const PRIVACY_VERSION = '2026-12-18';

export function agreedToPrivacy(): boolean {
  return prefs().getSync(PRIVACY, '') === PRIVACY_VERSION;
}

export function agreeToPrivacy(): void {
  const p = prefs();
  p.putSync(PRIVACY, PRIVACY_VERSION);
  p.flush();
}

/**
 * A lab on this phone, with no server (app/static/offline/lab.js): chosen on
 * the setup screen, and left by connecting to a server there (the phone's lab
 * stays, to come back to). As Server.java's and Server.swift's.
 */
const LOCAL = 'local';

export function isLocal(): boolean {
  return prefs().getSync(LOCAL, false) === true;
}

export function setLocal(on: boolean): void {
  const p = prefs();
  p.putSync(LOCAL, on);
  p.flush();
}

/** The first page: the privacy notice, the setup screen, or the lab (the server's, or this phone's). */
export function firstPage(): string {
  if (!agreedToPrivacy()) return 'pages/Privacy';
  return saved() === null && !isLocal() ? 'pages/Setup' : 'pages/Main';
}

/**
 * What someone typed, as an address to try: https:// when no scheme was
 * given, no path, no trailing slash. Null when it cannot be an address.
 */
export function normalise(typed: string): string | null {
  let text = (typed || '').trim();
  if (!text) return null;
  if (text.indexOf('://') < 0) text = 'https://' + text;
  try {
    const u = url.URL.parseURL(text);
    const scheme = u.protocol.replace(/:$/, '');
    if (!u.hostname || (scheme !== 'https' && scheme !== 'http')) return null;
    return scheme + '://' + u.hostname + (u.port ? ':' + u.port : '');
  } catch (e) {
    return null;
  }
}

/** Whether a link belongs to the saved server, so it opens in the app. */
export function owns(address: string | null, link: string): boolean {
  if (!address || !link) return false;
  try {
    const server = url.URL.parseURL(address);
    const other = url.URL.parseURL(link);
    return other.hostname.toLowerCase() === server.hostname.toLowerCase() && portOf(other) === portOf(server);
  } catch (e) {
    return false;
  }
}

function portOf(u: url.URL): string {
  if (u.port) return u.port;
  return u.protocol === 'http:' ? '80' : u.protocol === 'https:' ? '443' : '';
}

/** The installed version, for the user agent the server sees. */
export function version(): string {
  try {
    return bundleManager.getBundleInfoForSelfSync(bundleManager.BundleFlag.GET_BUNDLE_INFO_DEFAULT).versionName;
  } catch (e) {
    return 'unknown';
  }
}

/** Why the address can't be used, as one of the setup screen's messages, or '' when it answers as BioManager. */
export type Problem = '' | 'not_biomanager' | 'certificate' | 'unreachable';

/** Whether the address answers /healthz like BioManager does. */
export async function probe(address: string): Promise<Problem> {
  const request = http.createHttp();
  try {
    const answer = await request.request(address + '/healthz', {
      method: http.RequestMethod.GET,
      connectTimeout: 8000,
      readTimeout: 8000,
      usingCache: false,
      expectDataType: http.HttpDataType.STRING,
    });
    const body = answer.responseCode === 200 ? String(answer.result).trim() : '';
    return body === 'ok' ? '' : 'not_biomanager';
  } catch (e) {
    // The network kit's codes are 2300000 + curl's: 35 the TLS handshake,
    // 58–60 and 77 the certificate.
    const code = Number((e as { code?: number }).code);
    if (code === 2300035 || code === 2300058 || code === 2300059 || code === 2300060 || code === 2300077) {
      return 'certificate';
    }
    return 'unreachable';
  } finally {
    request.destroy();
  }
}
