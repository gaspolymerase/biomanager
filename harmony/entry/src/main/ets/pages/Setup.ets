import { promptAction, router } from '@kit.ArkUI';
import * as Server from '../common/Server';

/** Asks for the lab server's address and checks it is a BioManager server before saving it. */
@Entry
@Component
struct Setup {
  @State address: string = '';
  @State message: string = '';
  @State checking: boolean = false;

  aboutToAppear(): void {
    const saved = Server.saved();
    if (saved !== null) this.address = saved;
  }

  private text(id: Resource, arg?: string): string {
    const resources = getContext(this).resourceManager;
    return arg === undefined ? resources.getStringSync(id.id) : resources.getStringSync(id.id, arg);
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
    Server.save(address);
    if (address.startsWith('http://')) {
      promptAction.showToast({ message: $r('app.string.warn_http'), duration: 4000 });
    }
    // Only the main screen is left: nothing (an earlier setup screen, the old
    // server's page) stays underneath for Back to reveal.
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
          .defaultFocus(true)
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
