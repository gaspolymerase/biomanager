// Run by tests/test_notebook_blocks.py: which rows of a Samples block Store
// sends, and its answer put back on them, in Node.
import assert from 'node:assert/strict';
import { applyStored, defaultSamples, waiting } from '../../frontend/src/blocks/samples.js';

const data = defaultSamples();
assert.equal(data.rows.length, 3);
assert.deepEqual(waiting(data), [], 'empty rows are not sent');
data.rows = [
  { id: '', name: 'PET film', type: 'film' },
  { id: ' ', name: '', type: '' },                       // blank: left out
  { id: 'P-7', name: ' PET powder ', type: 'powder' },
  { id: 'F1', name: 'Done before', type: 'film', stored: { ref: '@samples 3', number: 3, name: 'F1' } },
];
assert.deepEqual(waiting(data), [
  { row: 0, id: '', name: 'PET film', type: 'film' },
  { row: 2, id: 'P-7', name: 'PET powder', type: 'powder' },
]);
// The answer names each record by the block's own row.
applyStored(data, [{ row: 0, ref: '@samples 4', number: 4, name: 'F2', url: '/inventory/samples?open=40' }]);
assert.deepEqual(data.rows[0].stored, { ref: '@samples 4', number: 4, name: 'F2', url: '/inventory/samples?open=40' });
assert.deepEqual(waiting(data).map((r) => r.row), [2], 'a stored row is not sent again');
// Its link is in the block's data, so in the page's Markdown.
assert.match(JSON.stringify(data), /"@samples 4"/);
console.log('ok');
