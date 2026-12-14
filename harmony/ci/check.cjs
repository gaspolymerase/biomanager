// The SDK's ArkTS checker, the one DevEco Studio runs before it builds:
// ArkTS's rules (no any, no untyped object literals, no destructuring...)
// and TypeScript's types, on every .ets and .ts in the module. Exits 1 on
// any error (compile.sh).
// node check.cjs <ets-loader dir> <module dir> <merged module.json> <cache dir>
const fs = require('fs');
const path = require('path');
const [loader, moduleDir, moduleJson, cache] = process.argv.slice(2);
const { etsStandaloneChecker } = require(path.join(loader, 'compile_plugin.js'));

const ets = path.join(moduleDir, 'src', 'main', 'ets');
const files = [];
(function walk(dir) {
  for (const name of fs.readdirSync(dir)) {
    const file = path.join(dir, name);
    if (fs.statSync(file).isDirectory()) walk(file);
    else if (/\.(ets|ts)$/.test(name)) files.push(file);
  }
})(ets);
const entry = {};
files.forEach((file, i) => { entry['f' + i] = file; });

let errors = 0;
const logger = {
  error: (...args) => { errors++; console.log(...args); },
  warn: (...args) => console.log(...args),
  info: () => {},
  debug: () => {},
  getLevel: () => 'info',
};
fs.mkdirSync(cache, { recursive: true });
process.env.compileMode = 'moduleJson';
// As hvigor gives it: the permissions the app asks for, so calls that need
// them pass without a warning.
const permissions = (JSON.parse(fs.readFileSync(moduleJson, 'utf-8')).module.requestPermissions || [])
  .map((p) => p.name);
etsStandaloneChecker(entry, logger, {
  projectPath: ets, aceModuleRoot: ets, modulePath: moduleDir, moduleName: 'entry',
  projectRootPath: path.dirname(moduleDir), aceModuleJsonPath: moduleJson,
  aceModuleBuild: cache, cachePath: cache, buildPath: cache,
  compileMode: 'esmodule', compileSdkVersion: 12, compatibleSdkVersion: 12, minAPIVersion: 12,
  arkTSMode: 'ArkTS', arkTSVersion: '1.1', runtimeOS: 'HarmonyOS', packageManagerType: 'ohpm',
  etsLoaderPath: loader, buildMode: 'Debug', requestPermissions: permissions, resolveModulePaths: [path.join(moduleDir, 'oh_modules')],
});
console.log(`${files.length} files checked, ${errors} error${errors === 1 ? '' : 's'}`);
process.exit(errors ? 1 : 0);
