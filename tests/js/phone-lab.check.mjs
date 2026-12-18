// Run by tests/test_phone_lab.py: a lab on this phone (app/static/offline/lab.js), in Node.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { writeFileSync } from 'node:fs';

const require = createRequire(import.meta.url);
const L = require('../../app/static/offline/lab.js');

const TODAY = '2026-12-18';
let n = 0;
const op = (action, target, fields) => ({ op: 'o' + (++n), made_at: TODAY + 'T09:00:00Z', action, target, fields: fields || {} });
const apply = (lab, action, target, fields) => L.apply(lab, op(action, target, fields), TODAY);
const refused = (lab, action, target, fields, words) => {
  const before = JSON.stringify(lab);
  assert.throws(() => apply(JSON.parse(before), action, target, fields), (e) => e.refused && words.test(e.message));
};
const cage = (lab, number) => lab.cages.find((c) => c.cage_id === number);
const mouse = (lab, number) => lab.mice.find((m) => m.number === number);

// A new lab: mice, the usual purposes, P21 and P28.
const lab = L.empty({ today: TODAY });
assert.equal(lab.kind, 'biomanager-phone-lab');
assert.deepEqual(lab.options.purpose, ['Breeder', 'Breeding', 'Experiment']);
assert.equal(lab.wean_days, 21);
apply(lab, 'lab_settings', null, { lab: 'Bench lab', owner: 'sam', keeps: { mice: true, fish: true, flies: true, worms: false } });
assert.equal(lab.lab, 'Bench lab');
refused(lab, 'lab_settings', null, { keeps: { mice: false, fish: false, flies: false } }, /at least one/);
refused(lab, 'lab_settings', null, { wean_days: 10 }, /between 18 and 60/);

// Racks, and cages in them.
apply(lab, 'rack_new', null, { name: 'Rack A', rows: 4, cols: 6 });
refused(lab, 'rack_new', null, { name: 'rack a' }, /already/);
apply(lab, 'cage_new', null, { cage_id: '101', purpose: 'Breeder', rack: 'Rack A', position: 'b3' });
const c101 = cage(lab, '101');
assert.deepEqual([c101.row, c101.col, c101.owner], [2, 3, 'sam']);
refused(lab, 'cage_new', null, { cage_id: '101' }, /already/);
refused(lab, 'cage_new', null, { cage_id: '102', rack: 'Rack A', position: 'B3' }, /taken/);
refused(lab, 'cage_new', null, { cage_id: '102', rack: 'Rack A', position: 'E1' }, /4 rows and 6 columns/);
refused(lab, 'cage_new', null, { cage_id: '102', rack: 'Rack A', position: 'middle' }, /row letter/);
assert.equal(L.nextCageNumber(lab), '102');

