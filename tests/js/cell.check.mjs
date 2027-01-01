// Run by tests/test_ai_cell.py: 元胞 (packages/biofamily-ai ui/ai-cell.js), the AI panel's cell, in Node: every
// state, program and event runs, it stays in its dish, and its nucleus is always there to see.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const { createSim, ROLES, REST, THINK, EVENTS } = createRequire(import.meta.url)('../../packages/biofamily-ai/biofamily_ai/ui/ai-cell.js');
let seed = 7;
const random = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
const sim = createSim({ grid: 30, random });
const N = sim.N, S = 100 / N;
const count = (r) => sim.role.reduce((n, x) => n + (x === r ? 1 : 0), 0);
const seen = new Set();

function run(seconds, check) {
  for (let i = 0; i < seconds * 30; i++) {
    sim.step(1 / 30);
    seen.add(sim.doing());
    if (check) { check(); }
  }
}
const inDish = () => {
  for (let q = 0; q < N * N; q++) {
    const r = sim.role[q];
    if (r === ROLES.NONE || r === ROLES.RING) { continue; }
    const x = (q % N + 0.5) * S - 50, y = (Math.floor(q / N) + 0.5) * S - 50;
    assert.ok(Math.hypot(x, y) < 46, `a pixel of role ${r} outside the dish at ${x}, ${y}`);
  }
};
const nucleus = () => assert.ok(count(ROLES.NUC) >= 12, `the nucleus is ${count(ROLES.NUC)} pixels`);

// At rest it breathes and, in a minute, does each of its own things.
run(60, () => { inDish(); nucleus(); });
for (const name of Object.keys(REST)) { assert.ok(seen.has(name), `at rest it never did ${name}`); }
// Thinking, it crawls on adhesion points, and turns round, crosses and searches.
sim.state('think');
run(90, inDish);
for (const name of Object.keys(THINK)) { assert.ok(seen.has(name), `thinking it never did ${name}`); }
assert.ok(count(ROLES.ANC) >= 2, 'crawling, it holds on to the glass');
// Each event plays once it is back at rest, and ends.
sim.state('rest');
for (const name of Object.keys(EVENTS)) {
  sim.event(name);
  run(EVENTS[name] + 2, inDish);
  assert.ok(seen.has(name), `${name} never played`);
}
assert.notEqual(sim.doing(), 'div');
// Something went wrong: it turns red for a while, then not.
sim.event('err');
let reddest = 0;
run(2, () => { reddest = Math.max(reddest, sim.errorTint()); });
assert.ok(reddest > 0.5, 'an error turns it red');
run(3);
assert.ok(sim.errorTint() < 0.05, 'and it recovers');
// An event while thinking: it comes back to rest, plays it, and thinks again.
sim.state('think');
run(4);
sim.event('div');
run(1.5);
assert.equal(sim.doing(), 'div');
run(5);
assert.ok(sim.thinking() > 0.9, 'it went back to thinking');
sim.state('rest');
run(2);
// Pointed at, it reaches that way.
sim.point(0);
run(2, nucleus);
sim.point(null);
// Reduced motion: it only breathes, whatever it is told.
const calm = createSim({ grid: 18, calm: true, random });
calm.state('think');
calm.event('div');
for (let i = 0; i < 300; i++) { calm.step(1 / 30); assert.equal(calm.doing(), 'breathe'); }
console.log('ok');
