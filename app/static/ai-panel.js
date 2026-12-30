/* The AI panel (app/ai_*.py): the button in the bottom-right corner, the panel
   it opens on the right, and the outlines on the page around records the AI
   reads. Drawn only where base.html includes this script (ai_panel_shown).

   The panel stays open, and goes on following a running answer, from page
   to page: whether it is open and its width are kept in this browser
   (localStorage), the conversation on the server (/ai/state).

   The feed (/ai/conversations/<id>/events?since=) is read every POLL_MS
   while an answer runs; its events are app/ai_feed.py's.

   History lists the person's past conversations (/ai/conversations), to open
   again, keep, or delete; one not kept goes 90 days after its last message
   (app/ai_history.py).

   Photos and files go with a message: the + button, dropped on the panel, or
   pasted. Each shows in the composer first (a photo as a picture, larger on a
   click), then is kept as one of the person's captures (POST /ai/attachments)
   and named with the words (attachments), so the AI reads it (get_capture). A
   photo is made a JPEG here, no longer than PHOTO_SIDE: the window's browser
   opens an iPhone's HEIC, which a lab server can't. */
(function () {
  'use strict';

  var POLL_MS = 400;
  var OPEN_KEY = 'biomanager:ai-open';
  var WIDTH_KEY = 'biomanager:ai-width';
  var PHOTO_SIDE = 2000;                  // a photo's longer side, as it is sent (handwriting stays legible)
  var KEEP_AS_IS = 4 * 1024 * 1024;       // a PNG, GIF or WebP up to this, and no larger than PHOTO_SIDE, goes as it is
  var FILE_MAX = 20 * 1024 * 1024;        // app/captures.py MAX_FILE
  var FILES_MAX = 10;                     // app/ai_routes.py MAX_ATTACHMENTS
  var t = window.t || function (s, v) {
    return v ? s.replace(/%\((\w+)\)[sd]/g, function (m, k) { return k in v ? v[k] : m; }) : s;
  };
  var me = document.currentScript;
  var sprite = (me && me.getAttribute('data-sprite')) || '/static/icons.svg';
  // 元胞, the panel's cell (static/ai-cell.js), in the person's own colours.
  var cellPalette = (me && me.getAttribute('data-cell')) || 'fl';
  var cells = { fab: null, head: null };
  // Its name: Cyto in English (cyto-, of the cell), 元胞 in Chinese.
  var NAME = t('Cyto');
  function eachCell(fn) { [cells.fab, cells.head].forEach(function (c) { if (c) { fn(c); } }); }

  var state = { conv: null, seq: 0, running: false, polling: null, model: null, reply: null, steps: {}, labels: {},
                revise: null, history: false, files: [] };
  var el = {};

  // ------------------------------------------------------------------ helpers
  function icon(name) {
    return '<svg class="icon" aria-hidden="true"><use href="' + sprite + '#' + name + '"></use></svg>';
  }
  var esc = window.BioHtml.escape;     // static/html.js, loaded before every page script
  // A reply as paragraphs, lists, headings and tables: **bold**, *italic*,
  // `code`, "- " and "1. " items, "## " headings, "| a | b |" rows (a "|---|"
  // line under the first makes it the header; a column of numbers is set
  // right). Escaped first. Checked in Node: tests/js/ai-text.check.mjs.
  function rich(text) {
    var out = [], list = null, table = null;
    var NUMBER = /^[-+−]?[$€£¥]?\d[\d,.]*\s*(%|[a-zA-Zµ°]{1,3})?$/;
    function cells(row) {
      return row.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(function (c) { return c.trim(); });
    }
    function flush() {
      if (list) { out.push('<' + list.tag + '>' + list.items.join('') + '</' + list.tag + '>'); list = null; }
      if (table) {
        var width = Math.max.apply(null, [table.head ? table.head.length : 0].concat(table.rows.map(function (r) { return r.length; })));
        var right = [];
        for (var i = 0; i < width; i++) {
          var filled = table.rows.map(function (r) { return r[i] || ''; }).filter(function (c) { return c && c !== '—' && c !== '-'; });
          right.push(filled.length > 0 && filled.every(function (c) { return NUMBER.test(c); }));
        }
        function cell(tag, c, i) { return '<' + tag + (right[i] ? ' class="ai-num"' : '') + '>' + c + '</' + tag + '>'; }
        var head = table.head ? '<thead><tr>' + table.head.map(function (c, i) { return cell('th', c, i); }).join('') + '</tr></thead>' : '';
        var body = table.rows.map(function (r) {
          return '<tr>' + r.map(function (c, i) { return cell('td', c, i); }).join('') + '</tr>';
        }).join('');
        out.push('<div class="ai-table"><table>' + head + '<tbody>' + body + '</tbody></table></div>');
        table = null;
      }
    }
    esc(text).split(/\n/).forEach(function (line) {
      var inline = line.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
        .replace(/(^|[^*\w])\*([^*\s](?:[^*]*[^*\s])?)\*(?![*\w])/g, '$1<em>$2</em>')
        .replace(/`([^`]+)`/g, '<code>$1</code>');
      if (/^\s*\|.*\|\s*$/.test(inline)) {
        if (list) { flush(); }
        if (/^\s*\|(\s*:?-{2,}:?\s*\|)+\s*$/.test(inline)) {
          if (table && !table.head && table.rows.length === 1) { table.head = table.rows.pop(); }
          return;
        }
        if (!table) { table = { head: null, rows: [] }; }
        table.rows.push(cells(inline));
        return;
      }
      var item = /^\s*(?:([-*•])|\d+[.)])\s+(.*)$/.exec(inline);
      if (item) {
        var tag = item[1] ? 'ul' : 'ol';
        if (table || (list && list.tag !== tag)) { flush(); }
        if (!list) { list = { tag: tag, items: [] }; }
        list.items.push('<li>' + item[2] + '</li>');
        return;
      }
      flush();
      var heading = /^\s*#{1,6}\s+(.*)$/.exec(inline);
      if (heading) { out.push('<p class="ai-h">' + heading[1] + '</p>'); return; }
      if (inline.trim()) { out.push('<p>' + inline + '</p>'); }
    });
    flush();
    return out.join('');
  }
  function api(method, url, body) {
    return fetch(url, {
      method: method,
      credentials: 'same-origin',
      headers: body ? { 'Content-Type': 'application/json', 'Accept': 'application/json' } : { 'Accept': 'application/json' },
      body: body ? JSON.stringify(body) : undefined
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (data) {
        if (!r.ok) { throw new Error(data.error || t('The server answered %(code)s.', { code: r.status })); }
        return data;
      });
    });
  }
  function pageContext() {
    var title = (document.title || '').replace(/\s*·\s*BioManager\s*$/, '');
    return { path: location.pathname + location.search, title: title };
  }

  // ------------------------------------------------------------------ building it
  function build() {
    var fab = document.createElement('button');
    fab.type = 'button';
    fab.className = 'ai-fab';
    fab.setAttribute('aria-label', t('Cyto (⌘J)'));
    fab.title = t('Cyto (⌘J)');
    fab.innerHTML = window.BioCell ? '<canvas aria-hidden="true"></canvas>' : icon('sparkle');
    fab.addEventListener('click', toggle);
    document.body.appendChild(fab);
    el.fab = fab;

    var panel = document.createElement('aside');
    panel.className = 'ai-panel';
    panel.setAttribute('aria-label', NAME);
    panel.innerHTML =
      '<div class="ai-resize" aria-hidden="true"></div>' +
      '<header class="ai-head">' +
        '<h2>' + (window.BioCell ? '<canvas class="ai-head-cell" aria-hidden="true"></canvas>' : icon('sparkle')) +
          esc(NAME) + '</h2>' +
        '<button type="button" class="ai-icon-btn" data-ai="history" aria-pressed="false" title="' + esc(t('History')) + '">' + icon('history') + '</button>' +
        '<button type="button" class="ai-icon-btn" data-ai="new" title="' + esc(t('New conversation')) + '">' + icon('plus') + '</button>' +
        '<a class="ai-icon-btn" data-ai="gear" href="/settings#ai" title="' + esc(t('Model: Settings → AI panel')) + '">' + icon('settings') + '</a>' +
        '<button type="button" class="ai-icon-btn" data-ai="close" title="' + esc(t('Close (⌘J)')) + '">' + icon('close') + '</button>' +
      '</header>' +
      '<div class="ai-setup" hidden><p></p><a class="ai-send" href="/settings#ai">' + esc(t('Choose a model')) + '</a></div>' +
      '<div class="ai-log" aria-live="polite"></div>' +
      '<div class="ai-history" hidden></div>' +
      // A long conversation: its earlier part goes to the model as a summary (app/ai_context.py).
      '<div class="ai-long" hidden><span>' + esc(t('This conversation is long: the AI now reads a summary of its earlier part.')) +
        '</span><button type="button">' + esc(t('New conversation')) + '</button></div>' +
      '<div class="ai-status" hidden><span class="ai-status-text"></span><button type="button" class="ai-stop">' + esc(t('Stop')) + '</button></div>' +
      '<form class="ai-compose">' +
        // The model and how hard it thinks: a menu over the box, opened from its chip.
        '<div class="ai-pick" role="dialog" aria-label="' + esc(t('Model and effort')) + '" hidden>' +
          '<ul class="ai-pick-list" role="radiogroup" aria-label="' + esc(t('Your models, in order')) + '" hidden></ul>' +
          '<input class="ai-pick-find" type="search" autocomplete="off" spellcheck="false" placeholder="' +
            esc(t('Find a model')) + '" hidden>' +
          '<div class="ai-pick-models" role="radiogroup" aria-label="' + esc(t('Model')) + '"></div>' +
          '<input class="ai-pick-typed" autocomplete="off" spellcheck="false" placeholder="' + esc(t('Model name')) + '" hidden>' +
          '<div class="ai-pick-effort-row"><span>' + esc(t('Effort')) + '</span>' +
            '<div class="ai-pick-effort" role="radiogroup" aria-label="' + esc(t('Effort')) + '"></div></div>' +
          '<p class="ai-pick-note"></p>' +
          '<a class="ai-pick-more" href="/settings#ai">' + icon('settings') + esc(t('Change provider in Settings')) + '</a>' +
        '</div>' +
        '<div class="ai-context"><span class="ai-chip"></span>' +
          '<span class="ai-chip ai-revise" hidden><span></span><button type="button" aria-label="' + esc(t('Cancel')) + '">×</button></span></div>' +
        '<div class="ai-attach" hidden></div>' +
        '<textarea rows="2" placeholder="' + esc(t('Ask about this page, or tell it what you did…')) + '"></textarea>' +
        '<div class="ai-row"><button type="button" class="ai-add" aria-label="' + esc(t('Attach photos or files')) + '" title="' +
          esc(t('Attach photos or files')) + '">' + icon('plus') + '</button>' +
          '<input type="file" class="ai-file" multiple hidden tabindex="-1">' +
          '<button type="button" class="ai-model-chip" aria-haspopup="dialog" aria-expanded="false" title="' +
            esc(t('Model and effort')) + '"></button>' +
          '<button type="submit" class="ai-send ai-send-round" aria-label="' + esc(t('Send')) + '" title="' + esc(t('Send')) + '">' +
            icon('arrow-up') + '</button></div>' +
      '</form>' +
      '<p class="ai-where"></p>' +
      '<div class="ai-drop" hidden><div>' + icon('image') + '<span>' + esc(t('Drop photos or files to attach')) + '</span></div></div>';
    document.body.appendChild(panel);
    el.panel = panel;
    el.chip = panel.querySelector('.ai-model-chip');
    el.pick = panel.querySelector('.ai-pick');
    el.chip.addEventListener('click', function () { showPick(el.pick.hidden); });
    document.addEventListener('pointerdown', function (e) {
      if (!el.pick.hidden && !el.pick.contains(e.target) && !el.chip.contains(e.target)) { showPick(false); }
    });
    el.pick.addEventListener('keydown', function (e) { if (e.key === 'Escape') { showPick(false); el.chip.focus(); } });
    el.pick.querySelector('.ai-pick-list').addEventListener('click', function (e) {
      var b = e.target.closest('[data-entry]');
      if (b && !b.disabled) { useFirst(b.dataset.entry); }
    });
    el.pick.querySelector('.ai-pick-models').addEventListener('click', function (e) {
      var b = e.target.closest('[data-model]');
      if (b) { choose({ model: b.dataset.model }); }
    });
    el.pick.querySelector('.ai-pick-find').addEventListener('input', function (e) { filterModels(e.target.value); });
    el.pick.querySelector('.ai-pick-typed').addEventListener('change', function (e) { choose({ model: e.target.value.trim() }); });
    el.pick.querySelector('.ai-pick-effort').addEventListener('click', function (e) {
      var b = e.target.closest('[data-effort]');
      if (b) { choose({ effort: b.dataset.effort }); }
    });
    el.setup = panel.querySelector('.ai-setup');
    el.log = panel.querySelector('.ai-log');
    el.history = panel.querySelector('.ai-history');
    el.historyBtn = panel.querySelector('[data-ai="history"]');
    el.status = panel.querySelector('.ai-status');
    el.long = panel.querySelector('.ai-long');
    el.long.querySelector('button').addEventListener('click', newConversation);
    el.statusText = panel.querySelector('.ai-status-text');
    el.compose = panel.querySelector('.ai-compose');
    el.input = el.compose.querySelector('textarea');
    el.send = el.compose.querySelector('.ai-send');
    el.where = panel.querySelector('.ai-where');
    el.context = el.compose.querySelector('.ai-context .ai-chip');
    el.reviseChip = el.compose.querySelector('.ai-revise');
    el.reviseChip.querySelector('button').addEventListener('click', function () { revise(null); });
    el.attach = el.compose.querySelector('.ai-attach');
    el.file = el.compose.querySelector('.ai-file');
    el.drop = panel.querySelector('.ai-drop');
    el.compose.querySelector('.ai-add').addEventListener('click', function () { el.file.click(); });
    el.file.addEventListener('change', function () { addFiles(el.file.files); el.file.value = ''; });
    el.attach.addEventListener('click', function (e) {
      var x = e.target.closest('[data-remove]');
      if (x) { removeFile(x.dataset.remove); return; }
      var big = e.target.closest('[data-preview]');
      if (big) { preview(big.dataset.preview); }
    });
    el.input.addEventListener('paste', function (e) {
      var files = e.clipboardData && e.clipboardData.files;
      if (files && files.length) { e.preventDefault(); addFiles(files); }
    });
    dropZone(panel);

    panel.querySelector('[data-ai="close"]').addEventListener('click', close);
    panel.querySelector('[data-ai="new"]').addEventListener('click', newConversation);
    el.historyBtn.addEventListener('click', function () { showHistory(!state.history); });
    el.compose.addEventListener('submit', function (e) { e.preventDefault(); send(el.input.value); });
    el.log.addEventListener('click', function (e) {
      var big = e.target.closest('[data-preview]');
      if (big) { preview(big.dataset.preview); }
    });
    el.input.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(el.input.value); }
    });
    panel.querySelector('.ai-stop').addEventListener('click', stop);
    resizer(panel.querySelector('.ai-resize'));

    var width = parseInt(localStorage.getItem(WIDTH_KEY) || '', 10);
    if (width >= 340 && width <= 720) { document.documentElement.style.setProperty('--ai-w', width + 'px'); }
    buildCells();
  }

  // The button's cell moves while the panel is closed, the title's while it is
  // open; it reaches towards the pointer over the button.
  function buildCells() {
    if (!window.BioCell) { return; }
    cells.fab = window.BioCell.mount(el.fab.querySelector('canvas'), { palette: cellPalette });
    el.fab.classList.add('has-cell');
    cells.head = window.BioCell.mount(el.panel.querySelector('.ai-head-cell'), { palette: cellPalette, grid: 20 });
    cells.head.pause();
    el.fab.style.background = window.BioCell.PALETTES[cellPalette] ? window.BioCell.PALETTES[cellPalette].bg : '';
    el.fab.addEventListener('pointermove', function (e) { cells.fab.pointAt(e.clientX, e.clientY); });
    el.fab.addEventListener('pointerleave', function () { cells.fab.point(null); });
  }
  function cellsShown(open) {
    if (!cells.fab) { return; }
    if (open) { cells.fab.pause(); cells.head.resume(); } else { cells.head.pause(); cells.fab.resume(); }
  }
  function setPalette(key) {
    if (!window.BioCell || !window.BioCell.PALETTES[key]) { return; }
    cellPalette = key;
    eachCell(function (c) { c.palette(key); });
    el.fab.style.background = window.BioCell.PALETTES[key].bg;
  }

  function resizer(handle) {
    handle.addEventListener('pointerdown', function (e) {
      e.preventDefault();
      handle.setPointerCapture(e.pointerId);
      function move(ev) {
        var w = Math.max(340, Math.min(720, window.innerWidth - ev.clientX));
        document.documentElement.style.setProperty('--ai-w', w + 'px');
      }
      function up(ev) {
        handle.removeEventListener('pointermove', move);
        handle.removeEventListener('pointerup', up);
        var w = Math.max(340, Math.min(720, window.innerWidth - ev.clientX));
        try { localStorage.setItem(WIDTH_KEY, String(w)); } catch (_) { /* storage off */ }
      }
      handle.addEventListener('pointermove', move);
      handle.addEventListener('pointerup', up);
    });
  }

  // ------------------------------------------------------------------ open and close
  function isOpen() { return document.body.classList.contains('ai-open'); }
  function remember(open) { try { localStorage.setItem(OPEN_KEY, open ? '1' : ''); } catch (_) { /* storage off */ } }
  function open() {
    document.body.classList.add('ai-open');
    remember(true);
    cellsShown(true);
    el.context.textContent = pageContext().title || location.pathname;
    return load().then(function () { el.input.focus(); });
  }
  // A page's own button for the panel: data-ai-ask sends its words (Papers
  // about this), data-ai-placeholder asks the person's question (Ask this paper).
  function ask(opts) {
    var ready = isOpen() ? Promise.resolve() : open();
    return ready.then(function () {
      if (opts.text && !state.running && state.model && state.model.ready) {
        send(opts.text);
        return;
      }
      if (opts.text) { el.input.value = opts.text; }
      if (opts.placeholder) { el.input.placeholder = opts.placeholder; }
      el.input.focus();
    });
  }
  function close() {
    document.body.classList.remove('ai-open');
    remember(false);
    cellsShown(false);
  }
  function toggle() { if (isOpen()) { close(); } else { open(); } }

  function load() {
    return api('GET', '/ai/state').then(function (data) {
      state.model = data.model;
      // In the desktop app the models are this computer's own (/ai/local/…, app/ai_accounts.py).
      state.desktop = !!data.desktop;
      state.regions = data.regions || [];
      setConversation(data.conversation);
      return state.desktop ? loadLocal() : showModel();
    }).catch(function (err) { errorLine(err.message); });
  }

  // A word that means two things: "effort::Medium" is 中, Utilities' Medium a culture medium.
  function tc(ctx, s) { var k = ctx + '::' + s; var v = t(k); return v === k ? t(s) : v; }
  var EFFORT_WORDS = function () {
    return { '': t('Auto'), low: t('Low'), medium: tc('effort', 'Medium'), high: t('High') };
  };
  function loadLocal() {
    return api('GET', '/ai/local/state?regions=' + encodeURIComponent(state.regions.join(','))).then(function (local) {
      state.local = local;
      var first = local.first;
      // The chip, the line under it and the chooser read the first that can answer.
      state.model = first ? { provider: first.provider, model: first.model, effort: first.effort, efforts: first.efforts,
                              has_auto: first.has_auto, auto_model: first.auto_model, ready: true, label: first.label,
                              destination: { text: first.destination, short: first.destination_short }, entry: first.id }
        : { ready: false, model: '', local: true };
      showModel();
    }).catch(function (err) { errorLine(err.message); });
  }
  function useFirst(entry) {
    api('POST', '/ai/local/entries/' + entry, { first: true }).then(loadLocal).then(function () { showPick(true); })
      .catch(function (err) { pickNote(err.message); });
  }
  function drawList() {
    var list = el.pick.querySelector('.ai-pick-list');
    var local = state.local;
    list.hidden = !state.desktop || !local || local.order.length < 2;
    if (list.hidden) { return; }
    var firstId = local.first ? local.first.id : '';
    list.innerHTML = local.order.map(function (e) {
      return '<li><button type="button" role="radio" data-entry="' + esc(e.id) + '" aria-checked="' + (e.id === firstId) +
        '"' + (e.why ? ' disabled' : '') + '><span>' + esc(e.label) + '</span>' +
        (e.why ? '<small>' + esc(e.why) + '</small>' : '') + '</button></li>';
    }).join('');
  }
  function showModel() {
    var m = state.model || {};
    var name = m.model || (m.provider && m.has_auto ? t('Auto') : '');
    el.chip.hidden = !name;
    el.chip.innerHTML = '<span class="ai-chip-name">' + esc(name) + '</span>' +
      (m.effort ? '<span class="ai-chip-effort">' + esc(EFFORT_WORDS()[m.effort] || m.effort) + '</span>' : '') +
      icon('chevron-down');
    // One short line under the box (where what is written goes); in full on hover.
    var dest = m.ready && m.destination ? m.destination : null;
    el.where.textContent = dest ? (dest.short || dest.text) : '';
    el.where.title = dest ? dest.text : '';
    el.where.hidden = !dest;
    el.where.dataset.region = (dest && dest.region) || '';
    // Not ready: say what is missing, with the way to Settings → AI panel.
    el.setup.hidden = !!m.ready;
    el.setup.querySelector('p').textContent = m.local
      ? (state.local && state.local.order.length
        ? t('None of your models can answer just now: Settings → AI panel says why beside each.')
        : t('Choose the model that answers: your own key for Anthropic, OpenAI, DeepSeek, Qwen and others, or a model on this computer or the lab network.'))
      : !m.model
        ? t('Choose the model that answers: your own key for Anthropic, OpenAI, DeepSeek, Qwen and others, or a model on this computer or the lab network.')
        : t('Add your API key for %(name)s to use %(model)s.', { name: (m.label || '').split(' (')[0], model: m.model });
    el.setup.querySelector('a').textContent = m.model && !m.local ? t('Add your key') : t('Choose a model');
  }

  // The model and how hard it thinks, chosen here: from what the person's
  // provider offers (GET /ai/models), saved at once (POST /ai/choice); the
  // provider itself is changed in Settings.
  function showPick(on) {
    el.pick.hidden = !on;
    el.chip.setAttribute('aria-expanded', on ? 'true' : 'false');
    if (!on) { return; }
    var m = state.model || {};
    drawPick(m, [m.model].filter(Boolean), t('Loading the models…'));
    drawList();
    if (state.desktop) {
      if (!m.entry) { drawPick(m, [], t('Add a model in Settings → AI panel.')); return; }
      api('GET', '/ai/local/entries/' + m.entry + '/models').then(function (data) {
        drawPick(state.model, data.models || [], data.message || '');
      }).catch(function (err) { drawPick(m, [m.model].filter(Boolean), err.message); });
      return;
    }
    api('GET', '/ai/models').then(function (data) {
      state.model = data.model || state.model;
      drawPick(state.model, data.models || [], data.message || '');
    }).catch(function (err) { drawPick(m, [m.model].filter(Boolean), err.message); });
  }
  // Like Claude's own: a list to pick from, Auto first where the provider has
  // one, a tick on the one chosen; a box to type in when the provider gave
  // no list (a CLI that doesn't say, a server not reached).
  function drawPick(m, models, note) {
    var typed = el.pick.querySelector('.ai-pick-typed');
    var find = el.pick.querySelector('.ai-pick-find');
    var list = models.slice();
    if (m.model && list.indexOf(m.model) < 0) { list.unshift(m.model); }
    var chosen = m.model || '';
    var rows = (m.has_auto ? [{ value: '', name: t('Auto'),
      about: m.auto_model ? t('%(model)s, the one its makers suggest', { model: m.auto_model }) : t('Its own default') }] : [])
      .concat(list.map(function (x) { return { value: x, name: x, about: '' }; }));
    el.pick.querySelector('.ai-pick-models').innerHTML = rows.map(function (r) {
      var on = r.value === chosen;
      return '<button type="button" role="radio" class="ai-pick-opt" data-model="' + esc(r.value) + '" aria-checked="' + on + '">' +
        '<span class="ai-pick-opt-text"><span class="ai-pick-opt-name">' + esc(r.name) + '</span>' +
        (r.about ? '<small>' + esc(r.about) + '</small>' : '') + '</span>' + (on ? icon('check') : '') + '</button>';
    }).join('');
    find.hidden = list.length <= 8;
    if (find.hidden) { find.value = ''; } else { filterModels(find.value); }
    typed.hidden = list.length > 0;
    typed.value = m.model || '';
    var efforts = m.efforts || [];
    var row = el.pick.querySelector('.ai-pick-effort-row');
    row.hidden = !efforts.length;
    var words = EFFORT_WORDS();
    el.pick.querySelector('.ai-pick-effort').innerHTML = [''].concat(efforts).map(function (lv) {
      return '<button type="button" role="radio" data-effort="' + esc(lv) + '" aria-checked="' +
        ((m.effort || '') === lv ? 'true' : 'false') + '">' + esc(words[lv] || lv) + '</button>';
    }).join('');
    // Only what is worth saying: loading, an error, "Saved".
    var p = el.pick.querySelector('.ai-pick-note');
    p.textContent = note || '';
    p.hidden = !note;
  }
  function filterModels(q) {
    q = (q || '').trim().toLowerCase();
    el.pick.querySelectorAll('.ai-pick-opt').forEach(function (b) {
      b.hidden = !!q && b.dataset.model !== '' && b.dataset.model.toLowerCase().indexOf(q) < 0;
    });
  }
  function shownModels() {
    return Array.prototype.map.call(el.pick.querySelectorAll('.ai-pick-opt'), function (b) { return b.dataset.model; })
      .filter(Boolean);
  }
  function choose(change) {
    var m = state.model || {};
    if (state.desktop && m.entry) {
      api('POST', '/ai/local/entries/' + m.entry, change).then(loadLocal).then(function () {
        drawPick(state.model, shownModels(), t('Saved: from your next message.'));
      }).catch(function (err) { pickNote(err.message); });
      return;
    }
    api('POST', '/ai/choice', { model: 'model' in change ? change.model : m.model,
                                effort: 'effort' in change ? change.effort : (m.effort || '') })
      .then(function (data) {
        state.model = data.model;
        showModel();
        drawPick(state.model, shownModels(), t('Saved: from your next message.'));
      }).catch(function (err) { pickNote(err.message); });
  }
  function pickNote(text) {
    var p = el.pick.querySelector('.ai-pick-note');
    p.textContent = text;
    p.hidden = !text;
  }

  // ------------------------------------------------------------------ the conversation
  function setConversation(conv) {
    if (state.history) { showHistory(false); }
    if (state.revise && el.reviseChip) { revise(null); }
    state.conv = conv;
    state.reply = null;
    state.steps = {};
    el.log.innerHTML = '';
    el.long.hidden = !(conv && conv.long);
    if (!conv || !conv.messages.length) {
      empty();
    } else {
      conv.messages.forEach(function (m) {
        if (m.role === 'user') { userLine(m.text, m.files); }
        else if (m.role === 'assistant') { replyBox().innerHTML = rich(m.text); state.reply = null; }
        else if (m.role === 'step') { stepLine(null, m.text, 'done', null, m.name); }
        else if (m.role === 'block') { addBlock(null, m); }
        else if (m.role === 'proposal') { proposalCard(m); }
      });
    }
    state.seq = conv ? conv.seq : 0;
    setRunning(!!(conv && conv.status === 'running'));
    if (state.running) { poll(); }
    scrollDown();
  }

  function empty() {
    var box = document.createElement('div');
    box.className = 'ai-empty';
    box.innerHTML = esc(t('Ask about what you see here, or tell it what you did in your own words. It reads what you may read, outlines each record it reads on the page, and changes nothing: a change comes as a proposal you approve.')) +
      '<div class="ai-starters"></div>';
    var starters = [t("What's due today?"), t('What is on this page?'), t('Summarise what changed this week')];
    var holder = box.querySelector('.ai-starters');
    starters.forEach(function (s) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'ai-starter';
      b.textContent = s;
      b.addEventListener('click', function () { send(s); });
      holder.appendChild(b);
    });
    el.log.appendChild(box);
  }

  function newConversation() {
    if (state.running) { return; }
    api('POST', '/ai/conversations').then(function (data) { setConversation(data.conversation); el.input.focus(); })
      .catch(function (err) { errorLine(err.message); });
  }

  function send(text) {
    text = (text || '').trim();
    var files = state.files.filter(function (f) { return f.ready; });
    if ((!text && !files.length) || state.running || state.files.some(function (f) { return !f.ready; })) { return; }
    if (!state.model || !state.model.ready) {
      showModel();
      return;
    }
    var ready = state.conv ? Promise.resolve(state.conv) :
      api('POST', '/ai/conversations').then(function (data) { return data.conversation; });
    var line = null;
    ready.then(function (conv) {
      if (!state.conv) { setConversation(conv); }
      var hint = el.log.querySelector('.ai-empty');
      if (hint) { hint.remove(); }
      line = userLine(text, files.map(function (f) { return { name: f.name, image: f.image, url: f.url }; }));
      eachCell(function (c) { c.event('phago'); });     // it takes in what was sent
      el.input.value = '';
      if (!state.revise) { el.input.placeholder = t('Ask about this page, or tell it what you did…'); }
      state.files = [];
      drawFiles();
      setRunning(true);
      if (files.length) { el.statusText.textContent = t('Sending %(n)s files…', { n: files.length }); }
      state.reply = null;
      return upload(files).then(function (ids) {
        el.statusText.textContent = t('Thinking…');
        var body = { text: text, context: pageContext() };
        if (ids.length) { body.attachments = ids; }
        if (state.revise) { body.revise = state.revise.id; }
        return api('POST', '/ai/conversations/' + conv.id + '/messages', body);
      }, function (err) {
        // Not sent: the words and files go back in the composer, to try again.
        if (line) { line.remove(); }
        el.input.value = text;
        state.files = files.concat(state.files);
        drawFiles();
        throw err;
      });
    }).then(function (data) {
      if (data) {
        if (state.revise) {
          var old = el.log.querySelector('.ai-proposal[data-id="' + state.revise.id + '"]');
          if (old && old.bioCard) {
            proposalCard(Object.assign({}, old.bioCard, { status: 'sent_back', reason: text, will_change: [] }), false);
          }
          revise(null);
          told();
        }
        poll();
      }
    }).catch(function (err) { setRunning(false); errorLine(err.message); });
  }

  function stop() {
    if (!state.conv) { return; }
    el.statusText.textContent = t('Stopping after this step…');
    api('POST', '/ai/conversations/' + state.conv.id + '/stop').catch(function () {});
  }

  function setRunning(on) {
    state.running = on;
    el.send.disabled = on;
    el.status.hidden = !on || state.history;
    if (el.fab) { el.fab.dataset.busy = on ? '1' : ''; }
    eachCell(function (c) { c.state(on ? 'think' : 'rest'); });     // 元胞 crawls while it answers
    if (on && !el.statusText.textContent) { el.statusText.textContent = t('Thinking…'); }
    if (!on) { el.statusText.textContent = ''; }
  }

  function poll() {
    clearTimeout(state.polling);
    if (!state.conv) { return; }
    var id = state.conv.id;
    api('GET', '/ai/conversations/' + id + '/events?since=' + state.seq).then(function (data) {
      if (!state.conv || state.conv.id !== id) { return; }
      (data.events || []).forEach(handle);
      if (state.running && data.status === 'running') {
        state.polling = setTimeout(poll, POLL_MS);
      } else if (state.running) {
        // It stopped without an end event we saw (a server restart): one more read, then idle.
        state.polling = setTimeout(function () { setRunning(false); }, POLL_MS);
      }
    }).catch(function () { state.polling = setTimeout(poll, POLL_MS * 4); });
  }

  // ------------------------------------------------------------------ History
  // In place of the conversation: the person's past ones, newest first.
  function showHistory(on) {
    state.history = on;
    el.history.hidden = !on;
    el.log.hidden = on;
    el.compose.hidden = on;
    el.status.hidden = on || !state.running;
    el.historyBtn.setAttribute('aria-pressed', on ? 'true' : 'false');
    if (on) { loadHistory(); } else { el.history.innerHTML = ''; }
  }
  function loadHistory() {
    el.history.innerHTML = '<p class="ai-hist-note">' + esc(t('Loading…')) + '</p>';
    api('GET', '/ai/conversations').then(function (data) {
      if (state.history) { drawHistory(data.conversations || [], data.days || 90); }
    }).catch(function (err) {
      el.history.innerHTML = '<p class="ai-error">' + esc(err.message) + '</p>';
    });
  }
  var LANG = document.documentElement.lang || undefined;
  function when(iso) {      // a UTC time from the server, in this browser's own time
    var d = new Date(iso + 'Z');
    return isNaN(d) ? iso : d.toLocaleString(LANG, { dateStyle: 'medium', timeStyle: 'short' });
  }
  function day(iso) {
    var d = new Date(iso + 'T00:00:00Z');
    return isNaN(d) ? iso : d.toLocaleDateString(LANG, { dateStyle: 'medium', timeZone: 'UTC' });
  }
  function drawHistory(list, days) {
    el.history.innerHTML =
      '<div class="ai-hist-head"><button type="button" class="ai-hist-back">' + icon('chevron-left') +
        esc(t('Back')) + '</button><h3>' + esc(t('History')) + '</h3></div>' +
      '<ul class="ai-hist-list"></ul>' +
      '<p class="ai-hist-note">' + esc(t('A conversation you don’t keep is deleted %(days)s days after its last message. The proposals it made stay in Proposed changes.', { days: days })) + '</p>';
    el.history.querySelector('.ai-hist-back').addEventListener('click', function () { showHistory(false); });
    var ul = el.history.querySelector('.ai-hist-list');
    if (!list.length) {
      ul.insertAdjacentHTML('beforeend', '<li class="ai-hist-empty">' + esc(t('No conversations yet.')) + '</li>');
    }
    list.forEach(function (c) { ul.appendChild(historyRow(c)); });
  }
  function historyRow(c) {
    var li = document.createElement('li');
    li.className = 'ai-hist-row';
    li.dataset.id = c.id;
    if (state.conv && state.conv.id === c.id) { li.dataset.current = '1'; }
    li.innerHTML =
      '<button type="button" class="ai-hist-open"><span class="ai-hist-title"></span><span class="ai-hist-meta"></span></button>' +
      '<button type="button" class="ai-icon-btn" data-do="keep">' + icon('pin') + '</button>' +
      '<button type="button" class="ai-icon-btn" data-do="delete" title="' + esc(t('Delete')) + '" aria-label="' + esc(t('Delete')) + '">' + icon('trash') + '</button>';
    li.querySelector('.ai-hist-title').textContent = c.title || t('Untitled');
    function meta() {
      li.dataset.kept = c.kept ? '1' : '';
      li.querySelector('.ai-hist-meta').textContent = when(c.updated) + ' · ' +
        (c.kept ? t('Kept') : t('Deleted on %(day)s', { day: day(c.expires) }));
      var keep = li.querySelector('[data-do="keep"]');
      keep.setAttribute('aria-pressed', c.kept ? 'true' : 'false');
      keep.title = c.kept ? t('Kept: press to let it expire') : t('Keep it');
      keep.setAttribute('aria-label', keep.title);
    }
    meta();
    li.querySelector('.ai-hist-open').addEventListener('click', function () {
      api('GET', '/ai/conversations/' + c.id).then(function (data) {
        clearTimeout(state.polling);
        setConversation(data.conversation);
        el.input.focus();
      }).catch(function (err) { errorLine(err.message); showHistory(false); });
    });
    li.querySelector('[data-do="keep"]').addEventListener('click', function () {
      api('POST', '/ai/conversations/' + c.id + '/keep', { kept: !c.kept }).then(function (data) {
        c.kept = data.kept;
        c.expires = data.expires;
        meta();
      }).catch(function (err) { window.BioDialog.alert(err.message); });
    });
    li.querySelector('[data-do="delete"]').addEventListener('click', function () {
      var ask = t('Delete “%(title)s”? Its messages go for good; the proposals it made stay.', { title: c.title || t('Untitled') });
      window.BioDialog.confirm(ask, { danger: true, okLabel: t('Delete') }).then(function (ok) {
        if (!ok) { return; }
        api('POST', '/ai/conversations/' + c.id + '/delete').then(function () {
          li.remove();
          if (state.conv && state.conv.id === c.id) {     // Back then shows a fresh start
            state.conv = null;
            state.seq = 0;
            el.log.innerHTML = '';
            empty();
          }
          var ul = el.history.querySelector('.ai-hist-list');
          if (ul && !ul.children.length) {
            ul.insertAdjacentHTML('beforeend', '<li class="ai-hist-empty">' + esc(t('No conversations yet.')) + '</li>');
          }
        }).catch(function (err) { window.BioDialog.alert(err.message); });
      });
    });
    return li;
  }

  // ------------------------------------------------------------------ the feed's events
  function handle(ev) {
    state.seq = Math.max(state.seq, ev.seq || 0);
    if (ev.kind === 'text') {
      var box = replyBox();
      box.dataset.raw = (box.dataset.raw || '') + ev.delta;
      box.innerHTML = rich(box.dataset.raw);
      el.statusText.textContent = t('Writing…');
    } else if (ev.kind === 'tool') {
      state.reply = null;
      stepLine(ev.call, ev.label || ev.name, 'running', ev.refs, ev.name);
      el.statusText.textContent = t(ev.label || ev.name) + '…';
      outline(ev.refs);
    } else if (ev.kind === 'tool_done') {
      var step = state.steps[ev.call];
      if (step) {
        step.dataset.pending = Math.max(0, (+step.dataset.pending || 1) - 1);
        if (!ev.ok) { step.dataset.failed = '1'; }
        if (+step.dataset.pending === 0) { stepState(step, step.dataset.failed ? 'error' : 'done'); }
        chips(step, ev.refs);
        if (!ev.ok && ev.error) {
          var why = document.createElement('span');
          why.className = 'ai-step-error';
          why.textContent = ev.error;
          step.appendChild(why);
        }
      }
      outline(ev.refs);
      el.statusText.textContent = t('Thinking…');
    } else if (ev.kind === 'block') {
      state.reply = null;
      addBlock(ev.call, ev);
    } else if (ev.kind === 'proposal') {
      proposalCard(ev, true);
      if (ev.status === 'pending') { eachCell(function (c) { c.event('div'); }); }   // a proposal is born
    } else if (ev.kind === 'model') {
      // The one before was out of quota or credit: the next in the person's list took over.
      state.reply = null;
      var took = document.createElement('div');
      took.className = 'ai-took-over';
      took.textContent = t('%(name)s took over: the one before was out of quota or credit.', { name: ev.label });
      el.log.appendChild(took);
      if (state.desktop) { loadLocal(); }
    } else if (ev.kind === 'context') {
      if (ev.long) { el.long.hidden = false; }
      if (ev.summarising) { el.statusText.textContent = t('Summarising the conversation so far…'); }
    } else if (ev.kind === 'error') {
      errorLine(ev.message);
      eachCell(function (c) { c.event('err'); });
    } else if (ev.kind === 'end') {
      state.reply = null;
      setRunning(false);
    }
    scrollDown();
  }

  function userLine(text, files) {
    var d = document.createElement('div');
    d.className = 'ai-user';
    if (files && files.length) {
      var holder = document.createElement('div');
      holder.className = 'ai-user-files';
      holder.innerHTML = files.map(function (f) {
        return f.image && f.url ?
          '<button type="button" class="ai-user-photo" data-preview="' + esc(f.url) + '" title="' + esc(f.name) + '">' +
            '<img src="' + esc(f.url) + '" alt="' + esc(f.name) + '" loading="lazy"></button>' :
          '<a class="ai-file-chip" href="' + esc(f.url || '#') + '" target="_blank" rel="noopener">' + icon('file') +
            '<span>' + esc(f.name) + '</span></a>';
      }).join('');
      d.appendChild(holder);
      holder.querySelectorAll('img').forEach(function (img) {
        img.addEventListener('load', scrollDown);
        img.addEventListener('error', function () { img.closest('button').classList.add('ai-photo-gone'); });
      });
    }
    if (text) {
      var words = document.createElement('div');
      words.className = 'ai-user-text';
      words.textContent = text;
      d.appendChild(words);
    }
    el.log.appendChild(d);
    scrollDown();
    return d;
  }

  // ------------------------------------------------------------------ photos and files
  function isPhoto(file) {
    return /^image\//.test(file.type || '') || /\.(heic|heif)$/i.test(file.name || '');
  }
  function sizeText(bytes) {
    return bytes >= 1048576 ? (bytes / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(bytes / 1024)) + ' KB';
  }
  function addFiles(list) {
    Array.prototype.slice.call(list || []).forEach(function (file) {
      if (state.files.length >= FILES_MAX) {
        errorLine(t('Attach at most %(n)s files to one message.', { n: FILES_MAX }));
        return;
      }
      var item = { key: Math.random().toString(36).slice(2), name: file.name || t('Pasted image'),
                   size: file.size, image: false, ready: false, blob: file, url: '' };
      state.files.push(item);
      (isPhoto(file) ? photo(file) : Promise.resolve(null)).then(function (made) {
        if (made) { item.blob = made.blob; item.name = made.name; item.image = true; item.size = made.blob.size; }
        if (item.size > FILE_MAX) {
          errorLine(t('%(name)s is over %(mb)s MB.', { name: item.name, mb: FILE_MAX / 1048576 }));
          removeFile(item.key);
          return;
        }
        if (item.image) { item.url = URL.createObjectURL(item.blob); }
        item.ready = true;
        drawFiles();
      });
      drawFiles();
    });
    el.input.focus();
  }
  // A photo as it is sent: opened by this window's browser (an iPhone's HEIC
  // too), turned upright, no longer than PHOTO_SIDE, a JPEG; a small PNG, GIF
  // or WebP as it is. null when the browser can't open it: it goes as a file.
  function photo(file) {
    return new Promise(function (resolve) {
      var url = URL.createObjectURL(file);
      var img = new Image();
      img.onload = function () {
        var w = img.naturalWidth, h = img.naturalHeight, scale = Math.min(1, PHOTO_SIDE / Math.max(w, h, 1));
        if (scale === 1 && file.size <= KEEP_AS_IS && /^image\/(png|gif|webp|jpeg)$/.test(file.type)) {
          URL.revokeObjectURL(url);
          resolve({ blob: file, name: file.name || 'image.png' });
          return;
        }
        var canvas = document.createElement('canvas');
        canvas.width = Math.round(w * scale);
        canvas.height = Math.round(h * scale);
        var g = canvas.getContext('2d');
        g.fillStyle = '#fff';                         // a transparent PNG's background, not black
        g.fillRect(0, 0, canvas.width, canvas.height);
        g.drawImage(img, 0, 0, canvas.width, canvas.height);
        URL.revokeObjectURL(url);
        canvas.toBlob(function (blob) {
          resolve(blob ? { blob: blob, name: (file.name || 'photo').replace(/\.[^.]*$/, '') + '.jpg' } : null);
        }, 'image/jpeg', 0.86);
      };
      img.onerror = function () { URL.revokeObjectURL(url); resolve(null); };
      img.src = url;
    });
  }
  function removeFile(key) {
    state.files = state.files.filter(function (f) {
      if (f.key === key && f.url) { URL.revokeObjectURL(f.url); }
      return f.key !== key;
    });
    drawFiles();
  }
  function drawFiles() {
    el.attach.hidden = !state.files.length;
    el.attach.innerHTML = state.files.map(function (f) {
      var remove = '<button type="button" class="ai-attach-x" data-remove="' + f.key + '" aria-label="' +
        esc(t('Remove %(name)s', { name: f.name })) + '">×</button>';
      if (!f.ready) {
        return '<div class="ai-attach-item ai-attach-wait" title="' + esc(f.name) + '"><span class="ai-attach-spin"></span>' + remove + '</div>';
      }
      if (f.image) {
        return '<div class="ai-attach-item"><button type="button" class="ai-attach-photo" data-preview="' + esc(f.url) +
          '" title="' + esc(f.name + ' · ' + sizeText(f.size)) + '"><img src="' + esc(f.url) + '" alt="' + esc(f.name) + '"></button>' + remove + '</div>';
      }
      return '<div class="ai-attach-item ai-attach-file" title="' + esc(f.name) + '">' + icon('file') +
        '<span class="ai-attach-name">' + esc(f.name) + '</span><span class="ai-attach-size">' + sizeText(f.size) + '</span>' + remove + '</div>';
    }).join('');
  }
  // Each file kept as a capture of the person's, in order; their ids.
  function upload(files) {
    var ids = [];
    return files.reduce(function (chain, f) {
      return chain.then(function () {
        var form = new FormData();
        form.append('file', f.blob, f.name);
        return fetch('/ai/attachments', { method: 'POST', credentials: 'same-origin', headers: { 'Accept': 'application/json' }, body: form })
          .then(function (r) {
            return r.json().catch(function () { return {}; }).then(function (data) {
              if (!r.ok || !data.file) { throw new Error(data.error || t('The server answered %(code)s.', { code: r.status })); }
              ids.push(data.file.id);
            });
          });
      });
    }, Promise.resolve()).then(function () { return ids; });
  }
  // Files dragged over the panel: it says it takes them, and a drop attaches them.
  function dropZone(panel) {
    var depth = 0;
    function carriesFiles(e) {
      return e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types || [], 'Files') >= 0;
    }
    panel.addEventListener('dragenter', function (e) {
      if (!carriesFiles(e) || state.history) { return; }
      e.preventDefault();
      depth += 1;
      el.drop.hidden = false;
    });
    panel.addEventListener('dragover', function (e) {
      if (!carriesFiles(e) || state.history) { return; }
      e.preventDefault();
      e.dataTransfer.dropEffect = 'copy';
    });
    panel.addEventListener('dragleave', function (e) {
      if (!carriesFiles(e)) { return; }
      depth = Math.max(0, depth - 1);
      if (!depth) { el.drop.hidden = true; }
    });
    panel.addEventListener('drop', function (e) {
      if (!carriesFiles(e)) { return; }
      e.preventDefault();
      depth = 0;
      el.drop.hidden = true;
      if (!state.history) { addFiles(e.dataTransfer.files); }
    });
  }
  // A photo, large, over the page: a click or Escape closes it.
  function preview(url) {
    var box = document.createElement('div');
    box.className = 'ai-lightbox';
    box.setAttribute('role', 'dialog');
    box.setAttribute('aria-label', t('Photo'));
    box.innerHTML = '<img src="' + esc(url) + '" alt=""><button type="button" class="ai-lightbox-x" aria-label="' + esc(t('Close')) + '">×</button>';
    function shut() { box.remove(); document.removeEventListener('keydown', key, true); }
    function key(e) { if (e.key === 'Escape') { e.stopPropagation(); shut(); } }
    box.addEventListener('click', shut);
    document.addEventListener('keydown', key, true);
    document.body.appendChild(box);
    box.querySelector('button').focus();
  }
  function replyBox() {
    if (!state.reply) {
      state.reply = document.createElement('div');
      state.reply.className = 'ai-reply';
      el.log.appendChild(state.reply);
    }
    return state.reply;
  }
  // A step: its label, shimmering while it runs. The same tool again right
  // after it folds into it ("Read a record ×4"), its records' chips together.
  function stepLine(call, label, st, refs, name) {
    var last = el.log.lastElementChild;
    if (last && last.classList.contains('ai-step-blocks')) { last = last.previousElementSibling; }
    var d;
    if (name && last && last.classList.contains('ai-step') && last.dataset.name === name &&
        last === lastStep(el.log)) {
      d = last;
      d.dataset.count = (+d.dataset.count || 1) + 1;
      d.querySelector('.ai-step-count').textContent = '×' + d.dataset.count;
    } else {
      d = document.createElement('div');
      d.className = 'ai-step';
      if (name) { d.dataset.name = name; }
      d.dataset.count = 1;
      d.dataset.pending = 0;
      d.innerHTML = '<span class="ai-step-mark" aria-hidden="true"></span><span class="ai-step-label">' + esc(t(label)) +
        '</span><span class="ai-step-count"></span>';
      el.log.appendChild(d);
    }
    if (st === 'running') { d.dataset.pending = (+d.dataset.pending || 0) + 1; }
    stepState(d, (+d.dataset.pending) > 0 ? 'running' : (d.dataset.failed ? 'error' : st));
    if (refs) { chips(d, refs); }
    if (call) { state.steps[call] = d; }
    return d;
  }
  function lastStep(log) {
    var steps = log.querySelectorAll(':scope > .ai-step');
    return steps[steps.length - 1];
  }
  function stepState(step, st) {
    step.dataset.state = st;
    step.querySelector('.ai-step-mark').textContent = st === 'running' ? '' : st === 'error' ? '✕' : '✓';
  }
  // What a step's tool answered, drawn under it (static/ai-blocks.js). Past
  // the second record card of a folded step, a card comes folded.
  function addBlock(call, block) {
    if (!window.BioAiBlocks) { return; }
    var node = window.BioAiBlocks.render(block, blockCtx());
    if (!node) { return; }
    var step = call ? state.steps[call] : lastStep(el.log);
    var holder = step && step.nextElementSibling && step.nextElementSibling.classList.contains('ai-step-blocks')
      ? step.nextElementSibling : null;
    if (!holder || holder !== el.log.lastElementChild) {
      holder = document.createElement('div');
      holder.className = 'ai-step-blocks';
      el.log.appendChild(holder);
    }
    if (block.type === 'record' && holder.querySelectorAll('.ai-block[data-type="record"]').length >= 2) {
      node.classList.add('ai-block-shut');
    }
    holder.appendChild(node);
  }
  function blockCtx() {
    return {
      t: t, esc: esc,
      chip: recordChip,
      say: function (text) {
        var now = el.input.value.replace(/\s+$/, '');
        el.input.value = (now ? now + '\n' : '') + text;
        el.input.dispatchEvent(new Event('input'));
        el.input.focus();
      },
      copy: function (text) {
        if (navigator.clipboard) { navigator.clipboard.writeText(text).catch(function () {}); }
      },
      remember: function (text) {
        return api('POST', '/ai/memories', { text: text, conversation: state.conv ? state.conv.id : null });
      }
    };
  }
  // A record named in a block: outlined on the page if it's there, else opened.
  function recordChip(ref, label, href) {
    var c = document.createElement('button');
    c.type = 'button';
    c.className = 'ai-chip';
    var here = ref ? findOnPage(ref).length > 0 : false;
    // No words of its own (a job's chip): it says what it does.
    c.textContent = label || (here ? t('Show') : href ? t('Open') : ref ? ref.label || (ref.kind + ' ' + ref.id) : '');
    if (!ref && !href) { c.disabled = true; return c; }
    c.dataset.here = here ? '1' : '';
    c.dataset.link = !here && href ? '1' : '';
    c.title = here ? t('On this page: show it') : href ? t('Open it') : t('Not on this page');
    c.addEventListener('click', function () {
      var now = ref ? findOnPage(ref) : [];
      if (now.length) {
        now[0].scrollIntoView({ block: 'center', behavior: 'smooth' });
        outline([ref]);
      } else if (href) {
        window.location.assign(href);
      }
    });
    if (ref) {
      c.addEventListener('mouseenter', function () { outline([ref]); });
    }
    return c;
  }
  function chips(step, refs, will) {
    (refs || []).slice(0, 8).forEach(function (r) {
      var key = r.kind + ':' + r.id;
      if (r.label) { state.labels[key] = r.label; }
      if (step.querySelector('[data-ref-key="' + key + '"]')) { return; }
      var found = findOnPage(r);
      var c = document.createElement('button');
      c.type = 'button';
      c.className = 'ai-chip';
      c.dataset.refKey = key;
      c.dataset.here = found.length ? '1' : '';
      c.textContent = r.label || state.labels[key] || (r.kind === 'mouse' ? '#' + r.id : r.kind.replace(/_/g, ' ') + ' ' + r.id);
      c.title = found.length ? t('On this page: show it') : t('Not on this page');
      c.addEventListener('click', function () {
        var now = findOnPage(r);
        if (now.length) {
          now[0].scrollIntoView({ block: 'center', behavior: 'smooth' });
          if (will) { willChange([r]); } else { outline([r]); }
        }
      });
      step.appendChild(c);
    });
  }
  // A proposal the AI sent (app/proposal_preview.py panel_card): each change,
  // what BioManager said of it, and Approve, Discard or Ask for changes right
  // here. Its records are outlined on the page, dashed, as "will change".
  var DECIDED = function () {
    return { approved: t('Approved'), discarded: t('Discarded'), superseded: t('Replaced by a newer one'),
             expired: t('Expired'), sent_back: t('Sent back for changes'), applying: t('Being approved…') };
  };
  function words(x) {
    if (typeof x === 'string') { return x; }
    if (x && Array.isArray(x.errors)) { return x.errors.map(words).join(' '); }
    return (x && (x.message || x.error)) || JSON.stringify(x);
  }
  function proposalCard(ev, live) {
    var card = el.log.querySelector('.ai-proposal[data-id="' + ev.id + '"]') || document.createElement('div');
    card.className = 'ai-proposal';
    card.dataset.id = ev.id;
    card.bioCard = ev;
    card.dataset.status = ev.status || '';
    var open = ev.status === 'pending' || ev.status === 'invalid';
    var changes = (ev.changes || []).map(function (c) {
      var mark = !c.ok ? '✕' : ((c.warnings || []).length ? '⚠' : '•');
      return '<li data-ok="' + (c.ok ? '1' : '0') + '"><span class="ai-mark">' + mark + '</span>' + esc(c.summary || '') +
        (c.ok ? '' : (c.errors || []).slice(0, 2).map(function (e) { return '<span class="ai-err">' + esc(words(e)) + '</span>'; }).join('')) +
        ((c.warnings || []).length ? (c.warnings || []).slice(0, 2).map(function (w) { return '<span class="ai-warn">' + esc(words(w)) + '</span>'; }).join('') : '') +
        '</li>';
    }).join('');
    var bad = (ev.errors || []).length > 0;
    var decided = DECIDED()[ev.status];
    card.innerHTML =
      '<h3>' + esc(t('Proposal #%(id)s', { id: ev.id })) + (decided ? ' · <span class="ai-status-word">' + esc(decided) + '</span>' : '') + '</h3>' +
      '<p>' + esc(ev.summary || '') + '</p>' +
      (changes ? '<ul class="ai-changes">' + changes + '</ul>' : '') +
      (bad && open ? '<p class="ai-warn">' + esc(t("BioManager can't apply it as it is: ask for changes, or discard it.")) + '</p>' : '') +
      (ev.status === 'sent_back' && ev.reason ? '<p class="ai-reason">' + esc(t('You asked: %(reason)s', { reason: ev.reason })) + '</p>' : '') +
      '<div class="ai-will"></div>' +
      '<p class="ai-card-msg" role="status"></p>' +
      (open ? '<div class="ai-card-actions">' +
        (bad ? '' : '<button type="button" class="ai-send" data-do="approve">' + esc(t('Approve')) + '</button>') +
        '<button type="button" class="ai-ghost" data-do="revise">' + esc(t('Ask for changes')) + '</button>' +
        '<button type="button" class="ai-ghost" data-do="discard">' + esc(t('Discard')) + '</button>' +
        (ev.review_url ? '<a class="ai-review" href="' + esc(ev.review_url) + '">' + esc(t('Open in Proposed changes')) + '</a>' : '') +
        '</div>' : '') +
      (ev.status === 'approved' ? '<div class="ai-card-actions"><button type="button" class="ai-ghost" data-do="reload">' +
        esc(t('Reload the page to see it')) + '</button></div>' : '');
    var will = card.querySelector('.ai-will');
    if (open && (ev.will_change || []).length) {
      var label = document.createElement('span');
      label.className = 'ai-will-label';
      label.textContent = t('Will change:');
      will.appendChild(label);
      chips(will, ev.will_change, true);
    }
    card.querySelectorAll('[data-do]').forEach(function (b) {
      b.addEventListener('click', function () { act(card, ev, b.dataset.do); });
    });
    if (!card.parentNode) { el.log.appendChild(card); }
    if (ev.replaces) { superseded(ev.replaces); }
    // As it arrives, and when the panel opens on a page with what it will change.
    if (open) { willChange(ev.will_change); }
    if (live) { told(); }
    waiting();
  }
  function superseded(id) {
    var old = el.log.querySelector('.ai-proposal[data-id="' + id + '"]');
    if (!old || old.dataset.status === 'superseded') { return; }
    old.dataset.status = 'superseded';
    old.querySelectorAll('.ai-card-actions, .ai-will').forEach(function (n) { n.remove(); });
    var h = old.querySelector('h3');
    var word = h.querySelector('.ai-status-word');
    if (word) { word.textContent = t('Replaced by a newer one'); }
    else { h.insertAdjacentHTML('beforeend', ' · <span class="ai-status-word">' + esc(t('Replaced by a newer one')) + '</span>'); }
  }
  function waiting() {
    if (el.fab) { el.fab.dataset.waiting = el.log.querySelector('.ai-proposal[data-status="pending"]') ? '1' : ''; }
  }
  // The calendar (static/calendar-page.js) draws what pending proposals would put there.
  function told() {
    try { window.dispatchEvent(new CustomEvent('bioai:proposals')); } catch (_) { /* old browser */ }
  }
  function act(card, ev, what) {
    var msg = card.querySelector('.ai-card-msg');
    if (what === 'reload') { location.reload(); return; }
    if (what === 'revise') { revise(ev); return; }
    card.querySelectorAll('[data-do]').forEach(function (b) { b.disabled = true; });
    msg.textContent = what === 'approve' ? t('Approving…') : '';
    api('POST', '/ai/proposals/' + ev.id + '/' + what).then(function (data) {
      proposalCard(data.card, false);
      if (state.revise && state.revise.id === ev.id) { revise(null); }
      told();
    }).catch(function (err) {
      card.querySelectorAll('[data-do]').forEach(function (b) { b.disabled = false; });
      msg.dataset.ok = '0';
      msg.textContent = err.message;
    });
  }
  // Ask for changes: the next words sent go with the proposal as the reason
  // it went back, and the AI proposes again in its place.
  function revise(ev) {
    state.revise = ev ? { id: ev.id } : null;
    el.reviseChip.hidden = !ev;
    if (ev) {
      el.reviseChip.querySelector('span').textContent = t('Changing proposal #%(id)s', { id: ev.id });
      el.input.placeholder = t('What should change?');
      el.input.focus();
    } else {
      el.input.placeholder = t('Ask about this page, or tell it what you did…');
    }
  }
  function errorLine(text) {
    var d = document.createElement('div');
    d.className = 'ai-error';
    d.textContent = text;
    el.log.appendChild(d);
    scrollDown();
  }
  function scrollDown() { el.log.scrollTop = el.log.scrollHeight; }

  // ------------------------------------------------------------------ outlining records on the page
  // How each kind of record is marked on the pages that draw it (the row writers
  // app/cage_rows.py and app/mouse_rows.py), and data-ref="kind:id" anywhere.
  var WHERE = {
    cage: function (id) { return 'tr[data-cage-row-id="' + id + '"], [data-cage-card="' + id + '"]'; },
    mouse: function (id) { return 'tr[data-id="' + id + '"][data-mouse_id]'; }
  };
  function findOnPage(ref) {
    var id = String(parseInt(ref.id, 10));
    if (id === 'NaN') { return []; }
    var sel = '[data-ref="' + ref.kind.replace(/[^a-z_]/g, '') + ':' + id + '"]';
    if (WHERE[ref.kind]) { sel += ', ' + WHERE[ref.kind](id); }
    try {
      return Array.prototype.filter.call(document.querySelectorAll(sel), function (n) {
        return !n.closest('.ai-panel');
      });
    } catch (_) { return []; }
  }
  function willChange(refs) {
    (refs || []).forEach(function (r) {
      findOnPage(r).forEach(function (n) {
        n.classList.add('ai-will-change');
        setTimeout(function () { n.classList.remove('ai-will-change'); }, 6000);
      });
    });
  }
  function outline(refs) {
    (refs || []).forEach(function (r) {
      findOnPage(r).forEach(function (n) {
        n.classList.remove('ai-reading');
        void n.offsetWidth;            // start the fade again
        n.classList.add('ai-reading');
        setTimeout(function () { n.classList.remove('ai-reading'); }, 3400);
      });
    });
  }

  // ------------------------------------------------------------------ start
  function start() {
    build();
    document.addEventListener('keydown', function (e) {
      if ((e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && (e.key === 'j' || e.key === 'J')) {
        e.preventDefault();
        toggle();
      } else if (e.key === 'Escape' && isOpen() && el.panel.contains(document.activeElement)) {
        close();
      }
    });
    document.addEventListener('click', function (e) {
      var b = e.target.closest && e.target.closest('[data-ai-ask],[data-ai-placeholder]');
      if (!b || b.closest('.ai-panel')) { return; }
      e.preventDefault();
      ask({ text: b.getAttribute('data-ai-ask') || '', placeholder: b.getAttribute('data-ai-placeholder') || '' });
    });
    var wasOpen = false;
    try { wasOpen = localStorage.getItem(OPEN_KEY) === '1'; } catch (_) { /* storage off */ }
    if (wasOpen) { open(); }
    window.BioAI = { open: open, close: close, toggle: toggle, ask: ask, outline: outline, palette: setPalette,
                     reload: function () { if (isOpen()) { load(); } } };
  }

  if (document.readyState === 'loading') { document.addEventListener('DOMContentLoaded', start); } else { start(); }
}());
