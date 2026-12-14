import { AbilityConstant, UIAbility, Want } from '@kit.AbilityKit';
import { window } from '@kit.ArkUI';
import { hilog } from '@kit.PerformanceAnalysisKit';
import * as Server from '../common/Server';

/** Opens the lab's BioManager, or asks for its address the first time. */
export default class EntryAbility extends UIAbility {
  onCreate(want: Want, launchParam: AbilityConstant.LaunchParam): void {
    Server.init(this.context);
  }

  onWindowStageCreate(windowStage: window.WindowStage): void {
    const page = Server.saved() === null ? 'pages/Setup' : 'pages/Main';
    windowStage.loadContent(page, (err) => {
      if (err.code) {
        hilog.error(0x0000, 'BioManager', 'Failed to load %{public}s: %{public}s', page, JSON.stringify(err));
      }
    });
  }
}
