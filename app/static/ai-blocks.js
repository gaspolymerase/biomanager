// What the AI panel draws under a step (app/ai_blocks.py builds them): a
// table, a record's card, numbers, a checklist, bars, a plate, a family, a
// timeline. Each is made to be used: a table sorts by a column and filters,
// a record outlines on the page, a job ticked off goes to the box for the AI.
// BioAiBlocks.render(block, ctx) -> an element; ctx gives t, esc, chip(ref,
// label, href) (the panel's record chip), say(text), copy(text) and
// remember(text) (a promise: keeps a memory).
// Checked in Node: tests/js/ai-blocks.check.mjs.
(function (root) {
  'use strict';

  var SHOWN = 10;            // a table's rows before "Show all"
  var FILTER_FROM = 8;       // a table with this many rows gets a filter
  var GOOD = /^(ok|ready|stock|active|alive|in stock|done|received|available|yes|weaned)$/i;
  var BAD = /^(sick|dead|expired|over|overdue|lost|cancelled|euthanized|euthanised|failed|culled|died|no)$/i;
  var WARN = /^(low|paused|planned|short|warning|near|waiting|ordered|asked|quarantine|pending|due)/i;
  var INFO = /^(breeder|breeding|experiment|holding|stock_?only|male|female)$/i;

  function tone(word) {
    var w = String(word == null ? '' : word).trim();
    if (GOOD.test(w)) { return 'ok'; }
    if (BAD.test(w)) { return 'bad'; }
    if (WARN.test(w)) { return 'warn'; }
    if (INFO.test(w)) { return 'info'; }
    return '';
  }

  function num(v) {
    if (typeof v !== 'number' || !isFinite(v)) { return v == null ? '' : String(v); }
    var abs = Math.abs(v);
    var s = abs >= 1000 ? v.toLocaleString('en-US', { maximumFractionDigits: 0 })
      : (Math.round(v * 100) / 100).toString();
    return s;
  }

  function text(v) {
    if (v == null) { return ''; }
    if (Array.isArray(v)) { return v.map(text).join(', '); }
    if (typeof v === 'object') { return v.label || ''; }
    return typeof v === 'number' ? num(v) : String(v);
  }

  function el(tag, cls, html) {
    var n = document.createElement(tag);
    if (cls) { n.className = cls; }
    if (html != null) { n.innerHTML = html; }
    return n;
  }

  // The frame every block has: its title, a count, its buttons; the title folds it.
  function frame(block, ctx, kind) {
    var box = el('div', 'ai-block');
    box.dataset.type = kind;
    if (block.title || block.count != null) {
      var head = el('div', 'ai-block-head');
      var title = el('button', 'ai-block-title');
      title.type = 'button';
      title.setAttribute('aria-expanded', 'true');
      title.innerHTML = '<span class="ai-block-caret" aria-hidden="true">▾</span><span>' + ctx.esc(ctx.t(block.title || '')) +
        '</span>' + (block.count != null && block.count !== '' ? '<span class="ai-block-count">' + ctx.esc(num(block.count)) + '</span>' : '');
      title.addEventListener('click', function () {
        var shut = box.classList.toggle('ai-block-shut');
        title.setAttribute('aria-expanded', shut ? 'false' : 'true');
      });
      head.appendChild(title);
      head.appendChild(el('span', 'ai-block-tools'));
      box.appendChild(head);
    }
    var body = el('div', 'ai-block-body');
    box.appendChild(body);
    return { box: box, body: body, tools: box.querySelector('.ai-block-tools') };
  }

  function toolButton(f, label, fn) {
    if (!f.tools) { return null; }
    var b = el('button', 'ai-block-btn');
    b.type = 'button';
    b.textContent = label;
    b.addEventListener('click', fn);
    f.tools.appendChild(b);
    return b;
  }

  function pill(word, ctx, toneOf) {
    var w = text(word);
    if (!w) { return ''; }
    var tn = toneOf || tone(w);
    return '<span class="ai-pill"' + (tn ? ' data-tone="' + tn + '"' : '') + '>' + ctx.esc(ctx.t(w)) + '</span>';
  }

  function fill(cell, value, kind, ctx) {
    if (kind === 'record' || (value && typeof value === 'object' && !Array.isArray(value)) ||
        (Array.isArray(value) && value.length && typeof value[0] === 'object')) {
      (Array.isArray(value) ? value : [value]).forEach(function (r) {
        if (r && typeof r === 'object') { cell.appendChild(ctx.chip(r.ref, r.label, r.href)); }
        else if (r != null && r !== '') { cell.appendChild(document.createTextNode(String(r))); }
      });
      return;
    }
    if (kind === 'status') { cell.innerHTML = pill(value, ctx); return; }
    if (kind === 'sex') {
      var s = text(value);
      cell.innerHTML = s === 'F' ? '<span title="' + ctx.esc(ctx.t('Female')) + '">♀</span>'
        : s === 'M' ? '<span title="' + ctx.esc(ctx.t('Male')) + '">♂</span>' : ctx.esc(s);
      return;
    }
    cell.textContent = kind === 'number' ? num(value) : text(value);
  }

  function sortKey(v) {
    if (typeof v === 'number') { return v; }
    var s = text(v);
    var n = /^#?(-?\d+(?:\.\d+)?)$/.exec(s.trim());
    return n ? parseFloat(n[1]) : s.toLowerCase();
  }

  function csv(columns, rows, ctx) {
    function q(s) { s = String(s); return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s; }
    return [columns.map(function (c) { return q(ctx.t(c.label)); }).join(',')].concat(rows.map(function (r) {
      return columns.map(function (c) { return q(text(r[c.key])); }).join(',');
    })).join('\n');
  }

  // ------------------------------------------------------------------ table
  function table(block, ctx) {
    var f = frame(block, ctx, 'table');
    var columns = block.columns || [];
    var rows = (block.rows || []).slice();
    var order = rows.slice();
    var sortBy = null, desc = false, query = '', all = rows.length <= SHOWN + 2;
    var wrap = el('div', 'ai-block-scroll');
    var tbl = el('table', 'ai-grid');
    var thead = el('thead');
    var tr = el('tr');
    columns.forEach(function (c) {
      var th = el('th');
      if (c.kind === 'number') { th.className = 'ai-num'; }
      var b = el('button', 'ai-sort');
      b.type = 'button';
      b.innerHTML = ctx.esc(ctx.t(c.label)) + '<span class="ai-sort-mark" aria-hidden="true"></span>';
      b.title = ctx.t('Sort');
      b.addEventListener('click', function () {
        if (sortBy === c.key) { desc = !desc; } else { sortBy = c.key; desc = c.kind === 'number'; }
        draw();
      });
      th.appendChild(b);
      tr.appendChild(th);
    });
    thead.appendChild(tr);
    tbl.appendChild(thead);
    var tbody = el('tbody');
    tbl.appendChild(tbody);
    wrap.appendChild(tbl);

    var filter = null;
    if (rows.length >= FILTER_FROM) {
      filter = el('input', 'ai-block-filter');
      filter.type = 'search';
      filter.placeholder = ctx.t('Filter');
      filter.setAttribute('aria-label', ctx.t('Filter'));
      filter.addEventListener('input', function () { query = filter.value.trim().toLowerCase(); draw(); });
      f.body.appendChild(filter);
    }
    f.body.appendChild(wrap);
    var foot = el('div', 'ai-block-foot');
    f.body.appendChild(foot);

    function draw() {
      order = rows.filter(function (r) {
        return !query || columns.some(function (c) { return text(r[c.key]).toLowerCase().indexOf(query) >= 0; });
      });
      if (sortBy) {
        order.sort(function (a, b) {
          var x = sortKey(a[sortBy]), y = sortKey(b[sortBy]);
          var r = (typeof x === typeof y) ? (x < y ? -1 : x > y ? 1 : 0) : (typeof x === 'number' ? -1 : 1);
          return desc ? -r : r;
        });
      }
      thead.querySelectorAll('th').forEach(function (th, i) {
        var on = columns[i].key === sortBy;
        th.setAttribute('aria-sort', on ? (desc ? 'descending' : 'ascending') : 'none');
        th.querySelector('.ai-sort-mark').textContent = on ? (desc ? '↓' : '↑') : '';
      });
      tbody.innerHTML = '';
      (all || query ? order : order.slice(0, SHOWN)).forEach(function (r) {
        var row = el('tr');
        columns.forEach(function (c) {
          var td = el('td');
          if (c.kind === 'number') { td.className = 'ai-num'; }
          else if ((c.kind || 'text') === 'text' && text(r[c.key]).length > 28) { td.className = 'ai-long'; }
          fill(td, r[c.key], c.kind, ctx);
          row.appendChild(td);
        });
        tbody.appendChild(row);
      });
      foot.innerHTML = '';
      var hidden = (all || query) ? 0 : Math.max(0, order.length - SHOWN);
      if (hidden) {
        var more = el('button', 'ai-block-more');
        more.type = 'button';
        more.textContent = ctx.t('Show all %(n)s', { n: order.length });
        more.addEventListener('click', function () { all = true; draw(); });
        foot.appendChild(more);
      }
      if (query && !order.length) { foot.appendChild(el('span', 'ai-block-note', ctx.esc(ctx.t('Nothing matches.')))); }
      if (block.more) {
        foot.appendChild(el('span', 'ai-block-note', ctx.esc(ctx.t('%(n)s more not shown: ask for fewer.', { n: block.more }))));
      }
    }
    draw();
    toolButton(f, ctx.t('Copy'), function (e) {
      ctx.copy(csv(columns, order, ctx));
      e.target.textContent = ctx.t('Copied');
      setTimeout(function () { e.target.textContent = ctx.t('Copy'); }, 1400);
    });
    if (block.href) {
      var open = toolButton(f, ctx.t('Open in its sheet'), function () { root.location.assign(block.href); });
      if (open) { open.dataset.href = block.href; }
    }
    return f.box;
  }

  // ------------------------------------------------------------------ the rest
  function stats(block, ctx) {
    var f = frame(block, ctx, 'stats');
    var grid = el('div', 'ai-stats');
    (block.items || []).forEach(function (it) {
      var s = el('div', 'ai-stat');
      if (it.tone) { s.dataset.tone = it.tone; }
      s.innerHTML = '<b>' + ctx.esc(text(it.value)) + '</b><span>' + ctx.esc(ctx.t(it.label || '')) + '</span>' +
        (it.note ? '<small>' + ctx.esc(it.note) + '</small>' : '');
      grid.appendChild(s);
    });
    f.body.appendChild(grid);
    if (block.note) { f.body.appendChild(el('p', 'ai-block-note', ctx.esc(block.note))); }
    return f.box;
  }

  function record(block, ctx) {
    var f = frame(block, ctx, 'record');
    var dl = el('dl', 'ai-fields');
    (block.fields || []).forEach(function (x) {
      var dd = el('dd');
      fill(dd, x.value, x.kind, ctx);
      dl.appendChild(el('dt', '', ctx.esc(ctx.t(x.label || ''))));
      dl.appendChild(dd);
    });
    f.body.appendChild(dl);
    if ((block.chips || []).length) {
      var row = el('div', 'ai-block-chips');
      row.appendChild(el('span', 'ai-block-label', ctx.esc(ctx.t(block.chips_label || 'Records'))));
      block.chips.forEach(function (r) { row.appendChild(ctx.chip(r.ref, r.label, r.href)); });
      f.body.appendChild(row);
    }
    if (block.ref && f.tools) {       // on this page: a chip to outline it there
      var here = ctx.chip(block.ref, '', '');
      if (here.dataset.here === '1') { f.tools.appendChild(here); }
    }
    if (block.href) { toolButton(f, ctx.t('Open'), function () { root.location.assign(block.href); }); }
    return f.box;
  }

  function checklist(block, ctx) {
    var f = frame(block, ctx, 'checklist');
    (block.groups || []).forEach(function (g) {
      if (g.label) {
        var h = el('div', 'ai-check-group', ctx.esc(ctx.t(g.label)));
        if (g.tone) { h.dataset.tone = g.tone; }
        f.body.appendChild(h);
      }
      (g.items || []).forEach(function (it) {
        var row = el('label', 'ai-check');
        var box = el('input');
        box.type = 'checkbox';
        box.title = ctx.t('Done: tell the AI');
        box.addEventListener('change', function () {
          row.classList.toggle('ai-check-done', box.checked);
          if (box.checked && it.say) { ctx.say(it.say); }
        });
        row.appendChild(box);
        var words = el('span', 'ai-check-text');
        words.textContent = it.text || '';
        row.appendChild(words);
        if (it.ref || it.href) { row.appendChild(ctx.chip(it.ref, '', it.href || '')); }
        if (it.note) { row.appendChild(el('span', 'ai-check-note', ctx.esc(it.note))); }
        f.body.appendChild(row);
      });
    });
    return f.box;
  }

  function bars(block, ctx) {
    var f = frame(block, ctx, 'bars');
    var items = block.items || [];
    var max = items.reduce(function (m, it) { return Math.max(m, Math.abs(it.value) || 0); }, 0) || 1;
    var unit = block.unit || '';
    function said(v) { return unit === '%' ? num(v) + '%' : (block.prefix ? unit + num(v) : num(v) + (unit ? ' ' + unit : '')); }
    var list = el('div', 'ai-bars');
    items.forEach(function (it) {
      var row = el('div', 'ai-bar');
      if (it.tone) { row.dataset.tone = it.tone; }
      row.tabIndex = 0;
      row.title = (it.label || '') + ': ' + said(it.value) + (it.note ? ' · ' + it.note : '');
      row.innerHTML = '<span class="ai-bar-label">' + ctx.esc(it.label || '') + '</span>' +
        '<span class="ai-bar-track"><i style="width:' + Math.max(1.5, Math.abs(it.value) / max * 100).toFixed(1) + '%"></i></span>' +
        '<span class="ai-bar-value">' + ctx.esc(said(it.value)) + '</span>';
      list.appendChild(row);
    });
    f.body.appendChild(list);
    return f.box;
  }

  function plate(block, ctx) {
    var f = frame(block, ctx, 'plate');
    var rows = block.rows || 8, cols = block.cols || 12, wells = block.wells || {};
    var vals = Object.keys(wells).map(function (k) { return wells[k]; });
    var lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals);
    var grid = el('div', 'ai-plate');
    grid.style.gridTemplateColumns = '14px repeat(' + cols + ', 1fr)';
    var tip = el('div', 'ai-plate-tip', ctx.esc(ctx.t('Point at a well')));
    grid.appendChild(el('span'));
    for (var c = 1; c <= cols; c++) { grid.appendChild(el('span', 'ai-plate-axis', String(c))); }
    for (var r = 0; r < rows; r++) {
      var letter = String.fromCharCode(65 + r);
      grid.appendChild(el('span', 'ai-plate-axis', letter));
      for (var k = 1; k <= cols; k++) {
        var name = letter + k;
        var w = el('i', 'ai-well');
        if (name in wells) {
          var share = hi > lo ? (wells[name] - lo) / (hi - lo) : 1;
          w.style.setProperty('--fill', (0.12 + share * 0.88).toFixed(2));
          w.dataset.v = '1';
        }
        w.dataset.name = name;
        w.addEventListener('mouseenter', function (e) {
          var n = e.target.dataset.name;
          tip.textContent = n + ': ' + (n in wells ? num(wells[n]) + (block.unit ? ' ' + block.unit : '') : ctx.t('empty'));
        });
        grid.appendChild(w);
      }
    }
    f.body.appendChild(grid);
    var legend = el('div', 'ai-plate-legend', '<span>' + ctx.esc(num(lo)) + '</span><i></i><span>' + ctx.esc(num(hi)) + '</span>');
    f.body.appendChild(legend);
    f.body.appendChild(tip);
    return f.box;
  }

  function family(block, ctx) {
    var f = frame(block, ctx, 'family');
    (block.groups || []).forEach(function (g) {
      var row = el('div', 'ai-family-row');
      row.appendChild(el('span', 'ai-block-label', ctx.esc(ctx.t(g.label || ''))));
      var list = el('div', 'ai-family-items');
      (g.items || []).forEach(function (it) {
        var one = el('span', 'ai-family-item');
        one.appendChild(ctx.chip(it.ref, it.label, it.href));
        if (it.note) { one.appendChild(el('small', '', ctx.esc(it.note))); }
        list.appendChild(one);
      });
      row.appendChild(list);
      f.body.appendChild(row);
    });
    return f.box;
  }

  function timeline(block, ctx) {
    var f = frame(block, ctx, 'timeline');
    var list = el('ol', 'ai-timeline');
    (block.items || []).forEach(function (it) {
      list.appendChild(el('li', '', '<span class="ai-when">' + ctx.esc(it.when || '') +
        (it.who ? ' · ' + ctx.esc(it.who) : '') + '</span><span>' + ctx.esc(it.text || '') + '</span>'));
    });
    f.body.appendChild(list);
    return f.box;
  }

  // Remember this? (the remember tool, app/ai_memory.py): kept only when the
  // person presses Remember; Only now leaves it to this conversation.
  function memory(block, ctx) {
    var box = el('div', 'ai-block ai-memory');
    box.dataset.type = 'memory';
    box.appendChild(el('p', 'ai-memory-ask', ctx.esc(ctx.t('Remember this?'))));
    box.appendChild(el('p', 'ai-memory-text', ctx.esc(block.text || '')));
    var bar = el('div', 'ai-memory-bar');
    var keep = el('button', 'btn btn-primary btn-sm', ctx.esc(ctx.t('Remember')));
    var now = el('button', 'btn btn-sm', ctx.esc(ctx.t('Only now')));
    keep.type = now.type = 'button';
    var said = el('p', 'ai-memory-said');
    said.setAttribute('role', 'status');
    function done(text) { bar.hidden = true; said.textContent = text; }
    keep.addEventListener('click', function () {
      keep.disabled = now.disabled = true;
      Promise.resolve(ctx.remember ? ctx.remember(block.text || '') : null).then(function () {
        done(ctx.t('Remembered. Settings → AI lists what the AI knows about you.'));
      }, function (err) {
        keep.disabled = now.disabled = false;
        said.textContent = err && err.message ? err.message : '';
      });
    });
    now.addEventListener('click', function () { done(ctx.t('Only for this conversation.')); });
    bar.appendChild(keep);
    bar.appendChild(now);
    box.appendChild(bar);
    box.appendChild(said);
    return box;
  }

  var DRAW = { table: table, stats: stats, record: record, checklist: checklist, bars: bars, plate: plate,
               family: family, timeline: timeline, memory: memory };

  root.BioAiBlocks = {
    render: function (block, ctx) {
      var draw = block && DRAW[block.type];
      return draw ? draw(block, ctx) : null;
    },
    tone: tone
  };
})(typeof window !== 'undefined' ? window : globalThis);
