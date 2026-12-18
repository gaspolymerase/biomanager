import { webview } from '@kit.ArkWeb';
import { promptAction, router, window } from '@kit.ArkUI';
import { common } from '@kit.AbilityKit';
import { connection } from '@kit.NetworkKit';
import { scanBarcode, scanCore } from '@kit.ScanKit';
import { picker, fileIo as fs } from '@kit.CoreFileKit';
import { BusinessError } from '@kit.BasicServicesKit';
import * as Server from '../common/Server';
import * as OfflineStore from '../common/OfflineStore';

/** The offline screens the app carries (app/static/offline/, copied into rawfile). */
const OFFLINE = 'resource://rawfile/offline/';
const REFRESH_EVERY = 15 * 60 * 1000;

/** Errors that mean the server could not be reached at all (Chromium's net errors). */
function isUnreachable(code: number): boolean {
  // -7 timed out, -21 network changed, -100…-109 connection closed, reset, refused,
  // aborted, failed, name not resolved, internet disconnected, SSL, address unreachable,
  // -118 connection timed out, -130 proxy, -137 name resolution failed, -200…-299 certificates.
  return code === -7 || code === -21 || (code <= -100 && code >= -109) || code === -118
    || code === -130 || code === -137 || (code <= -200 && code >= -299);
}

/**
 * What the lab server's pages may ask of the app (window.BioManagerApp), the
 * same as the Android app's, so the pages need nothing of their own for it. A
 * page with the phone tab bar has its own Scan: it hides the app's button and
 * asks for the scanner from there. Only the server's own pages are answered.
 */
class PageBridge {
  onPageHasScan: () => void = () => {};
  onScan: () => void = () => {};

  pageHasScan(): void {
    this.onPageHasScan();
  }

  scan(): void {
    this.onScan();
  }
}

/**
 * What the offline screens ask of this phone's copy (window.BMNative.post),
 * answered with window.BMStoreReply. Only the screens the app carries are answered.
 */
class StoreBridge {
  onPost: (message: string) => void = () => {};

  post(message: string): void {
    this.onPost(message);
  }
}

/**
 * The lab server's BioManager, full screen. Links to the server stay in the
 * app; anything else opens in the browser. A Scan button reads a cage card's
 * QR code and opens the record it points to.
 *
 * Or a lab on this phone (Server.isLocal()): the offline screens the app
 * carries are its screens, on the phone's own lab, and nothing is loaded from
 * anywhere else.
 */
@Entry
@Component
struct Main {
  private controller: webview.WebviewController = new webview.WebviewController();
  private server: string = Server.saved() ?? '';
  /** A lab on this phone: chosen on the setup screen, which opens a new main screen when it changes. */
  private local: boolean = Server.isLocal();
  private pageBridge: PageBridge = new PageBridge();
  private storeBridge: StoreBridge = new StoreBridge();
  private downloads: webview.WebDownloadDelegate = new webview.WebDownloadDelegate();
  private net: connection.NetConnection | null = null;
  private timer: number = -1;
  /** The page now showing, for the bridges. */
  private currentUrl: string = '';

  @State progress: number = 0;
  @State loading: boolean = false;
  @State unreachable: boolean = false;
  @State pageHasScan: boolean = false;
  @State typing: boolean = false;

  private text(id: Resource, arg?: string): string {
    const resources = getContext(this).resourceManager;
    return arg === undefined ? resources.getStringSync(id.id) : resources.getStringSync(id.id, arg);
  }

  private toast(message: string): void {
    promptAction.showToast({ message: message, duration: 3500 });
  }

