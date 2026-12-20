/* The BioAnalyst page's gate workbench: four real mice from FlowCAP-I's HSCT set, gated in the browser.
   hsct-4-mice.bin holds each mouse's events as Uint16 triples (CD45.1, CD45.2, PI, 0–1023), mouse after mouse,
   unchanged from the FCS files (rounded to whole channels). Move a gate and every mouse is counted again. */
(function () {
  var root = document.querySelector('[data-gb]');
  if (!root) return;
  var zh = /^zh/i.test(document.documentElement.lang);
  var L = zh ? {
    mouse: '小鼠', loading: '正在载入四只小鼠的数据…', failed: '数据没能载入。请刷新页面再试。',
    donor: '供体', host: '受体', live: '活细胞', sep: '：', piBelow: 'PI 低于 ', gate: '门',
    move: '方向键移动，Shift 加方向键改变大小'
  } : {
    mouse: 'Mouse', loading: 'Loading the four mice…', failed: 'The data did not load. Reload the page to try again.',
    donor: 'Donor', host: 'Host', live: 'Live', sep: ': ', piBelow: 'PI below ', gate: 'gate',
    move: 'Arrow keys move it; Shift and an arrow key resize it'
  };
  var MICE = [
    { id: '05', n: 9637, experts: 81.33 },
    { id: '06', n: 9783, experts: 84.40 },
    { id: '09', n: 9780, experts: 19.42 },
    { id: '12', n: 9928, experts: 13.53 }
  ];
  var START = { live: 450, donor: { x0: 450, x1: 1023, y0: 0, y1: 420 }, host: { x0: 0, x1: 400, y0: 560, y1: 1023 } };
  var G = JSON.parse(JSON.stringify(START));
  var sel = 0, ev = null, frame = 0, colours = null;

  var plot = root.querySelector('.gb-plot'), dens = plot.querySelector('canvas');
  var hist = root.querySelector('.gb-pi canvas'), cut = root.querySelector('.gb-cut');
  var title = root.querySelector('[data-gb-title]'), status = root.querySelector('.gb-status');
  var mini = Array.prototype.slice.call(root.querySelectorAll('.gb-mouse'));
  var rows = Array.prototype.slice.call(root.querySelectorAll('.gb-table tbody tr'));
  var gates = {};
  ['donor', 'host'].forEach(function (k) {
    var el = plot.querySelector('[data-gate="' + k + '"]');
    gates[k] = el;
    el.setAttribute('aria-roledescription', L.gate);
    el.setAttribute('aria-description', L.move);
  });

  status.textContent = L.loading;

  function rgb(css) {
    var c = document.createElement('canvas').getContext('2d');
    c.fillStyle = css; c.fillRect(0, 0, 1, 1);
    var d = c.getImageData(0, 0, 1, 1).data;
    return [d[0], d[1], d[2]];
  }
  function readColours() {
    var s = getComputedStyle(document.documentElement);
    colours = { accent: rgb(s.getPropertyValue('--accent').trim()), muted: rgb(s.getPropertyValue('--fg-3').trim()) };
  }

  function inGate(g, x, y) { return x >= g.x0 && x <= g.x1 && y >= g.y0 && y <= g.y1; }

  function count(m) {
    var o = MICE[m].off, n = MICE[m].n, live = 0, donor = 0, host = 0;
    for (var i = 0; i < n; i++) {
      var j = (o + i) * 3, x = ev[j], y = ev[j + 1];
      if (ev[j + 2] >= G.live) continue;
      live++;
      if (inGate(G.donor, x, y)) donor++;
      else if (inGate(G.host, x, y)) host++;
    }
    return { live: live, donor: 100 * donor / live, host: 100 * host / live };
  }

  function density(canvas, m, bins, withGates) {
    var ctx = canvas.getContext('2d'), w = bins, f = 1024 / bins;
    var h = new Uint32Array(w * w), o = MICE[m].off, n = MICE[m].n, max = 0;
    for (var i = 0; i < n; i++) {
      var j = (o + i) * 3;
      if (ev[j + 2] >= G.live) continue;
      var k = (w - 1 - Math.floor(ev[j + 1] / f)) * w + Math.floor(ev[j] / f);
      if (++h[k] > max) max = h[k];
    }
    var img = ctx.createImageData(w, w), a = colours.accent, lm = Math.log(1 + max);
    for (var p = 0; p < h.length; p++) {
      if (!h[p]) continue;
      var t = Math.log(1 + h[p]) / lm;
      img.data[p * 4] = a[0]; img.data[p * 4 + 1] = a[1]; img.data[p * 4 + 2] = a[2];
      img.data[p * 4 + 3] = Math.round(255 * (0.22 + 0.78 * t));
    }
    ctx.putImageData(img, 0, 0);
    if (withGates) {
      ctx.lineWidth = 1; ctx.strokeStyle = 'rgba(' + colours.muted.join(',') + ',0.9)';
      ['donor', 'host'].forEach(function (k) {
        var g = G[k];
        ctx.strokeRect(g.x0 / f + 0.5, (1023 - g.y1) / f + 0.5, (g.x1 - g.x0) / f - 1, (g.y1 - g.y0) / f - 1);
      });
    }
  }

  function pi(m) {
    var ctx = hist.getContext('2d'), W = hist.width, H = hist.height, B = 128, b = new Uint32Array(B), max = 0;
    var o = MICE[m].off, n = MICE[m].n;
    for (var i = 0; i < n; i++) { var k = Math.min(B - 1, ev[(o + i) * 3 + 2] >> 3); if (++b[k] > max) max = b[k]; }
    ctx.clearRect(0, 0, W, H);
    var bw = W / B, a = colours.accent, g = colours.muted;
    for (var q = 0; q < B; q++) {
      var hgt = Math.round((H - 2) * Math.sqrt(b[q] / max));
      var live = q * 8 + 8 <= G.live;
      ctx.fillStyle = live ? 'rgba(' + a.join(',') + ',0.85)' : 'rgba(' + g.join(',') + ',0.45)';
      ctx.fillRect(q * bw, H - hgt, Math.max(1, bw - 0.5), hgt);
    }
  }

  function place() {
    ['donor', 'host'].forEach(function (k) {
      var g = G[k], el = gates[k];
      el.style.left = (g.x0 / 1024 * 100) + '%';
      el.style.width = ((g.x1 - g.x0 + 1) / 1024 * 100) + '%';
      el.style.top = ((1023 - g.y1) / 1024 * 100) + '%';
      el.style.height = ((g.y1 - g.y0 + 1) / 1024 * 100) + '%';
      el.setAttribute('aria-label', (k === 'donor' ? L.donor : L.host) + L.sep + 'CD45.1 ' + g.x0 + '–' + g.x1 + ', CD45.2 ' + g.y0 + '–' + g.y1);
    });
    cut.style.left = (G.live / 1024 * 100) + '%';
    cut.setAttribute('aria-valuenow', G.live);
    cut.setAttribute('aria-valuetext', L.piBelow + G.live);
  }

  function fmt(v) { return v.toFixed(1); }
  function signed(v) { var r = v.toFixed(1); return (v > 0.05 ? '+' : v < -0.05 ? '−' : '±') + r.replace('-', ''); }

  function draw() {
    frame = 0;
    place();
    if (!ev) return;
    density(dens, sel, 256, false);
    pi(sel);
    MICE.forEach(function (m, i) {
      var c = count(i);
      density(mini[i].querySelector('canvas'), i, 128, true);
      mini[i].querySelector('[data-pct]').textContent = fmt(c.donor) + '%';
      mini[i].setAttribute('aria-pressed', i === sel ? 'true' : 'false');
      var td = rows[i].querySelectorAll('td');
      td[0].textContent = fmt(c.donor) + '%';
      td[1].textContent = fmt(m.experts) + '%';
      td[2].textContent = signed(c.donor - m.experts);
      rows[i].classList.toggle('on', i === sel);
      if (i === sel) {
        gates.donor.querySelector('[data-pct]').textContent = fmt(c.donor) + '%';
        gates.host.querySelector('[data-pct]').textContent = fmt(c.host) + '%';
      }
    });
    title.textContent = L.mouse + ' ' + MICE[sel].id;
  }
  function later() { if (!frame) frame = requestAnimationFrame(draw); }

  function pick(i) { sel = i; later(); }
  mini.forEach(function (b, i) { b.addEventListener('click', function () { pick(i); }); });
  rows.forEach(function (r, i) { r.addEventListener('click', function () { pick(i); }); });
  root.querySelector('[data-gb-reset]').addEventListener('click', function () { G = JSON.parse(JSON.stringify(START)); later(); });

  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
  function adjust(g, mode, dx, dy, s) {
    var MIN = 24, r = {};
    for (var k in s) r[k] = s[k];
    if (mode === 'move') {
      var w = s.x1 - s.x0, h = s.y1 - s.y0;
      r.x0 = clamp(s.x0 + dx, 0, 1023 - w); r.x1 = r.x0 + w;
      r.y0 = clamp(s.y0 + dy, 0, 1023 - h); r.y1 = r.y0 + h;
    } else {
      if (mode.indexOf('w') >= 0) r.x0 = clamp(s.x0 + dx, 0, s.x1 - MIN);
      if (mode.indexOf('e') >= 0) r.x1 = clamp(s.x1 + dx, s.x0 + MIN, 1023);
      if (mode.indexOf('s') >= 0) r.y0 = clamp(s.y0 + dy, 0, s.y1 - MIN);
      if (mode.indexOf('n') >= 0) r.y1 = clamp(s.y1 + dy, s.y0 + MIN, 1023);
    }
    for (k in r) g[k] = Math.round(r[k]);
  }

  // Dragging a gate, or one of its corners.
  Object.keys(gates).forEach(function (k) {
    var el = gates[k];
    el.addEventListener('pointerdown', function (e) {
      if (e.button) return;
      e.preventDefault();
      el.focus({ preventScroll: true });
      var mode = (e.target.getAttribute('data-h') || 'move');
      var box = plot.getBoundingClientRect(), s = JSON.parse(JSON.stringify(G[k]));
      var x0 = e.clientX, y0 = e.clientY;
      el.setPointerCapture(e.pointerId);
      el.classList.add('drag');
      function move(m) {
        adjust(G[k], mode, (m.clientX - x0) / box.width * 1024, -(m.clientY - y0) / box.height * 1024, s);
        later();
      }
      function up() {
        el.classList.remove('drag');
        el.removeEventListener('pointermove', move);
        el.removeEventListener('pointerup', up);
        el.removeEventListener('pointercancel', up);
      }
      el.addEventListener('pointermove', move);
      el.addEventListener('pointerup', up);
      el.addEventListener('pointercancel', up);
    });
    el.addEventListener('keydown', function (e) {
      var d = { ArrowLeft: [-16, 0], ArrowRight: [16, 0], ArrowUp: [0, 16], ArrowDown: [0, -16] }[e.key];
      if (!d) return;
      e.preventDefault();
      adjust(G[k], e.shiftKey ? 'ne' : 'move', d[0], d[1], JSON.parse(JSON.stringify(G[k])));
      later();
    });
  });

  // The live gate: a cut on PI.
  var bar = root.querySelector('.gb-pi');
  function setCut(v) { G.live = clamp(Math.round(v), 32, 1023); later(); }
  bar.addEventListener('pointerdown', function (e) {
    if (e.button) return;
    e.preventDefault();
    cut.focus({ preventScroll: true });
    var box = hist.getBoundingClientRect();
    function at(m) { setCut((m.clientX - box.left) / box.width * 1024); }
    at(e);
    bar.setPointerCapture(e.pointerId);
    function up() { bar.removeEventListener('pointermove', at); bar.removeEventListener('pointerup', up); bar.removeEventListener('pointercancel', up); }
    bar.addEventListener('pointermove', at);
    bar.addEventListener('pointerup', up);
    bar.addEventListener('pointercancel', up);
  });
  cut.addEventListener('keydown', function (e) {
    var d = { ArrowLeft: -8, ArrowDown: -8, ArrowRight: 8, ArrowUp: 8, PageDown: -64, PageUp: 64 }[e.key];
    if (!d) return;
    e.preventDefault();
    setCut(G.live + d);
  });

  if (window.matchMedia) {
    var mq = window.matchMedia('(prefers-color-scheme: dark)');
    (mq.addEventListener ? mq.addEventListener.bind(mq, 'change') : mq.addListener.bind(mq))(function () { readColours(); later(); });
  }

  function load() {
    var off = 0;
    MICE.forEach(function (m) { m.off = off; off += m.n; });
    fetch(root.getAttribute('data-gb'))
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.arrayBuffer(); })
      .then(function (buf) {
        ev = new Uint16Array(buf);
        if (ev.length !== off * 3) throw new Error('size');
        readColours();
        root.classList.add('ready');
        status.textContent = '';
        draw();
      })
      .catch(function () { status.textContent = L.failed; });
  }
  place();
  if ('IntersectionObserver' in window) {
    var io = new IntersectionObserver(function (es) {
      if (es.some(function (e) { return e.isIntersecting; })) { io.disconnect(); load(); }
    }, { rootMargin: '600px 0px' });
    io.observe(root);
  } else load();
})();
