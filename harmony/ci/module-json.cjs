// app.json5 and entry's module.json5 as one module.json, as hvigor merges
// them before the resource compiler reads them (compile.sh).
// node module-json.cjs <ets-loader dir> <harmony dir> <out file>
const fs = require('fs');
const path = require('path');
const [loader, harmony, out] = process.argv.slice(2);
const JSON5 = require(path.join(loader, 'node_modules', 'json5'));
const read = (file) => JSON5.parse(fs.readFileSync(path.join(harmony, file), 'utf-8'));

const app = read('AppScope/app.json5').app;
const mod = read('entry/src/main/module.json5').module;
const product = read('build-profile.json5').app.products[0];
const api = Number(/\((\d+)\)/.exec(product.compatibleSdkVersion)[1]);
Object.assign(app, { minAPIVersion: api, targetAPIVersion: api, apiReleaseType: 'Release', debug: true });
Object.assign(mod, { packageName: mod.name, virtualMachine: 'ark', compileMode: 'esmodule', dependencies: [] });
fs.mkdirSync(path.dirname(out), { recursive: true });
fs.writeFileSync(out, JSON.stringify({ app, module: mod }, null, 2), 'utf-8');