  aboutToAppear(): void {
    this.pageBridge.onPageHasScan = () => {
      if (this.fromServer()) this.pageHasScan = true;
    };
    this.pageBridge.onScan = () => {
      if (this.fromServer()) this.scan(true);
    };
    this.storeBridge.onPost = (message: string) => {
      if (!this.currentUrl.startsWith(OFFLINE)) return;
      OfflineStore.answer(message).then((reply: OfflineStore.StoreReply | null) => {
        if (reply === null) return;
        this.controller.runJavaScript(reply.script);
        if (reply.goOnline) this.controller.loadUrl(this.server + '/');
        if (reply.changeServer) this.changeServer();
      });
    };

    // CSV exports, printed sheets and backups: kept in the app's cache, then
    // the system's save dialog puts them where its person chooses.
    this.downloads.onBeforeDownload((item: webview.WebDownloadItem) => {
      const name = item.getSuggestedFileName() || 'download';
      this.toast(this.text($r('app.string.downloading'), name));
      item.start(getContext(this).cacheDir + '/' + Date.now() + '-' + name);
    });
    this.downloads.onDownloadFinish((item: webview.WebDownloadItem) => {
      this.saveDownload(item.getFullPath(), item.getSuggestedFileName() || 'download');
    });
    this.downloads.onDownloadFailed((item: webview.WebDownloadItem) => {
      this.toast(this.text($r('app.string.download_failed'), item.getSuggestedFileName() || ''));
    });

    // Catch up whenever the network comes back (a lab on this phone has nothing to catch up with).
    if (!this.local) {
      this.net = connection.createNetConnection();
      this.net.on('netAvailable', () => {
        OfflineStore.sync();
      });
      this.net.register(() => {});
    }

    // The Scan button would cover form fields while the keyboard is up.
    window.getLastWindow(getContext(this)).then((win: window.Window) => {
      win.on('keyboardHeightChange', (height: number) => {
        this.typing = height > 0;
      });
    });
  }

  aboutToDisappear(): void {
    if (this.net !== null) this.net.unregister(() => {});
    this.stopRefreshing();
  }

  // This phone's copy of the facility stays fresh while the app is open.
  onPageShow(): void {
    if (this.local) return;
    // Back from Change server with a new address: its BioManager, here.
    const saved = Server.saved() ?? '';
    if (saved && saved !== this.server) {
      this.server = saved;
      this.unreachable = false;
      this.controller.loadUrl(saved + '/');
    }
    this.stopRefreshing();
    OfflineStore.sync();
    this.timer = setInterval(() => {
      OfflineStore.sync();
    }, REFRESH_EVERY);
  }

  onPageHide(): void {
    webview.WebCookieManager.saveCookieAsync();  // stay signed in after the app is closed
    this.stopRefreshing();
  }

  private stopRefreshing(): void {
    if (this.timer >= 0) clearInterval(this.timer);
    this.timer = -1;
  }

  onBackPress(): boolean {
    if (this.controller.accessBackward()) {
      this.controller.backward();
      return true;
    }
    return false;
  }

  private fromServer(): boolean {
    try {
      return Server.owns(this.server, this.controller.getUrl());
    } catch (e) {
      return false;
    }
  }

  /** The offline screens, on this phone's copy. False when there is no copy yet. */
  private openOffline(): boolean {
    if (!OfflineStore.hasCopy()) return false;
    this.unreachable = false;
    this.controller.loadUrl(OFFLINE + 'index.html');
    return true;
  }

  private getReady(): void {
    OfflineStore.sync().then((status: Record<string, Object>) => {
      const error = String(status['error'] ?? '');
      if (status['has_copy'] === true && status['online'] === true) {
        this.toast(this.text($r('app.string.ready')));
      } else if (error) {
        this.toast(error);
      } else {
        this.toast(this.text($r('app.string.no_copy')));
      }
    });
  }

  /**
   * Read a cage card. A page that asked for the scanner (bench mode), and the
   * offline screens, get what was read (window.bmScanned), as on the iPhone;
   * otherwise the record its QR code points to opens.
   */
  private scan(forPage: boolean): void {
    // Scan Kit reads codes on phones and tablets, not on HarmonyOS PCs (2in1),
    // where its calls are undefined. The button stays: its long press holds the
    // offline menu.
    if (canIUse('SystemCapability.Multimedia.Scan.ScanBarcode')) {
      const options: scanBarcode.ScanOptions = {
        scanTypes: [scanCore.ScanType.ALL],
        enableMultiMode: false,
        enableAlbum: true,
      };
      scanBarcode.startScanForResult(getContext(this), options).then((result: scanBarcode.ScanResult) => {
        this.scanned(forPage, (result.originalValue ?? '').trim());
      }).catch((e: BusinessError) => {
        // 1000500002: the person closed the scanner.
        if (e.code !== 1000500002) this.toast(this.text($r('app.string.scan_unavailable')));
      });
    } else {
      this.toast(this.text($r('app.string.scan_unavailable')));
    }
  }

