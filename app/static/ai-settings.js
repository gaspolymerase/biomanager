/* Settings → AI panel (templates/settings.html, app/ai_settings.py): the
   person's models and, for admins, the lab's choices.

   In the desktop app (its own window, or a lab server's through its relay)
   the models are kept on this computer (app/ai_accounts.py, /ai/local/…):
   the list in order, with what each used, its limit and balance and why it
   can't answer, and the form adds one to it (form data-store). In a browser
   the form saves the person's model on the server, a model in the lab only.

   A key is sent once, when added, and never comes back: the page knows
   only its last four characters. */
(function () {
  'use strict';

  var t = window.t || function (s, v) {
    return v ? s.replace(/%\((\w+)\)[sd]/g, function (m, k) { return k in v ? v[k] : m; }) : s;
  };
  var esc = window.BioHtml.escape;

  function api(url, body) {
    return fetch(url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
      body: JSON.stringify(body || {})
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (data) {
        if (!r.ok) { throw new Error(data.error || t('The server answered %(code)s.', { code: r.status })); }
        return data;
      });
    });
  }

  // ------------------------------------------------------------------ the person's model
  // Three ways (route), a provider of that way (a tile), then what it needs;
  // Connect saves and checks, and with no model chosen picks the provider's
  // recommended one from what it offers.
  var form = document.querySelector('[data-ai-settings]');
  var dataEl = document.getElementById('ai-settings-data');
  if (form && dataEl) {
    var data = JSON.parse(dataEl.textContent || '{}');
    var providers = data.providers || {};
    var keys = data.keys || {};
    var f = form.elements;
    var msg = form.querySelector('[data-ai-msg]');
    var keyRow = form.querySelector('[data-ai-field="key"]');
    var keyInput = form.querySelector('[data-ai-key-input]');
    var keyRemove = form.querySelector('[data-ai-key-remove]');
    var keyLink = form.querySelector('[data-ai-key-link]');
    var note = form.querySelector('[data-ai-note]');
    var baseRow = form.querySelector('[data-ai-field="base_url"]');
    var baseHint = form.querySelector('[data-ai-base-hint]');
    var presets = form.querySelector('[data-ai-presets]');
    var where = form.querySelector('[data-ai-where]');
    var connect = form.querySelector('[data-ai-connect]');
    var list = document.getElementById('ai-model-list');
    var status = document.querySelector('[data-ai-status]');
    var tryIt = document.querySelector('[data-ai-try]');
    var clis = data.clis || {};
    var store = form.dataset.store || '';       // the desktop's own: /ai/local
    var mine = document.querySelector('[data-ai-mine]');
    var local = null;                           // what the desktop keeps (GET /ai/local/state)
    var ownFolder = form.querySelector('[data-ai-field="own_folder"]');
    var admin = !!(mine && mine.dataset.admin);
    var toast = function (text, tone) { if (window.BiomanagerShell) { window.BiomanagerShell.toast(text, tone); } };

    // In the desktop app the form to add a model opens from "+ Add a model",
    // and is open by itself only while there is none.
    var addBox = document.querySelector('[data-ai-add]');
    var addOpen = document.querySelector('[data-ai-add-open]');
    var addClose = document.querySelector('[data-ai-add-close]');
    var showAdd = function (on) {
      if (!store || !addBox) { return; }
      var none = !local || !local.order.length;
      addBox.hidden = !(on || none);
      if (addOpen) { addOpen.setAttribute('aria-expanded', addBox.hidden ? 'false' : 'true'); addOpen.hidden = !addBox.hidden; }
      if (addClose) { addClose.hidden = none; }
    };

    var say = function (text, ok) {
      msg.textContent = text || '';
      if (ok === undefined) { msg.removeAttribute('data-ok'); } else { msg.dataset.ok = ok ? '1' : '0'; }
    };
    var short = function (label) { return label.split(' (')[0]; };
    var isCli = function (p) { return (providers[p] || {}).adapter === 'cli'; };
    var needsKey = function (p) { return p !== 'local' && p !== 'other' && !isCli(p); };
    var routeOf = function (p) {
      var info = providers[p] || {};
      return info.adapter === 'cli' ? 'sub' : (info.region === 'lab' || info.region === 'any') ? 'lab' : 'key';
    };
    var tiles = function () { return Array.prototype.slice.call(form.querySelectorAll('input[name="provider"]')); };
    var chosen = function () {
      var on = tiles().filter(function (x) { return x.checked; })[0];
      return on ? on.value : '';
    };
    var current = chosen();

    var CLI_COMPANY = { claude_code: 'Anthropic', codex: 'OpenAI', gemini_cli: 'Google', qwen_code: 'Qwen' };
    var whereText = function (p) {
      var info = providers[p] || {};
      if (!p) { return ''; }
      if (p === 'local') { return t('Stays on this computer or the lab network'); }
      if (isCli(p)) {
        return t('Goes to %(name)s (%(where)s), through %(cli)s on this computer', {
          name: CLI_COMPANY[p],
          where: info.region === 'US' ? t('US') : t('China'), cli: short(info.label || p) });
      }
      if (p === 'other') {
        var host = '';
        try { host = new URL(f.base_url.value).hostname; } catch (_) { /* not an address yet */ }
        return host ? t('Goes to %(host)s', { host: host }) : t('Goes to the server you give');
      }
      return t('Goes to %(name)s (%(where)s)', { name: short(info.label || p), where: info.region === 'US' ? t('US') : t('China') });
    };

    // Only the chosen way's providers; one of them chosen if any can be.
    var ask = form.querySelector('[data-ai-ask]');
    var showRoute = function (route) {
      tiles().forEach(function (x) { x.closest('.ai-tile').hidden = routeOf(x.value) !== route; });
      // The ask card and each way's note (data-route-for) show under the ways they are about.
      form.querySelectorAll('[data-route-for]').forEach(function (el) {
        el.hidden = el.dataset.routeFor.split(' ').indexOf(route) < 0;
      });
      if (routeOf(current) !== route || !current) {
        var first = tiles().filter(function (x) { return routeOf(x.value) === route && !x.disabled; })[0];
        tiles().forEach(function (x) { x.checked = false; });
        if (first) { first.checked = true; }
        current = first ? first.value : '';
        say('');
        show(current, true);
      }
    };

    var show = function (p, fresh) {
      var info = providers[p] || {};
      var urls = info.base_urls || [];
      connect.disabled = !p;
      // The address: typed for a local or other server; one of the provider's own otherwise.
      f.base_url.hidden = urls.length > 0;
      f.base_choice.hidden = urls.length < 2;
      baseRow.hidden = !p || urls.length === 1 || isCli(p);
      presets.hidden = p !== 'local';
      if (urls.length) {
        f.base_choice.innerHTML = urls.map(function (u) {
          return '<option value="' + esc(u) + '">' + esc(new URL(u).hostname) + '</option>';
        }).join('');
        var keep = urls.indexOf(f.base_url.value) >= 0 ? f.base_url.value : urls[0];
        f.base_choice.value = keep;
        f.base_url.value = keep;
        baseHint.textContent = t('Which of its regions to use.');
      } else {
        if (fresh) { f.base_url.value = p === 'local' ? 'http://127.0.0.1:11434/v1' : ''; }
        f.base_url.placeholder = p === 'local' ? 'http://127.0.0.1:11434/v1' : 'https://api.example.com/v1';
        baseHint.textContent = p === 'local'
          ? t('Ollama: http://127.0.0.1:11434/v1 · LM Studio: http://127.0.0.1:1234/v1')
          : t('Its OpenAI-compatible address, ending in /v1 or the like.');
      }
      // The key: needed for a provider's API, optional for a server of the lab's own or another, none for a CLI.
      keyRow.hidden = !p || isCli(p) || (!store && !keys[p]);
      keyInput.value = '';
      keyInput.placeholder = keys[p] ? t('Saved: ends in %(last4)s. Type a new one to replace it.', { last4: keys[p] })
        : (needsKey(p) ? t('Paste your key') : t('If the server asks for one'));
      keyRemove.hidden = !keys[p];
      keyLink.hidden = !info.key_url;
      if (info.key_url) { keyLink.href = info.key_url; }
      note.textContent = info.note ? t(info.note) : '';
      if (isCli(p) && clis[p]) {
        note.textContent += ' ' + (!clis[p].installed ? t('Not installed: %(how)s', { how: clis[p].install })
          : clis[p].signed_in === false ? t('Found %(version)s, not signed in: %(how)s', { version: clis[p].version || short(info.label), how: clis[p].sign_in })
          : t('Found: %(version)s.', { version: clis[p].version || short(info.label) }));
      }
      note.hidden = !note.textContent.trim();
      if (ownFolder) {
        var has = local && local.accounts.some(function (a) { return a.provider === p; });
        ownFolder.hidden = !(has && (p === 'claude_code' || p === 'codex'));
        if (ownFolder.hidden) { f.own_folder.checked = false; }
      }
      if (fresh) { f.model.value = ''; list.innerHTML = ''; }
      f.model.placeholder = isCli(p) ? t('Its own default, or one it knows (e.g. %(model)s)', { model: info.placeholder || 'sonnet' })
        : (info.placeholder ? t('Recommended: %(model)s', { model: info.placeholder }) : '');
      where.textContent = whereText(p);
    };

    var setStatus = function (ready, title, sub) {
      if (!status) { return; }
      status.dataset.ready = ready ? '1' : '';
      status.querySelector('[data-ai-status-title]').textContent = title;
      status.querySelector('[data-ai-status-sub]').textContent = sub;
      if (tryIt) { tryIt.hidden = !ready; }
    };
    var showStatus = function (m) {
      if (!status || !m || store) { return; }   // the desktop's: from its list (drawStatus)
      var info = providers[m.provider] || {};
      setStatus(m.ready, m.ready ? t('Cyto answers with %(name)s', { name: t(info.label || m.provider) }) : t('Cyto has no model yet'),
        m.ready ? (m.model || t('its own default model')) + ' · ' + ((m.destination || {}).text || whereText(m.provider))
          : t('Choose one below: it takes a minute.'));
    };

    // The provider's recommended model if it offers it, else the first it lists.
    var pick = function (p, models) {
      var want = (providers[p] || {}).placeholder || '';
      if (want && models.indexOf(want) >= 0) { return want; }
      var near = models.filter(function (x) { return want && x.indexOf(want.split(':')[0]) === 0; })[0];
      return near || models[0] || '';
    };

    var save = function (body) {
      if (store) { return addHere(body); }
      return api('/ai/settings', body).then(function (res) {
        var m = res.model || {};
        if (m.key_last4) { keys[current] = m.key_last4; }
        return res;
      });
    };

    // ---------------------------------------------------------------- the desktop's list
    var lang = document.documentElement.lang || undefined;
    var compact = function (n) {
      try { return new Intl.NumberFormat(lang, { notation: 'compact', maximumFractionDigits: 2 }).format(n || 0); }
      catch (_) { return Number(n || 0).toLocaleString(); }
    };
    var money = function (b) {
      try { return new Intl.NumberFormat(lang, { style: 'currency', currency: b.currency }).format(b.amount); }
      catch (_) { return b.amount + ' ' + b.currency; }
    };
    var regionsQuery = function () { return mine ? '?regions=' + encodeURIComponent(mine.dataset.regions || '') : ''; };
    var get = function (url) {
      return fetch(url, { credentials: 'same-origin', headers: { Accept: 'application/json' } }).then(function (r) {
        return r.json().then(function (d) { if (!r.ok) { throw new Error(d.error || r.status); } return d; });
      });
    };
    var addHere = function (body) {
      body.label = f.label ? f.label.value.trim() : '';
      body.own_folder = !!(f.own_folder && f.own_folder.checked);
      body.first = true;
      return api(store + '/accounts', body).then(function (res) {
        local = res.state || local;
        drawMine();
        var first = (local && local.first) || {};
        var info = providers[body.provider] || {};
        res.model = { provider: body.provider, model: res.picked || body.model, ready: !!(local && local.ready),
                      destination: { text: first.destination || whereText(body.provider) } };
        if (res.picked) { res.message = t('Ready: %(model)s answers.', { model: res.picked }); res.picked = null; }
        if (res.reachable && !res.message) { res.message = t('Added: %(name)s answers first.', { name: short(info.label || body.provider) }); }
        res.local = true;
        if (f.label) { f.label.value = ''; }
        return res;
      });
    };
    var loadMine = function () {
      if (!mine || !store) { return Promise.resolve(); }
      return get(store + '/state' + regionsQuery()).then(function (s) { local = s; drawMine(); show(current, false); })
        .catch(function (err) { setStatus(false, t('Your models can’t be read'), err.message); showAdd(true); });
    };

    // Why one can't answer, as this person can act on it: an admin allows it below.
    var whyOf = function (e) { return e.needs_approval && admin ? t('the lab allows local models only') : e.why; };

    // Who answers, said with the list's own name for it, and which before it are skipped and why;
    // then who takes over when it runs out.
    var useBox = document.querySelector('[data-ai-status-use]');
    var drawStatus = function () {
      var order = local.order;
      var month = local.accounts.reduce(function (n, a) { return n + ((a.usage || {}).month || 0); }, 0);
      if (useBox) {
        useBox.hidden = !month;
        useBox.querySelector('[data-ai-status-use-n]').textContent = compact(month);
      }
      if (!order.length) { setStatus(false, t('Cyto has no model yet'), t('Choose one below: it takes a minute.')); return; }
      var first = local.first;
      var ids = order.map(function (e) { return e.id; });
      var at = first ? ids.indexOf(first.id) : order.length;
      // Those skipped, one line per reason: "Skipped Claude Code: out of quota until 17:39".
      var reasons = [];
      var names = {};
      order.slice(0, at).forEach(function (e) {
        var why = whyOf(e);
        if (!names[why]) { names[why] = []; reasons.push(why); }
        names[why].push(e.label);
      });
      var skipped = reasons.map(function (why) {
        var v = { names: names[why].join(', '), why: why };
        return first ? t('Skipped %(names)s: %(why)s', v) : t('%(names)s: %(why)s', v);
      });
      if (first) {
        var next = order.slice(at + 1).filter(function (e) { return !e.why; })[0];
        setStatus(true, t('Cyto answers with %(name)s', { name: first.label }),
          skipped.concat([next ? t('When it runs out, %(name)s takes over', { name: next.label }) : first.destination]).join(' · '));
      } else {
        setStatus(false, t('None of your models can answer now'), skipped.join(' · '));
      }
    };

    // How much an account used this month: against its limit, a thin bar that turns amber near it.
    var usageOf = function (a) {
      var used = a.usage || {};
      var today = t('%(n)s tokens today', { n: compact(used.today) });
      if (!a.monthly_limit) {
        return '<span class="ai-use" title="' + esc(today) + '"><span class="ai-use-n">' +
          esc(t('%(used)s tokens this month', { used: compact(used.month) })) + '</span></span>';
      }
      var share = Math.min(1, (used.month || 0) / a.monthly_limit);
      return '<span class="ai-use" title="' + esc(today) + '"><span class="ai-use-n">' +
        esc(t('%(used)s / %(limit)s this month', { used: compact(used.month), limit: compact(a.monthly_limit) })) + '</span>' +
        '<span class="ai-use-bar"' + (share >= 0.9 ? ' data-tone="warn"' : '') + ' data-share="' + share + '"><i></i></span></span>';
    };

    // A row's face: the provider's letter on its own tint (the Mono look turns the tints grey).
    var MONO = {
      claude_code: ['C', 'amber'], anthropic: ['C', 'amber'], codex: ['C', 'teal'], openai: ['O', 'teal'],
      gemini_cli: ['G', 'sky'], gemini: ['G', 'sky'], qwen_code: ['Q', 'violet'], qwen: ['Q', 'violet'],
      deepseek: ['D', 'sky'], kimi: ['K', 'ink'], glm: ['G', 'violet'], doubao: ['D', 'sky'], minimax: ['M', 'pink'],
      xai: ['X', 'ink'], openrouter: ['O', 'ink'], local: ['L', 'brand'], other: ['', 'ink']
    };
    var monogram = function (e) {
      var m = MONO[e.provider] || ['', 'ink'];
      var letter = m[0] || (e.label || '?').charAt(0).toUpperCase();
      return '<span class="ai-mono" data-tone="' + m[1] + '" aria-hidden="true">' + esc(letter) + '</span>';
    };
    // How it is reached, where it runs and where what you write goes, in one line.
    var lineOf = function (e, a) {
      var info = providers[e.provider] || {};
      var where = info.region === 'US' ? t('US') : t('China');
      if (isCli(e.provider)) {
        return [t('Subscription'), t('runs on this computer'), t('goes to %(name)s (%(where)s)', { name: CLI_COMPANY[e.provider], where: where })];
      }
      if (e.provider === 'local' || e.provider === 'other') {
        var host = '';
        try { host = new URL(a.base_url || '').host; } catch (_) { /* no address */ }
        return [e.provider === 'local' ? t('In the lab') : (e.destination || a.destination || ''), host].filter(Boolean);
      }
      return [t('API key'), t('goes to %(name)s (%(where)s)', { name: short(info.label || e.provider), where: where })];
    };
    var LOCK = '<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="3" y="7" width="10" height="7" rx="2"/><path d="M5.5 7V5a2.5 2.5 0 0 1 5 0v2" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>';

    var drawMine = function () {
      if (!mine || !local) { return; }
      var list = mine.querySelector('[data-ai-order]');
      var byId = {};
      local.accounts.forEach(function (a) { byId[a.id] = a; });
      mine.hidden = !local.order.length;
      var many = local.order.length > 1;
      list.innerHTML = local.order.map(function (e) {
        var a = byId[e.account] || {};
        var locked = !!(e.why && e.needs_approval);
        var tag = '';
        if (e.why && !locked) {
          tag = '<span class="ai-tag" data-tone="warn">' + esc(whyOf(e)) + '</span>';
        } else if (local.first && local.first.id === e.id) {
          tag = '<span class="ai-pill">' + esc(t('In use')) + '</span>';
        }
        var chips = (a.balance ? '<span class="ai-chip" title="' + esc(t('Balance')) + '">' + esc(money(a.balance)) + '</span>' : '') +
          (a.last4 ? '<span class="ai-chip" title="' + esc(t('Its key ends in %(last4)s', { last4: a.last4 })) + '">…' + esc(a.last4) + '</span>' : '');
        var signIn = a.cli && a.cli.signed_in === false && a.sign_in
          ? '<code class="ai-order-cmd">' + esc(a.sign_in) + '</code>' : '';
        // The lab's approval is what stops it: said here once, with who to ask (an admin: where to allow it).
        var side = locked
          ? '<span class="ai-order-locked"><span class="ai-lock">' + LOCK + '</span>' + esc(t('Not allowed by the lab')) + '</span>' +
            (admin ? '<button type="button" class="ai-link" data-ai-to-lab title="' + esc(t('Allow it under Models the lab allows, below.')) + '">' + esc(t('Allow it below')) + '</button>'
              : '<button type="button" class="ai-link" data-act="ask">' + esc(t('Ask an admin')) + '</button>')
          : usageOf(a);
        return '<li class="ai-order-row" data-entry="' + esc(e.id) + '" data-account="' + esc(e.account) + '"' +
            (e.why ? ' data-off="1"' : '') + (locked ? ' data-locked="1"' : '') + '>' +
          (many ? '<button type="button" class="ai-order-grip" data-grip aria-label="' +
            esc(t('Move %(name)s: drag it, or press the up or down arrow', { name: e.label })) + '">' +
            '<svg viewBox="0 0 10 16" aria-hidden="true"><circle cx="3" cy="3" r="1.3"/><circle cx="7" cy="3" r="1.3"/><circle cx="3" cy="8" r="1.3"/><circle cx="7" cy="8" r="1.3"/><circle cx="3" cy="13" r="1.3"/><circle cx="7" cy="13" r="1.3"/></svg></button>' : '') +
          monogram(e) +
          '<span class="ai-order-main">' +
            '<span class="ai-order-line"><b>' + esc(e.label) + '</b>' + tag + chips + '</span>' +
            '<small class="ai-order-sub">' + esc(lineOf(e, a).join(' · ')) + '</small>' + signIn + '</span>' +
          '<span class="ai-order-side">' + side + '</span>' +
          '<button type="button" class="ai-order-more" data-act="menu" aria-haspopup="menu" aria-expanded="false" aria-label="' +
            esc(t('More for %(name)s', { name: e.label })) + '">⋯</button>' +
          '</li>';
      }).join('');
      list.querySelectorAll('.ai-use-bar[data-share] i').forEach(function (bar) {
        bar.style.width = (parseFloat(bar.parentNode.dataset.share) * 100).toFixed(1) + '%';
      });
      drawStatus();
      showAdd(addBox && !addBox.hidden && local.order.length > 0);
    };

    // ---------------------------------------------------------------- changing the list
    var reorder = function (ids, focusId) {
      var refocus = function () {
        var grip = focusId && mine.querySelector('[data-entry="' + focusId + '"] [data-grip]');
        if (grip) { grip.focus(); }
      };
      return api(store + '/order', { entries: ids }).then(function (res) {
        local = res.state || local;
        drawMine();
        refocus();
      }).then(loadMine).then(refocus).catch(function (err) { toast(err.message, 'error'); loadMine(); });
    };
    var idsInList = function () {
      return Array.prototype.map.call(mine.querySelectorAll('[data-entry]'), function (li) { return li.dataset.entry; });
    };

    // ⋯: its limit, check it, remove it.
    var menu = null;
    var closeMenu = function () {
      if (!menu) { return; }
      if (menu._anchor) { menu._anchor.setAttribute('aria-expanded', 'false'); }
      menu.remove();
      menu = null;
    };
    var rowAction = function (act, row) {
      var done = function (res) {
        local = res.state || local;
        drawMine();
        if (res.message) { toast(res.message, res.reachable ? undefined : 'error'); }
      };
      var fail = function (err) { toast(err.message, 'error'); };
      var acct = local.accounts.filter(function (a) { return a.id === row.dataset.account; })[0] || {};
      if (act === 'limit') {
        window.BioDialog.prompt(t('Tokens this account may use in a month (0 for no limit):'), String(acct.monthly_limit || 0),
          { okLabel: t('Save') }).then(function (said) {
          if (said === null) { return; }
          api(store + '/accounts/' + row.dataset.account, { monthly_limit: parseInt(said, 10) || 0 }).then(done).then(loadMine).catch(fail);
        });
      } else if (act === 'check') {
        toast(t('Connecting…'));
        api(store + '/accounts/' + row.dataset.account + '/check', {}).then(done).then(loadMine).catch(fail);
      } else if (act === 'remove') {
        window.BioDialog.confirm(t('Remove this account from this computer? Its key and what it used go with it.'), { danger: true }).then(function (ok) {
          if (ok) { api(store + '/accounts/' + row.dataset.account + '/remove', {}).then(done).then(loadMine).catch(fail); }
        });
      }
    };
    var openMenu = function (button) {
      closeMenu();
      var row = button.closest('[data-entry]');
      menu = document.createElement('div');
      menu.className = 'menu ai-order-menu';
      menu.setAttribute('role', 'menu');
      menu.innerHTML = '<button type="button" class="menu-item" role="menuitem" data-do="limit">' + esc(t('Monthly limit…')) + '</button>' +
        '<button type="button" class="menu-item" role="menuitem" data-do="check">' + esc(t('Check it answers')) + '</button>' +
        '<button type="button" class="menu-item menu-item-danger" role="menuitem" data-do="remove">' + esc(t('Remove…')) + '</button>';
      document.body.appendChild(menu);
      var r = button.getBoundingClientRect();
      menu.style.top = (r.bottom + 6) + 'px';
      menu.style.left = Math.max(8, Math.min(r.right - menu.offsetWidth, window.innerWidth - menu.offsetWidth - 8)) + 'px';
      menu._anchor = button;
      button.setAttribute('aria-expanded', 'true');
      menu.querySelector('.menu-item').focus();
      menu.addEventListener('click', function (e) {
        var item = e.target.closest('[data-do]');
        if (!item) { return; }
        closeMenu();
        rowAction(item.dataset.do, row);
      });
      menu.addEventListener('keydown', function (e) {
        var items = Array.prototype.slice.call(menu.querySelectorAll('.menu-item'));
        var at = items.indexOf(document.activeElement);
        if (e.key === 'Escape') { e.preventDefault(); button.focus(); closeMenu(); }
        else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
          e.preventDefault();
          items[(at + (e.key === 'ArrowDown' ? 1 : items.length - 1)) % items.length].focus();
        }
      });
    };
    document.addEventListener('pointerdown', function (e) {
      if (menu && !menu.contains(e.target) && !(menu._anchor && menu._anchor.contains(e.target))) { closeMenu(); }
    });
    window.addEventListener('scroll', closeMenu, true);

    // Drag a row by its handle to put it elsewhere in the order.
    var dragging = null;
    if (mine) {
      mine.addEventListener('pointerdown', function (e) {
        var grip = e.target.closest('[data-grip]');
        if (!grip || e.button !== 0) { return; }
        e.preventDefault();
        dragging = { row: grip.closest('[data-entry]'), before: idsInList().join(), grip: grip };
        dragging.row.classList.add('is-dragging');
        grip.setPointerCapture(e.pointerId);
      });
      mine.addEventListener('pointermove', function (e) {
        if (!dragging) { return; }
        var rows = Array.prototype.slice.call(mine.querySelectorAll('[data-entry]'));
        var over = rows.filter(function (li) {
          var r = li.getBoundingClientRect();
          return li !== dragging.row && e.clientY > r.top && e.clientY < r.bottom;
        })[0];
        if (!over) { return; }
        var r = over.getBoundingClientRect();
        over.parentNode.insertBefore(dragging.row, e.clientY < r.top + r.height / 2 ? over : over.nextSibling);
      });
      var drop = function () {
        if (!dragging) { return; }
        var was = dragging;
        dragging = null;
        was.row.classList.remove('is-dragging');
        var ids = idsInList();
        if (ids.join() !== was.before) { reorder(ids); }
      };
      mine.addEventListener('pointerup', drop);
      mine.addEventListener('pointercancel', drop);

      mine.addEventListener('keydown', function (e) {
        var grip = e.target.closest('[data-grip]');
        if (!grip || (e.key !== 'ArrowUp' && e.key !== 'ArrowDown')) { return; }
        e.preventDefault();
        var ids = idsInList();
        var id = grip.closest('[data-entry]').dataset.entry;
        var at = ids.indexOf(id);
        var to = e.key === 'ArrowUp' ? at - 1 : at + 1;
        if (to < 0 || to >= ids.length) { return; }
        ids.splice(to, 0, ids.splice(at, 1)[0]);
        reorder(ids, id);
      });

      mine.addEventListener('click', function (e) {
        var b = e.target.closest('[data-act]');
        var row = b && b.closest('[data-entry]');
        if (!row) { return; }
        if (b.dataset.act === 'menu') { if (menu && menu._anchor === b) { closeMenu(); } else { openMenu(b); } }
        else if (b.dataset.act === 'ask') {
          // Waiting on the lab's approval: the form, on a way that asks for it, open at the card that asks.
          showAdd(true);
          if (ask && ask.hidden) {
            var sub = form.querySelector('input[name="route"][value="sub"]');
            sub.checked = true;
            showRoute('sub');
          }
          if (ask) { ask.scrollIntoView({ block: 'center', behavior: 'smooth' }); }
        }
      });
    }
    var serverKeys = document.querySelector('[data-ai-server-keys]');
    if (serverKeys) {
      serverKeys.addEventListener('click', function (e) {
        var keyBtn = e.target.closest('[data-ai-server-key]');
        if (!keyBtn) { return; }
        api('/ai/keys/remove', { provider: keyBtn.dataset.aiServerKey }).then(function () {
          keyBtn.closest('.ai-server-key').remove();
          if (!serverKeys.querySelector('.ai-server-key')) { serverKeys.remove(); }
        }).catch(function (err) { toast(err.message, 'error'); });
      });
    }
    if (addOpen) {
      addOpen.addEventListener('click', function () {
        showAdd(true);
        addBox.scrollIntoView({ block: 'start', behavior: 'smooth' });
      });
    }
    if (addClose) {
      addClose.addEventListener('click', function () { say(''); showAdd(false); if (addOpen) { addOpen.focus(); } });
    }

    form.addEventListener('change', function (e) {
      if (e.target.name === 'route') { showRoute(e.target.value); }
      else if (e.target.name === 'provider') { current = e.target.value; say(''); show(current, true); }
      else if (e.target.name === 'base_choice') { f.base_url.value = f.base_choice.value; }
    });
    f.base_url.addEventListener('input', function () { where.textContent = whereText(current); });
    presets.addEventListener('click', function (e) {
      var b = e.target.closest('[data-ai-preset]');
      if (!b) { return; }
      f.base_url.value = b.dataset.aiPreset;
      where.textContent = whereText(current);
    });

    // Cloud providers the lab hasn't approved for this person: ask its admins (POST /ai/cloud/request).
    var askSend = function () {
      var regions = Array.prototype.slice.call(ask.querySelectorAll('input[name="ask_region"]:checked'))
        .map(function (x) { return x.value; });
      var noteInput = ask.querySelector('input[name="ask_note"]');
      api('/ai/cloud/request', { regions: regions, note: noteInput ? noteInput.value : '' }).then(function () {
        toast(t('Asked. You get a notification when an admin answers.'));
        setTimeout(function () { location.reload(); }, 600);
      }).catch(function (err) { toast(err.message, 'error'); });
    };
    if (ask) {
      ask.addEventListener('click', function (e) {
        if (e.target.closest('[data-ai-ask-send]')) { askSend(); }
        if (e.target.closest('[data-ai-ask-cancel]')) {
          api('/ai/cloud/cancel').then(function () { location.reload(); })
            .catch(function (err) { toast(err.message, 'error'); });
        }
      });
      ask.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' && e.target.name === 'ask_note') { e.preventDefault(); askSend(); }
      });
    }

    form.addEventListener('submit', function (e) {
      e.preventDefault();
      if (!current) { return; }
      say(t('Connecting…'));
      connect.disabled = true;
      var body = { provider: current, base_url: f.base_url.value, model: f.model.value.trim() };
      if (keyInput.value.trim()) { body.key = keyInput.value; }
      save(body).then(function (res) {
        keyInput.value = '';
        var models = res.models || [];
        list.innerHTML = models.map(function (name) { return '<option value="' + esc(name) + '">'; }).join('');
        // Reached it with no model chosen: the recommended one, saved.
        if (res.reachable && !body.model && models.length && !isCli(current) && !res.local) {
          var chose = pick(current, models);
          f.model.value = chose;
          say(t('Connected. Choosing %(model)s…', { model: chose }));
          return save({ provider: current, base_url: f.base_url.value, model: chose }).then(function (again) {
            again.models = models;
            again.picked = chose;
            return again;
          });
        }
        return res;
      }).then(function (res) {
        var m = res.model || {};
        show(current, false);
        f.model.value = m.model || f.model.value;
        if (m.destination) { where.textContent = m.destination.text; }
        showStatus(m);
        if (!res.reachable) { say(res.message, false); }
        else if (res.local) { say(''); showAdd(false); toast(res.message); }
        else if (isCli(current)) { say(res.message, true); }
        else if (res.message) { say(res.message + ' ' + t('It has: %(names)s', { names: (res.models || []).slice(0, 6).join(', ') }), false); }
        else if (res.picked) { say(t('Ready: %(model)s answers. Another model? Pick it above and connect again.', { model: res.picked }), true); }
        else if (!m.model) { say(t('It answers. Now choose a model from the list.'), true); }
        else { say(t('It answers. Ready.'), true); }
        if (window.BioAI && window.BioAI.reload) { window.BioAI.reload(); }
      }).catch(function (err) { say(err.message, false); })
        .then(function () { connect.disabled = !current; });
    });

    keyRemove.addEventListener('click', function () {
      var name = short((providers[current] || {}).label || current);
      window.BioDialog.confirm(t('Remove your %(name)s key from this server?', { name: name }), { danger: true }).then(function (ok) {
        if (!ok) { return; }
        api('/ai/keys/remove', { provider: current }).then(function (res) {
          delete keys[current];
          show(current, false);
          say(t('Removed.'), true);
          if (res && res.model) { showStatus(res.model); }
          if (window.BioAI && window.BioAI.reload) { window.BioAI.reload(); }
        }).catch(function (err) { say(err.message, false); });
      });
    });

    if (tryIt) {
      tryIt.addEventListener('click', function () {
        if (window.BioAI && window.BioAI.open) { window.BioAI.open(); }
      });
    }

    show(current, false);
    loadMine();
  }

  // ------------------------------------------------------------------ links within the pane
  // "Models the lab allows" (an admin's own tiles and list point there), and
  // a CLI's install command, copied to paste in Terminal.
  document.addEventListener('click', function (e) {
    var toLab = e.target.closest('[data-ai-to-lab]');
    var labBox = document.querySelector('[data-ai-lab]');
    if (toLab && labBox) {
      e.preventDefault();
      labBox.scrollIntoView({ block: 'center', behavior: 'smooth' });
      var select = labBox.querySelector('[data-ai-lab-models]');
      if (select) { select.focus({ preventScroll: true }); }
      return;
    }
    var copy = e.target.closest('[data-ai-copy]');
    if (copy) {
      e.preventDefault();
      var cmd = copy.dataset.aiCopy;
      var said = function () { if (window.BiomanagerShell) { window.BiomanagerShell.toast(t('Copied: %(cmd)s', { cmd: cmd })); } };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(cmd).then(said, function () { window.BioDialog.prompt(t('Run this in Terminal:'), cmd); });
      } else { window.BioDialog.prompt(t('Run this in Terminal:'), cmd); }
    }
  });

  // ------------------------------------------------------------------ 元胞's colours
  // Its face in the status card, then the choice of colours.
  var face = document.querySelector('[data-ai-status-cell]');
  var faceCell = null;
  if (face && window.BioCell) {
    faceCell = window.BioCell.mount(face, { palette: face.getAttribute('data-ai-status-cell') });
    face.closest('.ai-status-avatar').classList.add('has-cell');
  }
  var cellBox = document.querySelector('[data-ai-cell]');
  if (cellBox && window.BioCell) {
    cellBox.querySelectorAll('[data-cell-preview]').forEach(function (cv) {
      var cell = window.BioCell.mount(cv, { palette: cv.getAttribute('data-cell-preview') });
      cv.addEventListener('pointermove', function (e) { cell.pointAt(e.clientX, e.clientY); });
      cv.addEventListener('pointerleave', function () { cell.point(null); });
    });
    cellBox.addEventListener('change', function (e) {
      if (e.target.name !== 'cell') { return; }
      var key = e.target.value;
      api('/ai/cell', { palette: key }).then(function () {
        if (window.BioAI && window.BioAI.palette) { window.BioAI.palette(key); }
        if (faceCell) { faceCell.palette(key); }
        if (window.BiomanagerShell) { window.BiomanagerShell.toast(t('Saved.')); }
      }).catch(function (err) { if (window.BiomanagerShell) { window.BiomanagerShell.toast(err.message, 'error'); } });
    });
  }

  // ------------------------------------------------------------------ the lab's choices (admins)
  var lab = document.querySelector('[data-ai-lab]');
  if (lab) {
    var models = lab.querySelector('[data-ai-lab-models]');
    models.addEventListener('change', function () {
      api('/ai/lab', { models: models.value }).then(function () {
        // Every tile's reason, and the people's approvals, follow the lab's choice: drawn again.
        if (window.BiomanagerShell) { window.BiomanagerShell.toast(t('Saved.')); }
        setTimeout(function () { location.reload(); }, 400);
      }).catch(function (err) { if (window.BiomanagerShell) { window.BiomanagerShell.toast(err.message, 'error'); } });
    });
    // One person's cloud providers: approve (all, US only, China only), decline, or take back.
    lab.addEventListener('click', function (e) {
      var b = e.target.closest('[data-ai-grant]');
      if (!b) { return; }
      var row = b.closest('[data-username]');
      var regions = b.dataset.aiGrant ? b.dataset.aiGrant.split(',') : [];
      b.disabled = true;
      api('/ai/lab/cloud', { username: row.dataset.username, regions: regions }).then(function () {
        if (window.BiomanagerShell) { window.BiomanagerShell.toast(t('Saved.')); }
        setTimeout(function () { location.reload(); }, 400);
      }).catch(function (err) {
        b.disabled = false;
        if (window.BiomanagerShell) { window.BiomanagerShell.toast(err.message, 'error'); }
      });
    });
    var removeAll = lab.querySelector('[data-ai-remove-all]');
    if (removeAll) removeAll.addEventListener('click', function () {
      window.BioDialog.confirm(t('Remove every API key kept on this server, everyone’s? Each person adds theirs again to go on using the AI panel.'), { danger: true }).then(function (ok) {
        if (!ok) { return; }
        api('/ai/lab/remove-keys').then(function (res) {
          removeAll.disabled = true;
          if (window.BiomanagerShell) { window.BiomanagerShell.toast(t('%(n)s keys removed.', { n: res.removed })); }
          setTimeout(function () { location.reload(); }, 600);
        }).catch(function (err) { if (window.BiomanagerShell) { window.BiomanagerShell.toast(err.message, 'error'); } });
      });
    });
  }

  // ------------------------------------------------------------------ what the AI knows about you
  // The person's memories (app/ai_memory.py): each line's words are saved
  // when it is left; × forgets it, with Undo; Forget everything asks first.
  var mem = document.querySelector('[data-ai-memories]');
  if (mem) {
    var list = mem.querySelector('[data-ai-memory-list]');
    var none = mem.querySelector('[data-ai-memory-none]');
    var foot = mem.querySelector('[data-ai-memory-foot]');
    var toast = function (text, kind) { if (window.BiomanagerShell) { window.BiomanagerShell.toast(text, kind); } };
    var draw = function (rows) {
      list.innerHTML = '';
      rows.forEach(function (m) {
        var li = document.createElement('li');
        li.className = 'set-row ai-memory-row';
        li.dataset.id = m.id;
        li.innerHTML = '<input class="ai-memory-input" maxlength="400" aria-label="' + esc(t('What the AI remembers')) +
          '" value="' + esc(m.text) + '"><small class="ai-memory-when">' + esc(m.updated) + '</small>' +
          '<button type="button" class="btn btn-sm btn-ghost" data-ai-memory-forget aria-label="' + esc(t('Forget')) +
          '" title="' + esc(t('Forget')) + '">×</button>';
        li.querySelector('input').dataset.was = m.text;
        list.appendChild(li);
      });
      none.hidden = rows.length > 0;
      foot.hidden = rows.length === 0;
    };
    var load = function () {
      return fetch('/ai/memories', { credentials: 'same-origin', headers: { 'Accept': 'application/json' } })
        .then(function (r) { return r.ok ? r.json() : { memories: [] }; })
        .then(function (data) { draw(data.memories || []); });
    };
    load();
    list.addEventListener('change', function (e) {
      var input = e.target.closest('.ai-memory-input');
      if (!input) { return; }
      var id = input.closest('[data-id]').dataset.id;
      api('/ai/memories/' + id, { text: input.value }).then(function (res) {
        draw(res.memories || []);
        toast(t('Saved.'));
      }).catch(function (err) { input.value = input.dataset.was; toast(err.message, 'danger'); });
    });
    list.addEventListener('click', function (e) {
      var b = e.target.closest('[data-ai-memory-forget]');
      if (!b) { return; }
      var row = b.closest('[data-id]');
      var text = row.querySelector('input').dataset.was;
      api('/ai/memories/' + row.dataset.id + '/delete').then(function (res) {
        draw(res.memories || []);
        if (window.BiomanagerShell) {
          window.BiomanagerShell.toast(t('Forgotten.'), 'ok', { action: { label: t('Undo'), run: function () {
            api('/ai/memories', { text: text }).then(function (back) { draw(back.memories || []); })
              .catch(function (err) { toast(err.message, 'danger'); });
          } } });
        }
      }).catch(function (err) { toast(err.message, 'danger'); });
    });
    mem.querySelector('[data-ai-forget-all]').addEventListener('click', function () {
      window.BioDialog.confirm(t('Forget everything the AI remembers about you? Your later conversations start without it.'), { danger: true, okLabel: t('Forget everything') }).then(function (ok) {
        if (!ok) { return; }
        api('/ai/memories/forget').then(function () { draw([]); toast(t('Forgotten.')); })
          .catch(function (err) { toast(err.message, 'danger'); });
      });
    });
  }
})();
