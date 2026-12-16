import { AbilityConstant, UIAbility, Want } from '@kit.AbilityKit';
import { window } from '@kit.ArkUI';
import { hilog } from '@kit.PerformanceAnalysisKit';
import * as Server from '../common/Server';

/** Opens the lab's BioManager, or, the first time, shows the privacy notice and asks for its address. */
export default class EntryAbility extends UIAbility {
  onCreate(want: Want, launchParam: AbilityConstant.LaunchParam): void {
    Server.init(this.context);
  }

  onWindowStageCreate(windowStage: window.WindowStage): void {
    const page = Server.firstPage();
    windowStage.loadContent(page, (err) => {
      if (err.code) {
        hilog.error(0x0000, 'BioManager', 'Failed to load %{public}s: %{public}s', page, JSON.stringify(err));
      }
    });
  }
}
