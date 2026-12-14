/*
 * A stand-in for HarmonyOS's Scan Kit, which the OpenHarmony SDK lacks:
 * only what pages/Main.ets uses, as Scan Kit declares it, so CI can compile
 * the app (harmony/ci/compile.sh). DevEco Studio uses the real one.
 */
declare namespace scanCore {
  enum ScanType {
    FORMAT_UNKNOWN = 0,
    QR_CODE = 11,
    ALL = 1001
  }
}
export default scanCore;
