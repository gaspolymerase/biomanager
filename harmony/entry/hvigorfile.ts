import { hapTasks } from '@ohos/hvigor-ohos-plugin';
import * as fs from 'fs';
import * as path from 'path';

// The offline screens, shared with the desktop's relay (app/relay.py) and the
// other phone apps, and their words: copied into rawfile at each build, as
// Gradle copies them into the Android app's assets (OfflineStore.ts).
const repo = path.resolve(__dirname, '..', '..');
const rawfile = path.resolve(__dirname, 'src', 'main', 'resources', 'rawfile');
fs.rmSync(path.join(rawfile, 'offline'), { recursive: true, force: true });
fs.cpSync(path.join(repo, 'app', 'static', 'offline'), path.join(rawfile, 'offline'), { recursive: true });
fs.copyFileSync(path.join(repo, 'app', 'translations', 'zh', 'js-offline.json'), path.join(rawfile, 'js-offline.json'));

export default {
  system: hapTasks,
  plugins: []
}