// Mice: numbered, in a cage; a number is never used twice.
apply(lab, 'mouse_new', null, { sex: 'M', born: '2026-09-01', strain: 'C57BL/6J', transgenes: ['Ai14'], cage: '101', status: 'breeder' });
apply(lab, 'mouse_new', null, { number: '7', sex: 'f', born: '2026-09-03', cage: '101' });
assert.deepEqual(lab.mice.map((m) => [m.number, m.sex]), [[1, 'M'], [7, 'F']]);
assert.deepEqual(mouse(lab, 1).transgenes, ['Ai14', '', '', '']);
refused(lab, 'mouse_new', null, { number: '7' }, /#7 already/);
refused(lab, 'mouse_new', null, { sex: 'X' }, /M or F/);
refused(lab, 'mouse_new', null, { born: '2026-02-30' }, /isn't a date/);
apply(lab, 'mouse_change', mouse(lab, 7).id, { ear_tag: 'L1', note: 'calm' });
assert.equal(mouse(lab, 7).ear_tag, 'L1');

// A mating: a Breeding cage with both.
refused(lab, 'mating_new', null, { cage_id: '200', mice: ['1'] }, /at least two/);
refused(lab, 'mating_new', null, { cage_id: '200', mice: ['1', '99'] }, /no mouse #99/);
apply(lab, 'mating_new', null, { cage_id: '200', mice: ['#1', '7'] });
const c200 = cage(lab, '200');
assert.equal(c200.purpose, 'Breeding');
assert.equal(mouse(lab, 7).cage, c200.id);

// Litters only in a Breeding cage; the screens see due days.
refused(lab, 'litter_born', c101.id, { date: '2026-11-20' }, /Only a Breeding cage/);
refused(lab, 'litter_born', c200.id, { date: '2026-12-25' }, /after today/);
apply(lab, 'litter_born', c200.id, { date: '2026-11-20', pups: 7, mother: '#7' });
apply(lab, 'litter_born', c200.id, { date: '2026-11-20' });      // that day's litter is there already
assert.equal(c200.litters.length, 1);
const v = L.view(lab, TODAY);
const seen = v.cages.find((c) => c.cage_id === '200');
assert.equal(seen.breeding, true);
assert.equal(seen.date_give_birth, '2026-11-20');
assert.equal(seen.litters[0].wean_due, '2026-12-11');
assert.equal(seen.litters[0].genotyping_due, '2026-12-18');
assert.deepEqual(v.due.map((d) => [d.what, d.due]), [['wean', '2026-12-11'], ['genotyping', '2026-12-18']]);
assert.equal(v.weaning_due.length, 1);

// Genotyping makes the pups mice, numbered on, sexed as counted.
refused(lab, 'litter_genotyping', c200.id, { males: 30, females: 20 }, /Between 1 and 40/);
const made = apply(lab, 'litter_genotyping', c200.id, { males: 3, females: 2, father: '#1' });
assert.equal(made.mice.length, 5);
const pups = lab.mice.filter((m) => m.litter === made.litter);
assert.deepEqual(pups.map((m) => [m.number, m.sex, m.status, m.born]),
  [[8, 'M', 'geno', '2026-11-20'], [9, 'M', 'geno', '2026-11-20'], [10, 'M', 'geno', '2026-11-20'],
   [11, 'F', 'geno', '2026-11-20'], [12, 'F', 'geno', '2026-11-20']]);
refused(lab, 'litter_genotyping', c200.id, { males: 1, litter: '2026-11-20' }, /genotyped already/);
assert.equal(L.view(lab, TODAY).due.filter((d) => d.what === 'genotyping').length, 0);

// Weaning moves them out by sex, into new or existing cages.
refused(lab, 'wean', c200.id, { males_to: '300' }, /females go to/);
apply(lab, 'wean', c200.id, { males_to: '300', females_to: '101' });
assert.equal(c200.litters.length, 0);
assert.ok(pups.filter((m) => m.sex === 'M').every((m) => m.cage === cage(lab, '300').id));
assert.ok(pups.filter((m) => m.sex === 'F').every((m) => m.cage === c101.id));
assert.equal(lab.litters.find((l) => l.id === made.litter).weaned_on, TODAY);

// Too young: P18 unless early.
apply(lab, 'litter_born', c200.id, { date: '2026-12-10', pups: 4 });
refused(lab, 'wean', c200.id, {}, /8 days old/);
apply(lab, 'wean', c200.id, { early: true });
assert.equal(c200.litters.length, 0);

// Weights, deaths, moves and notes.
apply(lab, 'mouse_weight', mouse(lab, 8).id, { grams: 21.5 });
refused(lab, 'mouse_weight', mouse(lab, 8).id, { grams: 'heavy' }, /between 0.01 and 500/);
apply(lab, 'mice_died', null, { mice: [mouse(lab, 12).id], reason: 'found dead' });
assert.equal(mouse(lab, 12).date_of_death, TODAY);
assert.equal(mouse(lab, 12).note, 'found dead');
apply(lab, 'mice_move', cage(lab, '300').id, { mice: [mouse(lab, 11).id] });
apply(lab, 'note_add', { kind: 'cage', id: c101.id }, { text: 'new bedding' });
assert.equal(c101.notes, 'new bedding');

// Retiring: only an empty cage, and it leaves its rack and the screens.
refused(lab, 'cage_retire', cage(lab, '300').id, {}, /Move or record the mice/);
refused(lab, 'cage_retire', c200.id, {}, /Move or record the mice/);
apply(lab, 'cage_new', null, { cage_id: '400', rack: 'Rack A', position: 'A1' });
apply(lab, 'cage_retire', cage(lab, '400').id, {});
assert.equal(cage(lab, '400').rack, null);
assert.equal(L.view(lab, TODAY).cages.some((c) => c.cage_id === '400'), false);
apply(lab, 'cage_new', null, { cage_id: '400', rack: 'Rack A', position: 'A1' });   // the place and number are free again

// To-dos.
apply(lab, 'task_new', null, { title: 'Order chow', due: '2026-12-20' });
refused(lab, 'task_new', null, { title: ' ' }, /what is to be done/);
apply(lab, 'task_done', lab.tasks[0].id, {});
assert.equal(lab.tasks[0].done, true);

// Tanks and vials.
apply(lab, 'rack_new', null, { kind: 'fish', name: 'System 1', rows: 5, cols: 10 });
apply(lab, 'tank_new', null, { tank_id: 'T1', line: 'casper', count: 20, rack: 'System 1', position: 'A2' });
refused(lab, 'tank_new', null, { tank_id: 't1' }, /already/);
apply(lab, 'tank_change', lab.tanks[0].id, { notes: 'fed' });
apply(lab, 'vial_new', null, { module: 'flies', genotype: 'w1118' });
apply(lab, 'vial_new', null, { module: 'flies', genotype: 'y w; UAS-GFP' });
refused(lab, 'vial_new', null, { module: 'worms', genotype: 'N2' }, /doesn't keep/);
assert.deepEqual(lab.stock_units.map((u) => u.number), [1, 2]);
apply(lab, 'stock_event', lab.stock_units[0].id, { event: 'copy' });
apply(lab, 'stock_event', lab.stock_units[1].id, { event: 'discard' });
assert.equal(lab.stock_units[0].flips, 1);
assert.equal(lab.stock_units[1].active, false);
refused(lab, 'teleport', null, {}, /can't do that/);

// Export sheets: what Import a spreadsheet reads.
const files = Object.fromEntries(L.exportSheets(lab).map((f) => [f.name, f.text]));
assert.deepEqual(Object.keys(files).sort(),
  ['cages.csv', 'fish.csv', 'flies.csv', 'litters.csv', 'mice.csv', 'todos.csv', 'weights.csv'].filter((f) => f !== 'todos.csv').sort());
assert.ok(files['mice.csv'].startsWith('﻿Mouse ID,Custom tag,Strain,Sex,Genotype,'));
const lines = files['mice.csv'].trim().split('\r\n');
assert.equal(lines.length, 1 + lab.mice.length);
assert.match(lines[1], /^1,,C57BL\/6J,M,Ai14,,,,2026-09-01,200,,,,,breeder,sam,,$/);
assert.match(files['mice.csv'], /\r\n8,,,M,,,,,2026-11-20,300,,,,L\d+,geno,sam,,\r\n/);
assert.match(files['fish.csv'], /T1,casper,,20,,alive,,System 1,A2,sam,fed/);
assert.match(files['flies.csv'], /w1118,,2026-12-18,,,sam,No\. 1 on the phone/);
// A cell Excel would take for a formula stays text; commas and quotes are quoted.
const odd = L.empty({ today: TODAY });
L.apply(odd, op('cage_new', null, { cage_id: '1', notes: '=HYPERLINK("x"), "y"' }), TODAY);
assert.match(L.exportSheets(odd).find((f) => f.name === 'cages.csv').text, /"'=HYPERLINK\(""x""\), ""y"""/);

// Back up and Restore.
const copy = L.check(JSON.parse(L.backup(lab, TODAY).text));
assert.deepEqual(copy.mice, lab.mice);
assert.ok(copy.next_id >= lab.next_id);
assert.throws(() => L.check({ kind: 'something else' }), /isn't a backup/);
assert.throws(() => L.check({ kind: 'biomanager-phone-lab', version: 99 }), /newer/);
const fixed = L.check({ kind: 'biomanager-phone-lab', version: 1, mice: [{ id: 41, number: 3 }] });
assert.equal(fixed.next_id, 42);
assert.deepEqual(fixed.cages, []);

// For the import round trip (tests/test_phone_lab.py): the sheets, where it asks.
if (process.argv[2]) writeFileSync(process.argv[2], JSON.stringify(files));
console.log('ok');
