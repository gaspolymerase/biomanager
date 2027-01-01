/* The BioAnalyst page's live window: five analyses on real public data, run in the browser.
   Flow cytometry is gates.js. Here: the window's tabs, and the qPCR, ELISA, survival and single-cell panels.
   qPCR: Yuan et al. 2006, 48 wells (Livak ΔΔCt, as BioAnalyst's relative expression step computes it).
   ELISA: the ELISAtools plate; every fit and concentration was computed by BioAnalyst's own ELISA tool
   (one result with all standards, one with each standard left out), so the page shows the tool's numbers.
   Survival: R's lung data, Kaplan-Meier and the log-rank test computed here.
   Single cell: the BAL lung run's UMAP, cell types and markers, exported from BioAnalyst's recorded steps. */
(function () {
  var win = document.querySelector('.bx');
  if (!win) return;
  var zh = /^zh/i.test(document.documentElement.lang);
  var base = win.getAttribute('data-bx-base') || 'assets/bioanalyst/';
  var L = zh ? {
    loading: '正在载入数据…', failed: '数据没能载入。请刷新页面再试。', reset: '还原',
    well: '孔', sample: '样本', target: '基因', ct: 'Ct', out: '剔除', edits: function (n) { return n ? '改动了 ' + n + ' 个孔' : '没有改动'; },
    fold: 'MT7 在处理组的倍数变化', vsCon: '相对对照组，以 UBQ 校正', ddct: 'ΔΔCt', ci: '95% 置信区间', p: 'p',
    welch: 'Welch t 检验（ΔCt）', con: '对照', tre: '处理', perSample: '每个样本的倍数变化（2^−ΔΔCt）',
    nSamples: function (a, b) { return '对照 ' + a + ' 个、处理 ' + b + ' 个样本'; }, tooFew: '每组至少要留两个样本才能比较。',
    std: '标准品', conc: '浓度 (pg/mL)', od: 'OD', r2: 'R²', range: '定量范围', leaveStd: '点一个标准品把它去掉，曲线重新拟合：',
    all: '全部标准品', below: '低于下限', above: '高于上限', from: '这个数字的来源', wells: '孔',
    meanOd: '平均 OD', onCurve: '按标准曲线换算', inWell: 'pg/mL（孔内）', dil: '稀释倍数', tool: '由 BioAnalyst 的 ELISA 工具计算',
    cvWarn: '重复孔 CV', pick: '点任意一个浓度，看它是怎么算出来的。', samples: '样本', status: '结果',
    groupBy: '分组', sex: '性别', ecog: 'ECOG 评分', age: '年龄', male: '男', female: '女', ecogN: function (k) { return 'ECOG ' + k; },
    ageLo: function (m) { return '≤ ' + m + ' 岁'; }, ageHi: function (m) { return '> ' + m + ' 岁'; },
    days: '天', surv: '生存比例', median: '中位生存', nPat: '例', logrank: 'Log-rank 检验', none: '未达到',
    noData: '缺失', cells: '个细胞', shown: '图中显示', marker: '标记基因', lfc: 'log2 倍数',
    rename: '改名', renamed: '你改过的名字', pickType: '点一个细胞类型，或在图上点一个细胞。', named: 'BioAnalyst 起的名字'
  } : {
    loading: 'Loading the data…', failed: 'The data did not load. Reload the page to try again.', reset: 'Reset',
    well: 'Well', sample: 'Sample', target: 'Target', ct: 'Ct', out: 'Leave out', edits: function (n) { return n ? n + ' well' + (n > 1 ? 's' : '') + ' edited' : 'No edits'; },
    fold: 'MT7 fold change in treated plants', vsCon: 'against control, normalised to UBQ', ddct: 'ΔΔCt', ci: '95% CI', p: 'p',
    welch: "Welch's t-test on ΔCt", con: 'Control', tre: 'Treated', perSample: 'Fold change per sample (2^−ΔΔCt)',
    nSamples: function (a, b) { return a + ' control and ' + b + ' treated samples'; }, tooFew: 'Keep at least two samples in each group to compare them.',
    std: 'Standards', conc: 'Concentration (pg/mL)', od: 'OD', r2: 'R²', range: 'Quantifiable range', leaveStd: 'Press a standard to leave it out; the curve is fitted again:',
    all: 'All standards', below: 'below range', above: 'above range', from: 'Where this number comes from', wells: 'Wells',
    meanOd: 'Mean OD', onCurve: 'Read off the curve', inWell: 'pg/mL in the well', dil: 'Dilution', tool: "Computed by BioAnalyst's ELISA tool",
    cvWarn: 'Replicate CV', pick: 'Press any concentration to see how it was computed.', samples: 'Samples', status: 'Result',
    groupBy: 'Group by', sex: 'Sex', ecog: 'ECOG score', age: 'Age', male: 'Male', female: 'Female', ecogN: function (k) { return 'ECOG ' + k; },
    ageLo: function (m) { return '≤ ' + m + ' years'; }, ageHi: function (m) { return '> ' + m + ' years'; },
    days: 'days', surv: 'Surviving', median: 'Median', nPat: 'patients', logrank: 'Log-rank test', none: 'not reached',
    noData: 'missing', cells: 'cells', shown: 'shown', marker: 'Markers', lfc: 'log2 fold',
    rename: 'Rename', renamed: 'Names you changed', pickType: 'Press a cell type, or a cell on the plot.', named: "BioAnalyst's name"
  };

  // ------------------------------------------------------------------ small helpers
  function $(sel, el) { return (el || document).querySelector(sel); }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function fmt(v, d) { return v == null || !isFinite(v) ? '–' : Number(v).toFixed(d == null ? 2 : d); }
  function sig(v) { if (v == null || !isFinite(v)) return '–'; return Number(Number(v).toPrecision(3)).toLocaleString(zh ? 'zh-CN' : 'en-US'); }
  function whole(v) { return Number(v).toLocaleString(zh ? 'zh-CN' : 'en-US'); }
  function pfmt(p) { return p < 0.001 ? '< 0.001' : p.toFixed(p < 0.01 ? 4 : 3); }
  function getJSON(name) {
    return fetch(base + name).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); });
  }
  function css(name) { return getComputedStyle(win).getPropertyValue(name).trim(); }
  function mean(a) { var s = 0; for (var i = 0; i < a.length; i++) s += a[i]; return s / a.length; }
  function variance(a) { var m = mean(a), s = 0; for (var i = 0; i < a.length; i++) s += (a[i] - m) * (a[i] - m); return s / (a.length - 1); }
  var SVGNS = 'http://www.w3.org/2000/svg';

  // Student's t: the regularised incomplete beta (Numerical Recipes' continued fraction), for p-values and quantiles.
  function lgamma(x) {
    var c = [76.18009172947146, -86.50532032941677, 24.01409824083091, -1.231739572450155, 0.1208650973866179e-2, -0.5395239384953e-5];
    var y = x, t = x + 5.5; t -= (x + 0.5) * Math.log(t); var s = 1.000000000190015;
    for (var j = 0; j < 6; j++) s += c[j] / ++y;
    return -t + Math.log(2.5066282746310005 * s / x);
  }
  function betacf(a, b, x) {
    var qab = a + b, qap = a + 1, qam = a - 1, c = 1, d = 1 - qab * x / qap;
    if (Math.abs(d) < 1e-30) d = 1e-30; d = 1 / d; var h = d;
    for (var m = 1; m <= 200; m++) {
      var m2 = 2 * m, aa = m * (b - m) * x / ((qam + m2) * (a + m2));
      d = 1 + aa * d; if (Math.abs(d) < 1e-30) d = 1e-30; c = 1 + aa / c; if (Math.abs(c) < 1e-30) c = 1e-30; d = 1 / d; h *= d * c;
      aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2));
      d = 1 + aa * d; if (Math.abs(d) < 1e-30) d = 1e-30; c = 1 + aa / c; if (Math.abs(c) < 1e-30) c = 1e-30; d = 1 / d;
      var del = d * c; h *= del; if (Math.abs(del - 1) < 3e-12) break;
    }
    return h;
  }
  function ibeta(a, b, x) {
    if (x <= 0) return 0; if (x >= 1) return 1;
    var bt = Math.exp(lgamma(a + b) - lgamma(a) - lgamma(b) + a * Math.log(x) + b * Math.log(1 - x));
    return x < (a + 1) / (a + b + 2) ? bt * betacf(a, b, x) / a : 1 - bt * betacf(b, a, 1 - x) / b;
  }
  function tTwoSided(t, df) { return ibeta(df / 2, 0.5, df / (df + t * t)); }
  function tQuantile(p, df) { // the t with P(T > t) = p
    var lo = 0, hi = 100;
    for (var i = 0; i < 80; i++) { var mid = (lo + hi) / 2; if (tTwoSided(mid, df) / 2 > p) lo = mid; else hi = mid; }
    return (lo + hi) / 2;
  }
  // chi-square upper tail: the regularised upper incomplete gamma
  function gammaQ(a, x) {
    if (x <= 0) return 1;
    if (x < a + 1) {
      var sum = 1 / a, del = sum, ap = a;
      for (var n = 0; n < 500; n++) { ap++; del *= x / ap; sum += del; if (Math.abs(del) < Math.abs(sum) * 1e-14) break; }
      return 1 - sum * Math.exp(-x + a * Math.log(x) - lgamma(a));
    }
    var b = x + 1 - a, c = 1e30, d = 1 / b, h = d;
    for (var i = 1; i < 500; i++) {
      var an = -i * (i - a); b += 2; d = an * d + b; if (Math.abs(d) < 1e-30) d = 1e-30; c = b + an / c; if (Math.abs(c) < 1e-30) c = 1e-30;
      d = 1 / d; var del2 = d * c; h *= del2; if (Math.abs(del2 - 1) < 1e-14) break;
    }
    return Math.exp(-x + a * Math.log(x) - lgamma(a)) * h;
  }

  // ------------------------------------------------------------------ tabs
  var tabs = Array.prototype.slice.call(win.querySelectorAll('[role="tab"]'));
  var panels = {};
  Array.prototype.forEach.call(win.querySelectorAll('[data-bx-panel]'), function (p) { panels[p.getAttribute('data-bx-panel')] = p; });
  var inits = {}, started = {};
  function show(tab, focus) {
    tabs.forEach(function (t) {
      var on = t === tab;
      t.setAttribute('aria-selected', on ? 'true' : 'false');
      t.tabIndex = on ? 0 : -1;
      panels[t.getAttribute('data-bx')].hidden = !on;
    });
    if (focus) tab.focus();
    var k = tab.getAttribute('data-bx');
    if (!started[k] && inits[k]) { started[k] = true; inits[k](panels[k]); }
    if (redraw[k]) redraw[k]();
  }
  var redraw = {};
  tabs.forEach(function (t, i) {
    t.addEventListener('click', function () { show(t); });
    t.addEventListener('keydown', function (e) {
      var d = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key];
      if (e.key === 'Home') d = -i; if (e.key === 'End') d = tabs.length - 1 - i;
      if (d == null) return;
      e.preventDefault();
      show(tabs[(i + d + tabs.length) % tabs.length], true);
    });
  });

  function loading(p) { var s = $('.bx-status', p); if (s) s.textContent = L.loading; return s; }
  function failed(s) { if (s) s.textContent = L.failed; }

  // ================================================================== qPCR: Yuan 2006
  inits.qpcr = function (p) {
    var status = loading(p), host = $('.bq', p);
    getJSON('qpcr-yuan2006.json').then(function (rows) {
      status.textContent = '';
      var orig = rows.map(function (r) { return { well: r[0], sample: r[1], target: r[2], ct: r[3] }; });
      var W = orig.map(function (r) { return { well: r.well, sample: r.sample, target: r.target, ct: r.ct, out: false }; });
      host.innerHTML =
        '<div class="bq-table" tabindex="0" role="region" aria-label="' + esc(L.well) + '"><table><thead><tr><th scope="col">' + L.well + '</th><th scope="col">' + L.sample +
        '</th><th scope="col">' + L.target + '</th><th scope="col">' + L.ct + '</th><th scope="col">' + L.out + '</th></tr></thead><tbody>' +
        W.map(function (w, i) {
          return '<tr data-i="' + i + '"><th scope="row">' + w.well + '</th><td>' + esc(w.sample) + '</td><td>' + w.target +
            '</td><td><input type="number" step="0.01" min="5" max="45" value="' + w.ct + '" aria-label="' + esc(w.well + ' ' + w.sample + ' ' + w.target + ' Ct') +
            '"></td><td><input type="checkbox" aria-label="' + esc(L.out + ' ' + w.well) + '"></td></tr>';
        }).join('') + '</tbody></table></div>' +
        '<div class="bq-res"><p class="bx-k">' + L.fold + '<small>' + L.vsCon + '</small></p><p class="bx-big" data-q="fold"></p>' +
        '<dl class="bx-dl"><div><dt>' + L.ddct + '</dt><dd data-q="ddct"></dd></div><div><dt>' + L.ci + '</dt><dd data-q="ci"></dd></div><div><dt>' + L.p +
        ' <small>' + L.welch + '</small></dt><dd data-q="p"></dd></div></dl>' +
        '<p class="bx-k">' + L.perSample + '</p><svg class="bq-dots" viewBox="0 0 320 170" role="img" aria-label="' + esc(L.perSample) + '"></svg>' +
        '<p class="bx-foot"><span data-q="edits"></span> · <span data-q="n"></span> <button type="button" class="bx-btn" data-q="reset">' + L.reset + '</button></p></div>';
      var trs = host.querySelectorAll('tbody tr');
      function compute() {
        var ct = {};
        W.forEach(function (w) { if (!w.out && isFinite(w.ct)) ct[w.sample + '|' + w.target] = w.ct; });
        var samples = {}; W.forEach(function (w) { samples[w.sample] = 1; });
        var d = {}; Object.keys(samples).forEach(function (s) {
          var a = ct[s + '|MT7'], b = ct[s + '|UBQ']; if (a != null && b != null) d[s] = a - b;
        });
        var con = [], tre = [];
        Object.keys(d).forEach(function (s) { (/^CON/.test(s) ? con : tre).push(d[s]); });
        var out = { con: con, tre: tre, d: d };
        if (con.length < 2 || tre.length < 2) return out;
        var mc = mean(con), mt = mean(tre), vc = variance(con) / con.length, vt = variance(tre) / tre.length;
        var se = Math.sqrt(vc + vt), df = (vc + vt) * (vc + vt) / (vc * vc / (con.length - 1) + vt * vt / (tre.length - 1));
        var ddct = mt - mc, t = ddct / se, q = tQuantile(0.025, df);
        out.ddct = ddct; out.lo = ddct - q * se; out.hi = ddct + q * se; out.p = tTwoSided(Math.abs(t), df); out.mc = mc;
        return out;
      }
      var acc = css('--accent'), amb = css('--amber') || '#C9771A', ink = css('--fg-3');
      function draw() {
        var r = compute(), n = 0;
        W.forEach(function (w, i) {
          var o = orig[i], ed = w.out || Math.abs(w.ct - o.ct) > 1e-9; if (ed) n++;
          trs[i].classList.toggle('ed', ed); trs[i].classList.toggle('off', w.out);
        });
        $('[data-q="edits"]', host).textContent = L.edits(n);
        $('[data-q="n"]', host).textContent = L.nSamples(r.con.length, r.tre.length);
        var svg = $('.bq-dots', host);
        if (r.ddct == null) {
          $('[data-q="fold"]', host).textContent = '–'; ['ddct', 'ci', 'p'].forEach(function (k) { $('[data-q="' + k + '"]', host).textContent = '–'; });
          svg.innerHTML = '<text x="160" y="90" text-anchor="middle" class="bx-tx">' + esc(L.tooFew) + '</text>'; return;
        }
        $('[data-q="fold"]', host).innerHTML = fmt(Math.pow(2, -r.ddct), 2) + '<span>×</span>';
        $('[data-q="ddct"]', host).textContent = fmt(r.ddct, 3);
        $('[data-q="ci"]', host).textContent = fmt(r.lo, 2) + ' ' + (zh ? '至' : 'to') + ' ' + fmt(r.hi, 2);
        $('[data-q="p"]', host).textContent = pfmt(r.p);
        // dots: fold per sample on a log2 axis from 0.25 to 4
        var y = function (f) { var l = Math.max(-2, Math.min(2, Math.log(f) / Math.LN2)); return 85 - l * 36; };
        var h = '';
        [0.25, 0.5, 1, 2, 4].forEach(function (f) {
          h += '<line x1="44" x2="310" y1="' + y(f) + '" y2="' + y(f) + '" class="' + (f === 1 ? 'bx-ax1' : 'bx-grid') + '"/><text x="38" y="' + (y(f) + 3.5) + '" text-anchor="end" class="bx-tx">' + f + '</text>';
        });
        [[r.con, L.con, 115, ink], [r.tre, L.tre, 245, acc]].forEach(function (g) {
          var v = g[0].map(function (x) { return Math.pow(2, -(x - r.mc)); }).sort(function (a, b) { return a - b; });
          v.forEach(function (f, i) { h += '<circle cx="' + (g[2] - 30 + (i % 6) * 12) + '" cy="' + y(f) + '" r="4.2" fill="' + g[3] + '" fill-opacity=".78"/>'; });
          var m = Math.pow(2, -(mean(g[0]) - r.mc));
          h += '<line x1="' + (g[2] - 42) + '" x2="' + (g[2] + 42) + '" y1="' + y(m) + '" y2="' + y(m) + '" stroke="' + g[3] + '" stroke-width="2.4"/>';
          h += '<text x="' + g[2] + '" y="166" text-anchor="middle" class="bx-tx bx-strong">' + esc(g[1]) + '</text>';
        });
        svg.innerHTML = h;
      }
      host.addEventListener('input', function (e) {
        var tr = e.target.closest('tr'); if (!tr) return; var w = W[+tr.getAttribute('data-i')];
        if (e.target.type === 'number') { var v = parseFloat(e.target.value); if (isFinite(v)) w.ct = v; }
        else w.out = e.target.checked;
        draw();
      });
      $('[data-q="reset"]', host).addEventListener('click', function () {
        W.forEach(function (w, i) { w.ct = orig[i].ct; w.out = false; trs[i].querySelector('input[type="number"]').value = w.ct; trs[i].querySelector('input[type="checkbox"]').checked = false; });
        draw();
      });
      redraw.qpcr = function () { acc = css('--accent'); ink = css('--fg-3'); draw(); };
      draw();
    }).catch(function () { failed(status); });
  };

  // ================================================================== ELISA: the ELISAtools plate
  inits.elisa = function (p) {
    var status = loading(p), host = $('.be', p);
    getJSON('elisa-plate1.json').then(function (D) {
      status.textContent = '';
      var cur = 'all', pick = null;
      var wellsOf = {}; Object.keys(D.layout).forEach(function (w) { (wellsOf[D.layout[w]] = wellsOf[D.layout[w]] || []).push(w); });
      var levels = ['s1', 's2', 's3', 's4', 's5', 's6', 's7'];
      host.innerHTML = '<div class="be-plot"><p class="bx-k" data-e="fitline"></p><svg viewBox="0 0 360 250" class="be-curve" role="img" aria-label="' + esc(L.std) + '"></svg>' +
        '<p class="bx-hint">' + L.leaveStd + '</p><div class="be-levels" role="group" aria-label="' + esc(L.std) + '">' +
        levels.map(function (s) { return '<button type="button" class="bx-chip" data-s="' + s + '" aria-pressed="false">' + s + ' <small>' + sig(D.standards[s]) + '</small></button>'; }).join('') +
        '</div></div><div class="be-side"><div class="be-list" role="region" tabindex="0" aria-label="' + esc(L.samples) + '"><table><thead><tr><th scope="col">' + L.sample + '</th><th scope="col">' + L.meanOd +
        '</th><th scope="col">' + L.conc + '</th></tr></thead><tbody></tbody></table></div><div class="be-trace" aria-live="polite"><p class="bx-hint">' + L.pick + '</p></div></div>';
      var svg = $('.be-curve', host), tbody = $('tbody', host), trace = $('.be-trace', host);
      var X0 = Math.log10(30), X1 = Math.log10(5000), Y1 = 3.0;
      function sx(c) { return 46 + (Math.log10(c) - X0) / (X1 - X0) * 300; }
      function sy(o) { return 220 - Math.max(0, Math.min(Y1, o)) / Y1 * 200; }
      function f4(x, q) { return q.d + (q.a - q.d) / (1 + Math.pow(x / q.c, q.b)); }
      function draw() {
        var V = D.variants[cur], q = V.fit, acc = css('--accent'), ink = css('--fg-3');
        $('[data-e="fitline"]', host).innerHTML = '4PL · ' + L.r2 + ' ' + fmt(q.r2, 3) + ' · ' + L.range + ' ' + sig(V.lloq) + '–' + sig(V.uloq) + ' pg/mL <small>' + L.tool + '</small>';
        var h = '<rect x="' + sx(V.lloq) + '" y="20" width="' + (sx(V.uloq) - sx(V.lloq)) + '" height="200" class="be-range"/>';
        [50, 100, 500, 1000, 5000].forEach(function (c) { h += '<line x1="' + sx(c) + '" x2="' + sx(c) + '" y1="20" y2="220" class="bx-grid"/><text x="' + sx(c) + '" y="236" text-anchor="middle" class="bx-tx">' + c + '</text>'; });
        [0, 1, 2, 3].forEach(function (o) { h += '<text x="38" y="' + (sy(o) + 3.5) + '" text-anchor="end" class="bx-tx">' + o + '</text>'; });
        h += '<text x="196" y="250" text-anchor="middle" class="bx-tx">pg/mL</text><text x="12" y="120" class="bx-tx" transform="rotate(-90 12 120)" text-anchor="middle">OD</text>';
        var d = ''; for (var i = 0; i <= 120; i++) { var x = Math.pow(10, X0 + (X1 - X0) * i / 120), yv = f4(x, q); if (yv > Y1 || yv < 0) continue; d += (d ? 'L' : 'M') + sx(x).toFixed(1) + ' ' + sy(yv).toFixed(1); }
        h += '<path d="' + d + '" fill="none" stroke="' + acc + '" stroke-width="2"/>';
        levels.forEach(function (s) {
          var c = D.standards[s], off = s === cur;
          (wellsOf[s] || []).forEach(function (w) {
            h += '<circle cx="' + sx(c) + '" cy="' + sy(D.od[w]) + '" r="4" class="' + (off ? 'be-off' : 'be-pt') + '" ' + (off ? '' : 'fill="' + ink + '"') + '/>';
          });
        });
        if (pick) {
          var row = V.samples.filter(function (r) { return r.sample === pick; })[0];
          if (row && row.conc != null) { var cw = row.conc / (row.dilution || 1); h += '<path d="M46 ' + sy(row.od_mean) + 'H' + sx(cw) + 'V220" class="be-read" stroke="' + acc + '"/><circle cx="' + sx(cw) + '" cy="' + sy(row.od_mean) + '" r="5" fill="' + acc + '"/>'; }
        }
        svg.innerHTML = h;
        levels.forEach(function (s) { var b = $('[data-s="' + s + '"]', host); b.setAttribute('aria-pressed', s === cur ? 'true' : 'false'); });
        var rows = V.samples.slice().sort(function (a, b) { return (b.conc || -1) - (a.conc || -1) || (a.sample < b.sample ? -1 : 1); });
        tbody.innerHTML = rows.map(function (r) {
          var val = r.conc != null ? sig(r.conc) : (r.status === '<LLOQ' ? L.below : r.status === '>ULOQ' ? L.above : r.status);
          return '<tr' + (r.sample === pick ? ' class="on"' : '') + '><th scope="row">' + esc(r.sample) + '</th><td>' + fmt(r.od_mean, 3) +
            '</td><td><button type="button" class="bx-num' + (r.conc == null ? ' muted' : '') + '" data-pick="' + esc(r.sample) + '">' + esc(val) + '</button></td></tr>';
        }).join('');
        if (pick) explain(V, pick);
      }
      function explain(V, s) {
        var r = V.samples.filter(function (x) { return x.sample === s; })[0]; if (!r) return;
        var ws = (r.wells || '').split(';').filter(Boolean);
        var cw = r.conc != null ? r.conc / (r.dilution || 1) : null;
        trace.innerHTML = '<p class="bx-k">' + L.from + '</p><p class="be-big">' + (r.conc != null ? sig(r.conc) + ' <small>pg/mL</small>' : esc(r.status)) + ' <small>' + esc(s) + '</small></p><ol class="be-steps">' +
          '<li><b>' + L.wells + '</b> ' + ws.map(function (w) { return w + ' <span>' + fmt(D.od[w], 3) + '</span>'; }).join(', ') + '</li>' +
          '<li><b>' + L.meanOd + '</b> ' + fmt(r.od_mean, 4) + (r.cv_pct != null ? ' <span>(' + L.cvWarn + ' ' + fmt(r.cv_pct, 1) + '%)</span>' : '') + '</li>' +
          '<li><b>' + L.onCurve + '</b> ' + (cw != null ? sig(cw) + ' ' + L.inWell : esc(r.status) + ' (' + sig(V.lloq) + '–' + sig(V.uloq) + ')') + '</li>' +
          (cw != null ? '<li><b>× ' + L.dil + '</b> ' + fmt(r.dilution, 0) + ' = ' + sig(r.conc) + ' pg/mL</li>' : '') + '</ol>';
      }
      host.addEventListener('click', function (e) {
        var b = e.target.closest('[data-s]'); if (b) { var s = b.getAttribute('data-s'); cur = cur === s ? 'all' : s; draw(); return; }
        var n = e.target.closest('[data-pick]'); if (n) { pick = n.getAttribute('data-pick'); draw(); }
      });
      redraw.elisa = draw;
      draw();
    }).catch(function () { failed(status); });
  };

  // ================================================================== survival: R's lung data
  inits.surv = function (p) {
    var status = loading(p), host = $('.bs', p);
    getJSON('lung.json').then(function (rows) {
      status.textContent = '';
      var ages = rows.map(function (r) { return r[4]; }).sort(function (a, b) { return a - b; });
      var medAge = ages[Math.floor(ages.length / 2)];
      var by = 'sex';
      host.innerHTML = '<div class="bs-top"><span class="bx-k">' + L.groupBy + '</span><div class="bx-seg" role="group" aria-label="' + esc(L.groupBy) + '">' +
        [['sex', L.sex], ['ecog', L.ecog], ['age', L.age]].map(function (g) { return '<button type="button" data-g="' + g[0] + '" aria-pressed="' + (g[0] === by) + '">' + g[1] + '</button>'; }).join('') +
        '</div></div><svg viewBox="0 0 560 250" class="bs-km" role="img" aria-label="Kaplan-Meier"></svg><div class="bs-legend"></div><p class="bs-test"></p>';
      var svg = $('.bs-km', host);
      function groups() {
        var g = {};
        rows.forEach(function (r) {
          var k;
          if (by === 'sex') k = r[2] === 1 ? L.male : L.female;
          else if (by === 'ecog') { if (r[3] == null) return; k = L.ecogN(r[3] >= 2 ? '2–3' : r[3]); }
          else k = r[4] <= medAge ? L.ageLo(medAge) : L.ageHi(medAge);
          (g[k] = g[k] || []).push({ t: r[0], e: r[1] === 2 ? 1 : 0 });
        });
        return Object.keys(g).sort().map(function (k) { return { name: k, pts: g[k] }; });
      }
      function km(pts) {
        var times = pts.map(function (x) { return x.t; }).filter(function (t, i, a) { return a.indexOf(t) === i; }).sort(function (a, b) { return a - b; });
        var s = 1, out = [{ t: 0, s: 1 }], cens = [], med = null;
        times.forEach(function (t) {
          var n = 0, d = 0, c = 0;
          pts.forEach(function (x) { if (x.t >= t) n++; if (x.t === t) { if (x.e) d++; else c++; } });
          if (d) { s *= 1 - d / n; out.push({ t: t, s: s }); if (med == null && s <= 0.5) med = t; }
          if (c) cens.push({ t: t, s: s });
        });
        return { steps: out, cens: cens, med: med, n: pts.length };
      }
      function logrank(G) { // chi-square with k-1 df, the usual (O-E) V^-1 (O-E) on the first k-1 groups
        var all = []; G.forEach(function (g, gi) { g.pts.forEach(function (x) { all.push({ t: x.t, e: x.e, g: gi }); }); });
        var times = all.filter(function (x) { return x.e; }).map(function (x) { return x.t; }).filter(function (t, i, a) { return a.indexOf(t) === i; }).sort(function (a, b) { return a - b; });
        var k = G.length, O = new Array(k).fill(0), E = new Array(k).fill(0), V = [];
        for (var i = 0; i < k; i++) V.push(new Array(k).fill(0));
        times.forEach(function (t) {
          var n = new Array(k).fill(0), d = new Array(k).fill(0), N = 0, Dt = 0;
          all.forEach(function (x) { if (x.t >= t) { n[x.g]++; N++; } if (x.t === t && x.e) { d[x.g]++; Dt++; } });
          for (var a = 0; a < k; a++) {
            O[a] += d[a]; E[a] += Dt * n[a] / N;
            for (var b = 0; b < k; b++) {
              if (N > 1) V[a][b] += Dt * (n[a] / N) * ((a === b ? 1 : 0) - n[b] / N) * (N - Dt) / (N - 1);
            }
          }
        });
        var m = k - 1, z = []; for (var a2 = 0; a2 < m; a2++) z.push(O[a2] - E[a2]);
        var A = []; for (var r = 0; r < m; r++) A.push(V[r].slice(0, m).concat(z[r])); // solve V x = z by elimination
        for (var c = 0; c < m; c++) {
          var piv = c; for (var r2 = c + 1; r2 < m; r2++) if (Math.abs(A[r2][c]) > Math.abs(A[piv][c])) piv = r2;
          var tmp = A[c]; A[c] = A[piv]; A[piv] = tmp;
          for (var r3 = 0; r3 < m; r3++) if (r3 !== c) { var f = A[r3][c] / A[c][c]; for (var c2 = c; c2 <= m; c2++) A[r3][c2] -= f * A[c][c2]; }
        }
        var chi = 0; for (var j = 0; j < m; j++) chi += z[j] * A[j][m] / A[j][j];
        return { chi: chi, df: m, p: gammaQ(m / 2, chi / 2) };
      }
      var pal = function () { return [css('--accent'), css('--amber') || '#C9771A', css('--fg-2')]; };
      function draw() {
        var G = groups(), cols = pal(), tmax = 1050;
        var sx = function (t) { return 44 + t / tmax * 500; }, sy = function (s) { return 18 + (1 - s) * 200; };
        var h = '';
        [0, 0.25, 0.5, 0.75, 1].forEach(function (s) { h += '<line x1="44" x2="544" y1="' + sy(s) + '" y2="' + sy(s) + '" class="bx-grid"/><text x="38" y="' + (sy(s) + 3.5) + '" text-anchor="end" class="bx-tx">' + Math.round(s * 100) + '%</text>'; });
        [0, 250, 500, 750, 1000].forEach(function (t) { h += '<text x="' + sx(t) + '" y="234" text-anchor="middle" class="bx-tx">' + t + '</text>'; });
        h += '<text x="294" y="248" text-anchor="middle" class="bx-tx">' + L.days + '</text>';
        var leg = '';
        G.forEach(function (g, i) {
          var k = km(g.pts), d = 'M' + sx(0) + ' ' + sy(1), last = 1;
          k.steps.slice(1).forEach(function (st) { d += 'H' + sx(st.t).toFixed(1) + 'V' + sy(st.s).toFixed(1); last = st.s; });
          var tEnd = Math.max.apply(null, g.pts.map(function (x) { return x.t; }));
          d += 'H' + sx(tEnd).toFixed(1);
          h += '<path d="' + d + '" fill="none" stroke="' + cols[i % 3] + '" stroke-width="2"/>';
          k.cens.forEach(function (c) { h += '<line x1="' + sx(c.t) + '" x2="' + sx(c.t) + '" y1="' + (sy(c.s) - 4) + '" y2="' + (sy(c.s) + 4) + '" stroke="' + cols[i % 3] + '" stroke-width="1.4"/>'; });
          leg += '<span><i style="background:' + cols[i % 3] + '"></i>' + esc(g.name) + ' <small>' + g.pts.length + ' ' + L.nPat + ' · ' + L.median + ' ' + (k.med != null ? k.med + ' ' + L.days : L.none) + '</small></span>';
        });
        svg.innerHTML = h;
        $('.bs-legend', host).innerHTML = leg;
        var t = logrank(G);
        $('.bs-test', host).innerHTML = L.logrank + ': χ² = ' + fmt(t.chi, 1) + ', df ' + t.df + ', p ' + (t.p < 0.001 ? '' : '= ') + pfmt(t.p) +
          (by === 'ecog' ? ' <small>(' + rows.filter(function (r) { return r[3] == null; }).length + ' ' + L.noData + ')</small>' : '');
        Array.prototype.forEach.call(host.querySelectorAll('[data-g]'), function (b) { b.setAttribute('aria-pressed', b.getAttribute('data-g') === by ? 'true' : 'false'); });
      }
      host.addEventListener('click', function (e) { var b = e.target.closest('[data-g]'); if (b) { by = b.getAttribute('data-g'); draw(); } });
      redraw.surv = draw;
      draw();
    }).catch(function () { failed(status); });
  };

  // ================================================================== single cell: BAL lung
  inits.sc = function (p) {
    var status = loading(p), host = $('.bc', p);
    getJSON('bal-lung.json').then(function (D) {
      status.textContent = '';
      var PAL = ['#4C78A8', '#E58606', '#54A24B', '#B279A2', '#E45756', '#72B7B2', '#9D755D', '#EECA3B', '#FF9DA6', '#79706E', '#2F4B7C'];
      var names = D.types.slice(), sel = -1;
      host.innerHTML = '<div class="bc-plot"><canvas width="560" height="560" aria-label="UMAP"></canvas></div><div class="bc-side"><p class="bx-k">' +
        whole(D.n_cells) + ' ' + L.cells + ' <small>' + whole(D.n_shown) + ' ' + L.shown + '</small></p><ul class="bc-types" role="listbox" aria-label="cell types">' +
        D.types.map(function (t, i) { return '<li role="option" tabindex="0" aria-selected="false" data-t="' + i + '"><i style="background:' + PAL[i % PAL.length] + '"></i><span>' + esc(t) + '</span><small>' + D.counts[i] + '</small></li>'; }).join('') +
        '</ul><div class="bc-detail" aria-live="polite"><p class="bx-hint">' + L.pickType + '</p></div></div>';
      var cv = $('canvas', host), ctx = cv.getContext('2d');
      var dpr = Math.min(2, window.devicePixelRatio || 1);
      function size() { var w = cv.clientWidth || 400; cv.width = w * dpr; cv.height = w * dpr; }
      function draw() {
        size();
        var w = cv.width, pad = 14 * dpr, s = (w - 2 * pad) / 1000, r = Math.max(1.4, 1.6 * dpr);
        ctx.clearRect(0, 0, w, w);
        var grey = css('--line-strong') || 'rgba(0,0,0,.15)';
        for (var pass = 0; pass < 2; pass++) {
          for (var i = 0; i < D.t.length; i++) {
            var on = sel < 0 || D.t[i] === sel;
            if ((pass === 0) === on && sel >= 0) continue;
            ctx.fillStyle = on ? PAL[D.t[i] % PAL.length] : grey;
            ctx.globalAlpha = on ? 0.85 : 0.5;
            ctx.beginPath(); ctx.arc(pad + D.xy[2 * i] * s, w - pad - D.xy[2 * i + 1] * s, r, 0, 6.283); ctx.fill();
          }
          if (sel < 0) break;
        }
        ctx.globalAlpha = 1;
      }
      function choose(i) {
        sel = sel === i ? -1 : i;
        Array.prototype.forEach.call(host.querySelectorAll('[data-t]'), function (li) { li.setAttribute('aria-selected', +li.getAttribute('data-t') === sel ? 'true' : 'false'); });
        var det = $('.bc-detail', host);
        if (sel < 0) { det.innerHTML = '<p class="bx-hint">' + L.pickType + '</p>'; draw(); return; }
        var t = D.types[sel], m = D.markers[t];
        det.innerHTML = '<p class="bx-k">' + L.marker + ' <small>' + L.lfc + '</small></p><ol class="bc-markers">' + m.map(function (g) { return '<li><b>' + esc(g.gene) + '</b><span>' + fmt(g.lfc, 1) + '</span></li>'; }).join('') +
          '</ol><label class="bc-rename"><span>' + L.rename + '</span><input type="text" value="' + esc(names[sel]) + '" maxlength="60"></label>' +
          (names[sel] !== t ? '<p class="bx-hint">' + L.named + ': ' + esc(t) + '</p>' : '');
        draw();
      }
      host.addEventListener('click', function (e) { var li = e.target.closest('[data-t]'); if (li) choose(+li.getAttribute('data-t')); });
      host.addEventListener('keydown', function (e) { var li = e.target.closest('[data-t]'); if (li && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); choose(+li.getAttribute('data-t')); } });
      host.addEventListener('input', function (e) {
        if (!e.target.closest('.bc-rename') || sel < 0) return;
        names[sel] = e.target.value.trim() || D.types[sel];
        var li = $('[data-t="' + sel + '"] span', host); li.textContent = names[sel];
        $('[data-t="' + sel + '"]', host).classList.toggle('ed', names[sel] !== D.types[sel]);
      });
      cv.addEventListener('click', function (e) {
        var b = cv.getBoundingClientRect(), w = b.width, pad = 14, s = (w - 2 * pad) / 1000;
        var x = (e.clientX - b.left - pad) / s, y = (w - pad - (e.clientY - b.top)) / s, best = -1, bd = 1e9;
        for (var i = 0; i < D.t.length; i++) { var dx = D.xy[2 * i] - x, dy = D.xy[2 * i + 1] - y, dd = dx * dx + dy * dy; if (dd < bd) { bd = dd; best = i; } }
        if (best >= 0 && bd < 900) choose(D.t[best]);
      });
      redraw.sc = draw;
      if (window.ResizeObserver) new ResizeObserver(function () { if (!panels.sc.hidden) draw(); }).observe(cv);
      draw();
    }).catch(function () { failed(status); });
  };

  if (window.matchMedia) {
    var mq = window.matchMedia('(prefers-color-scheme: dark)');
    (mq.addEventListener ? mq.addEventListener.bind(mq, 'change') : mq.addListener.bind(mq))(function () {
      tabs.forEach(function (t) { var k = t.getAttribute('data-bx'); if (!panels[k].hidden && redraw[k]) redraw[k](); });
    });
  }
  var first = tabs.filter(function (t) { return t.getAttribute('aria-selected') === 'true'; })[0] || tabs[0];
  show(first);
})();
