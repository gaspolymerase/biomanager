import { promptAction, router } from '@kit.ArkUI';
import * as Server from '../common/Server';
import * as OfflineStore from '../common/OfflineStore';

/**
 * Asks for the lab server's address and checks it is a BioManager server before saving it.
 * As Change server (from the main screen) it has Cancel, and asks first before leaving
 * changes made offline behind. Or, with no server, a lab on this phone (Start a lab on
 * this phone, or Open this phone's lab once there is one).
 */
@Entry
@Component
struct Setup {
  @State address: string = '';
  @State message: string = '';
  @State checking: boolean = false;
  @State changing: boolean = false;
  @State hasLocal: boolean = false;

  aboutToAppear(): void {
    const saved = Server.saved();
    if (saved !== null) this.address = saved;
    const params = router.getParams() as Record<string, Object> | undefined;
    this.changing = (saved !== null || Server.isLocal()) && params !== undefined && params['changing'] === true;
    this.hasLocal = OfflineStore.hasLocalLab();
  }

  private text(id: Resource, ...args: string[]): string {
    return getContext(this).resourceManager.getStringSync(id.id, ...args);
  }

  /** An address as people read it: its host, and its port when it has one. */
  private place(address: string): string {
    return address.replace(/^https?:\/\//, '');
  }

  private async check(): Promise<void> {
    if (this.checking) return;  // Enter and the button can both arrive
    const address = Server.normalise(this.address);
    if (address === null) {
      this.message = this.text($r('app.string.err_empty'));
      return;
    }
    this.message = '';
    this.checking = true;
    const problem = await Server.probe(address);
    this.checking = false;
    if (problem === 'not_biomanager') {
      this.message = this.text($r('app.string.err_not_biomanager'));
      return;
    }
    if (problem === 'certificate') {
      this.message = this.text($r('app.string.err_certificate'));
      return;
    }
    if (problem === 'unreachable') {
      this.message = this.text($r('app.string.err_unreachable'), address);
      return;
    }
    // Changes still waiting go along when the new address is the same lab;
    // otherwise ask before leaving them behind.
    const saved = Server.saved();
    const waiting = saved !== null && saved !== address ? OfflineStore.waiting() : 0;
    if (waiting > 0) {
      this.checking = true;
      let followed = false;
      try {
        followed = await OfflineStore.follow(address);
      } catch (e) {
        // The phone's storage failed: ask, as for another lab.
      }
      this.checking = false;
      if (!followed) {
        this.askFirst(address, saved as string, waiting);
        return;
      }
    }
    this.use(address);
  }

  private askFirst(address: string, saved: string, waiting: number): void {
    const resources = getContext(this).resourceManager;
    AlertDialog.show({
      title: resources.getPluralStringValueSync($r('app.plural.leaving_title').id, waiting),
      message: this.text($r('app.string.leaving_body'), this.place(address), this.place(saved)),
      primaryButton: { value: $r('app.string.cancel'), action: () => {} },
      secondaryButton: { value: $r('app.string.change_server'), action: () => { this.use(address); } },
    });
  }

  private use(address: string): void {
    Server.save(address);
    Server.setLocal(false);   // the phone's own lab stays, to come back to
    if (address.startsWith('http://')) {
      promptAction.showToast({ message: $r('app.string.warn_http'), duration: 4000 });
    }
    // Only the main screen is left: nothing (an earlier setup screen, the old
    // server's page) stays underneath for Back to reveal.
    router.replaceUrl({ url: 'pages/Main' }, router.RouterMode.Single, () => router.clear());
  }

  /** A lab on this phone: no server, nothing sent anywhere. */
  private useLocal(): void {
    Server.setLocal(true);
    router.replaceUrl({ url: 'pages/Main' }, router.RouterMode.Single, () => router.clear());
  }

  build() {
    Scroll() {
      Column({ space: 16 }) {
        Image($r('app.media.startIcon')).width(72).height(72).margin({ top: 48 })
        Text($r('app.string.setup_title'))
          .fontSize(26).fontWeight(FontWeight.Bold).fontColor($r('app.color.text'))
        Text($r('app.string.setup_body'))
          .fontSize(16).fontColor($r('app.color.text_secondary')).textAlign(TextAlign.Center)
        TextInput({ text: $$this.address, placeholder: $r('app.string.setup_hint') })
          .type(InputType.URL)
          .enterKeyType(EnterKeyType.Go)
          .height(48)
          .backgroundColor($r('app.color.surface'))
          .onSubmit(() => { this.check(); })
        if (this.message) {
          Text(this.message).fontSize(14).fontColor($r('app.color.error')).width('100%')
        }
        Button(this.checking ? $r('app.string.setup_checking') : $r('app.string.setup_connect'))
          .width('100%').height(48)
          .backgroundColor($r('app.color.accent'))
          .enabled(!this.checking)
          .onClick(() => { this.check(); })
        if (this.changing) {
          Button($r('app.string.cancel'))
            .width('100%').height(48)
            .backgroundColor(Color.Transparent).fontColor($r('app.color.accent'))
            .enabled(!this.checking)
            .onClick(() => { router.back(); })
        }
        Divider().margin({ top: 16 })
        Text($r('app.string.setup_local_body'))
          .fontSize(15).fontColor($r('app.color.text_secondary')).textAlign(TextAlign.Center)
        Button(this.hasLocal ? $r('app.string.setup_local_open') : $r('app.string.setup_local'))
          .width('100%').height(48)
          .backgroundColor($r('app.color.surface')).fontColor($r('app.color.accent'))
          .enabled(!this.checking)
          .onClick(() => { this.useLocal(); })
        Text($r('app.string.setup_footnote'))
          .fontSize(13).fontColor($r('app.color.text_secondary')).margin({ top: 24 })
      }
      .padding({ left: 24, right: 24, bottom: 32 })
      .width('100%')
      .constraintSize({ maxWidth: 480 })
    }
    .width('100%').height('100%')
    .align(Alignment.Top)
    .backgroundColor($r('app.color.window'))
  }
}
