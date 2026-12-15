/* Settings → AI panel (templates/settings.html, app/ai_settings.py): the
   person's model and their own API key, and, for admins, the lab's choices.

   The key is sent once, when saved, and never comes back: the page knows
   only its last four characters (#ai-settings-data "keys"). */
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

    var whereText = function (p) {
      var info = providers[p] || {};
      if (!p) { return ''; }
      if (p === 'local') { return t('Stays on this computer or the lab network'); }
      if (isCli(p)) {
        return t('Goes to %(name)s (%(where)s), through %(cli)s on this computer', {
          name: { claude_code: 'Anthropic', codex: 'OpenAI', gemini_cli: 'Google', qwen_code: 'Qwen' }[p],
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
      if (ask) { ask.hidden = route === 'lab'; }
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
      keyRow.hidden = !p || isCli(p);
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
      if (fresh) { f.model.value = ''; list.innerHTML = ''; }
      f.model.placeholder = isCli(p) ? t('Its own default, or one it knows (e.g. %(model)s)', { model: info.placeholder || 'sonnet' })
        : (info.placeholder ? t('Recommended: %(model)s', { model: info.placeholder }) : '');
      where.textContent = whereText(p);
    };

    var showStatus = function (m) {
      if (!status || !m) { return; }
      var info = providers[m.provider] || {};
      status.dataset.ready = m.ready ? '1' : '';
      status.querySelector('[data-ai-status-title]').textContent = m.ready
        ? t('Cyto answers with %(name)s', { name: t(info.label || m.provider) }) : t('Cyto has no model yet');
      status.querySelector('[data-ai-status-sub]').textContent = m.ready
        ? (m.model || t('its own default model')) + ' · ' + ((m.destination || {}).text || whereText(m.provider))
        : t('Choose one below: it takes a minute.');
      if (tryIt) { tryIt.hidden = !m.ready; }
    };

    // The provider's recommended model if it offers it, else the first it lists.
    var pick = function (p, models) {
      var want = (providers[p] || {}).placeholder || '';
      if (want && models.indexOf(want) >= 0) { return want; }
      var near = models.filter(function (x) { return want && x.indexOf(want.split(':')[0]) === 0; })[0];
      return near || models[0] || '';
    };

    var save = function (body) {
      return api('/ai/settings', body).then(function (res) {
        var m = res.model || {};
        if (m.key_last4) { keys[current] = m.key_last4; }
        return res;
      });
    };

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
    var toast = function (text, tone) { if (window.BiomanagerShell) { window.BiomanagerShell.toast(text, tone); } };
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
        if (res.reachable && !body.model && models.length && !isCli(current)) {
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
  }

  // ------------------------------------------------------------------ 元胞's colours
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
    removeAll.addEventListener('click', function () {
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
})();
