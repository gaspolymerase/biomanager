import { router } from '@kit.ArkUI';
import { common } from '@kit.AbilityKit';
import * as Server from '../common/Server';

/**
 * What the app keeps and sends, agreed to before it does anything else
 * (AppGallery's review asks for this on first launch). Not agreeing closes
 * the app; it asks again next time.
 */
@Entry
@Component
struct Privacy {
  private text(id: Resource): string {
    return getContext(this).resourceManager.getStringSync(id.id);
  }

  private agree(): void {
    Server.agreeToPrivacy();
    const next = Server.firstPage();
    router.replaceUrl({ url: next }, router.RouterMode.Single, () => router.clear());
  }

  private decline(): void {
    (getContext(this) as common.UIAbilityContext).terminateSelf();
  }

  private readPolicy(): void {
    const context = getContext(this) as common.UIAbilityContext;
    context.openLink(this.text($r('app.string.privacy_url')), { appLinkingOnly: false }).catch(() => {
      // Nothing on the phone opens web pages; the summary above still stands.
    });
  }

  @Builder
  point(title: Resource, body: Resource) {
    Column({ space: 4 }) {
      Text(title).fontSize(16).fontWeight(FontWeight.Medium).fontColor($r('app.color.text'))
      Text(body).fontSize(15).fontColor($r('app.color.text_secondary')).lineHeight(22)
    }
    .alignItems(HorizontalAlign.Start)
    .width('100%')
  }

  build() {
    Column() {
      Scroll() {
        Column({ space: 20 }) {
          Image($r('app.media.startIcon')).width(64).height(64).margin({ top: 48 })
          Text($r('app.string.privacy_title'))
            .fontSize(26).fontWeight(FontWeight.Bold).fontColor($r('app.color.text'))
          Text($r('app.string.privacy_body'))
            .fontSize(16).fontColor($r('app.color.text_secondary')).lineHeight(23).width('100%')
          this.point($r('app.string.privacy_records_title'), $r('app.string.privacy_records'))
          this.point($r('app.string.privacy_phone_title'), $r('app.string.privacy_phone'))
          this.point($r('app.string.privacy_scan_title'), $r('app.string.privacy_scan'))
          this.point($r('app.string.privacy_permissions_title'), $r('app.string.privacy_permissions'))
          Text($r('app.string.privacy_read'))
            .fontSize(15).fontColor($r('app.color.accent'))
            .decoration({ type: TextDecorationType.Underline })
            .onClick(() => { this.readPolicy(); })
        }
        .padding({ left: 24, right: 24, bottom: 24 })
        .width('100%')
        .constraintSize({ maxWidth: 480 })
      }
      .layoutWeight(1)
      .width('100%')
      .align(Alignment.Top)

      Column({ space: 8 }) {
        Button($r('app.string.privacy_agree'))
          .width('100%').height(48)
          .backgroundColor($r('app.color.accent'))
          .onClick(() => { this.agree(); })
        Button($r('app.string.privacy_decline'))
          .width('100%').height(44)
          .backgroundColor(Color.Transparent)
          .fontColor($r('app.color.text_secondary'))
          .onClick(() => { this.decline(); })
      }
      .padding({ left: 24, right: 24, top: 12, bottom: 24 })
      .width('100%')
      .constraintSize({ maxWidth: 480 })
    }
    .width('100%').height('100%')
    .backgroundColor($r('app.color.window'))
  }
}
