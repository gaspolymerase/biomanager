#!/usr/bin/env bash
# Compiles the HarmonyOS app with the OpenHarmony SDK, which anyone may
# download: the ArkTS checker DevEco Studio runs, the resource compiler, then
# the app's code to bytecode (modules.abc). It goes as far as is possible
# without a Huawei developer account: no .hap is packed or signed, and Scan
# Kit, which is HarmonyOS's own, is the stand-in in ci/scankit/.
#
#   harmony/ci/compile.sh <sdk dir holding ets/ and toolchains/> [out dir]
#
# .github/workflows/harmony.yml downloads the SDK and runs it.
set -euo pipefail

SDK=$(cd "${1:?usage: compile.sh <sdk dir> [out dir]}" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd)
HARMONY=$(dirname "$HERE")
REPO=$(dirname "$HARMONY")
OUT=${2:-$HARMONY/build/ci}
LOADER=$SDK/ets/build-tools/ets-loader
ETS=$HARMONY/entry/src/main/ets
rm -rf "$OUT" && mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)

echo "== Scan Kit stand-in"
cp "$HERE"/scankit/@hms.*.d.ts "$SDK/ets/api/"
cp "$HERE"/scankit/@kit.ScanKit.d.ts "$SDK/ets/kits/"
cp "$HERE"/scankit/@kit.ScanKit.json "$LOADER/kit_configs/"

echo "== Offline screens into rawfile (as entry/hvigorfile.ts does)"
RAW=$HARMONY/entry/src/main/resources/rawfile
mkdir -p "$RAW" && rm -rf "$RAW/offline"
cp -R "$REPO/app/static/offline" "$RAW/offline"
cp "$REPO/app/translations/zh/js-offline.json" "$RAW/js-offline.json"

echo "== Resources"
node "$HERE/module-json.cjs" "$LOADER" "$HARMONY" "$OUT/res/module.json"
mkdir -p "$OUT/res/out"
"$SDK/toolchains/restool" -i "$HARMONY/AppScope" -i "$HARMONY/entry/src/main" \
  -j "$OUT/res/module.json" -p org.biomanager.app -m entry -e 0x01000000 \
  -o "$OUT/res/out" -r "$OUT/res/ResourceTable.txt" -f | tee "$OUT/restool.log"
grep -q "restool resources compile success" "$OUT/restool.log"

echo "== ArkTS check"
node "$HERE/check.cjs" "$LOADER" "$HARMONY/entry" "$OUT/res/out/module.json" "$OUT/check"

echo "== Bytecode"
cat > "$OUT/aceBuild.json" <<JSON
{"modulePathMap": {"entry": "$HARMONY/entry"}, "projectRootPath": "$HARMONY",
 "packageManagerType": "ohpm", "nodeModulesPath": "$OUT/cache/node_modules",
 "harNameOhmMap": {}, "hspNameOhmMap": {}, "isOhosTest": false, "pandaMode": "es2abc"}
JSON
mkdir -p "$OUT/abc" "$OUT/cache"
args=(compilerType=ark buildMode=debug sourceMap=none aceModuleRoot="$ETS"
  aceModuleBuild="$OUT/abc" aceModuleJsonPath="$OUT/res/out/module.json"
  aceProfilePath="$OUT/res/out/resources/base/profile" appResource="$OUT/res/ResourceTable.txt"
  cachePath="$OUT/cache" aceBuildJson="$OUT/aceBuild.json")
env_args=()
for a in "${args[@]}"; do env_args+=(--env "$a"); done
(cd "$LOADER" && env "${args[@]}" compileMode=esmodule runtimeOS=HarmonyOS \
  node node_modules/webpack-cli/bin/cli.js --config webpack.config.js "${env_args[@]}") \
  2>&1 | tee "$OUT/webpack.log" || true
if grep -q "ArkTS:ERROR" "$OUT/webpack.log" || ! grep -q "COMPILE RESULT:SUCCESS" "$OUT/webpack.log"; then
  echo "The compiler did not succeed (above)." >&2
  exit 1
fi
test -s "$OUT/abc/modules.abc" || { echo "No modules.abc was written." >&2; exit 1; }
for page in pages/Main pages/Setup entryability/EntryAbility common/Server common/OfflineStore; do
  grep -qa "entry/src/main/ets/$page" "$OUT/abc/modules.abc" || { echo "modules.abc lacks $page" >&2; exit 1; }
done
echo "Compiled: $OUT/abc/modules.abc ($(wc -c < "$OUT/abc/modules.abc") bytes)"
