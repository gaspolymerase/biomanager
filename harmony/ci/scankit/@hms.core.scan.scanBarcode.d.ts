/*
 * A stand-in for HarmonyOS's Scan Kit, which the OpenHarmony SDK lacks:
 * only what pages/Main.ets uses, as Scan Kit declares it, so CI can compile
 * the app (harmony/ci/compile.sh). DevEco Studio uses the real one.
 */
import type common from '@ohos.app.ability.common';
import scanCore from '@hms.core.scan.scanCore';
declare namespace scanBarcode {
  interface ScanOptions {
    scanTypes?: Array<scanCore.ScanType>;
    enableMultiMode?: boolean;
    enableAlbum?: boolean;
  }
  interface ScanResult {
    scanType: scanCore.ScanType;
    originalValue: string;
  }
  function startScanForResult(context: common.Context, options?: ScanOptions): Promise<ScanResult>;
}
export default scanBarcode;
