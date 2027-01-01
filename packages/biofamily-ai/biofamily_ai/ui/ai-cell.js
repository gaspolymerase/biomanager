/* 元胞, the AI panel's cell (static/ai-panel.js draws it on the button and in
   the panel's title; Settings → AI panel previews its colours).

   A cell in a round glass dish, drawn on a grid of pixels:
     at rest     it breathes, and every second or two does one thing of its
                 own: a filopodium probes, it drinks (pinocytosis) or sends a
                 vesicle out (exocytosis), looks around, stretches, ruffles its
                 membrane, or streams its cytoplasm;
     thinking    it crawls along the glass on adhesion points (the front puts
                 out pseudopods and new adhesions, the rear lets go and pulls
                 in), and now and then turns round, crosses the dish, or
                 searches with filopodia;
     events      it engulfs (a message sent), divides (a proposal arrived) or
                 blebs and turns red (something went wrong).
   With reduced motion asked for, it only breathes.

   createSim(options) is the cell itself, with no drawing (tests/js run it in
   Node); mount(canvas, options) draws one on a canvas and keeps it moving. */
(function (root) {
  'use strict';

  const TAU = Math.PI * 2, C = 50, RG = 45, R0 = 32, OUT = RG - 1.3, WD = RG - 1.3 - R0 * 0.92;
  // Colours, by role: membrane, nucleus, nucleolus, organelles, adhesions,
  // food and vesicles. The first is the default (Settings → AI panel).
  const PALETTES = {
    fl: { name: 'Fluorescence', bg: '#07090C', mem: '#8BD450', nuc: '#3FA7FF', nl: '#0E4F8A', org: '#FF5A5F', anc: '#F5F749', food: '#F5F749' },
    ink: { name: 'Ink night', bg: '#141729', mem: '#A9BEFF', nuc: '#FFD166', nl: '#D9700F', org: '#7EE0C3', anc: '#FF7AA8', food: '#7EE0C3' },
    lab: { name: 'Lab white', bg: '#F3EFE6', mem: '#2B2D42', nuc: '#E4572E', nl: '#7A230C', org: '#3A86FF', anc: '#E4572E', food: '#3A86FF' },
    gr: { name: 'Original green', bg: '#1D9E75', mem: '#FFFFFF', nuc: '#FFD166', nl: '#A35F00', org: '#CFF5E7', anc: '#FFD166', food: '#FFD166' },
    co: { name: 'Coral night', bg: '#2A1A1F', mem: '#FF9E80', nuc: '#8FE3FF', nl: '#1F6E8C', org: '#FFD6A5', anc: '#FFE066', food: '#FFE066' }
  };
  const ERR = '#FF4D4D';
  const REST = { filo: 2.2, pino: 2.6, exo: 2.8, glance: 2.2, stretch: 2.6, ruffle: 2.4, stream: 3 };
  const THINK = { crawl: 5, reverse: 2.6, cross: 4.4, search: 3.4 };
  const EVENTS = { phago: 2.6, div: 3.2, err: 2.6 };
  // Roles a pixel can have (what it is drawn as).
  const NONE = 0, RING = 1, CYTO = 2, ORG = 3, NUC = 4, NL = 5, MEM = 6, FOOD = 7, ANC = 8;
  const ORGANELLES = [{ u: -0.7, v: 0.45, t: 'm' }, { u: 0.6, v: -0.4, t: 'm' }, { u: 0.15, v: 0.75, t: 'v' },
    { u: 0.85, v: 0.15, t: 'v' }, { u: -0.35, v: -0.7, t: 'v' }, { u: -0.8, v: -0.15, t: 'v' },
    { u: 0.45, v: 0.5, t: 'm' }, { u: -0.5, v: 0.8, t: 'v' }];

  const hash = (i, s) => { const x = Math.sin(i * 127.1 + s * 311.7) * 43758.5453; return (x - Math.floor(x)) * 2 - 1; };
  const nz = (s, t) => { const i = Math.floor(t), f = t - i, u = f * f * (3 - 2 * f); return hash(i, s) * (1 - u) + hash(i + 1, s) * u; };
  const ad = (a, b) => { const d = ((a - b) % TAU + TAU) % TAU; return d > Math.PI ? d - TAU : d; };
  const pod = (th, ph, h, w) => h * Math.exp(-Math.pow(ad(th, ph) / w, 2));
  const L = (a, b, k) => a + (b - a) * k;
  const E = (x) => (x <= 0 ? 0 : x >= 1 ? 1 : x * x * (3 - 2 * x));
  const CL = (x) => (x < 0 ? 0 : x > 1 ? 1 : x);
  const wallPos = (a) => [C + WD * Math.cos(a), C + WD * Math.sin(a)];
  const memb = (t, amp) => {
    const c = [];
    for (let n = 2; n <= 5; n++) {
      c.push([n, nz(n * 3.1, t * 0.32) * 0.065 / (n - 1) * amp, nz(n * 7.7 + 1, t * 0.32) * 0.065 / (n - 1) * amp]);
    }
    return (th) => c.reduce((s, [n, a, b]) => s + a * Math.cos(n * th) + b * Math.sin(n * th), 0);
  };

  function createSim(options) {
    const opt = options || {};
    const N = opt.grid || 30, S = 100 / N, calm = !!opt.calm, spd = opt.speed || 2;
    const rand = opt.random || Math.random;
    const role = new Uint8Array(N * N), alp = new Float32Array(N * N);
    let want = 0, k = 0, tn = 0, t = 0, act = null, pending = null, ec = 0, oa = 0, thinkCalm = false;
    let rp = { type: null, u: 0, dur: 1, a: 0 }, rgap = 0.6, lastR = null;
    let tp = { type: 'crawl', u: 0, dur: THINK.crawl }, lastT = 'crawl';
    const hover = { on: false, a: 0, h: 0 }, filo = { a: 0, l: 2 };
    const cr = { r: -3.0, sp: 1.7, d: 1, sym: 0, anc: [-2.88, -2.55, -2.22, -1.89, -1.56], foot: [], flash: [], ph: 0,
                 ret: null, pods: [], podT: 0 };
    const rest = { nx: C, ny: C, vx: 0, vy: 0 };
    const pick = (list) => list[Math.floor(rand() * list.length)];

    const put = (i, j, r, a) => { if (i < 0 || j < 0 || i >= N || j >= N) { return; } const q = j * N + i; role[q] = r; alp[q] = a; };
    const cellOf = (x, y) => [Math.floor(x / S), Math.floor(y / S)];
    const mark = (x, y, r, a) => { const [i, j] = cellOf(x, y); put(i, j, r, a); };
    const front = () => cr.r + cr.d * cr.sp;

    function T(s) {
      const a = 26 * Math.pow(Math.max(0, Math.sin(Math.PI * Math.pow(s, 0.75))), 0.6) * (1 - 0.36 * s);
      const b = 21 * Math.pow(Math.max(0, Math.sin(Math.PI * s)), 0.6);
      let v = L(a, b, cr.sym) * (1 + 0.07 * nz(77, s * 3 + tn * 0.8));
      for (const p of cr.pods) { v += (1 - cr.sym) * p.h * Math.sin(Math.PI * p.l) * Math.exp(-Math.pow((s - p.s) / 0.055, 2)); }
      return v;
    }

    // Crawling: the front advances in bursts, a new adhesion forms behind it,
    // and once the cell is stretched the rearmost lets go and the tail snaps in.
    function crawl(dt, g, cv) {
      if (g <= 0) { return 0; }
      cr.ph += dt * 2.2 * spd * g;
      const pulse = Math.pow(Math.max(0, Math.sin(cr.ph)), 1.3);
      cr.sp += dt * (0.1 + 0.45 * pulse) * spd * g * cv;
      const f = front(), last = cr.anc[cr.anc.length - 1];
      if ((f - last) * cr.d > 0.3) { cr.anc.push(f - cr.d * 0.05); cr.flash.push({ a: f - cr.d * 0.05, l: 1 }); }
      if (cr.ret === null && cr.sp > 1.85 && cr.anc.length > 2) {
        cr.anc.shift();
        cr.foot.push({ a: cr.r + cr.d * 0.05, l: 1 });
        cr.ret = cr.anc[0] - cr.d * 0.1;
      }
      if (cr.ret !== null) {
        const nr = cr.r + (cr.ret - cr.r) * Math.min(1, dt * 5 * spd);
        cr.sp -= (nr - cr.r) * cr.d;
        cr.r = nr;
        if (Math.abs(cr.ret - cr.r) < 0.01) { cr.ret = null; }
      }
      cr.podT -= dt * spd * g;
      if (cr.podT <= 0 && cv > 0.5 && cr.sym < 0.3) {
        cr.pods.push({ s: 0.76 + 0.18 * rand(), l: 0, h: 4.5 + 4.5 * rand() });
        cr.podT = 0.4 + 0.5 * rand();
      }
      cr.pods.forEach((p) => { p.l += dt * spd * g / 1.3; });
      cr.pods = cr.pods.filter((p) => p.l < 1);
      cr.foot.forEach((p) => { p.l -= dt * 0.6 * spd; });
      cr.foot = cr.foot.filter((p) => p.l > 0);
      cr.flash.forEach((p) => { p.l -= dt * 1.8 * spd; });
      cr.flash = cr.flash.filter((p) => p.l > 0);
      return pulse * cv;
    }

    // What it does next, at rest and while thinking.
    function schedule(dt, want) {
      if (k > 0.9 && want) {
        tp.u += dt * (spd / 2) / tp.dur;
        if (tp.type === 'reverse') {
          cr.sym = tp.u < 0.42 ? E(tp.u / 0.42) : 1 - E((tp.u - 0.45) / 0.55);
          if (!tp.swapped && tp.u >= 0.42) {
            tp.swapped = true;
            cr.r = front(); cr.d = -cr.d; cr.anc.reverse(); cr.ret = null; cr.pods = [];
          }
        }
        if (tp.type === 'cross' && !tp.shifted && tp.u >= 0.25) {
          tp.shifted = true;
          const dl = tp.a2 - tp.a1;
          cr.r += dl; cr.anc = cr.anc.map((a) => a + dl); cr.foot = []; cr.flash = []; cr.pods = []; cr.ret = null;
        }
        if (tp.u >= 1) {
          if (tp.type === 'reverse') { cr.sym = 0; }
          const next = lastT === 'crawl' ? pick(['crawl', 'reverse', 'cross', 'search', 'search', 'reverse']) : 'crawl';
          lastT = next;
          tp = { type: next, u: 0, dur: THINK[next] };
          if (next === 'cross') {
            const mid = cr.r + cr.d * cr.sp / 2;
            tp.a1 = mid; tp.a2 = mid + Math.PI + (rand() - 0.5) * 1.2;
          }
        }
      } else if (!want && tp.type !== 'crawl') {
        cr.sym = 0; tp = { type: 'crawl', u: 0, dur: THINK.crawl };
      }
      if (calm) { return; }
      if (k < 0.1 && !act && !want) {
        if (rp.type) {
          rp.u += dt / rp.dur;
          if (rp.u >= 1) { rp.type = null; rgap = 0.5 + 1.1 * rand(); }
        } else {
          rgap -= dt;
          if (rgap <= 0) {
            const next = pick(Object.keys(REST).filter((x) => x !== lastR));
            lastR = next;
            rp = { type: next, u: 0, dur: REST[next], a: rand() * TAU };
            if (next === 'filo') { filo.a = rp.a; filo.l = 0; }
          }
        }
      } else if (k >= 0.1) {
        rp.type = null;
      }
    }

    function build(dt) {
      role.fill(NONE);
      const cv = tp.type === 'crawl' ? 1 : tp.type === 'search' ? 0.12 : 0;
      const mc = tp.type === 'cross' ? (tp.u < 0.25 ? 1 - E(tp.u / 0.25) : tp.u < 0.75 ? 0 : E((tp.u - 0.75) / 0.25)) : 1;
      const mv = E(k / 0.45), m = E((k - 0.35) / 0.65) * mc;
      const pulse = crawl(dt, E((k - 0.35) / 0.65), cv) || 0;
      for (let j = 0; j < N; j++) {
        for (let i = 0; i < N; i++) {
          const r = Math.hypot((i + 0.5) * S - C, (j + 0.5) * S - C);
          if (r > RG + 0.4 && r < RG + 2.6) { put(i, j, RING, 0.16); }
        }
      }
      const sp = cr.sp, thMid = cr.r + cr.d * sp / 2, mb = memb(tn, L(calm ? 0.5 : 1, 0.5, m));
      let think = wallPos(thMid), travel = null;
      if (tp.type === 'cross' && k > 0.5) {
        const w = E((tp.u - 0.25) / 0.5), p1 = wallPos(tp.a1), p2 = wallPos(tp.a2);
        if (tp.u < 0.25) { think = p1; } else {
          think = [L(p1[0], p2[0], w), L(p1[1], p2[1], w)];
          travel = { dir: Math.atan2(p2[1] - p1[1], p2[0] - p1[0]), h: Math.sin(Math.PI * w) };
        }
      }
      const restC = [C + nz(11, tn * 0.25), C + nz(12, tn * 0.25)];
      const rc = [L(restC[0], think[0], mv), L(restC[1], think[1], mv)];
      hover.h += ((hover.on && k < 0.5 ? 1 : 0) - hover.h) * 0.08;
      const ru = rp.type ? rp.u : 0, bell = Math.sin(Math.PI * ru), ra = rp.a;
      oa += dt * (0.12 + (rp.type === 'stream' ? 1.9 * bell : 0));
      let R = R0, c = 0, blebs = [], arms = null, food = null, ves = null, nOff = [0, 0], str = 0;
      if (rp.type === 'glance') { nOff = [4.5 * bell * Math.cos(ra), 4.5 * bell * Math.sin(ra)]; }
      if (rp.type === 'stretch') { str = 0.13 * bell; }
      if (rp.type === 'pino' && ru > 0.3) {
        const rr = L(R - 3.5, R * 0.3, E((ru - 0.3) / 0.6));
        ves = { x: rc[0] + rr * Math.cos(ra), y: rc[1] + rr * Math.sin(ra), a: 1 - E((ru - 0.85) / 0.15) };
      }
      if (rp.type === 'exo') {
        if (ru < 0.55) {
          const rr = L(R * 0.3, R - 2.5, E(ru / 0.55));
          ves = { x: rc[0] + rr * Math.cos(ra), y: rc[1] + rr * Math.sin(ra), a: 1 };
        } else {
          const rr = L(R + 1.5, RG - 2, E((ru - 0.55) / 0.45));
          ves = { x: rc[0] + rr * Math.cos(ra), y: rc[1] + rr * Math.sin(ra), a: 1 - E((ru - 0.72) / 0.28), out: true };
        }
      }
      if (act && act.type === 'err') {
        const u = act.u;
        c = u < 0.25 ? E(u / 0.25) : 1 - E((u - 0.6) / 0.4);
        R = R0 * (1 - 0.2 * c);
        blebs = [0, 1, 2].map((n) => {
          const a = act.a + n * 2.1, b = 4.8 * Math.sin(Math.PI * CL((u - 0.1 - n * 0.1) / 0.5));
          return { x: rc[0] + (R + 1.5) * Math.cos(a), y: rc[1] + (R + 1.5) * Math.sin(a), r: b };
        });
      }
      ec += (c - ec) * 0.3;
      if (act && act.type === 'phago') {
        const u = act.u, a = act.a;
        const st = [C + (RG - 2.5) * Math.cos(a), C + (RG - 2.5) * Math.sin(a)];
        const tg = [rc[0] + R * 0.42 * Math.cos(a), rc[1] + R * 0.42 * Math.sin(a)];
        const tr = E(u / 0.5);
        let fx = L(st[0], tg[0], tr), fy = L(st[1], tg[1], tr), sz = 2.9;
        if (u > 0.5) {
          const w = E((u - 0.5) / 0.45);
          fx = L(tg[0], rest.nx, w * 0.6); fy = L(tg[1], rest.ny, w * 0.6); sz = 2.9 * (1 - E((u - 0.6) / 0.38));
        }
        food = { x: fx, y: fy, s: sz, inside: u > 0.46 };
        arms = { a, h: 8.5 * E((u - 0.05) / 0.35) * (1 - E((u - 0.5) / 0.25)), sp: 0.5 - 0.42 * E((u - 0.22) / 0.26) };
      }
      filo.l += dt / 1.7;
      const bump = (th) => {
        let v = 0;
        if (hover.h > 0.01) { v += pod(th, hover.a, 6 * hover.h, 0.32); }
        if (arms) { v += pod(th, arms.a - arms.sp, arms.h, 0.24) + pod(th, arms.a + arms.sp, arms.h, 0.24); }
        if (c > 0) { v += c * 1.4 * Math.sin(17 * th + 40 * t); }
        if (rp.type === 'pino') { v -= 4 * Math.sin(Math.PI * CL(ru / 0.5)) * pod(th, ra, 1, 0.22); }
        if (rp.type === 'exo') { v += 2.6 * Math.sin(Math.PI * CL((ru - 0.38) / 0.32)) * pod(th, ra, 1, 0.25); }
        if (rp.type === 'glance') { v += 2.8 * bell * pod(th, ra, 1, 0.42); }
        if (rp.type === 'ruffle') { v += 1.7 * bell * Math.sin(9 * th - 12 * t); }
        if (travel) { v += pod(th, travel.dir, 8 * travel.h, 0.45) - pod(th, travel.dir + Math.PI, 2.5 * travel.h, 0.5); }
        return v;
      };
      const fRound = (x, y) => {
        const dx = x - rc[0], dy = y - rc[1], th = Math.atan2(dy, dx);
        return R * (1 + mb(th) + str * Math.cos(2 * (th - ra))) + bump(th) - Math.hypot(dx, dy);
      };
      const fCrawl = (x, y) => {
        const dx = x - C, dy = y - C, rho = Math.hypot(dx, dy), s = ad(Math.atan2(dy, dx), cr.r) * cr.d / sp;
        if (s < 0 || s > 1) { return -3; }
        const tt = T(s);
        return Math.min(rho - (OUT - tt), OUT - rho);
      };
      const nRound = () => {
        const tx = rc[0] + 3 * nz(21, tn * 0.3) + hover.h * 3 * Math.cos(hover.a) + nOff[0];
        const ty = rc[1] + 3 * nz(22, tn * 0.3) + hover.h * 3 * Math.sin(hover.a) + nOff[1];
        rest.vx = (rest.vx + (tx - rest.nx) * 0.04) * 0.86; rest.vy = (rest.vy + (ty - rest.ny) * 0.04) * 0.86;
        rest.nx += rest.vx; rest.ny += rest.vy;
        const nr = 11.6 * (1 - 0.18 * c);
        return { x: rest.nx, y: rest.ny, rx: nr * (1 + str * 0.9), ry: nr * (1 - str * 0.6), rot: ra };
      };
      const bodies = [];
      if (act && act.type === 'div') {
        const u = act.u, B = R0 * 0.93, ca = Math.cos(-0.65), sa = Math.sin(-0.65);
        nRound();
        if (u < 0.52) {
          const A = B * E(u / 0.5), nr = L(11.6, 8.2, E(u / 0.45));
          bodies.push({ alpha: 1, main: true,
            inside: (x, y) => {
              const dx = x - rc[0], dy = y - rc[1], X = dx * ca + dy * sa, Y = -dx * sa + dy * ca;
              const b = B * (1 + 0.5 * mb(Math.atan2(dy, dx)));
              return ((X - A) ** 2 + Y * Y) * ((X + A) ** 2 + Y * Y) <= b ** 4 && Math.hypot(x - C, y - C) < RG - 1;
            },
            nucs: [{ x: rc[0] - A * 0.72 * ca, y: rc[1] - A * 0.72 * sa, rx: nr, ry: nr, rot: 0 },
              { x: rc[0] + A * 0.72 * ca, y: rc[1] + A * 0.72 * sa, rx: nr, ry: nr, rot: 0 }] });
        } else {
          const w = E((u - 0.52) / 0.48), grow = E((u - 0.62) / 0.38);
          const c1 = [L(rc[0] - 0.72 * B * ca, rc[0], w), L(rc[1] - 0.72 * B * sa, rc[1], w)], r1 = L(0.7 * B, R0, grow);
          const c2 = [rc[0] + 0.72 * B * ca + ca * 18 * w, rc[1] + 0.72 * B * sa + sa * 18 * w], r2 = 0.7 * B * (1 - 0.35 * w);
          const circ = (cc, rr) => (x, y) => Math.hypot(x - C, y - C) < RG - 1 &&
            Math.hypot(x - cc[0], y - cc[1]) <= rr * (1 + 0.6 * mb(Math.atan2(y - cc[1], x - cc[0])));
          bodies.push({ alpha: 1, main: true, inside: circ(c1, r1), nucs: [{ x: c1[0], y: c1[1], rx: L(8.2, 11.6, grow), ry: L(8.2, 11.6, grow), rot: 0 }] });
          bodies.push({ alpha: 1 - E((u - 0.68) / 0.32), inside: circ(c2, r2), nucs: [{ x: c2[0], y: c2[1], rx: 8.2 * (1 - 0.3 * w), ry: 8.2 * (1 - 0.3 * w), rot: 0 }] });
        }
      } else {
        const nr = nRound();
        let nucs = [nr];
        if (m > 0) {
          const sN = L(0.38, 0.5, cr.sym), phn = cr.r + cr.d * sN * sp, tN = T(sN), rn = OUT - tN * 0.5;
          const ncr = { x: C + rn * Math.cos(phn), y: C + rn * Math.sin(phn), rx: 11.6 * (1 + 0.1 * pulse), ry: Math.min(8.8, tN * 0.4), rot: phn + Math.PI / 2 };
          nucs = [{ x: L(nr.x, ncr.x, m), y: L(nr.y, ncr.y, m), rx: L(nr.rx, ncr.rx, m), ry: L(nr.ry, ncr.ry, m), rot: m > 0.5 ? ncr.rot : nr.rot }];
        }
        bodies.push({ alpha: 1, main: true, nucs, inside: (x, y) => {
          if (Math.hypot(x - C, y - C) > RG - 1) { return false; }
          const f = m >= 1 ? fCrawl(x, y) : m > 0 ? L(fRound(x, y), fCrawl(x, y), m) : fRound(x, y);
          if (f > 0) { return true; }
          for (const b of blebs) { if (b.r > 0.3 && Math.hypot(x - b.x, y - b.y) < b.r) { return true; } }
          return false;
        } });
      }
      const inNuc = (x, y, n) => {
        const cs = Math.cos(-n.rot), sn = Math.sin(-n.rot), dx = x - n.x, dy = y - n.y;
        const u = dx * cs - dy * sn, v = dx * sn + dy * cs;
        return (u / n.rx) ** 2 + (v / n.ry) ** 2 <= 1;
      };
      for (const b of bodies) {
        const ins = new Uint8Array(N * N);
        for (let j = 0; j < N; j++) { for (let i = 0; i < N; i++) { ins[j * N + i] = b.inside((i + 0.5) * S, (j + 0.5) * S) ? 1 : 0; } }
        for (let j = 0; j < N; j++) {
          for (let i = 0; i < N; i++) {
            const q = j * N + i;
            if (!ins[q]) { continue; }
            const x = (i + 0.5) * S, y = (j + 0.5) * S;
            if (!i || !j || i === N - 1 || j === N - 1 || !ins[q - 1] || !ins[q + 1] || !ins[q - N] || !ins[q + N]) {
              put(i, j, MEM, b.alpha); continue;
            }
            put(i, j, CYTO, 0.2 * b.alpha);
            for (const n of b.nucs) {
              if (!inNuc(x, y, n)) { continue; }
              put(i, j, NUC, b.alpha);
              const sc = n.rx / 11.6;
              if (Math.hypot(x - n.x - 2.3 * sc * nz(31, tn * 0.2), y - n.y - 2.3 * sc * nz(32, tn * 0.2)) < 2.9 * sc + S * 0.25) {
                put(i, j, NL, b.alpha);
              } else if (Math.hypot(x - n.x + 3.6 * sc * nz(41, tn * 0.15), y - n.y - 3 * sc * nz(42, tn * 0.15)) < 1.5) {
                put(i, j, NL, 0.5 * b.alpha);
              }
            }
          }
        }
        if (b.main && !(act && act.type === 'div')) {
          ORGANELLES.forEach((o, ix) => {
            const jx = 0.07 * nz(50 + ix, tn * 0.3), jy = 0.07 * nz(60 + ix, tn * 0.3);
            let x = rc[0] + R * 0.66 * ((o.u + jx) * Math.cos(oa) - (o.v + jy) * 0.85 * Math.sin(oa));
            let y = rc[1] + R * 0.66 * ((o.u + jx) * Math.sin(oa) + (o.v + jy) * 0.85 * Math.cos(oa));
            if (m > 0) {
              const s = 0.55 + 0.38 * o.u, ph = cr.r + cr.d * s * sp, dp = OUT - T(s) * (0.5 + 0.3 * o.v);
              x = L(x, C + dp * Math.cos(ph), m); y = L(y, C + dp * Math.sin(ph), m);
            }
            const [ci, cj] = cellOf(x, y), q = cj * N + ci;
            if (ci < 0 || cj < 0 || ci >= N || cj >= N || role[q] !== CYTO) { return; }
            put(ci, cj, ORG, 0.85);
            if (o.t === 'm') {
              const or = oa + ix + 0.6 * nz(70 + ix, tn * 0.3);
              for (const st of [1, 2]) {
                const [di, dj] = cellOf(x + st * S * Math.cos(or), y + st * S * Math.sin(or)), q2 = dj * N + di;
                if (di >= 0 && dj >= 0 && di < N && dj < N && role[q2] === CYTO) { put(di, dj, ORG, 0.85); }
              }
            }
          });
        }
      }
      if (m > 0.4) {
        const g = E((m - 0.4) / 0.6);
        for (const a of cr.anc) { mark(C + (OUT - 0.6) * Math.cos(a), C + (OUT - 0.6) * Math.sin(a), ANC, g); }
        for (const p of cr.flash) { mark(C + (OUT - 2.6) * Math.cos(p.a), C + (OUT - 2.6) * Math.sin(p.a), ANC, p.l * g); }
        for (const p of cr.foot) { mark(C + (OUT - 0.6) * Math.cos(p.a), C + (OUT - 0.6) * Math.sin(p.a), MEM, p.l * 0.7 * g); }
        if (cv > 0.5) {
          const len = 7 * (0.55 + 0.45 * Math.sin(cr.ph * 0.7)), rr = OUT - 1.8, f = front();
          for (let d = 0; d < len; d += S * 0.5) { const a = f + cr.d * d / rr; mark(C + rr * Math.cos(a), C + rr * Math.sin(a), MEM, g); }
        }
        if (tp.type === 'search' && k > 0.5) {
          for (let n = 0; n < 5; n++) {
            const si = 0.16 + 0.17 * n, ln = 10 * Math.max(0, Math.sin(Math.PI * CL(tp.u * 1.5 - n * 0.11)));
            const ph = cr.r + cr.d * si * sp, r0 = OUT - T(si);
            for (let d = 0; d < ln; d += S * 0.5) {
              const a = ph + 0.035 * Math.sin(d * 0.6 + t * 4 + n), rr = r0 - d;
              mark(C + rr * Math.cos(a), C + rr * Math.sin(a), MEM, g);
            }
          }
        }
      }
      if (filo.l < 1 && k < 0.2 && (!act || act.type === 'phago')) {
        const len = 4.5 * Math.sin(Math.PI * filo.l), a = filo.a, base = R * (1 + mb(a)) + bump(a);
        for (let d = 0; d < len; d += S * 0.5) {
          const bend = 0.05 * Math.sin(d * 0.5 + t * 3);
          const x = rc[0] + (base + d) * Math.cos(a + bend), y = rc[1] + (base + d) * Math.sin(a + bend);
          if (Math.hypot(x - C, y - C) < RG - 1) { mark(x, y, MEM, 1); }
        }
      }
      if (ves && ves.a > 0) {
        const [i, j] = cellOf(ves.x, ves.y);
        put(i, j, FOOD, ves.a);
        if (!ves.out) {
          for (const [di, dj] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
            const ii = i + di, jj = j + dj, q = jj * N + ii;
            if (ii >= 0 && jj >= 0 && ii < N && jj < N && role[q] === CYTO) { put(ii, jj, MEM, 0.45 * ves.a); }
          }
        }
      }
      if (food) {
        for (let j = 0; j < N; j++) {
          for (let i = 0; i < N; i++) {
            const d = Math.hypot((i + 0.5) * S - food.x, (j + 0.5) * S - food.y);
            if (food.inside && d > food.s + 0.9 && d < food.s + 2.2 && food.s > 0.5) { put(i, j, MEM, 0.7); }
            if (d < food.s + 0.3 && food.s > 0.2) { put(i, j, FOOD, 1); }
          }
        }
      }
    }

    return {
      N, role, alpha: alp,
      /** Advance by dt seconds and fill role/alpha for this moment. */
      step(dt) {
        dt = Math.min(0.05, Math.max(0, dt));
        t += dt;
        // An event plays from rest: thinking waits for it, then goes on.
        const goal = act || pending ? 0 : want;
        k += (goal - k) * Math.min(1, dt * 3);
        if (Math.abs(k - goal) < 0.002) { k = goal; }
        tn += dt * L(1, 0.6 + 0.4 * spd, k) * (thinkCalm ? 1.6 : 1);
        if (pending && k < 0.04) {
          act = { type: pending, u: 0, dur: EVENTS[pending], a: rand() * TAU };
          pending = null; rp.type = null;
        }
        if (act) { act.u += dt / act.dur; if (act.u >= 1) { act = null; rgap = 0.8; } }
        schedule(dt, goal);
        build(dt);
      },
      /** 'rest' or 'think'. With reduced motion asked for, thinking is a faster breath. */
      state(s) { want = s === 'think' && !calm ? 1 : 0; thinkCalm = calm && s === 'think'; },
      /** 'phago' (a message sent), 'div' (a proposal arrived), 'err' (something went wrong). */
      event(type) { if (!calm && EVENTS[type]) { pending = type; } },
      /** Reach towards a direction (radians), or stop (null). */
      point(a) { hover.on = a !== null && a !== undefined; if (hover.on) { hover.a = a; } },
      /** Where its nucleus is (for pointing from it). */
      nucleus() { return [rest.nx, rest.ny]; },
      /** What it is doing now, for tests and for a label. */
      doing() { return act ? act.type : k > 0.5 ? tp.type : rp.type || 'breathe'; },
      thinking() { return k; },
      errorTint() { return ec; }
    };
  }

  const rgb = (h) => { const n = parseInt(h.slice(1), 16); return [n >> 16, (n >> 8) & 255, n & 255]; };
  const mix = (a, b, k) => { const x = rgb(a), y = rgb(b); return 'rgb(' + x.map((v, i) => Math.round(v + (y[i] - v) * k)).join(',') + ')'; };

  function draw(canvas, sim, paletteKey) {
    const ctx = canvas.getContext && canvas.getContext('2d');
    if (!ctx) { return; }
    const P = PALETTES[paletteKey] || PALETTES.fl;
    const dpr = (root.devicePixelRatio || 1), px = canvas.clientWidth || 52, size = Math.max(8, Math.round(px * dpr));
    if (canvas.width !== size) { canvas.width = size; canvas.height = size; }
    const N = sim.N, cell = size / N, gap = cell >= 3 ? cell * 0.14 : 0, tint = sim.errorTint();
    const mem = tint > 0.01 ? mix(P.mem, ERR, tint) : P.mem;
    const colours = [null, P.mem, P.mem, P.org, P.nuc, P.nl, mem, P.food, P.anc];
    ctx.globalAlpha = 1;
    ctx.fillStyle = P.bg;
    ctx.fillRect(0, 0, size, size);
    for (let q = 0; q < N * N; q++) {
      const r = sim.role[q];
      if (!r) { continue; }
      ctx.globalAlpha = sim.alpha[q];
      ctx.fillStyle = colours[r];
      ctx.fillRect((q % N) * cell + gap / 2, Math.floor(q / N) * cell + gap / 2, cell - gap, cell - gap);
    }
    ctx.globalAlpha = 1;
  }

  /** A cell on `canvas`, moving at about 30 frames a second while it is shown.
      options: palette, grid, calm (reduced motion; default: the system's). */
  function mount(canvas, options) {
    const opt = options || {};
    const calm = opt.calm !== undefined ? opt.calm
      : !!(root.matchMedia && root.matchMedia('(prefers-reduced-motion: reduce)').matches);
    const sim = createSim({ grid: opt.grid, calm });
    let palette = opt.palette in PALETTES ? opt.palette : 'fl';
    let running = true, raf = 0, last = 0, acc = 0;
    function frame(now) {
      raf = 0;
      if (!running) { return; }
      const dt = last ? (now - last) / 1000 : 0;
      last = now;
      acc += dt;
      if (acc >= 1 / 30 || !dt) { sim.step(acc || 1 / 30); acc = 0; draw(canvas, sim, palette); }
      raf = root.requestAnimationFrame(frame);
    }
    sim.step(0.03);
    draw(canvas, sim, palette);
    if (root.requestAnimationFrame) { raf = root.requestAnimationFrame(frame); }
    return {
      sim,
      state: (s) => sim.state(s),
      event: (e) => sim.event(e),
      point: (a) => sim.point(a),
      palette(key) { if (key in PALETTES) { palette = key; draw(canvas, sim, palette); } },
      pause() { running = false; if (raf) { root.cancelAnimationFrame(raf); raf = 0; } },
      resume() { if (!running) { running = true; last = 0; raf = root.requestAnimationFrame(frame); } },
      /** Point from the nucleus towards a spot on the canvas (client coordinates). */
      pointAt(clientX, clientY) {
        const box = canvas.getBoundingClientRect(), n = sim.nucleus();
        const x = (clientX - box.left) / box.width * 100, y = (clientY - box.top) / box.height * 100;
        sim.point(Math.atan2(y - n[1], x - n[0]));
      }
    };
  }

  const api = { mount, createSim, draw, PALETTES, REST, THINK, EVENTS, ROLES: { NONE, RING, CYTO, ORG, NUC, NL, MEM, FOOD, ANC } };
  if (typeof module !== 'undefined' && module.exports) { module.exports = api; }
  root.BioCell = api;
})(typeof window !== 'undefined' ? window : globalThis);