  private scanned(forPage: boolean, value: string): void {
    if (forPage || this.currentUrl.startsWith(OFFLINE)) {
      this.controller.runJavaScript('window.bmScanned && window.bmScanned(' + JSON.stringify(value) + ')');
      return;
    }
    if (Server.owns(this.server, value)) {
      this.unreachable = false;
      this.controller.loadUrl(value);
    } else if (/^https?:\/\/[^\/]+/.test(value)) {
      this.toast(this.text($r('app.string.scan_other_server'), value.replace(/^https?:\/\//, '').split('/')[0]));
    } else {
      this.toast(this.text($r('app.string.scan_not_link')));
    }
  }

  private async saveDownload(path: string, name: string): Promise<void> {
    try {
      const chooser = new picker.DocumentViewPicker(getContext(this));
      const chosen: string[] = await chooser.save({ newFileNames: [name] });
      if (chosen.length > 0) {
        const target = fs.openSync(chosen[0], fs.OpenMode.READ_WRITE | fs.OpenMode.TRUNC);
        const source = fs.openSync(path, fs.OpenMode.READ_ONLY);
        fs.copyFileSync(source.fd, target.fd);
        fs.closeSync(source);
        fs.closeSync(target);
        this.toast(this.text($r('app.string.saved'), name));
      }
    } catch (e) {
      this.toast(this.text($r('app.string.download_failed'), name));
    } finally {
      try {
        fs.unlinkSync(path);
      } catch (e) {
        // already gone
      }
    }
  }

  private openElsewhere(link: string): void {
    const context = getContext(this) as common.UIAbilityContext;
    context.openLink(link, { appLinkingOnly: false }).catch(() => {
      // Nothing on the phone opens it; stay where we are.
    });
  }

  /** The setup screen, as Change server: Cancel comes back here. */
  private changeServer(): void {
    router.pushUrl({ url: 'pages/Setup', params: { changing: true } });
  }

  /** What the web view opens first: the server's BioManager, or this phone's lab. */
  private home(): string {
    return this.local ? OFFLINE + 'index.html' : this.server + '/';
  }

  @Builder
  scanMenu() {
    if (this.local) {
      Menu() {
        MenuItem({ content: $r('app.string.connect_server') })
          .onClick(() => { this.changeServer(); })
      }
    } else {
      this.serverMenu()
    }
  }

  @Builder
  serverMenu() {
    Menu() {
      MenuItem({ content: $r('app.string.get_ready') })
        .onClick(() => { this.getReady(); })
      MenuItem({ content: $r('app.string.work_offline') })
        .onClick(() => {
          if (!this.openOffline()) this.toast(this.text($r('app.string.no_copy')));
        })
      // And Change server while the server answers (a lab that moved, or back to one).
      MenuItem({ content: $r('app.string.change_server') })
        .onClick(() => { this.changeServer(); })
    }
  }

  build() {
    Stack({ alignContent: Alignment.BottomEnd }) {
      Web({ src: this.home(), controller: this.controller })
        .javaScriptAccess(true)
        .domStorageAccess(true)  // tabs and preferences live in localStorage
        .fileAccess(false)
        .onControllerAttached(() => {
          const agent = this.controller.getUserAgent();
          this.controller.setCustomUserAgent(agent + ' BioManagerHarmony/' + Server.version());
          this.controller.registerJavaScriptProxy(this.pageBridge, 'BioManagerApp', ['pageHasScan', 'scan']);
          this.controller.registerJavaScriptProxy(this.storeBridge, 'BMNative', ['post']);
          this.controller.setDownloadDelegate(this.downloads);
          webview.WebCookieManager.putAcceptCookieEnabled(true);
          webview.WebCookieManager.putAcceptThirdPartyCookieEnabled(false);
          // The bridges take effect from the next load: start (again) here.
          this.controller.loadUrl(this.home());
        })
        .onLoadIntercept((event) => {
          const link = event.data.getRequestUrl();
          if (Server.owns(this.server, link) || link.startsWith(OFFLINE) || link.startsWith('about:')
            || link.startsWith('blob:') || link.startsWith('data:')) {
            return false;
          }
          if (!event.data.isMainFrame()) return false;
          this.openElsewhere(link);
          return true;
        })
        .onPageBegin((event) => {
          this.currentUrl = event.url ?? '';
          this.loading = true;
          // Each page says again whether it has its own Scan.
          this.pageHasScan = false;
        })
        .onProgressChange((event) => {
          this.progress = event.newProgress;
        })
        .onPageEnd((event) => {
          this.loading = false;
          const address = event.url ?? '';
          // Signed in through the page: this phone gets its own device token to sync with.
          if (!this.local && Server.owns(this.server, address) && OfflineStore.token() === null) {
            const cookie = webview.WebCookieManager.fetchCookieSync(this.server);
            OfflineStore.registerIfNeeded(cookie, this.controller.getCustomUserAgent());
          }
        })
        .onErrorReceive((event) => {
          if (!event.request.isMainFrame()) return;
          const failed = event.request.getRequestUrl();
          if (failed.startsWith(OFFLINE)) return;
          if (isUnreachable(event.error.getErrorCode())) {
            // With a copy of the facility, the offline screens; without, "can't reach".
            if (!this.openOffline()) this.unreachable = true;
          } else if (failed.replace(/\/$/, '') !== this.server) {
            // Not a network problem: most often Back to a page that was the answer to a
            // form (it cannot be shown again without resending). Start over at home.
            this.controller.loadUrl(this.server + '/');
          } else {
            this.unreachable = true;
          }
        })
        .width('100%')
        .height('100%')

      if (this.loading) {
        Progress({ value: this.progress, total: 100, type: ProgressType.Linear })
          .color($r('app.color.accent'))
          .width('100%')
          .position({ x: 0, y: 0 })
      }

      if (this.unreachable) {
        Column({ space: 16 }) {
          Text($r('app.string.offline_title'))
            .fontSize(22).fontWeight(FontWeight.Bold).fontColor($r('app.color.text'))
          Text(this.text($r('app.string.err_unreachable'), this.server))
            .fontSize(15).fontColor($r('app.color.text_secondary')).textAlign(TextAlign.Center)
          Button($r('app.string.retry'))
            .width('100%').height(48).backgroundColor($r('app.color.accent'))
            .onClick(() => {
              this.unreachable = false;
              this.controller.loadUrl(this.server + '/');
            })
          Button($r('app.string.change_server'))
            .width('100%').height(48)
            .backgroundColor(Color.Transparent).fontColor($r('app.color.accent'))
            .onClick(() => { this.changeServer(); })
        }
        .padding(32)
        .width('100%').height('100%')
        .justifyContent(FlexAlign.Center)
        .backgroundColor($r('app.color.window'))
      }

      // Hold it before walking into a facility with no signal: a fresh copy, or its screens now;
      // or to change server.
      if (!this.pageHasScan && !this.typing && !this.unreachable) {
        Button({ type: ButtonType.Circle }) {
          Image($r('app.media.ic_scan')).width(28).height(28)
        }
        .width(60).height(60)
        .margin({ right: 20, bottom: 28 })
        .backgroundColor($r('app.color.accent'))
        .shadow({ radius: 12, color: '#33000000', offsetY: 4 })
        .accessibilityText($r('app.string.scan'))
        .onClick(() => { this.scan(false); })
        .bindContextMenu(this.scanMenu, ResponseType.LongPress)
      }
    }
    .width('100%')
    .height('100%')
    .backgroundColor($r('app.color.window'))
  }
}
