// Run by tests/test_notebook_blocks.py: a Formulation's grams, moles,
// equivalents, by-products and scaling, and which pasted sheets are drawn
// as a line over time, in Node.
import assert from 'node:assert/strict';
import { compute, forLibrary, fromLibrary, scale, showMol, signature } from '../../frontend/src/blocks/formulation.js';
import { looksLikeLog } from '../../frontend/src/blocks/sheet.js';

const close = (a, b, tol = 1e-9) => assert.ok(Math.abs(a - b) <= tol * Math.max(1, Math.abs(b)), `${a} ≠ ${b}`);

// Methyl methacrylate weighed, AIBN at 0.01 equiv, DMF by mass; the basis is MMA.
const data = {
  basis: 0,
  components: [
    { name: 'MMA', mw: '100.12', mass: '10.012', unit: 'g', given: 'mass', density: '0.94' },
    { name: 'AIBN', mw: '164.21', eq: '0.01', given: 'eq', unit: 'mg' },
    { name: 'DMF', mw: '73.09', mass: '20', unit: 'g', given: 'mass' },
  ],
};
let { rows, total } = compute(data);
close(rows[0].mol, 0.1);
close(rows[0].eq, 1);
close(rows[0].mL, 10.012 / 0.94);
close(rows[1].mol, 0.001);
close(rows[1].grams, 0.16421);
close(rows[2].eq, (20 / 73.09) / 0.1);
close(total, 10.012 + 0.16421 + 20);
close(rows[2].wt, (20 / total) * 100);

// Purity: 98 % pure means more to weigh for the same moles, fewer moles from the same mass.
data.components[1].purity = '98';
close(compute(data).rows[1].grams, 0.16421 / 0.98);
data.components[2].purity = '50';
close(compute(data).rows[2].mol, 10 / 73.09);

// A row in equivalents follows the basis; without a basis mass it has none.
data.components[0].mass = '5.006';
close(compute(data).rows[1].mol, 0.0005);
data.components[0].mass = '';
assert.ok(Number.isNaN(compute(data).rows[1].grams));

// A mass with no molecular weight still counts in the total, with no moles.
({ rows, total } = compute({ basis: 0, components: [{ name: 'Filler', mass: '2', unit: 'kg', given: 'mass' }] }));
close(total, 2000);
assert.ok(Number.isNaN(rows[0].mol));

// A by-product given off is a negative mass (#170): PET from ethylene glycol
// and terephthalic acid, the water off, two additives without a MW. Its
// moles are still an amount; the total is the net, what the batch weighs.
const pet = {
  basis: 0,
  components: [
    { name: 'EG', mw: '62', mass: '186', unit: 'g', given: 'mass' },
    { name: 'PTA', mw: '166', mass: '332', unit: 'g', given: 'mass' },
    { name: 'Water', mw: '18', mass: '-72', unit: 'g', given: 'mass', density: '1' },
    { name: 'Additive A', mass: '20', unit: 'g', given: 'mass' },
    { name: 'Solvent B', mass: '30', unit: 'g', given: 'mass', density: '0.8' },
  ],
};
let made = compute(pet);
close(made.total, 496);
close(made.input, 568);
close(made.byProducts, 72);
close(made.rows[2].mol, 4);
assert.ok(made.rows[2].byProduct && !made.rows[0].byProduct);
close(made.rows[2].eq, -4 / 3);
close(made.rows[2].wt, (-72 / 496) * 100);
close(made.liquids, 30 / 0.8, 1e-9);   // the water given off is not poured in
// Water given in equivalents keeps the sign: −4/3 equiv. of 3 mol is 72 g off.
pet.components[2] = { name: 'Water', mw: '18', eq: '-1.3333333333333333', given: 'eq', unit: 'g' };
close(compute(pet).rows[2].grams, -72);
close(compute(pet).rows[2].mol, 4);

