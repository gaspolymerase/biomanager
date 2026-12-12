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
    var baseHint = form.querySelector('[data-ai-base-hint]');
    var where = form.querySelector('[data-ai-where]');
    var list = document.getElementById('ai-model-list');
    var current = f.provider.value;

    var say = function (text, ok) {
      msg.textContent = text || '';
      if (ok === undefined) { msg.removeAttribute('data-ok'); } else { msg.dataset.ok = ok ? '1' : '0'; }
    };
    var short = function (label) { return label.split(' (')[0]; };
    var needsKey = function (p) { return p !== 'local' && p !== 'other'; };

    var whereText = function (p) {
      var info = providers[p] || {};
      if (p === 'local') { return t('Stays on this computer or the lab network'); }
      if (p === 'other') {
        var host = '';
        try { host = new URL(f.base_url.value).hostname; } catch (_) { /* not an address yet */ }
        return host ? t('Goes to %(host)s', { host: host }) : t('Goes to the server you give');
      }
      return t('Goes to %(name)s (%(where)s)', { name: short(info.label || p), where: info.region === 'US' ? t('the US') : t('China') });
    };

    var show = function (p, fresh) {
      var info = providers[p] || {};
      var urls = info.base_urls || [];
      // The address: typed for a local or other server; one of the provider's own otherwise.
      f.base_url.hidden = urls.length > 0;
      f.base_choice.hidden = urls.length < 2;
      form.querySelector('[data-ai-field="base_url"]').hidden = urls.length === 1;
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
      // The key: needed for a provider's API, optional for another server, none for a local one.
      keyRow.hidden = p === 'local';
      keyInput.value = '';
      keyInput.placeholder = keys[p] ? t('Saved: ends in %(last4)s. Type a new one to replace it.', { last4: keys[p] })
        : (needsKey(p) ? t('Paste your key') : t('If the server asks for one'));
      keyRemove.hidden = !keys[p];
      keyLink.hidden = !info.key_url;
      if (info.key_url) { keyLink.href = info.key_url; }
      note.textContent = info.note ? t(info.note) : '';
      if (fresh) { f.model.value = ''; list.innerHTML = ''; }
      f.model.placeholder = info.placeholder ? t('e.g. %(model)s', { model: info.placeholder }) : '';
      where.textContent = whereText(p);
    };

    f.provider.addEventListener('change', function () {
      current = f.provider.value;
      say('');
      show(current, true);
    });
    f.base_choice.addEventListener('change', function () { f.base_url.value = f.base_choice.value; });
    f.base_url.addEventListener('input', function () { where.textContent = whereText(current); });

    form.addEventListener('submit', function (e) {
      e.preventDefault();
      say(t('Checking…'));
      var body = { provider: current, base_url: f.base_url.value, model: f.model.value };
      if (keyInput.value.trim()) { body.key = keyInput.value; }
      api('/ai/settings', body).then(function (res) {
        var m = res.model || {};
        if (m.key_last4) { keys[current] = m.key_last4; }
        keyInput.value = '';
        show(current, false);
        if (m.destination) { where.textContent = m.destination.text; }
        list.innerHTML = (res.models || []).map(function (name) { return '<option value="' + esc(name) + '">'; }).join('');
        if (!res.reachable) { say(res.message, false); }
        else if (res.message) { say(res.message + ' ' + t('It has: %(names)s', { names: (res.models || []).slice(0, 6).join(', ') }), false); }
        else if (!m.model) { say(t('It answers. Now choose a model from the list.'), true); }
        else { say(t('It answers. Ready.'), true); }
        if (window.BioAI && window.BioAI.reload) { window.BioAI.reload(); }
      }).catch(function (err) { say(err.message, false); });
    });

    keyRemove.addEventListener('click', function () {
      var name = short((providers[current] || {}).label || current);
      window.BioDialog.confirm(t('Remove your %(name)s key from this server?', { name: name }), { danger: true }).then(function (ok) {
        if (!ok) { return; }
        api('/ai/keys/remove', { provider: current }).then(function () {
          delete keys[current];
          show(current, false);
          say(t('Removed.'), true);
          if (window.BioAI && window.BioAI.reload) { window.BioAI.reload(); }
        }).catch(function (err) { say(err.message, false); });
      });
    });

    show(current, false);
  }

  // ------------------------------------------------------------------ the lab's choices (admins)
  var lab = document.querySelector('[data-ai-lab]');
  if (lab) {
    var models = lab.querySelector('[data-ai-lab-models]');
    models.addEventListener('change', function () {
      api('/ai/lab', { models: models.value }).then(function (res) {
        if (form) {
          // Providers' own APIs: on or off in the list at once.
          Array.prototype.forEach.call(form.elements.provider.options, function (o) {
            var region = (providers[o.value] || {}).region;
            o.disabled = res.models !== 'any' && (region === 'US' || region === 'China');
          });
        }
        if (window.BiomanagerShell) { window.BiomanagerShell.toast(t('Saved.')); }
      }).catch(function (err) { if (window.BiomanagerShell) { window.BiomanagerShell.toast(err.message, 'error'); } });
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
