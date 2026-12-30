/* The notebook page around the editor: saving, the page's kind, status and
 * tags, and the side panels — sharing, comments, version history, search,
 * protocols. The editor itself is the bundle in notebook-build/
 * (frontend/src/main.js); without it the page falls back to a plain
 * Markdown textarea so nothing is ever locked away.
 */
(function () {
  'use strict';

  var dataEl = document.getElementById('nb-data');
  if (!dataEl) return;
  var DATA = JSON.parse(dataEl.textContent || '{}');
  var page = DATA.page;
  var me = DATA.me || {};
  var canEdit = !!page && (page.role === 'owner' || page.role === 'edit');
  var isOwner = !!page && page.role === 'owner';
  var nb = null; // the mounted editor (BiomanagerNotebook.mount)
  var people = null;

  // ------------------------------------------------------------ helpers

  function $(sel, root) { return (root || document).querySelector(sel); }
  function $$(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
  const esc = BioHtml.escape;
  function icon(name) { return '<svg class="icon" aria-hidden="true"><use href="/static/icons.svg#' + name + '"></use></svg>'; }

  // The page's path and its tools (Share, Comments, Sign, History, •••)
  // float in the window's title row, in place of the word Notebook, so the
  // page itself starts with its title. Moved before anything is wired, and
  // every lookup below is by id or across the document, so nothing minds.
  (function liftHeader() {
    // A phone's title row has no room for them: they stay in the page there.
    if (window.matchMedia && window.matchMedia('(max-width: 767px)').matches) return;
    var top = $('.nb-page-top');
    var title = $('#app-toolbar > .min-w-0');
    var actions = $('#app-toolbar .toolbar-actions');
    if (!top || !title || !actions) return;
    var where = $('.nb-page-where', top);
    var tools = $('.nb-page-tools', top);
    if (where) { title.textContent = ''; title.appendChild(where); }
    if (tools) actions.appendChild(tools);
    document.body.classList.add('nb-header-lifted');
    top.hidden = true;
  })();
  // Dates in the page's language; a label that arrives as a value with its
  // meaning here ("notebook::Note": a page, not a note on a record).
  var LOC = window.BM_LANG === 'zh' ? 'zh-CN' : [];
  function tc(ctx, s) { var k = ctx + '::' + s; var v = t(k); return v === k ? t(s) : v; }
  // Server times are UTC without a zone.
  function when(iso) {
    if (!iso) return null;
    return new Date(/Z|[+-]\d\d:\d\d$/.test(iso) ? iso : iso + 'Z');
  }
  // Times on the lab's clock, not this browser's: "started 16:00" in the
  // header then says what the "Started: 16:00" line in the page says, for
  // everyone, wherever their computer thinks it is.
  var ZONE = (function (z) {
    try { if (z) new Intl.DateTimeFormat([], { timeZone: z }); return z || undefined; } catch (_) { return undefined; }
  })(DATA.labZone);
  function inLab(o) {
    o = Object.assign({}, o || {});
    if (ZONE) o.timeZone = ZONE;
    return o;
  }
  function timeText(iso) {
    var d = when(iso);
    if (!d || isNaN(d)) return '';
    var now = new Date();
    var day = function (x) { return x.toLocaleDateString('en-CA', inLab()); };
    var same = day(d) === day(now);
    var hm = d.toLocaleTimeString(LOC, inLab({ hour: '2-digit', minute: '2-digit' }));
    return same ? t('today') + ' ' + hm : d.toLocaleDateString(LOC, inLab({ day: 'numeric', month: 'short', year: day(d).slice(0, 4) === day(now).slice(0, 4) ? undefined : 'numeric' })) + ' ' + hm;
  }
  function api(url, opts) {
    opts = opts || {};
    var init = { method: opts.method || (opts.body || opts.form ? 'POST' : 'GET'), headers: { Accept: 'application/json' } };
    if (opts.keepalive) init.keepalive = true;   // sent as the page goes
    if (opts.form) init.body = opts.form;
    else if (opts.body !== undefined) { init.headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(opts.body); }
    return fetch(url, init).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (data) {
        if (!r.ok || data.ok === false) {
          var err = new Error(data.error || ('HTTP ' + r.status));
          err.status = r.status; err.data = data;
          throw err;
        }
        return data;
      });
    });
  }
  // Messages here are built as escaped HTML (some carry a link).
  function toast(message, isError) {
    window.BiomanagerShell.toast(message, isError ? 'danger' : '', { html: true });
  }
  function debounce(fn, ms) {
    var t = null;
    return function () {
      var args = arguments;
      clearTimeout(t);
      t = setTimeout(function () { fn.apply(null, args); }, ms);
    };
  }
  function loadPeople() {
    if (people) return Promise.resolve(people);
    return api('/notebook/api/people').then(function (d) { people = d.people; return people; });
  }
  function initials(name) {
    var parts = String(name || '?').trim().split(/\s+/);
    return ((parts[0] || '?')[0] + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase();
  }
  // A person's round badge: the short name they chose (THX), else their initials.
  function avatar(username, name, extra) {
    var short = (DATA.shorts || {})[username];
    var text = short || initials(name);
    return '<span class="nb-avatar' + (extra ? ' ' + extra : '') + (text.length > 2 ? ' is-wide' : '') +
      '" style="background:' + colorFor(username) + '">' + esc(text) + '</span>';
  }
  var COLORS = ['#2a78d6', '#eb6834', '#1baf7a', '#c98500', '#d55181', '#008300', '#4a3aa7', '#e34948'];
  function colorFor(name) {
    var h = 0;
    for (var i = 0; i < String(name).length; i++) h = (h * 31 + String(name).charCodeAt(i)) >>> 0;
    return COLORS[h % COLORS.length];
  }
  function go(url) { window.location.href = url; }

  // ------------------------------------------------------------ sidebar

  var filter = $('#notebook-page-filter');
  if (filter) {
    filter.addEventListener('input', function () {
      var q = filter.value.trim().toLowerCase();
      $$('.notebook-page-item[data-page-title]').forEach(function (li) {
        li.style.display = !q || (li.dataset.pageTitle || '').indexOf(q) >= 0 ? '' : 'none';
      });
      if (q) $$('.notebook-tab').forEach(function (tab) { tab.setAttribute('open', ''); });
    });
  }
  var searchForm = $('#nb-search-form');
  if (searchForm) {
    searchForm.addEventListener('submit', function (event) {
      event.preventDefault();
      openPanel('search', { q: filter.value.trim() });
    });
  }
  $$('.nb-tag[data-tag]').forEach(function (b) {
    b.addEventListener('click', function () { openPanel('search', { tag: b.dataset.tag }); });
  });
  $$('[data-panel]').forEach(function (b) {
    b.addEventListener('click', function () { openPanel(b.dataset.panel); });
  });

  var sideToggle = $('#nb-side-toggle');
  if (sideToggle) sideToggle.addEventListener('click', function () {
    var open = $('#nb-shell').classList.toggle('nb-side-open');
    sideToggle.setAttribute('aria-expanded', String(open));
  });

  // The sidebar folds away to give the page the window (Ctrl+\ or ⌘\, as
  // in Notion), remembered in this browser.
  var shell = $('#nb-shell');
  function setSide(closed) {
    if (!shell) return;
    shell.classList.toggle('is-side-closed', closed);
    document.body.classList.toggle('nb-side-is-closed', closed);
    try { localStorage.setItem('nb-side', closed ? 'closed' : 'open'); } catch (_e) { /* private window: not remembered */ }
  }
  $$('[data-side-toggle]').forEach(function (b) {
    b.addEventListener('click', function () { setSide(!shell.classList.contains('is-side-closed')); });
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === '\\' && (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey) {
      e.preventDefault();
      setSide(!shell.classList.contains('is-side-closed'));
    }
  });

  // ------------------------------------------------------------ new pages, templates, import

  // New page asks four things, each labelled: a title, the topic, the kind
  // of page (what it does), and what to start from (the starters and your
  // templates of that kind). A reading note can take its paper's details
  // from a DOI or Zotero here too.
  var modal = $('#notebook-template-modal');
  var newForm = $('#nb-new-form');
  var templates = null;
  var cited = null;
  function checkedKind() { var r = newForm && $('input[name="kind"]:checked', newForm); return r ? r.value : 'note'; }
  function drawStarts() {
    var box = $('#nb-new-starts');
    if (!box) return;
    var kind = checkedKind();
    var rows = (DATA.starters || []).filter(function (s) { return s.kind === kind && s.key !== 'blank' && s.key !== 'daily'; }).map(function (s) {
      return { value: 'starter:' + s.key, title: tc('notebook', s.title), hint: t(s.hint) };
    });
    rows.push({ value: 'empty', title: t('Empty page'), hint: '' });
    (templates || []).filter(function (tpl) { return (tpl.kind || 'note') === kind; }).forEach(function (tpl) {
      rows.push({ value: 'template:' + tpl.id, title: tpl.title, hint: tpl.body_preview || '', mine: tpl.can_delete, id: tpl.id,
        badge: tpl.lab ? (tpl.group || t('Lab')) + (tpl.mine ? '' : ' · ' + tpl.owner_name) : t('Your template') });
    });
    box.innerHTML = rows.map(function (r, i) {
      return '<label class="nb-new-start"><input type="radio" name="start" value="' + esc(r.value) + '"' + (i === 0 ? ' checked' : '') + '>' +
        '<span class="nb-grow"><b>' + esc(r.title) + (r.badge ? ' <em class="badge badge-quiet">' + esc(r.badge) + '</em>' : '') + '</b>' +
        (r.hint ? '<small>' + esc(r.hint) + '</small>' : '') + '</span>' +
        (r.mine ? '<button type="button" class="nb-icon-btn" data-del-template="' + r.id + '" title="' + t('Delete template') + '" aria-label="' + t('Delete template') + '">' + icon('trash') + '</button>' : '') +
        '</label>';
    }).join('');
    $$('[data-only-kind]', newForm).forEach(function (el) { el.hidden = el.dataset.onlyKind !== kind; });
    $$('[data-not-kind]', newForm).forEach(function (el) { el.hidden = el.dataset.notKind === kind; });
  }
  // Templates deleted here but not yet in the lab, while their toast offers
  // Undo (BiomanagerShell.removeLater).
  var goingTemplates = {};
  function loadTemplates() {
    return api('/notebook/templates').then(function (d) {
      templates = (d.templates || []).filter(function (r) { return !goingTemplates[r.id]; });
      drawStarts();
    })
      .catch(function () { templates = []; drawStarts(); });
  }
  function openNewPage(opts) {
    if (!modal || !newForm) return;
    opts = opts || {};
    newForm.reset();
    cited = null;
    var found = $('#nb-new-found');
    if (found) found.hidden = true;
    var twice = $('#nb-new-already');
    if (twice) twice.hidden = true;
    if (opts.kind) { var r = $('input[name="kind"][value="' + opts.kind + '"]', newForm); if (r) r.checked = true; }
    if (opts.tab && newForm.tab_id) newForm.tab_id.value = String(opts.tab);
    modal.hidden = false;
    drawStarts();
    loadTemplates();
    setTimeout(function () { newForm.title.focus(); }, 0);
  }
  function closeNewPage() { if (modal) modal.hidden = true; }
  window.NotebookNewPage = { open: openNewPage };
  $$('[data-close-modal]').forEach(function (b) { b.addEventListener('click', closeNewPage); });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && modal && !modal.hidden) closeNewPage(); });
  var newBtn = $('#nb-new-page');
  if (newBtn) newBtn.addEventListener('click', function () { openNewPage({ tab: DATA.topicChosen ? DATA.selectedTab : null }); });
  $$('[data-new-kind]').forEach(function (b) {
    b.addEventListener('click', function () { openNewPage({ kind: b.dataset.newKind, tab: DATA.topicChosen ? DATA.selectedTab : null }); });
  });
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-new-page-kind]');
    if (b) openNewPage({ kind: b.dataset.newPageKind, tab: DATA.topicChosen ? DATA.selectedTab : null });
  });

  // What a pasted DOI or Zotero item says, as a reading note's details,
  // and the papers already in Reading with its DOI (#167), as HTML: {fields,
  // already}. `page`: the one being filled in, which doesn't count.
  function lookUp(text, page) {
    return api('/notebook/api/cite', { body: { text: text, page: page || null } }).then(function (d) {
      return { fields: d.fields || {}, already: d.already || [] };
    });
  }
  function fieldsToProperties(fields, kind) {
    var keys = ((DATA.kindFields || {})[kind] || []).map(function (f) { return f[0]; });
    return keys.filter(function (k) { return fields[k]; }).map(function (k) { return { key: k, value: fields[k] }; });
  }
  if (newForm) {
    newForm.addEventListener('change', function (e) { if (e.target.name === 'kind') drawStarts(); });
    var citeGo = $('#nb-new-cite-go');
    var citeLookup = function () {
      var text = newForm.cite.value.trim();
      if (!text) return Promise.resolve();
      citeGo.disabled = true;
      return lookUp(text).then(function (answer) {
        var fields = answer.fields;
        cited = fields;
        var found = $('#nb-new-found');
        found.hidden = false;
        found.classList.remove('is-error');
        found.textContent = [fields.title, fields.authors, [fields.journal, fields.year].filter(Boolean).join(' ')].filter(Boolean).join(' · ');
        if (fields.title && !newForm.title.value.trim()) newForm.title.value = fields.title;
        var twice = $('#nb-new-already');
        twice.innerHTML = answer.already.join('<br>');
        twice.hidden = !answer.already.length;
        return answer.already.length > 0;
      }).catch(function (err) {
        var found = $('#nb-new-found');
        found.hidden = false;
        found.classList.add('is-error');
        found.textContent = err.message;
        var twice = $('#nb-new-already');
        if (twice) twice.hidden = true;
        return false;
      }).then(function (twice) { citeGo.disabled = false; return twice; });
    };
    if (citeGo) citeGo.addEventListener('click', citeLookup);
    newForm.cite.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); citeLookup(); } });
    newForm.addEventListener('click', function (e) {
      var del = e.target.closest('[data-del-template]');
      if (!del) return;
      e.preventDefault();
      var id = del.dataset.delTemplate;
      var was = templates.filter(function (r) { return String(r.id) === id; })[0];
      window.BiomanagerShell.removeLater(t('Deleted the template %(name)s.', { name: was ? was.title : '' }), {
        hide: function () { goingTemplates[id] = true; templates = templates.filter(function (r) { return String(r.id) !== id; }); drawStarts(); },
        show: function () { delete goingTemplates[id]; loadTemplates(); },
        send: function (leaving) {
          return fetch('/notebook/templates/' + id + '/delete', { method: 'POST', keepalive: Boolean(leaving) }).then(function (r) {
            if (!r.ok) throw new Error(t("Couldn't delete that."));
            delete goingTemplates[id];
          });
        },
      });
    });
    newForm.addEventListener('submit', function (e) {
      e.preventDefault();
      var kind = checkedKind();
      // Today's log, made now if it isn't yet: never a second one (#182).
      if (kind === 'daily') { go(newForm.dataset.todayUrl); return; }
      var start = (($('input[name="start"]:checked', newForm) || {}).value) || 'empty';
      var body = { title: newForm.title.value.trim(), kind: kind };
      if (newForm.tab_id) body.tab_id = newForm.tab_id.value;
      else body.open_tab_id = DATA.topicChosen ? DATA.selectedTab || '' : '';
      if (start.indexOf('starter:') === 0) body.starter = start.slice(8);
      if (start.indexOf('template:') === 0) body.template_id = Number(start.slice(9));
      var submit = $('button[type="submit"]', newForm);
      submit.disabled = true;
      // A DOI typed and not looked up yet is looked up now. A paper already
      // in Reading stops here, once, so the line under it can be read.
      var ready = kind === 'reading' && newForm.cite.value.trim() && !cited ? citeLookup() : Promise.resolve(false);
      ready.then(function (twice) {
        if (twice) { submit.disabled = false; return null; }
        if (kind === 'reading' && cited) {
          body.properties = fieldsToProperties(cited, kind);
          if (!body.title && cited.title) body.title = cited.title;
        }
        return api('/notebook/api/pages/new', { body: body });
      }).then(function (d) { if (d) go(d.url); })
        .catch(function (err) { submit.disabled = false; toast(t('Could not make the page: %(error)s', { error: esc(err.message) }), true); });
    });
  }

  // Save a template; one of the same name already yours is replaced only
  // when that is what was wanted.
  function saveTemplate(form) {
    var post = function () { return fetch('/notebook/templates/create', { method: 'POST', body: form }).then(function (r) { return r.json(); }); };
    return post().then(function (d) {
      if (!d.exists) return d;
      return BioDialog.confirm(d.error + ' ' + t('Replace it with this one?'), { okLabel: t('Replace it') }).then(function (ok) {
        if (!ok) return null;
        form.set('replace', '1');
        return post();
      });
    });
  }

  function importMarkdown() {
    var input = document.createElement('input');
    input.type = 'file';
    input.accept = '.md,.markdown,.txt,text/markdown,text/plain';
    input.addEventListener('change', function () {
      if (!input.files[0]) return;
      var form = new FormData();
      form.append('file', input.files[0]);
      var tab = newForm && newForm.tab_id ? newForm.tab_id.value : DATA.selectedTab;
      if (tab) form.append('tab_id', tab);
      api('/notebook/api/import', { form: form }).then(function (d) { go(d.url); })
        .catch(function (e) { toast(t('Could not import: %(error)s', { error: esc(e.message) }), true); });
    });
    input.click();
  }
  ['#nb-import'].forEach(function (sel) { var b = $(sel); if (b) b.addEventListener('click', importMarkdown); });

  // ------------------------------------------------------------ drawer

  var drawer = $('#nb-drawer');
  var drawerBody = $('#nb-drawer-body');
  var drawerTitle = $('#nb-drawer-title');
  var currentPanel = null;
  function closePanel() {
    if (drawer) drawer.hidden = true;
    document.body.classList.remove('nb-drawer-open');
    currentPanel = null;
  }
  if ($('#nb-drawer-close')) $('#nb-drawer-close').addEventListener('click', closePanel);
  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape' && currentPanel && !document.querySelector('.nb-run')) closePanel();
  });
  function openPanel(name, opts) {
    if (!drawer) return;
    var panel = PANELS[name];
    if (!panel) return;
    currentPanel = name;
    drawer.hidden = false;
    drawer.dataset.panel = name;
    document.body.classList.add('nb-drawer-open');
    drawerTitle.textContent = t(panel.title);
    // A fresh box each time: a slow answer for a panel already closed
    // lands in a box no longer on the page, not in the one now open.
    var box = document.createElement('div');
    box.className = 'nb-panel';
    box.innerHTML = '<p class="nb-muted">' + t('Loading…') + '</p>';
    drawerBody.innerHTML = '';
    drawerBody.appendChild(box);
    panel.render(box, opts || {});
  }

  var PANELS = {};

  // ---- share
  PANELS.share = {
    title: 'Share',
    render: function (box) {
      Promise.all([api('/notebook/api/pages/' + page.id + '/shares'), loadPeople()]).then(function (res) {
        var d = res[0];
        var lab = d.shares.filter(function (s) { return s.username === '*'; })[0];
        var shared = d.shares.filter(function (s) { return s.username !== '*'; });
        var taken = {};
        shared.forEach(function (s) { taken[s.username] = true; });
        var options = d.people.filter(function (p) { return !taken[p.username]; })
          .map(function (p) { return '<option value="' + esc(p.username) + '">' + esc(p.name) + (p.guest ? ' ' + t('(guest)') : '') + '</option>'; }).join('');
        // Project groups the page can be shared with, as one choice each.
        var groupOptions = (d.groups || []).filter(function (grp) { return !taken[grp.username]; })
          .map(function (grp) { return '<option value="' + esc(grp.username) + '">' + esc(grp.name) + '</option>'; }).join('');
        if (groupOptions) options = (options ? '<optgroup label="' + t('People') + '">' + options + '</optgroup>' : '') +
          '<optgroup label="' + t('Project groups') + '">' + groupOptions + '</optgroup>';
        box.innerHTML =
          '<p class="nb-muted">' + t('They find it under <b>Shared with me</b>.') + '</p>' +
          '<div class="nb-field-row"><label>' + t('Everyone in the lab') + ' <select id="nb-share-lab">' +
          '<option value="">' + t('can’t see it') + '</option><option value="view"' + (lab && lab.role === 'view' ? ' selected' : '') + '>' + t('can view') + '</option>' +
          '<option value="edit"' + (lab && lab.role === 'edit' ? ' selected' : '') + '>' + t('can edit') + '</option></select></label></div>' +
          '<form class="nb-field-row" id="nb-share-add"><select id="nb-share-who" aria-label="' + t('Person or project group') + '">' + (options || '<option value="">' + t('Everyone already has access') + '</option>') + '</select>' +
          '<select id="nb-share-role" aria-label="' + t('Role') + '"><option value="edit">' + t('can edit') + '</option><option value="view">' + t('can view') + '</option></select>' +
          '<button class="btn btn-primary" type="submit">' + t('Share') + '</button></form>' +
          '<ul class="nb-list">' + (shared.length ? shared.map(function (s) {
            var avatar = s.group ? '<span class="nb-avatar" style="background:#0d9488">' + icon('users') + '</span>'
              : avatar(s.username, s.name);
            return '<li class="nb-list-row">' + avatar + '<span class="nb-grow">' + esc(s.name) + '</span>' +
              '<select data-share-role="' + esc(s.username) + '"><option value="edit"' + (s.role === 'edit' ? ' selected' : '') + '>' + t('can edit') + '</option><option value="view"' + (s.role === 'view' ? ' selected' : '') + '>' + t('can view') + '</option></select>' +
              '<button type="button" class="nb-icon-btn" data-share-remove="' + esc(s.username) + '" aria-label="' + t('Stop sharing') + '">' + icon('close') + '</button></li>';
          }).join('') : '<li class="nb-muted">' + t('Not shared with anyone yet.') + '</li>') + '</ul>';
        var refresh = function () { PANELS.share.render(box); setSharedLabel(true); };
        $('#nb-share-lab', box).addEventListener('change', function (e) {
          var role = e.target.value;
          (role ? api('/notebook/api/pages/' + page.id + '/shares', { body: { username: '*', role: role } })
            : api('/notebook/api/pages/' + page.id + '/shares/remove', { body: { username: '*' } })).then(refresh);
        });
        $('#nb-share-add', box).addEventListener('submit', function (e) {
          e.preventDefault();
          var who = $('#nb-share-who', box).value;
          if (!who) return;
          api('/notebook/api/pages/' + page.id + '/shares', { body: { username: who, role: $('#nb-share-role', box).value } })
            .then(function () { toast(t('Shared. They have been told.')); refresh(); })
            .catch(function (err) { toast(esc(err.message), true); });
        });
        box.onchange = function (e) {      // once per box, however often the panel redraws
          var u = e.target.dataset && e.target.dataset.shareRole;
          if (u) api('/notebook/api/pages/' + page.id + '/shares', { body: { username: u, role: e.target.value } });
        };
        box.onclick = function (e) {
          var b = e.target.closest('[data-share-remove]');
          if (b) api('/notebook/api/pages/' + page.id + '/shares/remove', { body: { username: b.dataset.shareRemove } }).then(refresh);
        };
      }).catch(function (e) { box.innerHTML = '<p class="nb-warn">' + esc(e.message) + '</p>'; });
    },
  };
  function setSharedLabel(shared) {
    var b = $('.nb-tool[data-panel="share"] span');
    if (b) b.textContent = shared ? t('Shared') : t('Share');
  }

  // ---- comments
  var commentThreads = [];
  function mentionize(text) {
    return esc(text).replace(/(^|\s)@([A-Za-z0-9][\w.-]*)/g, '$1<span class="nb-mention">@$2</span>').replace(/\n/g, '<br>');
  }
  function attachMentions(textarea) {
    var menu = document.createElement('div');
    menu.className = 'nb-mention-menu';
    menu.hidden = true;
    textarea.parentNode.insertBefore(menu, textarea.nextSibling);
    function word() {
      var before = textarea.value.slice(0, textarea.selectionStart);
      var m = /(^|\s)@([\w.-]*)$/.exec(before);
      return m ? m[2] : null;
    }
    textarea.addEventListener('input', function () {
      var w = word();
      if (w === null) { menu.hidden = true; return; }
      loadPeople().then(function (list) {
        var q = w.toLowerCase();
        var hits = list.filter(function (p) { return p.username !== me.username && (p.username.toLowerCase().indexOf(q) === 0 || p.name.toLowerCase().indexOf(q) >= 0); }).slice(0, 6);
        menu.innerHTML = hits.map(function (p) { return '<button type="button" data-user="' + esc(p.username) + '"><b>' + esc(p.name) + '</b> <small>@' + esc(p.username) + '</small></button>'; }).join('');
        menu.hidden = !hits.length;
      });
    });
    function pick(b) {
      var pos = textarea.selectionStart;
      var before = textarea.value.slice(0, pos).replace(/@([\w.-]*)$/, '@' + b.dataset.user + ' ');
      textarea.value = before + textarea.value.slice(pos);
      textarea.selectionStart = textarea.selectionEnd = before.length;
      menu.hidden = true;
      textarea.focus();
    }
    function highlight(step) {
      var items = $$('[data-user]', menu);
      if (!items.length) return;
      var at = items.findIndex(function (x) { return x.classList.contains('is-active'); });
      items.forEach(function (x) { x.classList.remove('is-active'); });
      items[(at + step + items.length) % items.length].classList.add('is-active');
    }
    // With the list open, the keyboard chooses from it: arrows move, Enter
    // or Tab picks (the first one when none is highlighted), Escape closes.
    // Enter used to add a new line and leave "@Sas" as plain text, so
    // nobody was told.
    textarea.addEventListener('keydown', function (e) {
      if (menu.hidden) return;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); highlight(e.key === 'ArrowDown' ? 1 : -1); }
      else if (e.key === 'Enter' || e.key === 'Tab') {
        var b = $('[data-user].is-active', menu) || $('[data-user]', menu);
        if (b) { e.preventDefault(); e.stopPropagation(); pick(b); }
      } else if (e.key === 'Escape') { e.preventDefault(); menu.hidden = true; }
    });
    menu.addEventListener('mousedown', function (e) { e.preventDefault(); });
    menu.addEventListener('click', function (e) {
      var b = e.target.closest('[data-user]');
      if (b) pick(b);
    });
    textarea.addEventListener('blur', function () { setTimeout(function () { menu.hidden = true; }, 150); });
  }
  function refreshHighlights() {
    if (!nb) return;
    nb.setQuotes(commentThreads.filter(function (t) { return !t.resolved && t.quote; }).map(function (t) { return { id: t.id, quote: t.quote }; }));
    var open = commentThreads.filter(function (t) { return !t.resolved; }).length;
    var badge = $('#nb-comment-count');
    var tool = $('.nb-tool[data-panel="comments"]');
    if (!badge && open && tool) { badge = document.createElement('b'); badge.className = 'nb-badge'; badge.id = 'nb-comment-count'; tool.appendChild(badge); }
    if (badge) { badge.textContent = open; badge.hidden = !open; }
  }
  // Comments deleted here but not yet in the lab, while their toast offers
  // Undo (BiomanagerShell.removeLater): left out, with a thread's replies.
  var goingComments = {};
  function loadComments() {
    return api('/notebook/api/pages/' + page.id + '/comments').then(function (d) {
      commentThreads = d.threads.filter(function (th) { return !goingComments[th.id]; }).map(function (th) {
        return Object.assign({}, th, { replies: th.replies.filter(function (r) { return !goingComments[r.id]; }) });
      });
      refreshHighlights();
      return d;
    });
  }
  function commentHtml(c, isReply) {
    return '<div class="nb-comment' + (isReply ? ' is-reply' : '') + '" id="comment-' + c.id + '">' +
      '<div class="nb-comment-head">' + avatar(c.author, c.author_name) +
      '<b>' + esc(c.author_name) + '</b><time>' + esc(timeText(c.created_at)) + (c.updated_at ? ' · ' + t('edited') : '') + '</time>' +
      (c.can_delete ? '<button type="button" class="nb-icon-btn" data-comment-delete="' + c.id + '" aria-label="' + t('Delete comment') + '">' + icon('trash') + '</button>' : '') + '</div>' +
      '<div class="nb-comment-body">' + mentionize(c.body) + '</div></div>';
  }
  PANELS.comments = {
    title: 'Comments',
    render: function (box, opts) {
      var selected = nb ? nb.selectionText() : '';
      loadComments().then(function () {
        var open = commentThreads.filter(function (t) { return !t.resolved; });
        var done = commentThreads.filter(function (t) { return t.resolved; });
        var thread = function (th) {
          return '<article class="nb-thread' + (th.resolved ? ' is-resolved' : '') + '" data-thread="' + th.id + '">' +
            (th.quote ? '<button type="button" class="nb-thread-quote" data-quote="' + th.id + '">“' + esc(th.quote) + '”</button>' : '') +
            commentHtml(th) + th.replies.map(function (r) { return commentHtml(r, true); }).join('') +
            '<form class="nb-reply" data-reply="' + th.id + '"><textarea rows="1" placeholder="' + t('Reply… @name to tell someone') + '"></textarea><button class="btn" type="submit">' + t('Reply') + '</button></form>' +
            '<button type="button" class="btn-link" data-resolve="' + th.id + '" data-to="' + (th.resolved ? '0' : '1') + '">' + (th.resolved ? t('Reopen') : t('Resolve')) + '</button></article>';
        };
        box.innerHTML =
          '<form class="nb-new-comment" id="nb-new-comment">' +
          (selected ? '<div class="nb-thread-quote is-static">“' + esc(selected.slice(0, 300)) + '”</div>' : '<p class="nb-muted">' + t('Select text in the page first to comment on that passage.') + '</p>') +
          '<textarea rows="3" placeholder="' + t('Comment… type @ to mention a lab mate') + '"></textarea>' +
          '<div class="nb-field-row"><span class="nb-grow"></span><button class="btn btn-primary" type="submit">' + t('Comment') + '</button></div></form>' +
          (open.length ? open.map(thread).join('') : '<p class="nb-muted">' + t('No open comments.') + '</p>') +
          (done.length ? '<details class="nb-resolved"><summary>' + t('%(n)s resolved', { n: done.length }) + '</summary>' + done.map(thread).join('') + '</details>' : '');
        $$('textarea', box).forEach(attachMentions);
        var form = $('#nb-new-comment', box);
        form.addEventListener('submit', function (e) {
          e.preventDefault();
          var text = $('textarea', form).value.trim();
          if (!text) return;
          api('/notebook/api/pages/' + page.id + '/comments', { body: { body: text, quote: selected.slice(0, 500) } }).then(afterPost);
        });
        if (opts.focus && commentThreads.length) {
          var target = $('#comment-' + opts.focus, box);
          if (target) { target.scrollIntoView({ block: 'center' }); target.classList.add('is-flash'); }
        } else {
          $('textarea', form).focus();
        }
        box.onsubmit = function (e) {
          var reply = e.target.closest('[data-reply]');
          if (!reply) return;
          e.preventDefault();
          var text = $('textarea', reply).value.trim();
          if (text) api('/notebook/api/pages/' + page.id + '/comments', { body: { body: text, parent_id: Number(reply.dataset.reply) } }).then(afterPost);
        };
        box.onclick = function (e) {
          var q = e.target.closest('[data-quote]');
          var r = e.target.closest('[data-resolve]');
          var del = e.target.closest('[data-comment-delete]');
          if (q && nb) nb.scrollToQuote(Number(q.dataset.quote));
          if (r) api('/notebook/api/comments/' + r.dataset.resolve + '/resolve', { body: { resolved: r.dataset.to === '1' } }).then(function () { PANELS.comments.render(box, {}); });
          if (del) {
            var id = del.dataset.commentDelete;
            var again = function () { PANELS.comments.render(box, {}); };
            window.BiomanagerShell.removeLater(t('Deleted the comment.'), {
              hide: function () { goingComments[id] = true; again(); },
              show: function () { delete goingComments[id]; again(); },
              send: function (leaving) {
                return api('/notebook/api/comments/' + id + '/delete', { body: {}, keepalive: leaving })
                  .finally(function () { delete goingComments[id]; })
                  .then(function () { if (!leaving) again(); });
              },
            });
          }
        };
      }).catch(function (e) { box.innerHTML = '<p class="nb-warn">' + esc(e.message) + '</p>'; });

      function afterPost(d) {
        if (d.no_access && d.no_access.length) {
          var names = d.no_access_names.join(', ');
          if (isOwner) {
            BioDialog.confirm(t('%(names)s cannot see this page, so was not told. Let them view it?', { names: names }), { okLabel: t('Let them view it') }).then(function (ok) {
              if (!ok) return;
              Promise.all(d.no_access.map(function (u) { return api('/notebook/api/pages/' + page.id + '/shares', { body: { username: u, role: 'view' } }); }))
                .then(function () { toast(t('Shared with %(names)s.', { names: esc(names) })); });
            });
          } else {
            toast(t('%(names)s cannot see this page, so was not told. Ask %(owner)s to share it.', { names: esc(names), owner: esc(page.owner_name) }), true);
          }
        }
        PANELS.comments.render(box, {});
      }
    },
  };

  // ---- history
  function lineDiff(a, b) {
    var x = String(a || '').split('\n');
    var y = String(b || '').split('\n');
    if (x.length * y.length > 4e6) return null;
    var n = x.length, m = y.length;
    var dp = [];
    for (var i = 0; i <= n; i++) { dp.push(new Uint32Array(m + 1)); }
    for (i = n - 1; i >= 0; i--) for (var j = m - 1; j >= 0; j--) dp[i][j] = x[i] === y[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    var out = [];
    i = 0; j = 0;
    while (i < n && j < m) {
      if (x[i] === y[j]) { out.push([' ', x[i]]); i++; j++; }
      else if (dp[i + 1][j] >= dp[i][j + 1]) { out.push(['-', x[i]]); i++; }
      else { out.push(['+', y[j]]); j++; }
    }
    while (i < n) out.push(['-', x[i++]]);
    while (j < m) out.push(['+', y[j++]]);
    return out;
  }
  function diffHtml(ops) {
    if (!ops) return '<p class="nb-muted">' + t('Too long to compare here.') + '</p>';
    var html = [];
    var skipped = 0;
    ops.forEach(function (op, idx) {
      var near = ops.slice(Math.max(0, idx - 2), idx + 3).some(function (o) { return o[0] !== ' '; });
      if (op[0] === ' ' && !near) { skipped++; return; }
      if (skipped) { html.push('<div class="nb-diff-skip">⋯ ' + t(skipped > 1 ? '%(n)s unchanged lines' : '%(n)s unchanged line', { n: skipped }) + '</div>'); skipped = 0; }
      html.push('<div class="nb-diff-' + (op[0] === '+' ? 'add' : op[0] === '-' ? 'del' : 'same') + '">' + esc(op[0] + ' ' + op[1]) + '</div>');
    });
    if (skipped) html.push('<div class="nb-diff-skip">⋯ ' + t(skipped > 1 ? '%(n)s unchanged lines' : '%(n)s unchanged line', { n: skipped }) + '</div>');
    var changes = ops.filter(function (o) { return o[0] !== ' '; }).length;
    return changes ? '<div class="nb-diff">' + html.join('') + '</div>' : '<p class="nb-muted">' + t('No differences from the page as it is now.') + '</p>';
  }
  // ---- sign: the page as a locked record (app/signatures.py). The
  // person's choice: nothing asks for it.
  PANELS.sign = {
    title: 'Signatures',
    render: function (box) {
      api('/notebook/api/pages/' + page.id + '/signatures').then(function (d) {
        var when = function (iso) { return new Date(iso).toLocaleString(LOC, inLab({ dateStyle: 'medium', timeStyle: 'short' })); };
        var label = { sign: t('Signed'), review: t('Reviewed'), witness: t('Witnessed'), amend: t('Opened to amend') };
        var list = d.entries.length ? '<ol class="nb-sig-list">' + d.entries.map(function (e) {
          return '<li class="nb-sig" data-action="' + esc(e.action) + '"><b>' + esc(label[e.action] || e.action) + '</b> ' + t('by %(name)s', { name: esc(e.name) }) +
            ' <span class="nb-muted">' + esc(when(e.at)) + '</span>' +
            (e.meaning ? '<div class="nb-sig-meaning">“' + esc(e.meaning) + '”</div>' : '') +
            (e.reason ? '<div class="nb-sig-meaning">' + t('Reason: %(reason)s', { reason: esc(e.reason) }) + '</div>' : '') +
            (e.sha256 && e.action !== 'amend' ? '<div class="nb-muted nb-sig-hash" title="' + t('SHA-256 of the title and text signed') + '">' +
              (e.matches ? t('✓ The page reads exactly as signed') : t('The page has changed since (amended)')) + ' · ' + esc(e.sha256.slice(0, 12)) + '…</div>' : '') +
            '</li>';
        }).join('') + '</ol>' : '';
        var identity = d.needs_password
          ? '<label>' + t('Your password') + ' <input type="password" id="nb-sig-secret" autocomplete="current-password" required></label>'
          : '<label>' + t('Type your user name (%(name)s)', { name: esc(d.me) }) + ' <input id="nb-sig-secret" autocomplete="off" required></label>';
        var mySign = d.entries.filter(function (e) { return e.action === 'sign'; }).pop();
        var forms = '';
        if (!d.locked && d.can_sign) {
          forms += '<form class="nb-sig-form" data-sig="sign"><p class="nb-muted">' + t('Signing makes this page the record of your work: its exact text is fingerprinted and kept, any live experiment in it is frozen as it is now, and the page is locked. Later changes are amendments with a reason. Whether to sign is your choice.') + '</p>' +
            '<label>' + t('What you are saying') + ' <select id="nb-sig-meaning"><option value="sign">' + esc(d.meanings.sign) + '</option>' +
            '<option value="review">' + esc(d.meanings.review) + '</option></select></label>' + identity +
            '<button type="submit" class="btn btn-primary">' + t('Sign and lock') + '</button></form>';
        }
        if (d.locked && !(mySign && mySign.username === d.me)) {
          forms += '<form class="nb-sig-form" data-sig="witness"><p class="nb-muted">' + t('Witness it: say you have read and understood it.') + '</p>' + identity +
            '<button type="submit" class="btn">' + t('Witness') + '</button></form>';
        }
        if (d.locked && d.can_amend) {
          forms += '<form class="nb-sig-form" data-sig="amend"><p class="nb-muted">' + t('Amend: open it again to change it. The reason stays in the record, and so do the signatures; sign it again when it is done.') + '</p>' +
            '<label>' + t('Why it is being amended') + ' <textarea id="nb-sig-reason" rows="2" required></textarea></label>' + identity +
            '<button type="submit" class="btn">' + t('Open to amend') + '</button></form>';
        }
        box.innerHTML = (d.locked ? '<p class="nb-sig-state is-locked">' + t('Signed and locked.') + '</p>' : (d.signed ? '<p class="nb-sig-state">' + t('Being amended: sign it again to lock it.') + '</p>' : '<p class="nb-sig-state">' + t('Not signed.') + '</p>')) +
          list + forms + '<p class="nb-error" id="nb-sig-error" hidden></p>';
        box.querySelectorAll('.nb-sig-form').forEach(function (form) {
          form.addEventListener('submit', function (ev) {
            ev.preventDefault();
            var action = form.dataset.sig;
            var secret = form.querySelector('#nb-sig-secret').value;
            var body = d.needs_password ? { password: secret } : { confirm: secret };
            body.action = action === 'sign' ? form.querySelector('#nb-sig-meaning').value : action;
            if (action === 'amend') body.reason = form.querySelector('#nb-sig-reason').value;
            var go = action === 'sign' ? flushed() : Promise.resolve();
            go.then(function () { return api('/notebook/api/pages/' + page.id + '/sign', { body: body }); })
              .then(function () { window.location.reload(); })
              .catch(function (err) {
                var el = box.querySelector('#nb-sig-error');
                el.textContent = err.message;
                el.hidden = false;
              });
          });
        });
      }).catch(function (err) { box.innerHTML = '<p class="nb-error">' + esc(err.message) + '</p>'; });
    },
  };

  PANELS.history = {
    title: 'Version history',
    render: function (box) {
      api('/notebook/api/pages/' + page.id + '/versions').then(function (d) {
        if (!d.versions.length) { box.innerHTML = '<p class="nb-muted">' + t('No versions yet: they are kept as the page is edited.') + '</p>'; return; }
        var lastDay = '';
        box.innerHTML = (canEdit ? '<div class="nb-field-row"><button type="button" class="btn" id="nb-save-version">' + icon('success') + ' ' + t('Save a named version') + '</button></div>' : '') +
          '<ul class="nb-list nb-versions">' + d.versions.map(function (v, i) {
            var day = (when(v.saved_at) || new Date()).toDateString();
            var head = day !== lastDay ? '<li class="nb-list-day">' + esc((when(v.saved_at) || new Date()).toLocaleDateString(LOC, inLab({ weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' }))) + '</li>' : '';
            lastDay = day;
            var label = v.kind === 'release' ? '<b class="nb-pill">v' + v.number + '</b> ' : v.kind === 'manual' ? '<b class="nb-pill is-quiet">' + t('saved') + '</b> ' : v.kind === 'restore' ? '<b class="nb-pill is-quiet">' + t('restored') + '</b> ' : '';
            return head + '<li class="nb-list-row nb-version" data-version="' + v.id + '">' + avatar(v.saved_by, v.saved_by_name) +
              '<span class="nb-grow"><span>' + label + esc(v.label ? t(v.label) : (i === 0 ? tc('notebook', 'Latest') : t('Edits'))) + '</span><small>' + esc(v.saved_by_name) + ' · ' + esc((when(v.saved_at) || new Date()).toLocaleTimeString(LOC, inLab({ hour: '2-digit', minute: '2-digit' }))) + '</small></span></li>';
          }).join('') + '</ul><div id="nb-version-view"></div>';
        var save = $('#nb-save-version', box);
        if (save) save.addEventListener('click', function () { saveNamedVersion().then(function () { PANELS.history.render(box); }); });
        box.onclick = function (e) {
          var row = e.target.closest('[data-version]');
          if (row) showVersion(Number(row.dataset.version), box);
          var restore = e.target.closest('[data-restore]');
          if (restore) BioDialog.confirm(t('Put the page back as it was in this version? What is there now stays in the history.'), { okLabel: t('Restore') }).then(function (ok) {
            if (!ok) return;
            flushed().then(function () { return api('/notebook/api/versions/' + restore.dataset.restore + '/restore', { body: {} }); })
              .then(function () { window.location.reload(); })
              .catch(function (err) { toast(esc(err.message), true); });
          });
        };
      }).catch(function (e) { box.innerHTML = '<p class="nb-warn">' + esc(e.message) + '</p>'; });
    },
  };
  function showVersion(id, box) {
    var view = $('#nb-version-view', box);
    $$('.nb-version', box).forEach(function (r) { r.classList.toggle('is-active', Number(r.dataset.version) === id); });
    view.innerHTML = '<p class="nb-muted">' + t('Loading…') + '</p>';
    api('/notebook/api/versions/' + id).then(function (d) {
      var current = nb ? nb.getMarkdown() : ($('#initial-body') || {}).value;
      view.innerHTML = '<div class="nb-version-head"><b>' + esc(d.version.title) + '</b> · ' + esc(timeText(d.version.saved_at)) +
        (canEdit ? ' <button type="button" class="btn btn-primary" data-restore="' + id + '">' + t('Restore this version') + '</button>' : '') + '</div>' +
        '<div class="nb-seg"><button type="button" class="is-on" data-vmode="diff">' + t('Changes since') + '</button><button type="button" data-vmode="text">' + t('Text') + '</button></div>' +
        '<div class="nb-version-body">' + diffHtml(lineDiff(d.version.body, current)) + '</div>';
      view.onclick = function (e) {
        var m = e.target.closest('[data-vmode]');
        if (!m) return;
        $$('[data-vmode]', view).forEach(function (b) { b.classList.toggle('is-on', b === m); });
        $('.nb-version-body', view).innerHTML = m.dataset.vmode === 'diff' ? diffHtml(lineDiff(d.version.body, current)) : '<pre class="nb-version-text">' + esc(d.version.body) + '</pre>';
      };
    });
  }
  function saveNamedVersion() {
    return BioDialog.prompt(t('Name this version'), '', { placeholder: t('e.g. before re-analysis'), okLabel: t('Save version') }).then(function (label) {
      if (label === null) return undefined;
      return flushed()
        .then(function () { return api('/notebook/api/pages/' + page.id + '/versions', { body: { label: label } }); })
        .then(function () { toast(t('Version saved.')); });
    });
  }

  // ---- search
  PANELS.search = {
    title: 'Search',
    render: function (box, opts) {
      var kinds = DATA.kinds || {};
      var statuses = DATA.statuses || {};
      box.innerHTML = '<form class="nb-search" id="nb-search">' +
        '<input type="search" name="q" placeholder="' + t('Words in the title or text') + '" value="' + esc(opts.q || '') + '" aria-label="' + t('Search') + '">' +
        '<div class="nb-field-row">' +
        '<select name="kind" aria-label="' + t('Kind') + '"><option value="">' + t('Any kind') + '</option>' + Object.keys(kinds).map(function (k) { return '<option value="' + k + '">' + esc(tc('notebook', kinds[k])) + '</option>'; }).join('') + '</select>' +
        '<select name="status" aria-label="' + t('Status') + '"><option value="">' + t('Any status') + '</option>' + Object.keys(statuses).filter(Boolean).map(function (k) { return '<option value="' + k + '">' + esc(t(statuses[k])) + '</option>'; }).join('') + '</select>' +
        '<select name="whose" aria-label="' + t('Whose') + '"><option value="all">' + t('Mine & shared') + '</option><option value="mine">' + t('Mine') + '</option><option value="shared">' + t('Shared with me') + '</option></select></div>' +
        '<div class="nb-field-row"><select name="tag" aria-label="' + t('Tag') + '"><option value="">' + t('Any tag') + '</option></select>' +
        '<label>' + t('From') + ' <input type="date" name="from"></label><label>' + t('To') + ' <input type="date" name="to"></label></div></form>' +
        '<div id="nb-search-results"></div>';
      var form = $('#nb-search', box);
      api('/notebook/api/tags').then(function (d) {
        form.tag.innerHTML = '<option value="">' + t('Any tag') + '</option>' + d.tags.map(function (t) { return '<option value="' + esc(t.tag) + '"' + (t.tag === opts.tag ? ' selected' : '') + '>#' + esc(t.tag) + ' (' + t.count + ')</option>'; }).join('');
        run();
      });
      var run = debounce(function () {
        var params = new URLSearchParams(new FormData(form));
        var out = $('#nb-search-results', box);
        api('/notebook/api/search?' + params.toString()).then(function (d) {
          out.innerHTML = d.results.length ? '<p class="nb-muted">' + t(d.results.length === 1 ? '%(n)s page' : '%(n)s pages', { n: d.results.length + (d.results.length === 100 ? '+' : '') }) + '</p><ul class="nb-list">' + d.results.map(function (r) {
            return '<li><a class="nb-result' + (r.cover ? ' has-cover' : '') + '" href="' + esc(r.url) + '">' + (r.cover ? '<img class="nb-result-cover" src="' + esc(r.cover) + '" alt="">' : '') + '<b>' + esc(r.title) + '</b>' +
              '<small>' + esc(tc('notebook', kinds[r.kind] || 'Note')) + (r.status ? ' · ' + esc(t(statuses[r.status])) : '') + ' · ' + esc(r.mine ? t(r.tab) : t('by %(name)s', { name: r.owner_name })) + ' · ' + esc(r.entry_date || timeText(r.updated_at)) + '</small>' +
              (r.snippet ? '<span class="nb-snippet">' + esc(r.snippet) + '</span>' : '') +
              // Found in the paper's PDF (app/paper_files.py): the sentence and its page.
              (r.pdf_snippet ? '<span class="nb-snippet nb-snippet-pdf"><b>' + esc(t('PDF, p. %(page)s', { page: r.pdf_page })) + '</b> ' + esc(r.pdf_snippet) + '</span>' : '') +
              (r.tags.length ? '<span class="nb-result-tags">' + r.tags.map(function (t) { return '#' + esc(t); }).join(' ') + '</span>' : '') + '</a></li>';
          }).join('') + '</ul>' : '<p class="nb-muted">' + t('Nothing found.') + '</p>';
        }).catch(function (e) { out.innerHTML = '<p class="nb-warn">' + esc(e.message) + '</p>'; });
      }, 220);
      form.addEventListener('input', run);
      form.addEventListener('change', run);
      form.addEventListener('submit', function (e) { e.preventDefault(); run(); });
      form.q.focus();
    },
  };

  // The lab's protocols or recipes as the library files them: a part for
  // each folder with something in it, by name, then what is in none (under
  // `rest`, or "Not in a folder" when there are folders).
  function byFolder(items, folders, rest) {
    var parts = (folders || []).map(function (f) {
      return { folder: f, label: f.name, items: items.filter(function (x) { return x.folder_id === f.id; }) };
    }).filter(function (part) { return part.items.length; });
    var known = {};
    (folders || []).forEach(function (f) { known[f.id] = true; });
    var loose = items.filter(function (x) { return !known[x.folder_id]; });
    if (loose.length) parts.push({ folder: null, label: parts.length ? t('Not in a folder') : rest, items: loose });
    return parts;
  }

  // ---- protocols: the lab's protocol pages and the common ones built in
  PANELS.protocols = {
    title: 'Protocols',
    render: function (box) {
      api('/notebook/api/protocols').then(function (d) {
        var insertable = !!(nb && canEdit);
        var labRow = function (p) {
          var meta = [p.owner_name, p.version ? 'v' + p.version : t('not numbered yet')].filter(Boolean).join(' · ');
          return '<li class="nb-list-row" data-find="' + esc((p.title + ' ' + (p.tags || []).join(' ')).toLowerCase()) + '">' +
            '<span class="nb-grow"><b>' + esc(p.title) + '</b><small>' + esc(meta) + '</small></span>' +
            (insertable ? '<button type="button" class="btn" data-insert-page="' + p.id + '">' + tc('notebook', 'Insert') + '</button>' : '') +
            '<a class="btn btn-ghost" href="/notebook?page=' + p.id + '">' + t('Open') + '</a></li>';
        };
        var presetRow = function (p) {
          return '<li class="nb-list-row" data-find="' + esc((p.title + ' ' + p.category + ' ' + p.summary).toLowerCase()) + '">' +
            '<span class="nb-grow"><b>' + esc(p.title) + '</b><small>' + esc(p.summary) + '</small></span>' +
            (insertable ? '<button type="button" class="btn" data-insert-preset="' + esc(p.key) + '">' + tc('notebook', 'Insert') + '</button>' : '') +
            '<button type="button" class="btn btn-ghost" data-copy-preset="' + esc(p.key) + '" title="' + t('Save a copy as your own protocol to change') + '">' + t('Copy') + '</button></li>';
        };
        var groups = {};
        d.presets.forEach(function (p) { (groups[p.category] = groups[p.category] || []).push(p); });
        box.innerHTML =
          '<p class="nb-muted">' + (insertable
            ? t('Insert one into this page: its steps come in as a checklist you can run, with a link back to the protocol.')
            : t('Open a page you can edit to insert a protocol into it.')) + '</p>' +
          '<div class="nb-panel-actions"><input type="search" class="nb-panel-search" placeholder="' + t('Find a protocol…') + '" aria-label="' + t('Find a protocol') + '">' +
          '<button type="button" class="btn btn-primary" data-new-protocol>' + icon('plus') + ' ' + t('New protocol') + '</button></div>' +
          (d.protocols.length ? byFolder(d.protocols, d.folders, t('Lab protocols')).map(function (part) {
            return '<div class="notebook-section-label">' + (part.folder ? icon(part.folder.icon || 'folder') + ' ' : '') + esc(part.label) + '</div>' +
              '<ul class="nb-list">' + part.items.map(labRow).join('') + '</ul>';
          }).join('')
            : '<div class="notebook-section-label">' + t('Lab protocols') + '</div><p class="nb-muted">' + t('None yet. Write one with New protocol, or copy a common one below and make it yours.') + '</p>') +
          Object.keys(groups).map(function (cat) {
            return '<div class="notebook-section-label">' + esc(t(cat)) + '</div><ul class="nb-list">' + groups[cat].map(presetRow).join('') + '</ul>';
          }).join('');
        var search = box.querySelector('.nb-panel-search');
        search.addEventListener('input', function () {
          var q = search.value.trim().toLowerCase();
          box.querySelectorAll('[data-find]').forEach(function (row) { row.hidden = !!q && row.dataset.find.indexOf(q) < 0; });
        });
        box.onclick = function (e) {
          var target = e.target.closest('[data-insert-page],[data-insert-preset],[data-copy-preset],[data-new-protocol]');
          if (!target) return;
          if (target.hasAttribute('data-new-protocol') || target.dataset.copyPreset) {
            target.disabled = true;
            api('/notebook/api/protocols/new', { body: target.dataset.copyPreset ? { preset: target.dataset.copyPreset } : {} })
              .then(function (r) { window.location.href = r.url; })
              .catch(function (err) { target.disabled = false; toast(esc(err.message), true); });
            return;
          }
          if (!nb) return;
          var query = target.dataset.insertPage ? 'page=' + target.dataset.insertPage : 'preset=' + encodeURIComponent(target.dataset.insertPreset);
          api('/notebook/api/protocols/text?' + query).then(function (r) {
            nb.editor.chain().focus().insertContent(r.markdown).run();
            toast(t('Inserted %(name)s.', { name: esc(r.title) }));
          }).catch(function (err) { toast(esc(err.message), true); });
        };
      }).catch(function (e) { box.innerHTML = '<p class="nb-warn">' + esc(e.message) + '</p>'; });
    },
  };
  // The editor's /protocol command asks for this panel.
  window.addEventListener('nb:open-panel', function (e) { openPanel((e.detail && e.detail.name) || ''); });

  // ---- experiments that followed a protocol
  PANELS.experiments = {
    title: 'Experiments from this protocol',
    render: function (box) {
      api('/notebook/api/pages/' + page.id + '/experiments').then(function (d) {
        box.innerHTML = d.experiments.length ? '<ul class="nb-list">' + d.experiments.map(function (x) {
          return '<li><a class="nb-result" href="/notebook?page=' + x.id + '"><b>' + esc(x.title) + '</b><small>' + esc(x.owner_name) + (x.version ? ' · v' + x.version : '') + ' · ' + esc(timeText(x.started_at)) + (x.status ? ' · ' + esc(t((DATA.statuses || {})[x.status] || x.status)) : '') + '</small></a></li>';
        }).join('') + '</ul>' : '<p class="nb-muted">' + t('None yet. “Start an experiment from it” makes one with these steps as a checklist.') + '</p>';
      });
    },
  };

  // ------------------------------------------------------------ Zotero

  // A paper added to your Zotero library (or one collection of it) becomes
  // a paper note here (app/zotero.py). Connected from Reading's Zotero
  // button; checked when the notebook opens, at most every few minutes.
  var zotero = DATA.zotero || { connected: false };
  function zoteroMade(made) {
    if (!made || !made.length) return;
    toast(t(made.length === 1 ? 'A paper note from Zotero: %(titles)s' : '%(n)s paper notes from Zotero: %(titles)s', {
      n: made.length,
      titles: made.slice(0, 3).map(function (m) { return '<a href="' + esc(m.url) + '">' + esc(m.title) + '</a>'; }).join(', ') + (made.length > 3 ? '…' : ''),
    }));
    window.dispatchEvent(new CustomEvent('nb:zotero-made', { detail: { made: made } }));
  }
  // A check's PDFs and highlights, put into paper notes already there.
  function zoteroBrought(d) {
    var b = d.brought || {};
    if (!b.pdfs && !b.highlights) return false;
    var what = [];
    if (b.pdfs) what.push(t(b.pdfs === 1 ? '1 PDF' : '%(n)s PDFs', { n: b.pdfs }));
    if (b.highlights) what.push(t(b.highlights === 1 ? '1 highlight' : '%(n)s highlights', { n: b.highlights }));
    if ((d.made || []).length) return true;          // said, and Reading reloaded, with the notes made
    toast(esc(t('From Zotero, into paper notes: %(what)s.', { what: what.join(', ') })));
    window.dispatchEvent(new CustomEvent('nb:zotero-made', { detail: { made: [] } }));
    return true;
  }
  function zoteroCheck(now) {
    return api('/notebook/api/zotero/check', { body: { now: !!now } }).then(function (d) {
      zotero = d.zotero || zotero;
      zoteroMade(d.made);
      d.broughtAny = zoteroBrought(d);
      window.dispatchEvent(new CustomEvent('nb:zotero-state', { detail: zotero }));
      return d;
    });
  }
  if (zotero.connected) {
    var lastCheck = zotero.checked_at ? when(zotero.checked_at) : null;
    if (!lastCheck || Date.now() - lastCheck.getTime() > 5 * 60 * 1000) zoteroCheck(false).catch(function () { /* said next time */ });
  }

  function zoteroDialog() {
    var tabs = (DATA.tabs || []).map(function (id, i) { return [id, (DATA.tabTitles || [])[i] || '', (DATA.tabIndents || [])[i] || '']; });
    var libs = [];
    var overlay = document.createElement('div');
    overlay.className = 'notebook-modal';
    overlay.innerHTML = '<div class="notebook-modal-backdrop" data-x></div>' +
      '<form class="notebook-modal-card nb-new-card nb-zotero-card" role="dialog" aria-label="Zotero" autocomplete="off">' +
      '<header class="notebook-modal-head"><h3>' + t('Paper notes from Zotero') + '</h3><button type="button" class="modal-close" data-x aria-label="' + t('Close') + '">' + icon('close') + '</button></header>' +
      '<div class="notebook-modal-body nb-new">' +
      '<p class="nb-new-note nb-zotero-intro">' + t('Each paper you add to Zotero becomes a paper note here, with its details, its PDF and the highlights you make in Zotero. Zotero has to sync to zotero.org.') + '</p>' +
      '<div class="nb-new-field nb-new-cite"><span class="nb-new-label">' + t('API key') + '</span><div>' +
      '<div class="nb-new-cite-row"><input name="api_key" type="password" placeholder="' + esc(zotero.connected ? t('Kept. Paste a new one to change it.') : t('Paste your Zotero API key')) + '" aria-label="' + t('API key') + '">' +
      '<button type="button" class="btn" data-connect>' + (zotero.connected ? t('Reload') : t('Connect')) + '</button></div>' +
      '<small class="nb-new-help">' + t('Make one at <a href="https://www.zotero.org/settings/keys/new" target="_blank" rel="noopener">zotero.org → Settings → Security</a>: tick “Allow library access” (read only), and for a lab group, read access to groups.') + '</small>' +
      '<small class="nb-new-found" data-said hidden></small></div></div>' +
      '<div data-step2 hidden>' +
      '<label class="nb-new-field"><span class="nb-new-label">' + t('Library') + '</span><select name="library"></select></label>' +
      '<label class="nb-new-field"><span class="nb-new-label">' + t('Collection') + '</span><select name="collection"></select></label>' +
      '<label class="nb-new-field"><span class="nb-new-label">' + t('Topic') + '</span><select name="tab_id"><option value="">' + t('Inbox') + '</option>' +
      tabs.map(function (tb) { return '<option value="' + tb[0] + '"' + (zotero.tab_id === tb[0] ? ' selected' : '') + '>' + tb[2] + esc(t(tb[1])) + '</option>'; }).join('') + '</select></label>' +
      '<label class="nb-new-check"><input type="checkbox" name="include_existing" value="1"><span><b>' + t('Also the papers already there') + '</b><small>' +
      t('Otherwise only papers added from now on become notes.') + '</small></span></label>' +
      '<label class="nb-new-check"><input type="checkbox" name="bring_pdfs" value="1"' + (zotero.bring_pdfs === false ? '' : ' checked') + '><span><b>' + t('Bring PDFs') + '</b><small>' +
      t('The PDFs Zotero stores on zotero.org, each into its paper note. They take space on the lab’s server.') + '</small></span></label></div>' +
      (zotero.connected ? '<p class="nb-new-note">' + esc(t('Connected: %(where)s. %(n)s notes made so far.', {
        where: [zotero.library_name, zotero.collection_name].filter(Boolean).join(' › '), n: zotero.made })) +
        (zotero.error ? ' <span class="nb-warn">' + esc(zotero.error) + '</span>' : '') + '</p>' : '') +
      '</div><footer class="nb-new-foot">' +
      (zotero.connected ? '<button type="button" class="btn btn-ghost is-danger" data-disconnect>' + t('Disconnect') + '</button><button type="button" class="btn btn-ghost" data-check>' + icon('refresh') + ' ' + t('Check now') + '</button>' : '') +
      '<span class="nb-grow"></span><button type="button" class="btn" data-x>' + t('Cancel') + '</button>' +
      '<button type="submit" class="btn btn-primary" disabled>' + t('Save') + '</button></footer></form>';
    document.body.appendChild(overlay);
    var form = $('form', overlay);
    var said = $('[data-said]', overlay);
    var save = $('button[type="submit"]', overlay);
    function say(text, isError) { said.hidden = !text; said.textContent = text || ''; said.classList.toggle('is-error', !!isError); }
    function close() { overlay.remove(); }
    function fillCollections() {
      var lib = libs.filter(function (l) { return l.library === form.library.value; })[0] || { collections: [] };
      form.collection.innerHTML = '<option value="">' + t('The whole library') + '</option>' + lib.collections.map(function (c) {
        return '<option value="' + esc(c.key) + '"' + (c.key === zotero.collection && lib.library === zotero.library ? ' selected' : '') + '>' + esc(c.name) + '</option>';
      }).join('');
    }
    function connect() {
      var b = $('[data-connect]', overlay);
      b.disabled = true;
      say(t('Asking Zotero…'));
      api('/notebook/api/zotero/libraries', { body: { api_key: form.api_key.value.trim() } }).then(function (d) {
        libs = d.libraries;
        form.library.innerHTML = libs.map(function (l) {
          return '<option value="' + esc(l.library) + '"' + (l.library === zotero.library ? ' selected' : '') + '>' + esc(l.name) + '</option>';
        }).join('');
        fillCollections();
        $('[data-step2]', overlay).hidden = false;
        save.disabled = false;
        say(d.username ? t('Zotero account: %(name)s', { name: d.username }) : '');
      }).catch(function (err) { say(err.message, true); }).then(function () { b.disabled = false; });
    }
    form.addEventListener('change', function (e) { if (e.target.name === 'library') fillCollections(); });
    form.api_key.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); connect(); } });
    overlay.addEventListener('keydown', function (e) { if (e.key === 'Escape') close(); });
    overlay.addEventListener('click', function (e) {
      if (e.target.closest('[data-x]')) close();
      if (e.target.closest('[data-connect]')) connect();
      if (e.target.closest('[data-check]')) {
        zoteroCheck(true).then(function (d) {
          if (d.error) toast(esc(d.error), true);
          else if (!d.made.length && !d.broughtAny) toast(t('Nothing new in Zotero.'));
          close();
        }).catch(function (err) { toast(esc(err.message), true); });
      }
      if (e.target.closest('[data-disconnect]')) {
        BioDialog.confirm(t('Stop making paper notes from Zotero? The notes made stay.'), { okLabel: t('Disconnect') }).then(function (ok) {
          if (!ok) return;
          api('/notebook/api/zotero/delete', { body: {} }).then(function () {
            zotero = { connected: false };
            window.dispatchEvent(new CustomEvent('nb:zotero-state', { detail: zotero }));
            close();
          });
        });
      }
    });
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var lib = form.library.selectedOptions[0];
      var col = form.collection.selectedOptions[0];
      save.disabled = true;
      say(t('Saving, and reading Zotero…'));
      api('/notebook/api/zotero', { body: {
        api_key: form.api_key.value.trim(), library: form.library.value, library_name: lib ? lib.textContent : '',
        collection: form.collection.value, collection_name: col && form.collection.value ? col.textContent : '',
        tab_id: form.tab_id.value, include_existing: form.include_existing.checked, bring_pdfs: form.bring_pdfs.checked,
      } }).then(function (d) {
        zotero = d.zotero;
        window.dispatchEvent(new CustomEvent('nb:zotero-state', { detail: zotero }));
        close();
        if (d.error) toast(esc(d.error), true);
        else if (d.made.length) { zoteroMade(d.made); zoteroBrought(d); }
        else if (zoteroBrought(d)) { /* said */ }
        else toast(t('Connected. Papers you add to Zotero will become paper notes.'));
      }).catch(function (err) { save.disabled = false; say(err.message, true); });
    });
    if (zotero.connected) connect(); else form.api_key.focus();
  }
  document.addEventListener('click', function (e) { if (e.target.closest('[data-zotero]')) zoteroDialog(); });

  // Fit the window, or the paper's width: kept in this browser.
  (function () {
    var btn = document.getElementById('nb-wide-btn');
    var shell = document.getElementById('nb-shell');
    if (!btn || !shell) return;
    function show() {
      var wide = shell.classList.contains('is-wide');
      btn.setAttribute('aria-pressed', String(wide));
      var label = btn.querySelector('span');
      if (label) label.textContent = wide ? btn.dataset.narrowLabel : btn.dataset.wideLabel;
    }
    btn.addEventListener('click', function () {
      shell.classList.toggle('is-wide');
      try { localStorage.setItem('nb-wide', shell.classList.contains('is-wide') ? '1' : '0'); } catch (e) { /* not kept */ }
      show();
      window.dispatchEvent(new Event('resize'));      // plots redraw for the width they now have
    });
    show();
  })();

  // For the protocol and recipe libraries (static/notebook-library.js).
  window.NotebookPage = {
    api: api, esc: esc, icon: icon, toast: toast, tc: tc, timeText: timeText, debounce: debounce,
    byFolder: byFolder,
    zotero: function () { return zotero; },
  };

  if (!page) return;

  // ------------------------------------------------------------ the page

  var saveState = $('#page-saved-state');
  function setSaved(text, isError) {
    if (!saveState) return;
    saveState.textContent = text;
    saveState.classList.toggle('is-error', !!isError);
  }

  function post(fields, headers) {
    var body = new URLSearchParams();
    Object.keys(fields).forEach(function (k) { body.set(k, fields[k]); });
    var h = { 'Content-Type': 'application/x-www-form-urlencoded', 'X-Autosave': '1' };
    Object.keys(headers || {}).forEach(function (k) { h[k] = headers[k]; });
    return fetch('/notebook/pages/' + page.id + '/update', { method: 'POST', headers: h, body: body.toString(), keepalive: true });
  }

  function saveField(field, value) {
    if (!canEdit) return;
    var f = {};
    f[field] = value;
    return post(f).then(function (r) { return r.json(); }).then(function (d) {
      if (d.ok) setSaved(t('Saved %(time)s', { time: new Date().toLocaleTimeString(LOC, inLab({ hour: '2-digit', minute: '2-digit' })) }));
      else setSaved(t('Not saved'), true);
    }).catch(function () { setSaved(t('Offline — not saved yet'), true); });
  }

  // Wait for the editor's latest text to be saved before asking the server
  // to act on it (a version, a protocol's steps, action items).
  function flushed() {
    return nb ? Promise.resolve(nb.flush()) : Promise.resolve();
  }

  function saveBody(markdown, meta) {
    var headers = meta && meta.gen !== undefined ? { 'X-Collab-Gen': String(meta.gen) } : {};
    var fields = { body: markdown };
    if (meta && meta.state) fields.collab_state = meta.state;     // which edits this text holds
    return post(fields, headers).then(function (r) {
      if (r.status === 409) { restartEditor(); return; }
      return r.json().then(function (d) {
        if (d.ok) setSaved(t('Saved %(time)s', { time: new Date().toLocaleTimeString(LOC, inLab({ hour: '2-digit', minute: '2-digit' })) }));
        else setSaved(t('Not saved'), true);
      });
    }).catch(function () { setSaved(t('Offline — will save with the next change'), true); });
  }

  // Title, date, topic.
  var title = $('#page-title');
  // A title typed here and not yet saved is the page's title: the sync
  // poll (onMeta) brings the server's, which is older until the save lands,
  // and must not put it back (a title typed just before tabbing into the
  // page or opening Markdown was lost that way).
  var titleUnsaved = null;
  function saveTitleNow() {
    if (titleUnsaved === null) return Promise.resolve();
    var value = title.value;
    $$('.notebook-page-item[data-page-id="' + page.id + '"] .page-title-label').forEach(function (el) { el.textContent = value || t('Untitled page'); });
    var crumbHere = $('#nb-crumb-here');
    if (crumbHere) crumbHere.textContent = value || t('Untitled page');
    document.title = (value || t('Untitled page')) + document.title.replace(/^[^·|—-]*/, ' ');
    if (window.BiomanagerTabs && window.BiomanagerTabs.retitle) window.BiomanagerTabs.retitle(value || t('Untitled page'));
    return saveField('title', value).then(function () {
      page.title = value;
      if (titleUnsaved === value) titleUnsaved = null;
    });
  }
  if (title && canEdit) {
    var saveTitle = debounce(saveTitleNow, 400);
    title.addEventListener('input', function () { titleUnsaved = title.value; saveTitle(); });
    title.addEventListener('change', saveTitleNow);     // leaving the box saves at once
    title.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); saveTitleNow(); if (nb) nb.editor.commands.focus('start'); }
    });
  }
  // A new page: the title is where you start. "Untitled page" is only the
  // box's placeholder (the page is saved under it), so typing starts clean.
  // A page still named as its starter named it ("New experiment") starts
  // there too, the name selected so typing replaces it.
  var starterTitle = title && (DATA.starterTitles || []).indexOf(title.value) >= 0 && title.value !== '';
  if (title && canEdit && (!title.value || starterTitle)) {
    var focusTitle = function () {
      var here = document.activeElement;
      var elsewhere = here && here !== document.body && here !== title && !here.closest('.ProseMirror');
      if (!document.querySelector('dialog[open]') && !elsewhere) {
        title.focus();
        if (starterTitle && title.value && titleUnsaved === null) title.select();
      }
    };
    setTimeout(focusTitle, 0);
    setTimeout(focusTitle, 400);     // after the editor has mounted
  }
  var dateInput = $('#page-entry-date');
  if (dateInput && canEdit) dateInput.addEventListener('change', function () { saveField('entry_date', dateInput.value); });
  // Topics are folders. The breadcrumb's topic opens "Move to": the
  // page (with the pages made inside it) goes to another one, or a new one.
  function popMenu(btn, menu) {
    if (!btn || !menu) return;
    btn.addEventListener('click', function (e) {
      e.stopPropagation();
      var open = menu.hidden;
      $$('.nb-head-menu').forEach(function (m) { m.hidden = true; });
      menu.hidden = !open;
      btn.setAttribute('aria-expanded', String(open));
      if (open) { var s = $('input', menu); if (s) { s.value = ''; s.dispatchEvent(new Event('input')); s.focus(); } }
    });
    document.addEventListener('click', function (e) { if (!menu.hidden && !menu.contains(e.target)) { menu.hidden = true; btn.setAttribute('aria-expanded', 'false'); } });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !menu.hidden) { menu.hidden = true; btn.focus(); } });
  }
  function moveTo(tabId) {
    var f = new FormData();
    f.append('tab_id', tabId);
    return fetch('/notebook/pages/' + page.id + '/move', { method: 'POST', body: f }).then(function (r) { return r.json(); })
      .then(function (d) { if (d.ok) go('/notebook?page=' + d.page_id); else toast(t('Could not move the page.'), true); });
  }
  var moveBtn = $('#nb-move-btn');
  var moveMenu = $('#nb-move-menu');
  popMenu(moveBtn, moveMenu);
  if (moveMenu) {
    var moveSearch = $('#nb-move-search');
    var moveNew = $('#nb-move-new');
    var newLabel = $('span', moveNew);
    moveSearch.addEventListener('input', function () {
      var q = moveSearch.value.trim().toLowerCase();
      var exact = false;
      $$('[data-move-to]', moveMenu).forEach(function (b) {
        b.hidden = q && b.dataset.name.indexOf(q) < 0;
        if (b.dataset.name === q) exact = true;
      });
      newLabel.textContent = q && !exact ? newLabel.dataset.named.replace('%(name)s', moveSearch.value.trim()) : newLabel.dataset.label;
    });
    moveSearch.addEventListener('keydown', function (e) {
      if (e.key !== 'Enter') return;
      e.preventDefault();
      var first = $$('[data-move-to]', moveMenu).filter(function (b) { return !b.hidden; })[0];
      if (first && moveSearch.value.trim()) first.click(); else moveNew.click();
    });
    moveMenu.addEventListener('click', function (e) {
      var b = e.target.closest('[data-move-to]');
      if (b && !b.classList.contains('is-on')) moveTo(b.dataset.moveTo);
    });
    moveNew.addEventListener('click', function () {
      var typed = moveSearch.value.trim();
      (typed ? Promise.resolve(typed) : BioDialog.prompt(t('New topic'), '', { placeholder: t('e.g. Photometry'), okLabel: t('Create topic') }))
        .then(function (name) {
          if (!name || !name.trim()) return;
          var f = new FormData();
          f.append('title', name.trim());
          return fetch('/notebook/tabs/create', { method: 'POST', body: f }).then(function (r) { return r.json(); })
            .then(function (d) { if (d.ok) return moveTo(d.id); });
        });
    });
  }

  // The page's icon is its kind; changing it never moves the page.
  var kindBtn = $('#nb-kind-btn');
  var kindMenu = $('#nb-kind-menu');
  popMenu(kindBtn, kindMenu);
  if (kindMenu) kindMenu.addEventListener('click', function (e) {
    var b = e.target.closest('[data-kind]');
    if (!b || b.classList.contains('is-on')) return;
    kindMenu.hidden = true;
    meta({ kind: b.dataset.kind }).then(function () { window.location.reload(); });
  });

  // "Linked from": the pages whose text links this one.
  var linkedBox = $('#nb-linked-from');
  if (linkedBox) api('/notebook/api/pages/' + page.id + '/linked-from').then(function (d) {
    var pages = d.pages || [];
    if (!pages.length) return;
    linkedBox.hidden = false;
    linkedBox.innerHTML = '<button type="button" class="nb-linked-toggle" aria-expanded="false">' + icon('link') + ' ' +
      t(pages.length === 1 ? 'Linked from %(n)s page' : 'Linked from %(n)s pages', { n: pages.length }) + '</button>' +
      '<ul class="nb-linked-list" hidden>' + pages.map(function (x) {
        return '<li><a href="' + esc(x.url) + '" data-in-tab>' + icon('file') + ' ' + esc(x.title) + '</a>' + (x.owner_name ? ' <small>' + esc(x.owner_name) + '</small>' : '') + '</li>';
      }).join('') + '</ul>';
    var toggle = $('.nb-linked-toggle', linkedBox);
    toggle.addEventListener('click', function () {
      var list = $('.nb-linked-list', linkedBox);
      list.hidden = !list.hidden;
      toggle.setAttribute('aria-expanded', String(!list.hidden));
    });
  }).catch(function () {});
  // Links marked data-in-tab open in a BioManager tab, not a browser one.
  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('a[data-in-tab]');
    if (!a || e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
    if (!window.BiomanagerTabs || !window.BiomanagerTabs.open) return;
    e.preventDefault();
    window.BiomanagerTabs.open(a.getAttribute('href'));
  });

  // Kind, status, start / finish.
  function meta(body) {
    return api('/notebook/api/pages/' + page.id + '/meta', { body: body }).then(function (d) {
      page = Object.assign(page, d.page);
      drawStamps();
      return d;
    });
  }
  var folderSel = $('#nb-protocol-folder');
  if (folderSel) folderSel.addEventListener('change', function () {
    api('/notebook/api/folders/file', { body: { kind: 'protocol', item_id: page.id, folder_id: folderSel.value || null } })
      .then(function () { toast(folderSel.value ? t('Filed in %(folder)s.', { folder: esc(folderSel.selectedOptions[0].textContent) }) : t('Taken out of its folder.')); })
      .catch(function (err) { toast(esc(err.message), true); });
  });
  var statusSel = $('#nb-status');
  if (statusSel) statusSel.addEventListener('change', function () {
    meta({ status: statusSel.value }).then(function () { statusSel.parentNode.dataset.status = statusSel.value; });
  });
  $$('[data-action]').forEach(function (b) {
    b.addEventListener('click', function () {
      var action = b.dataset.action;
      if (action === 'start') {
        meta({ action: 'start' }).then(function () { window.location.reload(); });
      } else if (action === 'finish') {
        meta({ action: 'finish', outcome: b.dataset.outcome }).then(function () { window.location.reload(); });
      } else if (action === 'start-experiment') {
        BioDialog.prompt(t('Name the experiment'), page.title + ' — ' + new Date().toLocaleDateString(LOC, inLab({ day: 'numeric', month: 'short', year: 'numeric' })), { okLabel: t('Start') }).then(function (name) {
          if (name === null) return;
          flushed().then(function () {
            return api('/notebook/api/pages/' + page.id + '/start-experiment', { body: { title: name } });
          }).then(function (d) { go(d.url); }).catch(function (e) { toast(esc(e.message), true); });
        });
      } else if (action === 'release') {
        flushed().then(function () {
          return api('/notebook/api/pages/' + page.id + '/versions', { body: { release: true } });
        }).then(function (d) {
          toast(t('Saved as v%(number)s. Experiments started from now on follow this version.', { number: d.number }));
          setTimeout(function () { window.location.reload(); }, 900);
        });
      } else if (action === 'action-items') {
        flushed().then(function () {
          return api('/notebook/api/pages/' + page.id + '/action-items', { body: {} });
        }).then(function (d) {
            if (!d.made.length) {
              toast(d.skipped ? t('Those action items were sent already.') : t('No open tasks name anyone. Write them like “- [ ] @name order primers, due 2026-10-01”.'));
              return;
            }
            toast(t(d.made.length > 1 ? 'Sent %(n)s to-dos: %(names)s.' : 'Sent %(n)s to-do: %(names)s.', { n: d.made.length, names: d.made.map(function (m) { return esc(m.name); }).join(', ') }));
        }).catch(function (e) { toast(esc(e.message), true); });
      }
    });
  });

  function drawStamps() {
    var box = $('#nb-stamps');
    if (!box) return;
    var parts = [];
    if (page.started_at) parts.push('<span title="' + esc(when(page.started_at).toLocaleString(LOC, inLab())) + '">' + icon('clock') + ' ' + t('started %(time)s', { time: esc(timeText(page.started_at)) }) + '</span>');
    if (page.finished_at) parts.push('<span title="' + esc(when(page.finished_at).toLocaleString(LOC, inLab())) + '">' + t('finished %(time)s', { time: esc(timeText(page.finished_at)) }) + '</span>');
    if (page.edited_by_name && page.edited_by !== me.username) parts.push('<span>' + t('last edited by %(name)s', { name: esc(page.edited_by_name) }) + '</span>');
    box.innerHTML = parts.length ? '<span class="meta-sep">·</span>' + parts.join(' · ') : '';
    var started = $('#nb-started');
    if (started && page.started_at) started.textContent = when(page.started_at).toLocaleString(LOC, inLab({ weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }));
  }
  drawStamps();

  // Tags.
  var tagsBox = $('#nb-tags');
  function drawTags() {
    if (!tagsBox) return;
    tagsBox.innerHTML = (page.tags || []).map(function (tag) {
      return '<span class="nb-tag is-chip">#' + esc(tag) + (canEdit ? '<button type="button" data-untag="' + esc(tag) + '" aria-label="' + t('Remove tag %(tag)s', { tag: esc(tag) }) + '">×</button>' : '') + '</span>';
    }).join('') + (canEdit ? '<input class="nb-tag-input" placeholder="' + ((page.tags || []).length ? t('+ tag') : t('Add tags…')) + '" aria-label="' + t('Add a tag') + '" list="nb-tag-list"><datalist id="nb-tag-list"></datalist>' : (page.tags || []).length ? '' : '<span class="nb-muted">' + t('no tags') + '</span>');
    var input = $('.nb-tag-input', tagsBox);
    if (!input) return;
    input.addEventListener('focus', function () {
      api('/notebook/api/tags').then(function (d) {
        $('#nb-tag-list', tagsBox).innerHTML = d.tags.map(function (t) { return '<option value="' + esc(t.tag) + '">'; }).join('');
      });
    }, { once: true });
    input.addEventListener('keydown', function (e) {
      if ((e.key === 'Enter' || e.key === ',') && input.value.trim()) {
        e.preventDefault();
        var next = (page.tags || []).concat(input.value.split(',').map(function (s) { return s.trim(); }).filter(Boolean));
        meta({ tags: next }).then(function () { drawTags(); $('.nb-tag-input', tagsBox).focus(); });
      } else if (e.key === 'Backspace' && !input.value && (page.tags || []).length) {
        meta({ tags: page.tags.slice(0, -1) }).then(drawTags);
      }
    });
  }
  if (tagsBox) {
    tagsBox.addEventListener('click', function (e) {
      var b = e.target.closest('[data-untag]');
      if (b) meta({ tags: page.tags.filter(function (t) { return t !== b.dataset.untag; }) }).then(drawTags);
    });
    drawTags();
  }

  // ---- the title: one line of text that wraps, however long
  function fitTitle() {
    if (!title || title.tagName !== 'TEXTAREA') return;
    title.style.height = 'auto';
    title.style.height = title.scrollHeight + 'px';
  }
  if (title) {
    title.addEventListener('input', function () {
      // A title is one line: a pasted line break becomes a space.
      if (/[\r\n]/.test(title.value)) {
        var at = title.selectionStart;
        title.value = title.value.replace(/\s*[\r\n]+\s*/g, ' ');
        title.selectionStart = title.selectionEnd = Math.min(at, title.value.length);
        titleUnsaved = title.value;
      }
      fitTitle();
    });
    window.addEventListener('resize', debounce(fitTitle, 100));
    fitTitle();
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(fitTitle);
  }

  // ---- details: a paper's or a talk's fields, and the cover. All are the
  // page's properties ([{key, value}]); entries from before ({name, value})
  // are kept and shown as they were.
  var props = (page.properties || []).slice();
  var FIELDS = (DATA.kindFields || {})[page.kind] || [];     // [key, label] pairs, in order
  var FIELD_ICONS = { authors: 'users', journal: 'book-open', year: 'calendar', doi: 'link', url: 'external', zotero: 'book-open',
    speaker: 'person-chalkboard', affiliation: 'location' };
  function prop(key) {
    var item = props.filter(function (p) { return p.key === key; })[0];
    return item ? item.value || '' : '';
  }
  function setProp(key, value) {
    props = props.filter(function (p) { return p.key !== key; });
    if (value) props.push({ key: key, value: value });
  }
  function saveProps() {
    return saveField('properties', JSON.stringify(props)).then(function () { page.properties = props.slice(); });
  }
  function linkFor(key, value) {
    if (!value) return '';
    if (key === 'doi') return 'https://doi.org/' + value.replace(/^https?:\/\/(dx\.)?doi\.org\//i, '');
    if (key === 'url' && /^https?:\/\//i.test(value)) return value;
    if (key === 'zotero' && /^(zotero:\/\/|https:\/\/(www\.)?zotero\.org\/)/i.test(value)) return value;
    return '';
  }
  var propsBox = $('#nb-props');
  function drawProps() {
    if (!propsBox) return;
    var keys = FIELDS.map(function (f) { return f[0]; });
    var old = props.filter(function (p) { return !p.key && p.name; });
    propsBox.hidden = !keys.length && !old.length;
    if (propsBox.hidden) return;
    var row = function (key, label, value, iconName, legacy) {
      var href = legacy ? '' : linkFor(key, value);
      var placeholder = key === 'zotero' ? t('zotero:// link') : key === 'doi' ? '10.xxxx/…' : tc('notebook', 'Empty');
      return '<div class="nb-prop"><span class="nb-prop-label">' + icon(iconName || 'tag') + esc(label) + '</span>' +
        '<input class="nb-prop-value" ' + (legacy ? 'data-name="' + esc(key) + '"' : 'data-key="' + esc(key) + '"') + ' value="' + esc(value) + '" placeholder="' + esc(canEdit ? placeholder : '') + '"' + (canEdit ? '' : ' readonly') + ' aria-label="' + esc(label) + '">' +
        (href ? '<a class="nb-prop-open" href="' + esc(href) + '" target="_blank" rel="noopener" title="' + (key === 'zotero' ? t('Open in Zotero') : t('Open')) + '">' + icon('external') + '</a>' : '') + '</div>';
    };
    propsBox.innerHTML = FIELDS.map(function (f) { return row(f[0], tc('notebook', f[1]), prop(f[0]), FIELD_ICONS[f[0]]); }).join('') +
      old.map(function (p) { return row(p.name, p.name, p.value || '', 'tag', true); }).join('') +
      pdfRow() +
      (canEdit && page.kind === 'reading' ? '<div class="nb-prop nb-prop-fill"><span class="nb-prop-label">' + icon('sparkle') + t('Fill in') + '</span>' +
        '<input class="nb-prop-value" id="nb-cite" placeholder="' + t('Paste a DOI, link or an item copied from Zotero, then Enter') + '" aria-label="' + t('Fill in from a DOI or Zotero') + '"></div>' : '');
  }
  if (propsBox) {
    drawProps();
    propsBox.addEventListener('change', function (e) {
      var input = e.target.closest('.nb-prop-value');
      if (!input || !canEdit || input.id === 'nb-cite') return;
      if (input.dataset.key) setProp(input.dataset.key, input.value.trim());
      else props.forEach(function (p) { if (!p.key && p.name === input.dataset.name) p.value = input.value; });
      saveProps().then(drawProps);
    });
    propsBox.addEventListener('keydown', function (e) {
      var input = e.target.closest('.nb-prop-value');
      if (!input || e.key !== 'Enter') return;
      e.preventDefault();
      if (input.id !== 'nb-cite') { input.blur(); return; }
      var text = input.value.trim();
      if (!text) return;
      input.disabled = true;
      lookUp(text, page.id).then(function (answer) {
        var fields = answer.fields;
        FIELDS.forEach(function (f) { if (fields[f[0]]) setProp(f[0], fields[f[0]]); });
        var named = title && (!title.value.trim() || starterTitle);
        if (fields.title && named) {
          title.value = fields.title;
          titleUnsaved = fields.title;
          fitTitle();
          saveTitleNow();
        }
        return saveProps().then(function () {
          drawProps();
          toast(t('Filled in.'));
          answer.already.forEach(function (note) { toast(note); });
        });
      }).catch(function (err) { input.disabled = false; toast(esc(err.message), true); });
    });
  }

  // ---- the paper's PDF: its note's Paper slot (properties "pdf", the
  // upload's address, and "pdf_name"). Opens in a tab of its own; in the
  // desktop app's window it is saved instead, as attachments are (#183).
  function pdfRow() {
    if (page.kind !== 'reading') return '';
    var src = prop('pdf');
    if (!src && !canEdit) return '';
    var name = prop('pdf_name') || t('Paper PDF');
    return '<div class="nb-prop nb-prop-pdf" data-pdf-row><span class="nb-prop-label">' + icon('file') + 'PDF</span>' +
      (src
        ? '<button type="button" class="nb-pdf-open" data-pdf="open" title="' + t('Open the PDF') + '">' + esc(name) + icon('external') + '</button>' +
          // Ask this paper: the AI panel (static/ai-panel.js), where it is shown, reads it with read_paper.
          (document.querySelector('script[src*="ai-panel.js"]')
            ? '<button type="button" class="nb-pdf-act nb-pdf-ask" data-ai-placeholder="' + esc(t('Ask about this paper…')) + '">' +
              icon('sparkle') + t('Ask this paper') + '</button>' +
              // Draft a protocol: the AI reads its Methods and proposes a protocol page that quotes them.
              '<button type="button" class="nb-pdf-act nb-pdf-draft" data-ai-ask="' +
              esc(t('Draft a protocol from this paper’s methods. If they describe several procedures, list them and ask me which one first.')) +
              '">' + icon('protocol') + t('Draft a protocol') + '</button>' : '') +
          (canEdit ? '<button type="button" class="nb-pdf-act" data-pdf="replace">' + t('Replace') + '</button>' +
            '<button type="button" class="nb-pdf-act" data-pdf="remove">' + t('Remove') + '</button>' : '')
        : '<button type="button" class="nb-pdf-add" data-pdf="add">' + icon('upload') + t('Add PDF') + '</button>' +
          '<span class="nb-pdf-hint">' + t('or drop it here') + '</span>') +
      (src ? pdfTextNote() : '') + '</div>';
  }
  // Reading's search looks inside a paper's PDF (app/paper_files.py); one
  // with no words to search says so, rather than quietly never being found.
  function pdfTextNote() {
    var why = page.pdf_text === 'pictures' ? t('This PDF is pictures of pages: its words can’t be searched.')
      : page.pdf_text === 'unreadable' ? t('This PDF couldn’t be read (damaged, or locked with a password): its words can’t be searched.') : '';
    return why ? '<span class="nb-pdf-hint nb-pdf-text">' + why + '</span>' : '';
  }
  function openPdf() {
    var src = prop('pdf');
    if (!src) return;
    if (window.pywebview) {
      var a = document.createElement('a');
      a.href = src;
      a.download = prop('pdf_name') || '';
      document.body.appendChild(a);
      a.click();
      a.remove();
    } else {
      window.open(src, '_blank', 'noopener');
    }
  }
  function setPdf(src, name) {
    page.pdf_text = '';     // a new PDF is still being read
    setProp('pdf', src);
    setProp('pdf_name', src ? name : '');
    return saveProps().then(drawProps);
  }
  function uploadPdf(file) {
    if (!file) return;
    var row = $('[data-pdf-row]');
    if (row) row.classList.add('is-busy');
    var form = new FormData();
    form.append('file', file);
    form.append('page_id', page.id);
    api('/notebook/upload-pdf', { form: form })
      .then(function (d) { return setPdf(d.url, d.name).then(function () { toast(t('PDF added.')); }); })
      .catch(function (err) {
        if (row) row.classList.remove('is-busy');
        toast(esc(err.message && err.status ? err.message : t('Could not upload that PDF.')), true);
      });
  }
  function choosePdf() {
    var input = document.createElement('input');
    input.type = 'file';
    input.accept = 'application/pdf,.pdf';
    input.addEventListener('change', function () { uploadPdf(input.files[0]); });
    input.click();
  }
  if (propsBox && page.kind === 'reading') {
    propsBox.addEventListener('click', function (e) {
      var b = e.target.closest('[data-pdf]');
      if (!b) return;
      if (b.dataset.pdf === 'open') openPdf();
      else if (!canEdit) return;
      else if (b.dataset.pdf === 'remove') setPdf('', '');
      else choosePdf();
    });
    // A PDF dragged from the Finder or the browser's downloads onto the row.
    var dragging = function (e) {
      return canEdit && e.target.closest && e.target.closest('[data-pdf-row]') &&
        e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types || [], 'Files') >= 0;
    };
    propsBox.addEventListener('dragover', function (e) {
      if (!dragging(e)) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = 'copy';
      e.target.closest('[data-pdf-row]').classList.add('is-drop');
    });
    propsBox.addEventListener('dragleave', function (e) {
      var row = e.target.closest && e.target.closest('[data-pdf-row]');
      if (row && !row.contains(e.relatedTarget)) row.classList.remove('is-drop');
    });
    propsBox.addEventListener('drop', function (e) {
      if (!dragging(e)) return;
      e.preventDefault();
      e.target.closest('[data-pdf-row]').classList.remove('is-drop');
      uploadPdf(e.dataTransfer.files[0]);
    });
  }

  // ---- the cover
  var coverBox = $('#nb-cover');
  var addCover = $('#nb-add-cover');
  function drawCover() {
    var src = prop('cover');
    if (coverBox) { coverBox.hidden = !src; $('#nb-cover-img').src = src || ''; }
    if (addCover) addCover.hidden = !!src;
    var paper = $('.nb-page');
    if (paper) paper.classList.toggle('has-cover', !!src);
  }
  function setCover(src) {
    setProp('cover', src);
    drawCover();
    return saveProps();
  }
  function uploadCover() {
    var input = document.createElement('input');
    input.type = 'file';
    input.accept = 'image/*';
    input.addEventListener('change', function () {
      if (!input.files[0]) return;
      var form = new FormData();
      form.append('image', input.files[0]);
      form.append('page_id', page.id);
      api('/notebook/upload-image', { form: form }).then(function (d) { setCover(d.url); })
        .catch(function () { toast(t('Could not upload that picture.'), true); });
    });
    input.click();
  }
  // A cover from this page's own pictures (a paper's figure), or a new one.
  function chooseCover(anchor) {
    var pics = $$('.ProseMirror img').map(function (img) { return img.getAttribute('src'); })
      .filter(function (src, i, all) { return src && all.indexOf(src) === i; });
    if (!pics.length) { uploadCover(); return; }
    var menu = document.createElement('div');
    menu.className = 'nb-head-menu nb-cover-menu';
    menu.innerHTML = '<p class="nb-cover-menu-label">' + t('A picture from this page') + '</p><div class="nb-cover-pics">' +
      pics.slice(0, 12).map(function (src) { return '<button type="button" data-pic="' + esc(src) + '"><img src="' + esc(src) + '" alt=""></button>'; }).join('') +
      '</div><button type="button" class="nb-head-item nb-head-add" data-upload>' + icon('upload') + '<span>' + t('Upload a picture…') + '</span></button>';
    anchor.parentNode.appendChild(menu);
    var close = function (e) { if (!e || !menu.contains(e.target)) { menu.remove(); document.removeEventListener('click', close, true); } };
    setTimeout(function () { document.addEventListener('click', close, true); }, 0);
    menu.addEventListener('click', function (e) {
      var pic = e.target.closest('[data-pic]');
      if (pic) setCover(pic.dataset.pic);
      if (e.target.closest('[data-upload]')) uploadCover();
      if (pic || e.target.closest('[data-upload]')) close();
    });
  }
  if (addCover) addCover.addEventListener('click', function () { chooseCover(addCover); });
  if (coverBox) coverBox.addEventListener('click', function (e) {
    var b = e.target.closest('[data-cover]');
    if (!b) return;
    if (b.dataset.cover === 'remove') setCover('');
    else chooseCover(b);
  });

  // ---- Save as template: a name, who may use it, and whether to keep
  // only the page's structure.
  function templateDialog() {
    var groupsHtml = (DATA.templateGroups || []).map(function (g) { return '<option value="g' + g[0] + '">' + esc(g[1]) + '</option>'; }).join('');
    var overlay = document.createElement('div');
    overlay.className = 'notebook-modal';
    overlay.innerHTML = '<div class="notebook-modal-backdrop" data-x></div>' +
      '<form class="notebook-modal-card nb-new-card nb-tpl-card" role="dialog" aria-label="' + t('Save as template') + '">' +
      '<header class="notebook-modal-head"><h3>' + t('Save as template') + '</h3><button type="button" class="modal-close" data-x aria-label="' + t('Close') + '">' + icon('close') + '</button></header>' +
      '<div class="notebook-modal-body nb-new">' +
      '<label class="nb-new-field"><span class="nb-new-label">' + t('Name') + '</span><input name="title" required maxlength="200" value="' + esc(page.title && page.title !== 'Untitled page' ? page.title : '') + '" placeholder="' + t('e.g. PCR protocol') + '"></label>' +
      '<label class="nb-new-field"><span class="nb-new-label">' + t('Who can use it') + '</span><select name="lab"><option value="">' + t('Just me') + '</option><option value="1">' + t('Everyone in the lab') + '</option>' + groupsHtml + '</select></label>' +
      '<label class="nb-new-check"><input type="checkbox" name="structure_only" value="1" checked><span><b>' + t('Structure only') + '</b><small>' +
      t('Keeps the headings, steps and table headers; leaves out the results, ticks, readings and pictures.') + '</small></span></label>' +
      '<p class="nb-new-note">' + t('New pages of this kind list it under Start from.') + '</p></div>' +
      '<footer class="nb-new-foot"><span class="nb-grow"></span><button type="button" class="btn" data-x>' + t('Cancel') + '</button><button type="submit" class="btn btn-primary">' + t('Save template') + '</button></footer></form>';
    document.body.appendChild(overlay);
    var form = $('form', overlay);
    form.title.focus();
    form.title.select();
    overlay.addEventListener('click', function (e) { if (e.target.closest('[data-x]')) overlay.remove(); });
    overlay.addEventListener('keydown', function (e) { if (e.key === 'Escape') overlay.remove(); });
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var name = form.title.value.trim();
      if (!name) return;
      var f = new FormData();
      f.append('title', name);
      f.append('from_page_id', page.id);
      if (form.structure_only.checked) f.append('structure_only', '1');
      if (form.lab.value) f.append('lab', form.lab.value);
      overlay.remove();
      flushed().then(function () { return saveTemplate(f); })
        .then(function (d) { if (d && d.ok) toast(t('Saved as the template “%(name)s”.', { name: esc(name) })); });
    });
  }

  // More menu.
  var moreBtn = $('#nb-more-btn');
  var moreMenu = $('#nb-more-menu');
  if (moreBtn) {
    moreBtn.addEventListener('click', function (e) {
      e.stopPropagation();
      moreMenu.hidden = !moreMenu.hidden;
      moreBtn.setAttribute('aria-expanded', String(!moreMenu.hidden));
    });
    document.addEventListener('click', function (e) { if (!moreMenu.hidden && !moreMenu.contains(e.target)) moreMenu.hidden = true; });
    moreMenu.addEventListener('click', function (e) {
      var b = e.target.closest('[data-more]');
      if (!b) return;
      moreMenu.hidden = true;
      var what = b.dataset.more;
      if (what === 'print') window.print();
      if (what === 'source') openSource();
      if (what === 'version') saveNamedVersion();
      if (what === 'template') templateDialog();
      if (what === 'delete') {
        BioDialog.confirm(t('Delete “%(title)s”? Its history and comments go with it.', { title: page.title || t('Untitled page') }), { danger: true, okLabel: t('Delete page') }).then(function (ok) {
          if (!ok) return;
          fetch('/notebook/pages/' + page.id + '/delete', { method: 'POST', headers: { 'X-Requested-With': 'fetch' } })
            .then(function (r) { return r.json(); }).then(function (d) { go('/notebook?tab=' + d.tab_id); });
        });
      }
    });
  }

  // Markdown source.
  function openSource() {
    var md = nb ? nb.getMarkdown() : $('#initial-body').value;
    var overlay = document.createElement('div');
    overlay.className = 'notebook-modal';
    overlay.innerHTML = '<div class="notebook-modal-backdrop" data-x></div><div class="notebook-modal-card nb-source-card" role="dialog" aria-label="Markdown">' +
      '<header class="notebook-modal-head"><h3>Markdown</h3><button type="button" class="modal-close" data-x aria-label="' + t('Close') + '">' + icon('close') + '</button></header>' +
      '<div class="notebook-modal-body"><p class="nb-muted">' + t('The page as Markdown: sheets, recipes and diagrams are the fenced blocks.') + ' ' + (canEdit ? t('Edit and apply, or paste Markdown from elsewhere.') : '') + '</p>' +
      '<textarea class="nb-source" spellcheck="false"' + (canEdit ? '' : ' readonly') + '></textarea>' +
      '<div class="nb-field-row"><button type="button" class="btn" data-copy>' + t('Copy') + '</button><span class="nb-grow"></span>' + (canEdit ? '<button type="button" class="btn btn-primary" data-apply>' + t('Apply') + '</button>' : '') + '</div></div></div>';
    document.body.appendChild(overlay);
    var ta = $('textarea', overlay);
    ta.value = md;
    ta.focus();
    overlay.addEventListener('click', function (e) {
      if (e.target.closest('[data-x]')) overlay.remove();
      if (e.target.closest('[data-copy]')) { ta.select(); try { navigator.clipboard.writeText(ta.value); } catch (_e) { document.execCommand('copy'); } toast(t('Copied.')); }
      if (e.target.closest('[data-apply]')) {
        if (nb) nb.setContent(ta.value);
        else { $('.notebook-fallback').value = ta.value; saveBody(ta.value); }
        overlay.remove();
      }
    });
  }

  // Presence.
  function drawPeers(peers) {
    var box = $('#nb-presence');
    if (!box) return;
    // Your own other tabs are not company.
    peers = peers.filter(function (p) { return p.username !== me.username; });
    box.innerHTML = peers.map(function (p) {
      return avatar(p.username, p.name).replace('<span ', '<span title="' + esc(t('%(name)s is here', { name: p.name })) + '" ');
    }).join('');
    box.title = peers.length ? t(peers.length > 1 ? '%(names)s are on this page' : '%(names)s is on this page', { names: peers.map(function (p) { return p.name; }).join(', ') }) : '';
  }

  // Daily log quick entry.
  var quick = $('#nb-quicklog');
  if (quick) quick.addEventListener('submit', function (e) {
    e.preventDefault();
    var input = $('#nb-quicklog-input');
    var text = input.value.trim();
    if (!text || !nb) return;
    nb.addLog(text);
    input.value = '';
    input.focus();
  });
  // Open the notebook on each day's log (lab_notebook.daily_start).
  var dailyStart = $('#nb-daily-start');
  if (dailyStart) dailyStart.addEventListener('change', function () {
    var on = dailyStart.checked;
    api('/notebook/api/daily-start', { method: 'POST', body: { on: on } }).catch(function (err) {
      dailyStart.checked = !on;
      toast(esc(t('Could not save: %(error)s', { error: err.message })), true);
    });
  });

  // Run mode button.
  var runBtn = $('#nb-run');
  function updateRun() { if (runBtn && nb) runBtn.hidden = !nb.hasSteps(); }
  if (runBtn) runBtn.addEventListener('click', function () { if (nb) nb.runMode(); });

  // ------------------------------------------------------------ the editor

  var mountEl = $('#editor-mount');
  var initialBody = $('#initial-body');

  function fallback() {
    var banner = document.createElement('div');
    banner.className = 'notebook-banner';
    banner.innerHTML = '<strong>' + t('The editor isn’t built yet.') + '</strong> ' + t('Run this once in a terminal, then refresh. Until then you can write in plain Markdown below.') + '<pre>cd frontend &amp;&amp; npm install &amp;&amp; npm run build</pre>';
    mountEl.parentNode.insertBefore(banner, mountEl);
    var ta = document.createElement('textarea');
    ta.value = initialBody.value;
    ta.spellcheck = false;
    ta.className = 'notebook-fallback';
    ta.readOnly = !canEdit;
    mountEl.replaceWith(ta);
    // No X-Collab-Gen: the server starts live editors again from this text.
    ta.addEventListener('input', debounce(function () { saveBody(ta.value); }, 600));
  }

  function mount(body) {
    return window.BiomanagerNotebook.mount({
      element: mountEl,
      page: Object.assign({}, page, { body: body }),
      me: me,
      getTitle: function () { return title ? title.value : page.title; },
      onSave: saveBody,
      onPeers: drawPeers,
      onChange: debounce(updateRun, 400),
      onStatus: function (s) { if (s === 'offline') setSaved(t('Offline — changes will be sent when back'), true); },
      onMeta: function (m) {
        var shown = m.title === 'Untitled page' ? '' : m.title;
        if (m.title && title && titleUnsaved === null && document.activeElement !== title && title.value !== shown) { title.value = shown; fitTitle(); }
      },
      onReset: restartEditor,
      onCommentOpen: function (id) { openPanel('comments', { focus: id }); },
    }).then(function (api_) {
      nb = api_;
      updateRun();
      if (page.open_comments || location.hash.indexOf('#comment-') === 0) loadComments().then(function () {
        var m = /^#comment-(\d+)/.exec(location.hash);
        if (m) openPanel('comments', { focus: Number(m[1]) });
      });
      return nb;
    });
  }

  var restarting = false;
  function restartEditor() {
    if (restarting) return;
    restarting = true;
    setSaved(t('Updating to the latest version…'));
    api('/notebook/api/pages/' + page.id).then(function (d) {
      page = Object.assign(page, d.page);
      if (nb) { try { nb.destroy(); } catch (_e) { /* already gone */ } nb = null; }
      mountEl.innerHTML = '';
      return mount(d.page.body);
    }).then(function () {
      restarting = false;
      setSaved(t('Up to date'));
      refreshHighlights();
    }).catch(function () { restarting = false; setSaved(t('Could not reload the page — refresh to continue'), true); });
  }

  window.addEventListener('DOMContentLoaded', function () {
    if (!mountEl || !initialBody) return;
    if (window.__notebookBundleMissing || !window.BiomanagerNotebook || typeof window.BiomanagerNotebook.mount !== 'function') {
      fallback();
      return;
    }
    mount(initialBody.value).catch(function (e) {
      console.error(e);
      toast(t('The live editor could not start (%(error)s). Showing the plain text instead.', { error: esc(e.message) }), true);
      mountEl.innerHTML = '';
      fallback();
    });
  });
})();