// Make 1 kg: every row given by mass scales, the basis among them; rows in
// equivalents follow it, so the net comes out at 1000 g.
scale(pet, 1000 / compute(pet).total);
made = compute(pet);
close(made.total, 1000, 1e-5);
close(Number(pet.components[0].mass), 375, 1e-5);
assert.equal(pet.components[2].mass, undefined, 'a row in equivalents keeps no mass of its own');
close(made.rows[2].grams, -72 * 1000 / 496, 1e-5);
// Nothing to scale by: left alone.
const before = JSON.stringify(pet);
scale(pet, 0);
scale(pet, NaN);
assert.equal(JSON.stringify(pet), before);

// Loaded from the library (#170 part B): a copy, without the library's
// kind or any ticks, that remembers where it came from.
const item = { id: 7, name: 'PET', data: { kind: 'formulation', name: '', basis: 0, notes: 'Under N2', components: [
  { name: 'EG', mw: '62', mass: '186', unit: 'g', given: 'mass', done: true },
  { name: 'PTA', mw: '166', mass: '332', unit: 'g', given: 'mass' },
  { name: 'Water', mw: '18', mass: '-72', unit: 'g', given: 'mass' }] } };
const copy = fromLibrary(item);
assert.equal(copy.kind, undefined);
assert.equal(copy.name, 'PET');
assert.ok(copy.components.every((c) => !('done' in c)));
assert.deepEqual([copy.from.id, copy.from.name], [7, 'PET']);
assert.equal(copy.from.sig, signature(copy));
// Made at another size it is the same formulation; another amount, or
// another row, and it has changed.
const bigger = JSON.parse(JSON.stringify(copy));
scale(bigger, 1000 / compute(bigger).total);
assert.equal(signature(bigger), copy.from.sig);
const tweaked = JSON.parse(JSON.stringify(copy));
tweaked.components[1].mass = '340';
assert.notEqual(signature(tweaked), copy.from.sig);
const more = JSON.parse(JSON.stringify(copy));
more.components.push({ name: 'Sb2O3', mw: '291.5', mass: '0.2', unit: 'g', given: 'mass' });
assert.notEqual(signature(more), copy.from.sig);
// Back to the library: its kind again, and nothing of the page's.
const kept = forLibrary({ ...copy, components: copy.components.map((c, i) => (i ? c : { ...c, done: true })) });
assert.equal(kept.kind, 'formulation');
assert.equal(kept.from, undefined);
assert.ok(kept.components.every((c) => !('done' in c)));

assert.equal(showMol(0.1), '100 mmol');
assert.equal(showMol(2.5e-6), '2.5 µmol');

// Logs: time down the first column, readings beside it.
const cols = (...names) => names.map((name) => ({ name, type: 'number' }));
const log = [['0', '25', '1.0'], ['1', '40', '1.2'], ['2', '60', '1.9'], ['3', '80', '2.4'], ['4', '80', '2.5']];
assert.ok(looksLikeLog(cols('Time (min)', 'T (°C)', 'P (bar)'), log));
assert.ok(looksLikeLog(cols('Run', 'T (°C)', 'P (bar)'), log), 'a steadily rising first column');
assert.ok(looksLikeLog(cols('时间', '温度'), [['10:00', '25'], ['10:05', '30'], ['10:10', '41'], ['10:15', '52'], ['10:20', '60']]));
// Groups to compare are not logs, whatever the header says.
const groups = [['Control', '1'], ['Control', '2'], ['Control', '3'], ['Treated', '5'], ['Treated', '6']];
assert.ok(!looksLikeLog(cols('Sample(s)', 'Value'), groups));
assert.ok(!looksLikeLog(cols('Dose', 'Response'), [['10', '1'], ['1', '2'], ['100', '3'], ['5', '4'], ['50', '5']]));
assert.ok(!looksLikeLog(cols('Time', 'Value'), log.slice(0, 4)), 'too short to be a log');
console.log('ok');
