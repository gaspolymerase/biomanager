// Run by tests/test_ai_panel.py: how the AI panel (app/static/ai-panel.js) shows a reply.
// rich() is taken from the file as it is and run with BioHtml's escape.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const src = readFileSync(new URL('../../app/static/ai-panel.js', import.meta.url), 'utf8');
const start = src.indexOf('  function rich(text) {');
const end = src.indexOf('\n  }\n', start) + 4;
assert.ok(start > 0 && end > start, 'rich() is in ai-panel.js');
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const rich = new Function('esc', src.slice(start, end) + '\nreturn rich;')(esc);

// A table with a header row.
const table = rich('Cage 106 holds 3 mice:\n| Mouse | Sex |\n|---|:--:|\n| 15 | F |\n| 16 | F |\nAll females.');
assert.equal(table,
  '<p>Cage 106 holds 3 mice:</p>' +
  '<div class="ai-table"><table><thead><tr><th>Mouse</th><th>Sex</th></tr></thead>' +
  '<tbody><tr><td>15</td><td>F</td></tr><tr><td>16</td><td>F</td></tr></tbody></table></div>' +
  '<p>All females.</p>');
// No separator: every row is a body row.
assert.match(rich('| a | b |\n| c | d |'), /^<div class="ai-table"><table><tbody><tr><td>a<\/td>/);
// Headings, lists, bold and code; and everything escaped.
assert.equal(rich('## Due today\n- **#15** weigh\n- `cage 106`'),
  '<p class="ai-h">Due today</p><ul><li><strong>#15</strong> weigh</li><li><code>cage 106</code></li></ul>');
assert.equal(rich('| <b>x</b> |'), '<div class="ai-table"><table><tbody><tr><td>&lt;b&gt;x&lt;/b&gt;</td></tr></tbody></table></div>');
// A list right after a table ends the table.
assert.match(rich('| a |\n- b'), /<\/table><\/div><ul><li>b<\/li><\/ul>$/);
console.log('ai-text: ok');
