/* The AI panel (app/ai_*.py): the button in the bottom-right corner, the panel
   it opens on the right, and the outlines on the page around records the AI
   reads. Drawn only where base.html includes this script (ai_panel_shown).

   The panel stays open, and goes on following a running answer, from page
   to page: whether it is open and its width are kept in this browser
   (localStorage), the conversation on the server (/ai/state).

   The feed (/ai/conversations/<id>/events?since=) is read every POLL_MS
   while an answer runs; its events are app/ai_feed.py's. */
(function () {
  'use strict';

  var POLL_MS = 400;
  var OPEN_KEY = 'biomanager:ai-open';
  var WIDTH_KEY = 'biomanager:ai-width';
  var t = window.t || function (s, v) {
    return v ? s.replace(/%\((\w+)\)[sd]/g, function (m, k) { return k in v ? v[k] : m; }) : s;
  };
  var me = document.currentScript;
  var sprite = (me && me.getAttribute('data-sprite')) || '/static/icons.svg';

  var state = { conv: null, seq: 0, running: false, polling: null, model: null, reply: null, steps: {}, labels: {} };
  var el = {};

  // ------------------------------------------------------------------ helpers
  function icon(name) {
    return '<svg class="icon" aria-hidden="true"><use href="' + sprite + '#' + name + '"></use></svg>';
  }
  var esc = window.BioHtml.escape;     // static/html.js, loaded before every page script
  // A reply as a few paragraphs and lists: **bold**, `code`, "- " items. Escaped first.
  function rich(text) {
    var out = [], list = null;
    esc(text).split(/\n/).forEach(function (line) {
      var inline = line.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>').replace(/`([^`]+)`/g, '<code>$1</code>');
      var item = /^\s*(?:[-*•]|\d+[.)])\s+(.*)$/.exec(inline);
      if (item) {
        if (!list) { list = []; }
        list.push('<li>' + item[1] + '</li>');
        return;
      }
      if (list) { out.push('<ul>' + list.join('') + '</ul>'); list = null; }
      if (inline.trim()) { out.push('<p>' + inline + '</p>'); }
    });
    if (list) { out.push('<ul>' + list.join('') + '</ul>'); }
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
    fab.setAttribute('aria-label', t('AI (⌘J)'));
    fab.title = t('AI (⌘J)');
    fab.innerHTML = icon('sparkle');
    fab.addEventListener('click', toggle);
    document.body.appendChild(fab);
    el.fab = fab;

    var panel = document.createElement('aside');
    panel.className = 'ai-panel';
    panel.setAttribute('aria-label', t('AI'));
    panel.innerHTML =
      '<div class="ai-resize" aria-hidden="true"></div>' +
      '<header class="ai-head">' +
        '<h2>' + icon('sparkle') + esc(t('AI')) + ' <span class="ai-model-chip"></span></h2>' +
        '<button type="button" class="ai-icon-btn" data-ai="new" title="' + esc(t('New conversation')) + '">' + icon('plus') + '</button>' +
        '<button type="button" class="ai-icon-btn" data-ai="gear" title="' + esc(t('Model')) + '">' + icon('settings') + '</button>' +
        '<button type="button" class="ai-icon-btn" data-ai="close" title="' + esc(t('Close (⌘J)')) + '">' + icon('close') + '</button>' +
      '</header>' +
      '<form class="ai-settings" hidden>' +
        '<p class="ai-note">' + esc(t('In this preview the AI is a model on this computer or the lab network: nothing you write leaves the lab. Ollama, LM Studio, vLLM and SGLang work; choose a model that can call tools, such as Qwen3 or gpt-oss.')) + '</p>' +
        '<label>' + esc(t('Server address')) + '<input name="base_url" placeholder="http://127.0.0.1:11434/v1" autocomplete="off"></label>' +
        '<label>' + esc(t('Model')) + '<input name="model" list="ai-models" placeholder="qwen3:8b" autocomplete="off"><datalist id="ai-models"></datalist></label>' +
        '<div class="ai-row"><button type="submit" class="ai-send">' + esc(t('Save and check')) + '</button><p class="ai-msg"></p></div>' +
      '</form>' +
      '<div class="ai-log" aria-live="polite"></div>' +
      '<div class="ai-status" hidden><span class="ai-status-text"></span><button type="button" class="ai-stop">' + esc(t('Stop')) + '</button></div>' +
      '<form class="ai-compose">' +
        '<div class="ai-context"><span class="ai-chip"></span></div>' +
        '<textarea rows="2" placeholder="' + esc(t('Ask about this page, or tell it what you did…')) + '"></textarea>' +
        '<div class="ai-row"><span class="ai-where"></span><button type="submit" class="ai-send">' + esc(t('Send')) + '</button></div>' +
      '</form>';
    document.body.appendChild(panel);
    el.panel = panel;
    el.chip = panel.querySelector('.ai-model-chip');
    el.settings = panel.querySelector('.ai-settings');
    el.log = panel.querySelector('.ai-log');
    el.status = panel.querySelector('.ai-status');
    el.statusText = panel.querySelector('.ai-status-text');
    el.compose = panel.querySelector('.ai-compose');
    el.input = el.compose.querySelector('textarea');
    el.send = el.compose.querySelector('.ai-send');
    el.where = el.compose.querySelector('.ai-where');
    el.context = el.compose.querySelector('.ai-context .ai-chip');

    panel.querySelector('[data-ai="close"]').addEventListener('click', close);
    panel.querySelector('[data-ai="new"]').addEventListener('click', newConversation);
    panel.querySelector('[data-ai="gear"]').addEventListener('click', function () {
      el.settings.hidden = !el.settings.hidden;
      if (!el.settings.hidden) { el.settings.querySelector('input').focus(); }
    });
    el.settings.addEventListener('submit', saveSettings);
    el.compose.addEventListener('submit', function (e) { e.preventDefault(); send(el.input.value); });
    el.input.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(el.input.value); }
    });
    panel.querySelector('.ai-stop').addEventListener('click', stop);
    resizer(panel.querySelector('.ai-resize'));

    var width = parseInt(localStorage.getItem(WIDTH_KEY) || '', 10);
    if (width >= 340 && width <= 720) { document.documentElement.style.setProperty('--ai-w', width + 'px'); }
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
    el.context.textContent = pageContext().title || location.pathname;
    load().then(function () { el.input.focus(); });
  }
  function close() {
    document.body.classList.remove('ai-open');
    remember(false);
  }
  function toggle() { if (isOpen()) { close(); } else { open(); } }

  function load() {
    return api('GET', '/ai/state').then(function (data) {
      state.model = data.model;
      showModel();
      if (!data.model || !data.model.model) { el.settings.hidden = false; }
      setConversation(data.conversation);
    }).catch(function (err) { errorLine(err.message); });
  }

  function showModel() {
    var m = state.model || {};
    el.chip.textContent = m.model ? '· ' + m.model : '';
    el.settings.elements.base_url.value = m.base_url || '';
    el.settings.elements.model.value = m.model || '';
    el.where.textContent = m.model ? t('Stays in the lab') : t('Choose a model first');
  }

  function saveSettings(e) {
    e.preventDefault();
    var msg = el.settings.querySelector('.ai-msg');
    msg.textContent = t('Checking…');
    msg.removeAttribute('data-ok');
    api('POST', '/ai/settings', {
      base_url: el.settings.elements.base_url.value,
      model: el.settings.elements.model.value
    }).then(function (data) {
      state.model = data.model;
      showModel();
      var list = el.settings.querySelector('#ai-models');
      list.innerHTML = (data.models || []).map(function (m) { return '<option value="' + esc(m) + '">'; }).join('');
      if (!data.reachable) {
        msg.dataset.ok = '0'; msg.textContent = data.message;
      } else if (data.message) {
        msg.dataset.ok = '0'; msg.textContent = data.message + ' ' + t('It has: %(names)s', { names: (data.models || []).slice(0, 6).join(', ') });
      } else {
        msg.dataset.ok = '1'; msg.textContent = t('It answers. Ready.');
        setTimeout(function () { el.settings.hidden = true; }, 900);
      }
    }).catch(function (err) { msg.dataset.ok = '0'; msg.textContent = err.message; });
  }

  // ------------------------------------------------------------------ the conversation
  function setConversation(conv) {
    state.conv = conv;
    state.reply = null;
    state.steps = {};
    el.log.innerHTML = '';
    if (!conv || !conv.messages.length) {
      empty();
    } else {
      conv.messages.forEach(function (m) {
        if (m.role === 'user') { userLine(m.text); }
        else if (m.role === 'assistant') { replyBox().innerHTML = rich(m.text); state.reply = null; }
        else if (m.role === 'step') { stepLine(null, m.text, 'done'); }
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
    if (!text || state.running) { return; }
    if (!state.model || !state.model.model) {
      el.settings.hidden = false;
      errorLine(t('Choose a model first: the gear above.'));
      return;
    }
    var ready = state.conv ? Promise.resolve(state.conv) :
      api('POST', '/ai/conversations').then(function (data) { return data.conversation; });
    ready.then(function (conv) {
      if (!state.conv) { setConversation(conv); }
      var hint = el.log.querySelector('.ai-empty');
      if (hint) { hint.remove(); }
      userLine(text);
      el.input.value = '';
      setRunning(true);
      state.reply = null;
      return api('POST', '/ai/conversations/' + conv.id + '/messages', { text: text, context: pageContext() });
    }).then(function (data) {
      if (data) { poll(); }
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
    el.status.hidden = !on;
    if (el.fab) { el.fab.dataset.busy = on ? '1' : ''; }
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
      stepLine(ev.call, ev.label || ev.name, 'running', ev.refs);
      el.statusText.textContent = (ev.label || ev.name) + '…';
      outline(ev.refs);
    } else if (ev.kind === 'tool_done') {
      var step = state.steps[ev.call];
      if (step) {
        step.dataset.state = ev.ok ? 'done' : 'error';
        step.querySelector('.ai-step-mark').textContent = ev.ok ? '✓' : '✕';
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
    } else if (ev.kind === 'proposal') {
      proposalCard(ev);
    } else if (ev.kind === 'error') {
      errorLine(ev.message);
    } else if (ev.kind === 'end') {
      state.reply = null;
      setRunning(false);
    }
    scrollDown();
  }

  function userLine(text) {
    var d = document.createElement('div');
    d.className = 'ai-user';
    d.textContent = text;
    el.log.appendChild(d);
    scrollDown();
  }
  function replyBox() {
    if (!state.reply) {
      state.reply = document.createElement('div');
      state.reply.className = 'ai-reply';
      el.log.appendChild(state.reply);
    }
    return state.reply;
  }
  function stepLine(call, label, st, refs) {
    var d = document.createElement('div');
    d.className = 'ai-step';
    d.dataset.state = st;
    d.innerHTML = '<span class="ai-step-mark">' + (st === 'running' ? '●' : '✓') + '</span><span>' + esc(label) + '</span>';
    if (refs) { chips(d, refs); }
    el.log.appendChild(d);
    if (call) { state.steps[call] = d; }
    return d;
  }
  function chips(step, refs) {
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
      c.textContent = r.label || state.labels[key] || (r.kind + ' ' + r.id);
      c.title = found.length ? t('On this page: show it') : t('Not on this page');
      c.addEventListener('click', function () {
        var now = findOnPage(r);
        if (now.length) {
          now[0].scrollIntoView({ block: 'center', behavior: 'smooth' });
          outline([r]);
        }
      });
      step.appendChild(c);
    });
  }
  function proposalCard(ev) {
    var card = document.createElement('div');
    card.className = 'ai-proposal';
    var warnings = (ev.warnings || []).map(function (w) {
      return '<p class="ai-warn">⚠ ' + esc(typeof w === 'string' ? w : (w.message || JSON.stringify(w))) + '</p>';
    }).join('');
    function words(x) {
      if (typeof x === 'string') { return x; }
      if (x && Array.isArray(x.errors)) { return x.errors.map(words).join(' '); }
      return (x && (x.message || x.error)) || JSON.stringify(x);
    }
    var errors = (ev.errors || []).map(words).filter(Boolean);
    var decided = { approved: t('Approved'), discarded: t('Discarded'), superseded: t('Replaced by a newer one'),
                    expired: t('Expired') }[ev.status];
    card.innerHTML = '<h3>' + esc(t('Proposal #%(id)s', { id: ev.id })) + (decided ? ' · ' + esc(decided) : '') + '</h3>' +
      '<p>' + esc(ev.summary || '') + '</p>' + warnings +
      (errors.length ? '<p class="ai-warn">' + esc(t("BioManager can't apply it as it is:")) + '</p>' +
        errors.slice(0, 4).map(function (e) { return '<p class="ai-err">' + esc(e) + '</p>'; }).join('') : '') +
      (ev.review_url && ev.status === 'pending'
        ? '<a class="ai-review" href="' + esc(ev.review_url) + '">' + esc(t('Review and approve')) + '</a>' : '');
    el.log.appendChild(card);
    if (el.fab && ev.status === 'pending') { el.fab.dataset.waiting = '1'; }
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
    var wasOpen = false;
    try { wasOpen = localStorage.getItem(OPEN_KEY) === '1'; } catch (_) { /* storage off */ }
    if (wasOpen) { open(); }
    window.BioAI = { open: open, close: close, toggle: toggle, outline: outline };
  }

  if (document.readyState === 'loading') { document.addEventListener('DOMContentLoaded', start); } else { start(); }
}());
