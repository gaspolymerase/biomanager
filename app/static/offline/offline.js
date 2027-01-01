/* The offline screens (app/static/offline/).
 *
 * They show the facility from this device's copy (the server's snapshot,
 * app/sync.py) and record what is done as a queue of changes, which goes to
 * the lab when its server answers again. What they record is shown at once,
 * marked "waiting", until the lab has it.
 *
 * Where the copy lives depends on who serves the screens:
 *   the desktop's relay   fetch /_relay/store, /_relay/store/queue, /_relay/sync (app/relay.py)
 *   a phone app           window.webkit.messageHandlers.bmStore (iPhone) or window.BMNative (Android),
 *                         answering through window.BMStoreReply(id, ok, value)
 *
 * A phone app also offers Change server here (its setup screen): a lab whose
 * server moved to a new address is followed from these screens too.
 *
 * A phone app can also keep a lab of its own, with no server (lab.js,
 * docs/adr/0011): its store then says status.local, and these screens are
 * that lab's. Each change is made to the lab here and the whole lab handed to
 * the store to keep (save); there is no queue and nothing is sent.
 */
(function () {
  "use strict";

  // ------------------------------------------------------------ the store
  var pending = {}, seq = 0;
  var nativePost = (window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.bmStore)
    ? function (m) { window.webkit.messageHandlers.bmStore.postMessage(m); }
    : (window.BMNative ? function (m) { window.BMNative.post(m); } : null);

  window.BMStoreReply = function (id, ok, value) {
    var p = pending[id];
    if (!p) return;
    delete pending[id];
    var v = typeof value === "string" ? JSON.parse(value || "null") : value;
    if (ok) p.resolve(v); else p.reject(new Error(String(v && v.error || v || "failed")));
  };

  function native(name, arg) {
    return new Promise(function (resolve, reject) {
      var id = ++seq;
      pending[id] = { resolve: resolve, reject: reject };
      nativePost(JSON.stringify({ id: id, name: name, arg: arg === undefined ? null : arg }));
    });
  }

  function json(url, options) {
    return fetch(url, options).then(function (r) {
      return r.json().then(function (body) {
        if (!r.ok && body && body.error) throw new Error(body.error);
        return body;
      });
    });
  }

  var store = nativePost ? {
    load: function () { return native("load"); },            // {snapshot, queue, status}
    add: function (op) { return native("add", op); },        // {ok, waiting}
    sync: function () { return native("sync"); },            // {ok, status}
    status: function () { return native("status"); },        // {online, store}
    strings: function () { return native("strings"); },      // {lang, words}
    backOnline: function () { return native("online"); },
    changeServer: function () { return native("change_server"); },  // the app's setup screen
    save: function (lab) { return native("save", lab); },     // a lab on this phone: {ok}
    files: function (files) { return native("export", { files: files }); },   // {ok, saved}
    restore: function () { return native("restore"); }        // {text} | {cancelled}
  } : {
    load: function () { return json("/_relay/store"); },
    add: function (op) {
      return json("/_relay/store/queue", { method: "POST", headers: { "Content-Type": "application/json" },
                                          body: JSON.stringify(op) });
    },
    sync: function () { return json("/_relay/sync", { method: "POST" }); },
    status: function () { return json("/_relay/status"); },
    strings: function () { return json("/_offline/strings.json"); },
    backOnline: function () { location.href = from || "/"; },
    changeServer: null                                       // the desktop joins its lab elsewhere
  };

  // ------------------------------------------------------------ words
  var WORDS = {}, LANG = "en";
  function t(text, values) {
    var out = WORDS[text] || text;
    if (values) Object.keys(values).forEach(function (k) { out = out.split("%(" + k + ")s").join(values[k]); });
    return out;
  }
  function translatePage() {
    document.documentElement.lang = LANG === "zh" ? "zh-CN" : "en";
    document.querySelectorAll("[data-t]").forEach(function (el) {
      el.dataset.en = el.dataset.en || el.textContent.trim();
      el.textContent = t(el.dataset.en);
    });
    document.querySelectorAll("[data-t-placeholder]").forEach(function (el) {
      el.placeholder = t(el.dataset.tPlaceholder);
    });
    document.title = "BioManager · " + t("Offline");
  }

  // ------------------------------------------------------------ state
  var snap = null, queue = [], status = {}, view = null;
  var LOCAL = false, lab = null;        // a lab on this phone (lab.js)
  var tab = "cages", from = new URLSearchParams(location.search).get("from") || "";
  var main = document.getElementById("main");

  function clone(o) { return JSON.parse(JSON.stringify(o)); }
  function today() {
    var d = new Date();
    return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
  }
  function uid() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID().replace(/-/g, "");
    return Date.now().toString(16) + Math.random().toString(16).slice(2);
  }
  function tmp() { return "tmp:" + uid().slice(0, 12); }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function byId(list, id) { return (list || []).find(function (r) { return r.id === id; }) || null; }
  function ref(kind, id) { return typeof id === "string" ? id : { kind: kind, id: id }; }
  function idOf(r) { return r && typeof r === "object" ? r.id : r; }

  // What the screens show: the copy, with what waits applied on top.
  function rebuild() {
    if (LOCAL) { view = BMLab.view(lab, today()); return; }
    view = clone(snap || {});
    ["mice", "cages", "litters", "weights", "tasks", "tanks", "stock_units", "racks"].forEach(function (k) {
      view[k] = view[k] || [];
    });
    queue.forEach(function (op) { applyLocally(view, op); });
  }

  function mark(rec) { if (rec) rec._waiting = true; }

  // A cage's litters not yet weaned, oldest first (sync.cage_litters). A copy
  // taken before 1.9 has only the cage's one birth date.
  function littersOf(c) {
    if (c.litters) return c.litters;
    return c.date_give_birth ? [{ born: c.date_give_birth }] : [];
  }
  function setLitters(c, list) {
    list.sort(function (a, b) { return a.born < b.born ? -1 : a.born > b.born ? 1 : 0; });
    c.litters = list;
    c.date_give_birth = list.length ? list[0].born : null;   // the cage's date is its oldest
    mark(c);
  }
  function litterBorn(list, born) { return list.find(function (l) { return l.born === born; }) || null; }

  function applyLocally(v, op) {
    var f = op.fields || {}, target = idOf(op.target);
    if (op.action === "mouse_weight") {
      v.weights.unshift({ id: "w" + op.op, mouse: target, date: f.date || today(), grams: f.grams, _waiting: true });
    } else if (op.action === "mice_died") {
      (f.mice || []).forEach(function (m) {
        var rec = byId(v.mice, idOf(m));
        if (rec) { rec.status = "sac"; rec.date_of_death = f.date || today(); mark(rec); }
      });
    } else if (op.action === "mice_move") {
      (f.mice || []).forEach(function (m) {
        var rec = byId(v.mice, idOf(m));
        if (rec) { rec.cage = target; mark(rec); }
      });
    } else if (op.action === "note_add") {
      var kind = op.target && op.target.kind || "mouse";
      var rec = byId(kind === "cage" ? v.cages : v.mice, target);
      if (rec) {
        var key = kind === "cage" ? "notes" : "note";
        rec[key] = rec[key] ? rec[key] + "; " + f.text : f.text;
        mark(rec);
      }
    } else if (op.action === "litter_born") {
      var cage = byId(v.cages, target);
      if (cage) {
        var list = littersOf(cage).slice(), born = f.date || today();
        var fixed = f.another === false && (litterBorn(list, f.litter) || list[0]);
        if (litterBorn(list, born)) {
          // that day's litter is there already
        } else if (fixed) {
          list[list.indexOf(fixed)] = Object.assign({}, fixed, { born: born, _waiting: true });
        } else {
          list.push({ born: born, pups: f.pups || null, dam: f.mother || "", _waiting: true });
        }
        setLitters(cage, list);
      }
    } else if (op.action === "litter_genotyping") {
      var made = (op.creates || {}).mouse || [];
      var gcage = byId(v.cages, target);
      if (gcage) {
        var glist = littersOf(gcage).slice();
        var whose = litterBorn(glist, f.litter) || glist.find(function (l) { return !l.litter; });
        if (whose) { glist[glist.indexOf(whose)] = Object.assign({}, whose, { litter: ((op.creates || {}).litter || [])[0] || true }); setLitters(gcage, glist); }
      }
      made.forEach(function (id, i) {
        v.mice.push({ id: id, number: "", label: t("New pup %(n)s", { n: i + 1 }), sex: "", transgenes: [],
                      status: "geno", owner: "", note: "", cage: target, _waiting: true });
      });
    } else if (op.action === "wean") {
      var weaned = byId(v.cages, target);
      if (weaned) {
        var wlist = littersOf(weaned).slice();
        wlist.splice(Math.max(0, wlist.indexOf(litterBorn(wlist, f.litter))), 1);   // the one named, else the oldest
        setLitters(weaned, wlist);
      }
    } else if (op.action === "mouse_change") {
      var m = byId(v.mice, target);
      if (m) { Object.keys(f).forEach(function (k) { m[k] = f[k]; }); mark(m); }
    } else if (op.action === "task_done") {
      var task = byId(v.tasks, target);
      if (task) { task.done = true; mark(task); }
    } else if (op.action === "stock_event") {
      var unit = byId(v.stock_units, target);
      if (unit) { if (f.event === "discard") unit.active = false; unit._flipped = f.event === "copy"; mark(unit); }
    } else if (op.action === "tank_change") {
      var tank = byId(v.tanks, target);
      if (tank) { Object.keys(f).forEach(function (k) { tank[k] = f[k]; }); mark(tank); }
    }
  }

  // ------------------------------------------------------------ recording a change
  function record(action, target, fields, base, creates) {
    var op = { op: uid(), made_at: new Date().toISOString(), cursor: snap && snap.cursor, action: action,
               fields: fields || {}, base: base || {} };
    if (target !== undefined && target !== null) op.target = target;
    if (creates) op.creates = creates;
    if (LOCAL) {
      // Made to a copy of the lab first: a change refused leaves the lab as it was.
      var next = clone(lab);
      BMLab.apply(next, op, today());
      return store.save(next).then(function (answer) {
        if (answer && answer.ok === false) throw new Error(answer.error || t("It couldn't be kept."));
        lab = next;
        rebuild();
        render();
      });
    }
    return store.add(op).then(function (answer) {
      if (answer && answer.ok === false) throw new Error(answer.error || t("It couldn't be kept."));
      queue.push(op);
      rebuild();
      render();
    });
  }

  function saw(kind, rec, keys) {
    var out = {};
    if (!rec || typeof rec.id === "string") return out;
    var b = { v: rec.v };
    (keys || []).forEach(function (k) { b[k] = rec[k] === undefined ? null : rec[k]; });
    out[kind + ":" + rec.id] = b;
    return out;
  }

  // ------------------------------------------------------------ the bar
  function renderBar() {
    if (LOCAL) return renderLocalBar();
    var fresh = document.getElementById("freshness");
    var taken = snap && snap.taken ? new Date(snap.taken) : null;
    if (taken && !isNaN(taken)) {
      var old = Date.now() - taken.getTime() > 24 * 3600 * 1000;
      var locale = LANG === "zh" ? "zh-CN" : undefined;
      var sameDay = taken.toDateString() === new Date().toDateString();
      fresh.textContent = t("Updated %(when)s", { when: sameDay
        ? taken.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" })
        : taken.toLocaleString(locale, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) });
      fresh.className = old ? "stale" : "muted";
      fresh.title = old ? t("This copy is more than a day old.") : "";
    } else {
      fresh.textContent = t("No copy yet");
    }
    var w = document.getElementById("waiting");
    w.hidden = !queue.length;
    w.textContent = t("%(n)s waiting", { n: queue.length });
    w.title = queue.length === 1 ? t("1 change waiting to reach the lab") : t("%(n)s changes waiting to reach the lab", { n: queue.length });
    document.querySelectorAll("#tabs [data-tab]").forEach(function (b) {
      b.setAttribute("aria-current", b.dataset.tab === tab ? "true" : "false");
      if (b.dataset.tab === "vials") b.hidden = !view.stock_units.length;
      if (b.dataset.tab === "tanks") b.hidden = !view.tanks.length;
    });
  }

  // ------------------------------------------------------------ screens
  function render() {
    renderBar();
    var hash = location.hash.replace(/^#/, "");
    var q = document.getElementById("find").value.trim();
    if (hash.indexOf("cage/") === 0) return renderCage(hash.slice(5));
    if (q) return renderFound(q);
    ({ cages: renderCages, todos: renderTodos, vials: renderVials, tanks: renderTanks, sent: renderSent,
       settings: renderSettings }[tab] || renderCages)();
  }

  function living(cageId) {
    return view.mice.filter(function (m) { return m.cage === cageId && !m.date_of_death && m.status !== "sac"; });
  }
  function rackName(id) { var r = byId(view.racks, id); return r ? r.name : ""; }
  function cageLine(c) {
    var n = living(c.id).length;
    var bits = [c.purpose ? t(c.purpose) : t("No purpose"), c.owner, n === 1 ? t("1 mouse") : t("%(n)s mice", { n: n })];
    if (c.rack) bits.push(rackName(c.rack) + (c.place ? " " + c.place : ""));
    return bits.filter(Boolean).join(" · ");
  }
  function cageItem(c) {
    var due = (view.weaning_due || []).some(function (d) { return d.cage === c.id; });
    return '<button class="item" data-open-cage="' + esc(c.id) + '"><span class="grow"><span class="title">' +
      esc(c.cage_id) + '</span><span class="sub">' + esc(cageLine(c)) + '</span></span>' +
      (c.breeding ? '<span class="tag">' + esc(t("Breeding")) + '</span>' : "") +
      (due ? '<span class="tag warn">' + esc(t("Wean due")) + '</span>' : "") +
      (c._waiting ? '<span class="tag wait">' + esc(t("waiting")) + '</span>' : "") + "</button>";
  }

  function renderCages() {
    var tools = LOCAL ? '<div class="row tools">' + button("new-cage", "New cage") + button("mating", "Set up mating") +
      button("new-mouse", "New mouse") + newRackButton("mice") + "</div>" : "";
    var cages = LOCAL ? view.cages : view.cages.filter(function (c) { return living(c.id).length || c.breeding || c.date_give_birth; });
    if (!cages.length) {
      main.innerHTML = tools + '<p class="empty">' + esc(LOCAL ? t("No cages yet. Start with New rack, then New cage.")
                                                             : t("No cages with mice in this copy.")) + "</p>";
      return;
    }
    var groups = {};
    cages.forEach(function (c) { var k = rackName(c.rack) || t("Not in a rack"); (groups[k] = groups[k] || []).push(c); });
    main.innerHTML = tools + Object.keys(groups).sort(function (a, b) { return a.localeCompare(b, undefined, { numeric: true }); }).map(function (k) {
      return "<h3>" + esc(k) + '</h3><div class="list">' + groups[k].map(cageItem).join("") + "</div>";
    }).join("");
  }

  /** A small button for an action (ACTS), its text translated. */
  function button(act, label, id, kind) {
    return '<button class="btn small" type="button" data-act="' + act + '"' + (id !== undefined && id !== "" ? ' data-id="' + esc(id) + '"' : "") +
      (kind ? ' data-kind="' + esc(kind) + '"' : "") + ">" + esc(t(label)) + "</button>";
  }

  function mouseLabel(m) { return m.number ? "#" + m.number : (m.label || t("New pup")); }

  function renderFound(q) {
    var low = q.toLowerCase().replace(/^#/, "");
    var link = q.match(/#cage-(\d+)/);
    if (link) { location.hash = "cage/" + link[1]; return; }
    var cages = view.cages.filter(function (c) {
      return c.cage_id.toLowerCase().indexOf(low) >= 0 || (c.card_id || "").toLowerCase().indexOf(low) >= 0;
    }).slice(0, 30);
    var mice = view.mice.filter(function (m) {
      return String(m.number) === low || (m.ear_tag || "").toLowerCase() === low;
    }).slice(0, 30);
    main.innerHTML = (cages.length ? "<h3>" + esc(t("Cages")) + '</h3><div class="list">' + cages.map(cageItem).join("") + "</div>" : "") +
      (mice.length ? "<h3>" + esc(t("Mice")) + '</h3><div class="list">' + mice.map(function (m) {
        var c = byId(view.cages, m.cage);
        return '<button class="item" data-open-cage="' + esc(m.cage) + '" data-hit="' + esc(m.id) + '"><span class="grow"><span class="title">' +
          esc(mouseLabel(m)) + '</span><span class="sub">' + esc([m.status ? t(m.status) : "", c ? t("cage %(cage)s", { cage: c.cage_id }) : ""].filter(Boolean).join(" · ")) +
          "</span></span></button>";
      }).join("") + "</div>" : "") +
      (!cages.length && !mice.length ? '<p class="empty">' + esc(t("Nothing in this copy matches “%(q)s”.", { q: q })) + "</p>" : "");
  }

  var hit = null;
  function renderCage(raw) {
    var id = /^\d+$/.test(raw) ? Number(raw) : raw;
    var c = byId(view.cages, id);
    if (!c) { main.innerHTML = '<button class="back" data-home>‹ ' + esc(t("Cages")) + '</button><p class="empty">' + esc(t("This cage isn't in this copy.")) + "</p>"; return; }
    var mice = living(c.id);
    var acts = ['<button class="btn small" data-act="cage-note">' + esc(t("Add a note")) + "</button>"];
    if (LOCAL) {
      acts.push(button("edit-cage", "Edit cage"), button("new-mouse", "New mouse here", c.id));
      if (!mice.length && !littersOf(c).length) acts.push(button("retire-cage", "Retire"));
    }
    if (c.breeding) {
      acts.unshift('<button class="btn small" data-act="wean">' + esc(t("Wean")) + "</button>");
      acts.unshift('<button class="btn small" data-act="genotyping">' + esc(t("Genotyping")) + "</button>");
      acts.unshift('<button class="btn small" data-act="litter">' + esc(t("Litter born")) + "</button>");
    }
    main.innerHTML = '<button class="back" data-home>‹ ' + esc(t("Cages")) + "</button>" +
      '<section class="card"><h2>' + esc(t("Cage %(cage)s", { cage: c.cage_id })) +
      (c._waiting ? ' <span class="tag wait">' + esc(t("waiting")) + "</span>" : "") + "</h2>" +
      '<p class="muted">' + esc(cageLine(c)) + "</p>" +
      littersOf(c).map(function (l) {
        return '<p class="muted">' + esc(t("Litter born %(day)s", { day: l.born })) +
          (l.pups ? " · " + esc(t("%(n)s pups", { n: l.pups })) : "") +
          (l.wean_due ? " · " + esc(t("wean %(day)s", { day: l.wean_due })) : "") +
          (l._waiting ? ' <span class="tag wait">' + esc(t("waiting")) + "</span>" : "") + "</p>";
      }).join("") +
      (c.notes ? "<p>" + esc(c.notes) + "</p>" : "") +
      (c.edit === false ? '<p class="muted">' + esc(t("Someone else's cage: the lab checks your changes when they arrive.")) + "</p>" : "") +
      '<div class="row">' + acts.join("") + "</div></section>" +
      '<section class="card">' + (mice.length ? mice.map(function (m) { return mouseRow(m, c); }).join("") :
        '<p class="empty">' + esc(t("No living mice in this cage.")) + "</p>") + "</section>";
    if (hit) {
      var el = main.querySelector('[data-mouse="' + CSS.escape(String(hit)) + '"]');
      if (el) { el.classList.add("hit"); el.scrollIntoView({ block: "center" }); }
      hit = null;
    }
  }

  function lastWeight(m) {
    var w = view.weights.find(function (x) { return x.mouse === m.id; });
    return w ? t("%(g)s g on %(day)s", { g: w.grams, day: w.date }) + (w._waiting ? " · " + t("waiting") : "") : "";
  }

  function mouseRow(m) {
    var genes = (m.transgenes || []).filter(Boolean).join("; ") || m.genotype || "";
    return '<div class="mouse" data-mouse="' + esc(m.id) + '"><div><strong>' + esc(mouseLabel(m)) + "</strong> " +
      '<span class="muted">' + esc([m.sex, genes, m.status ? t(m.status) : "", m.born ? t("born %(day)s", { day: m.born }) : ""].filter(Boolean).join(" · ")) + "</span>" +
      (m._waiting ? ' <span class="tag wait">' + esc(t("waiting")) + "</span>" : "") +
      (m.note ? '<div class="muted">' + esc(m.note) + "</div>" : "") + '</div><div class="muted">' + esc(lastWeight(m)) + "</div>" +
      '<div class="acts"><button class="btn small" data-act="weigh" data-id="' + esc(m.id) + '">' + esc(t("Record a weight")) + "</button>" +
      '<button class="btn small" data-act="died" data-id="' + esc(m.id) + '">' + esc(t("Died")) + "</button>" +
      '<button class="btn small" data-act="move" data-id="' + esc(m.id) + '">' + esc(t("Move")) + "</button>" +
      '<button class="btn small" data-act="mouse-note" data-id="' + esc(m.id) + '">' + esc(t("Note")) + "</button>" +
      (LOCAL ? button("edit-mouse", "Edit", m.id) : "") + "</div></div>";
  }

  function renderTodos() {
    var open = view.tasks.filter(function (x) { return !x.done || x._waiting; });
    if (LOCAL) return renderLocalTodos(open);
    main.innerHTML = open.length ? '<div class="list">' + open.map(function (x) {
      return '<label class="item"><input class="check" type="checkbox" data-task="' + esc(x.id) + '"' + (x.done ? " checked disabled" : "") +
        (x.edit === false ? " disabled" : "") + '><span class="grow"><span class="title">' + esc(x.title) + '</span><span class="sub">' +
        esc([x.due ? t("due %(day)s", { day: x.due }) : "", x.shared ? t("the lab's") : ""].filter(Boolean).join(" · ")) +
        "</span></span>" + (x._waiting ? '<span class="tag wait">' + esc(t("waiting")) + "</span>" : "") + "</label>";
    }).join("") + "</div>" : '<p class="empty">' + esc(t("No to-dos due in the next two weeks.")) + "</p>";
  }

  function renderVials() {
    var units = view.stock_units.filter(function (u) { return u.active; });
    if (LOCAL) return renderLocalVials(units);
    main.innerHTML = '<div class="list">' + units.map(function (u) {
      return '<div class="item"><span class="grow"><span class="title">' + esc(t("No. %(n)s", { n: u.number })) + '</span><span class="sub">' +
        esc([u.genotype, u.purpose, u.owner].filter(Boolean).join(" · ")) + "</span></span>" +
        (u._flipped ? '<span class="tag wait">' + esc(t("flipped")) + "</span>" : "") +
        '<button class="btn small" data-act="flip" data-id="' + esc(u.id) + '">' + esc(t("Flipped")) + "</button>" +
        '<button class="btn small" data-act="discard" data-id="' + esc(u.id) + '">' + esc(t("Discard")) + "</button></div>";
    }).join("") + "</div>";
  }

  function renderTanks() {
    if (LOCAL) return renderLocalTanks();
    main.innerHTML = '<div class="list">' + view.tanks.filter(function (x) { return x.active; }).map(function (x) {
      return '<div class="item"><span class="grow"><span class="title">' + esc(x.tank_id) + '</span><span class="sub">' +
        esc([x.line, x.purpose, x.owner, x.notes].filter(Boolean).join(" · ")) + "</span></span>" +
        (x._waiting ? '<span class="tag wait">' + esc(t("waiting")) + "</span>" : "") +
        '<button class="btn small" data-act="tank-note" data-id="' + esc(x.id) + '">' + esc(t("Note")) + "</button></div>";
    }).join("") + "</div>";
  }

  function renderSent() {
    var refused = (status.refused || []).slice().reverse();
    main.innerHTML = "<h3>" + esc(t("Waiting to reach the lab")) + "</h3>" + (queue.length ? '<div class="list">' + queue.map(function (op) {
      return '<div class="item"><span class="grow"><span class="title">' + esc(t(ACTION_NAMES[op.action] || op.action)) +
        '</span><span class="sub">' + esc(new Date(op.made_at).toLocaleString()) + "</span></span></div>";
    }).join("") + "</div>" : '<p class="muted">' + esc(t("Nothing is waiting.")) + "</p>") +
      (status.held ? '<p class="note">' + esc(t("%(n)s changes need your decision: open Needs your decision once you are back online.", { n: status.held })) + "</p>" : "") +
      (refused.length ? "<h3>" + esc(t("Refused by the lab")) + '</h3><div class="list">' + refused.map(function (r) {
        return '<div class="item"><span class="grow"><span class="sub">' + esc(r.message) + "</span></span></div>";
      }).join("") + "</div>" : "") + serverCard();
  }

  // Where what waits goes (a phone app): the lab's server, and Change server
  // for a lab that moved to a new address.
  function serverCard() {
    if (!store.changeServer) return "";
    return "<h3>" + esc(t("The lab's server")) + '</h3><div class="item"><span class="grow"><span class="title addr">' +
      esc(status.server || "") + '</span><span class="sub wrap">' +
      esc(t("Moved to a new address? Change to it here: what is waiting goes there too.")) + "</span></span>" +
      '<button class="btn small" type="button" data-change-server>' + esc(t("Change server")) + "</button></div>";
  }

  var ACTION_NAMES = { mouse_weight: "Weight", mice_died: "Died", mice_move: "Moved", note_add: "Note",
                       litter_born: "Litter born", litter_genotyping: "Genotyping", wean: "Wean", task_done: "To-do done",
                       stock_event: "Flies and worms", tank_change: "Tank", mouse_change: "Mouse changed" };

  // ------------------------------------------------------------ asking for a value
  var dialog = document.getElementById("ask");
  function ask(title, fields, done, okLabel) {
    document.getElementById("ask-title").textContent = title;
    document.getElementById("ask-ok").textContent = okLabel || t("Save");   // a confirmation says what it does
    var box = document.getElementById("ask-fields");
    box.innerHTML = fields.map(function (f, i) {
      if (f.type === "note") return '<p class="muted">' + esc(f.label) + "</p>";
      if (f.type === "checkbox") {
        return '<label class="tick"><input name="f' + i + '" type="checkbox"' + (f.value ? " checked" : "") + "> " + esc(f.label) + "</label>";
      }
      var input = f.type === "select"
        ? '<select name="f' + i + '">' + f.options.map(function (o) { return '<option value="' + esc(o[0]) + '"' + (o[0] === f.value ? " selected" : "") + ">" + esc(o[1]) + "</option>"; }).join("") + "</select>"
        : '<input name="f' + i + '" type="' + (f.type || "text") + '"' + (f.step ? ' step="' + f.step + '"' : "") +
          (f.list ? ' list="ask-list"' : "") + ' value="' + esc(f.value === undefined || f.value === null ? "" : f.value) + '"' +
          (f.placeholder ? ' placeholder="' + esc(f.placeholder) + '"' : "") + (f.required ? " required" : "") + ">";
      return "<label>" + esc(f.label) + input + "</label>";
    }).join("") + (fields.some(function (f) { return f.list; }) ? '<datalist id="ask-list">' +
      fields.find(function (f) { return f.list; }).list.map(function (o) { return '<option value="' + esc(o) + '">'; }).join("") + "</datalist>" : "");
    var error = document.getElementById("ask-error");
    error.hidden = true;
    var form = document.getElementById("ask-form");
    form.onsubmit = function (e) {
      e.preventDefault();
      var values = fields.map(function (f, i) {
        var el = form.elements["f" + i];
        if (!el) return "";
        return el.type === "checkbox" ? (el.checked ? "1" : "") : el.value.trim();
      });
      Promise.resolve().then(function () { return done(values); }).then(function () { closeAsk(); })
        .catch(function (err) { error.textContent = err.message; error.hidden = false; });
    };
    dialog.showModal();
    // The phone's Back closes the dialog, not the app: it goes back past this entry (popstate).
    asking = ++asked;
    history.pushState({ ask: asking }, "");
    var first = box.querySelector("input, select");
    if (first) first.focus();
  }
  var asked = 0, asking = 0;
  function closeAsk() {
    if (dialog.open) dialog.close();
  }
  // Closed by Save or Cancel: its own history entry goes too, unless the page moved on meanwhile.
  dialog.addEventListener("close", function () {
    if (history.state && history.state.ask === asking) history.back();
    asking = 0;
  });
  window.addEventListener("popstate", function () { closeAsk(); });
  document.getElementById("ask-cancel").onclick = function () { closeAsk(); };

  function cageNow() { var id = location.hash.slice(6); return byId(view.cages, /^\d+$/.test(id) ? Number(id) : id); }
  function mouseById(raw) { var id = /^\d+$/.test(raw) ? Number(raw) : raw; return byId(view.mice, id); }

  // On a cage with two litters, Genotyping and Wean ask which (its birth date).
  function whichLitter(list, chosen) {
    return { label: t("Which litter"), type: "select", value: chosen && chosen.born,
             options: list.map(function (l) { return [l.born, t("Litter born %(day)s", { day: l.born })]; }) };
  }

  var ACTS = {
    weigh: function (id) {
      var m = mouseById(id);
      ask(t("Weigh %(mouse)s", { mouse: mouseLabel(m) }), [
        { label: t("Grams"), type: "number", step: "0.1", required: true },
        { label: t("Weighed on"), type: "date", value: today() }], function (v) {
        var g = parseFloat(v[0]);
        if (!(g > 0)) throw new Error(t("Type a weight in grams."));
        return record("mouse_weight", ref("mouse", m.id), { grams: g, date: v[1] || today() });
      });
    },
    died: function (id) {
      var m = mouseById(id);
      ask(t("%(mouse)s died or was culled", { mouse: mouseLabel(m) }), [
        { label: t("Died on"), type: "date", value: today() }, { label: t("Why (found dead, culled…)") }], function (v) {
        var fields = { mice: [ref("mouse", m.id)], date: v[0] || today() };
        if (v[1]) fields.reason = v[1];
        return record("mice_died", null, fields, saw("mouse", m, ["status"]));
      });
    },
    move: function (id) {
      var m = mouseById(id);
      ask(t("Move %(mouse)s", { mouse: mouseLabel(m) }), [
        { label: t("To cage"), required: true, list: view.cages.map(function (c) { return c.cage_id; }) }], function (v) {
        var dest = view.cages.find(function (c) { return c.cage_id.toLowerCase() === v[0].toLowerCase(); });
        if (!dest) throw new Error(t("There is no cage %(cage)s in this copy.", { cage: v[0] }));
        return record("mice_move", ref("cage", dest.id), { mice: [ref("mouse", m.id)] }, saw("mouse", m, ["cage"]));
      });
    },
    "mouse-note": function (id) {
      var m = mouseById(id);
      ask(t("Note on %(mouse)s", { mouse: mouseLabel(m) }), [{ label: t("What to add"), required: true }], function (v) {
        return record("note_add", ref("mouse", m.id), { text: v[0] });
      });
    },
    "cage-note": function () {
      var c = cageNow();
      ask(t("Note on cage %(cage)s", { cage: c.cage_id }), [{ label: t("What to add"), required: true }], function (v) {
        return record("note_add", ref("cage", c.id), { text: v[0] });
      });
    },
    litter: function () {
      var c = cageNow(), list = littersOf(c);
      var fields = [{ label: t("Born on"), type: "date", value: today() },
                    { label: t("How many pups"), type: "number" }, { label: t("Mother") }];
      // A litter not yet weaned: a second female's, or a wrong date? The
      // server refuses to guess, so the phone asks too, and which one to correct.
      if (list.length) {
        var options = [["another", t("Another litter")]].concat(list.map(function (l) {
          return [l.born, list.length > 1 ? t("Correct the litter born %(day)s", { day: l.born }) : t("Correct the date")];
        }));
        fields.push({ label: list.length > 1
                        ? t("This cage has litters born %(days)s, not yet weaned. This one is:", { days: list.map(function (l) { return l.born; }).join(LANG === "zh" ? "、" : ", ") })
                        : t("This cage has a litter born %(day)s, not yet weaned. This one is:", { day: list[0].born }),
                      type: "select", options: options });
      }
      ask(t("Litter born in cage %(cage)s", { cage: c.cage_id }), fields, function (v) {
        var f = { date: v[0] || today() };
        if (v[1]) {
          var n = parseInt(v[1], 10);
          if (!(n >= 1 && n <= 40)) throw new Error(t("Between 1 and 40 pups."));
          f.pups = n;
        }
        if (v[2]) f.mother = v[2];
        if (list.length && !litterBorn(list, f.date)) {
          f.another = v[3] === "another";
          if (!f.another && list.length > 1) f.litter = v[3];
        }
        return record("litter_born", ref("cage", c.id), f, saw("cage", c, ["date_give_birth"]));
      });
    },
    genotyping: function () {
      if (LOCAL) return LOCAL_ACTS.genotyping();
      var c = cageNow(), list = littersOf(c);
      // Whose pups: the oldest litter not yet genotyped, unless chosen.
      var first = list.find(function (l) { return !l.litter; }) || list[0];
      // Its count and mother as recorded at Litter born, when there's no choosing.
      var known = list.length === 1 ? first : null;
      var fields = [{ label: t("How many pups"), type: "number", required: true, value: known && known.pups || "" },
                    { label: t("Father") }, { label: t("Mother"), value: known && known.dam || "" }];
      if (list.length > 1) fields.push(whichLitter(list, first));
      ask(t("Genotyping: the pups in cage %(cage)s", { cage: c.cage_id }), fields, function (v) {
        var n = parseInt(v[0], 10);
        if (!(n >= 1 && n <= 40)) throw new Error(t("Between 1 and 40 pups."));
        var pups = []; for (var i = 0; i < n; i++) pups.push(tmp());
        var fields = { pups: n };
        if (v[1]) fields.father = v[1];
        if (v[2]) fields.mother = v[2];
        if (list.length > 1) fields.litter = v[3];
        return record("litter_genotyping", ref("cage", c.id), fields, saw("cage", c, []), { litter: [tmp()], mouse: pups });
      });
    },
    wean: function () {
      if (LOCAL) return LOCAL_ACTS.wean();
      var c = cageNow(), list = littersOf(c);
      ask(t("Wean cage %(cage)s", { cage: c.cage_id }), list.length > 1 ? [whichLitter(list, list[0])] : [], function (v) {
        return record("wean", ref("cage", c.id), list.length > 1 ? { litter: v[0] } : {}, saw("cage", c, []));
      });
    },
    flip: function (id) {
      var u = byId(view.stock_units, Number(id));
      return record("stock_event", ref("stock_unit", u.id), { event: "copy" }, saw("stock_unit", u, []));
    },
    discard: function (id) {
      var u = byId(view.stock_units, Number(id));
      ask(t("Discard No. %(n)s?", { n: u.number }), [], function () {
        return record("stock_event", ref("stock_unit", u.id), { event: "discard" }, saw("stock_unit", u, ["active"]));
      }, t("Discard"));
    },
    "tank-note": function (id) {
      var x = byId(view.tanks, Number(id));
      ask(t("Note on tank %(tank)s", { tank: x.tank_id }), [{ label: t("What to add"), required: true }], function (v) {
        var notes = x.notes ? x.notes + "; " + v[0] : v[0];
        return record("tank_change", ref("tank", x.id), { notes: notes }, saw("tank", x, ["notes"]));
      });
    }
  };


  // ------------------------------------------------------------ a lab on this phone (lab.js)
  function renderLocalBar() {
    document.body.classList.add("local");
    document.querySelector(".bar-title strong").textContent = view.lab || t("This phone's lab");
    document.title = "BioManager · " + (view.lab || t("This phone's lab"));
    var fresh = document.getElementById("freshness");
    fresh.textContent = t("On this phone only");
    fresh.className = "muted";
    fresh.title = "";
    document.getElementById("waiting").hidden = true;
    document.getElementById("retry").hidden = true;
    var k = view.keeps || {};
    var showing = location.hash.indexOf("#cage/") === 0 ? "cages" : tab;   // a cage opened from To-dos or Settings
    document.querySelectorAll("#tabs [data-tab]").forEach(function (b) {
      var name = b.dataset.tab;
      b.setAttribute("aria-current", name === showing ? "true" : "false");
      b.hidden = name === "sent" || (name === "cages" && !k.mice) || (name === "tanks" && !k.fish) ||
        (name === "vials" && !k.flies && !k.worms);
    });
  }

  function newRackButton(kind) {
    if (kind === "fish") return button("new-rack", "New fish rack", "", "fish");
    if (kind === "flies") return button("new-rack", "New fly rack", "", "flies");
    if (kind === "worms") return button("new-rack", "New worm rack", "", "worms");
    return button("new-rack", "New rack", "", "mice");
  }
  function racksFor(kind) {
    if (kind === "fish") return view.fish_racks;
    if (kind === "flies" || kind === "worms") return view.stock_racks.filter(function (r) { return r.module === kind; });
    return view.racks;
  }
  function rackField(kind, chosen) {
    return { key: "rack", label: t("Rack"), type: "select", value: chosen || "",
             options: [["", t("No rack")]].concat(racksFor(kind).map(function (r) { return [r.name, r.name]; })) };
  }
  function rackOf(kind, id) { var r = byId(racksFor(kind), id); return r ? r.name : ""; }
  function placeOf(rec) { return BMLab.place(rec.row, rec.col); }
  function positionField(rec) {
    return { key: "position", label: t("Position in the rack"), placeholder: "B3", value: rec ? placeOf(rec) : "" };
  }
  function keyed(fields, values) {
    var out = {};
    fields.forEach(function (f, i) { if (f.key) out[f.key] = values[i]; });
    return out;
  }
  function genes(text) { return String(text || "").split(/[;；]/).map(function (g) { return g.trim(); }).filter(Boolean); }
  function choices(list, chosen) {
    var out = [["", "—"]].concat(list.map(function (o) { return [o, t(o)]; }));
    if (chosen && list.indexOf(chosen) < 0) out.push([chosen, chosen]);
    return out;
  }
  function openCageNumbered(number) {
    var c = view.cages.find(function (x) { return x.cage_id.toLowerCase() === String(number).toLowerCase(); });
    if (c) { tab = "cages"; location.hash = "cage/" + c.id; }
  }

  function renderSettings() {
    var k = view.keeps || {};
    var kept = [k.mice && t("Mice"), k.fish && t("Zebrafish"), k.flies && t("Flies"), k.worms && t("Worms")]
      .filter(Boolean).join(LANG === "zh" ? "、" : ", ");
    var kinds = [["mice", t("Mouse racks")], ["fish", t("Fish racks")], ["flies", t("Fly racks")], ["worms", t("Worm racks")]]
      .filter(function (x) { return k[x[0]]; });
    main.innerHTML =
      '<section class="card"><h2>' + esc(view.lab || t("This phone's lab")) + "</h2>" +
      '<p class="muted">' + esc(t("Keeps: %(what)s", { what: kept })) + "</p>" +
      (k.mice ? '<p class="muted">' + esc(t("Cage purposes: %(list)s", { list: view.options.purpose.map(function (p) { return t(p); }).join(LANG === "zh" ? "、" : ", ") })) + "</p>" +
        '<p class="muted">' + esc(t("Litters are weaned on day %(wean)s and genotyped on day %(geno)s.", { wean: view.wean_days, geno: view.geno_days })) + "</p>" : "") +
      (view.owner ? '<p class="muted">' + esc(t("New records are yours, as %(name)s.", { name: view.owner })) + "</p>" : "") +
      '<div class="row">' + button("settings", "Change settings") + "</div></section>" +
      '<section class="card"><h2>' + esc(t("Racks")) + "</h2>" + kinds.map(function (x) {
        var list = racksFor(x[0]);
        return "<h3>" + esc(x[1]) + "</h3>" + (list.length ? '<p class="muted">' + list.map(function (r) {
          return esc(r.name) + (r.rows && r.cols ? " (" + esc(t("%(rows)s rows × %(cols)s columns", { rows: r.rows, cols: r.cols })) + ")" : "");
        }).join("<br>") + "</p>" : "") + '<div class="row">' + newRackButton(x[0]) + "</div>";
      }).join("") + "</section>" +
      '<section class="card"><h2>' + esc(t("Take the lab with you")) + "</h2>" +
      '<p class="muted">' + esc(t("Export sheets saves the mice, cages, fish and vials as spreadsheets. The desktop app's Import from Excel reads them, to move this lab to a computer or a lab server.")) + "</p>" +
      '<div class="row">' + button("export", "Export sheets") + "</div>" +
      '<p class="muted">' + esc(t("Back up keeps the whole lab in one file; Restore puts it back, on this phone or another.")) + "</p>" +
      '<div class="row">' + button("backup", "Back up") + button("restore", "Restore") + "</div></section>" +
      (store.changeServer ? '<section class="card"><h2>' + esc(t("A lab server")) + "</h2>" +
        '<p class="muted">' + esc(t("Everything here stays on this phone; nothing is sent anywhere. To work on a lab's server instead, connect to it: this phone's lab is kept, and you can come back to it.")) + "</p>" +
        '<div class="row"><button class="btn small" type="button" data-change-server>' + esc(t("Connect to a lab server")) + "</button></div></section>" : "");
  }

  function renderLocalTodos(open) {
    var now = today();
    var due = (view.due || []).map(function (d) {
      return '<button class="item" data-open-cage="' + esc(d.cage) + '"><span class="grow"><span class="title">' +
        esc(d.what === "wean" ? t("Wean cage %(cage)s", { cage: d.cage_id }) : t("Genotype the pups in cage %(cage)s", { cage: d.cage_id })) +
        '</span><span class="sub">' + esc(t("Litter born %(day)s", { day: d.born }) + " · " + t("due %(day)s", { day: d.due })) +
        "</span></span>" + (d.due < now ? '<span class="tag warn">' + esc(t("Overdue")) + "</span>" : "") + "</button>";
    }).join("");
    main.innerHTML = '<div class="row tools">' + button("new-task", "New to-do") + "</div>" +
      (due ? "<h3>" + esc(t("Litters due")) + '</h3><div class="list">' + due + "</div>" : "") +
      "<h3>" + esc(t("To-dos")) + "</h3>" +
      (open.length ? '<div class="list">' + open.map(function (x) {
        return '<div class="item"><input class="check" type="checkbox" data-task="' + esc(x.id) + '"><span class="grow"><span class="title">' +
          esc(x.title) + '</span><span class="sub">' + esc([x.due ? t("due %(day)s", { day: x.due }) : "", x.notes].filter(Boolean).join(" · ")) +
          "</span></span>" + (x.due && x.due < now ? '<span class="tag warn">' + esc(t("Overdue")) + "</span>" : "") +
          button("edit-task", "Edit", x.id) + "</div>";
      }).join("") + "</div>" : '<p class="empty">' + esc(t("No to-dos.")) + "</p>");
  }

  function renderLocalTanks() {
    var tanks = view.tanks.filter(function (x) { return x.active; });
    main.innerHTML = '<div class="row tools">' + button("new-tank", "New tank") + newRackButton("fish") + "</div>" +
      (tanks.length ? '<div class="list">' + tanks.map(function (x) {
        return '<div class="item wide"><span class="grow"><span class="title">' + esc(x.tank_id) + '</span><span class="sub wrap">' +
          esc([x.line, x.genotype, x.count ? t("%(n)s fish", { n: x.count }) : "", x.sex, x.purpose, x.owner,
               x.rack ? rackOf("fish", x.rack) + " " + placeOf(x) : "", x.notes].filter(Boolean).join(" · ")) + "</span></span>" +
          '<span class="acts">' + button("tank-note", "Note", x.id) + button("edit-tank", "Edit", x.id) +
          button("retire-tank", "Retire", x.id) + "</span></div>";
      }).join("") + "</div>" : '<p class="empty">' + esc(t("No tanks yet.")) + "</p>");
  }

  function renderLocalVials(units) {
    var k = view.keeps || {};
    var tools = (k.flies ? button("new-vial", "New fly vial", "", "flies") + newRackButton("flies") : "") +
      (k.worms ? button("new-vial", "New worm plate", "", "worms") + newRackButton("worms") : "");
    main.innerHTML = '<div class="row tools">' + tools + "</div>" + ["flies", "worms"].filter(function (m) { return k[m]; }).map(function (m) {
      var mine = units.filter(function (u) { return u.module === m; });
      return "<h3>" + esc(m === "flies" ? t("Flies") : t("Worms")) + "</h3>" + (mine.length ? '<div class="list">' + mine.map(function (u) {
        return '<div class="item wide"><span class="grow"><span class="title">' + esc(t("No. %(n)s", { n: u.number })) + '</span><span class="sub wrap">' +
          esc([u.genotype, u.purpose, u.owner, u.set_up_on ? t("set up %(day)s", { day: u.set_up_on }) : "",
               u.rack ? rackOf(m, u.rack) + " " + placeOf(u) : "", u.notes].filter(Boolean).join(" · ")) + "</span></span>" +
          '<span class="acts">' + button("flip", "Flipped", u.id) + button("edit-vial", "Edit", u.id) + button("discard", "Discard", u.id) +
          "</span></div>";
      }).join("") + "</div>" : '<p class="muted">' + esc(t("None yet.")) + "</p>");
    }).join("");
  }

  function mouseFields(m, cageNumber) {
    var g = m ? (m.transgenes || []).filter(Boolean).join("; ") : "";
    var fields = [
      { key: "number", label: t("Mouse number"), type: "number", value: m ? m.number : BMLab.nextMouseNumber(lab), required: true },
      { key: "sex", label: t("Sex"), type: "select", value: m ? m.sex : "", options: [["", "—"], ["M", t("Male")], ["F", t("Female")]] },
      { key: "born", label: t("Born"), type: "date", value: m ? m.born : "" },
      { key: "strain", label: t("Strain"), value: m ? m.strain : "", placeholder: "C57BL/6J" },
      { key: "genotype", label: t("Genotype (several: separate with ;)"), value: g },
      { key: "status", label: t("Status"), type: "select", value: m ? m.status : "", options: choices(view.options.status, m && m.status) },
      { key: "ear_tag", label: t("Custom tag (ear tag, punch…)"), value: m ? m.ear_tag : "" },
      { key: "owner", label: t("Owner"), value: m ? m.owner : view.owner || "" },
      { key: "note", label: t("Notes"), value: m ? m.note : "" }];
    if (!m) fields.splice(2, 0, { key: "cage", label: t("Cage"), value: cageNumber || "", list: view.cages.map(function (c) { return c.cage_id; }) });
    return fields;
  }
  function mouseValues(v) {
    var out = { number: v.number, sex: v.sex, born: v.born, strain: v.strain, transgenes: genes(v.genotype), status: v.status,
                ear_tag: v.ear_tag, owner: v.owner, note: v.note };
    if ("cage" in v) out.cage = v.cage;
    return out;
  }
  function cageFields(c) {
    return [{ key: "cage_id", label: t("Cage number"), value: c ? c.cage_id : BMLab.nextCageNumber(lab), required: true },
            { key: "purpose", label: t("Purpose"), type: "select", value: c ? c.purpose : "", options: choices(view.options.purpose, c && c.purpose) },
            { key: "owner", label: t("Owner"), value: c ? c.owner : view.owner || "" },
            rackField("mice", c ? rackOf("mice", c.rack) : ""), positionField(c),
            { key: "notes", label: t("Notes"), value: c ? c.notes : "" }];
  }
  function tankFields(x) {
    return [{ key: "tank_id", label: t("Tank number"), value: x ? x.tank_id : "", required: true },
            { key: "line", label: t("Line"), value: x ? x.line : "" },
            { key: "genotype", label: t("Genotype"), value: x ? x.genotype : "" },
            { key: "count", label: t("How many fish"), type: "number", value: x ? x.count : "" },
            { key: "sex", label: t("Sex"), type: "select", value: x ? x.sex : "",
              options: [["", "—"], ["M", t("Male")], ["F", t("Female")], ["mixed", t("Mixed")]] },
            { key: "fertilised", label: t("Fertilised"), type: "date", value: x ? x.fertilised : "" },
            { key: "purpose", label: t("Purpose"), value: x ? x.purpose : "" },
            { key: "owner", label: t("Owner"), value: x ? x.owner : view.owner || "" },
            rackField("fish", x ? rackOf("fish", x.rack) : ""), positionField(x),
            { key: "notes", label: t("Notes"), value: x ? x.notes : "" }];
  }
  function vialFields(u, module) {
    return [{ key: "genotype", label: t("Genotype"), value: u ? u.genotype : "", required: true },
            { key: "purpose", label: t("Purpose"), value: u ? u.purpose : "" },
            { key: "set_up_on", label: t("Set up on"), type: "date", value: u ? u.set_up_on : today() },
            { key: "owner", label: t("Owner"), value: u ? u.owner : view.owner || "" },
            rackField(module, u ? rackOf(module, u.rack) : ""), positionField(u),
            { key: "notes", label: t("Notes"), value: u ? u.notes : "" }];
  }

  var LOCAL_ACTS = {
    settings: function () {
      var k = lab.keeps;
      var fields = [{ key: "lab", label: t("The lab's name"), value: lab.lab, placeholder: t("Smith lab") },
                    { key: "owner", label: t("Your name, on the records you make"), value: lab.owner },
                    { type: "note", label: t("What does this lab keep?") },
                    { key: "mice", label: t("Mice"), type: "checkbox", value: k.mice },
                    { key: "fish", label: t("Zebrafish"), type: "checkbox", value: k.fish },
                    { key: "flies", label: t("Flies"), type: "checkbox", value: k.flies },
                    { key: "worms", label: t("Worms"), type: "checkbox", value: k.worms },
                    { key: "purposes", label: t("Cage purposes (separate with commas)"), value: lab.options.purpose.join(", ") },
                    { key: "wean_days", label: t("Wean litters on day"), type: "number", value: lab.wean_days },
                    { key: "geno_days", label: t("Genotype litters on day"), type: "number", value: lab.geno_days }];
      ask(t("This phone's lab"), fields, function (values) {
        var v = keyed(fields, values);
        return record("lab_settings", null, { lab: v.lab, owner: v.owner, purposes: v.purposes, wean_days: v.wean_days,
          geno_days: v.geno_days, keeps: { mice: !!v.mice, fish: !!v.fish, flies: !!v.flies, worms: !!v.worms } });
      });
    },
    "new-rack": function (_, kind) {
      var fields = [{ key: "name", label: t("Name"), required: true, placeholder: t("Rack 1") },
                    { key: "rows", label: t("Rows"), type: "number", value: 5 },
                    { key: "cols", label: t("Columns"), type: "number", value: 6 }];
      var title = kind === "fish" ? t("New fish rack") : kind === "flies" ? t("New fly rack")
        : kind === "worms" ? t("New worm rack") : t("New rack");
      ask(title, fields, function (values) {
        var v = keyed(fields, values);
        return record("rack_new", null, { kind: kind || "mice", name: v.name, rows: v.rows, cols: v.cols });
      });
    },
    "new-cage": function () {
      var fields = cageFields(null);
      ask(t("New cage"), fields, function (values) {
        var v = keyed(fields, values);
        return record("cage_new", null, v).then(function () { openCageNumbered(v.cage_id); });
      });
    },
    "edit-cage": function () {
      var c = byId(lab.cages, cageNow().id), fields = cageFields(c);
      ask(t("Cage %(cage)s", { cage: c.cage_id }), fields, function (values) {
        return record("cage_change", ref("cage", c.id), keyed(fields, values));
      });
    },
    "retire-cage": function () {
      var c = cageNow();
      ask(t("Retire cage %(cage)s?", { cage: c.cage_id }), [{ type: "note", label: t("It leaves its rack and the list of cages; its records are kept.") }], function () {
        return record("cage_retire", ref("cage", c.id), {}).then(function () { location.hash = ""; });
      }, t("Retire"));
    },
    "new-mouse": function (cageId) {
      var c = cageId ? byId(view.cages, Number(cageId)) : null, fields = mouseFields(null, c && c.cage_id);
      ask(t("New mouse"), fields, function (values) {
        return record("mouse_new", null, mouseValues(keyed(fields, values)));
      });
    },
    "edit-mouse": function (id) {
      var m = byId(lab.mice, Number(id)), fields = mouseFields(m);
      ask(t("Mouse #%(n)s", { n: m.number }), fields, function (values) {
        return record("mouse_change", ref("mouse", m.id), mouseValues(keyed(fields, values)));
      });
    },
    mating: function () {
      var fields = [{ key: "cage_id", label: t("Cage number"), value: BMLab.nextCageNumber(lab), required: true },
                    { key: "mice", label: t("Mice (their numbers, e.g. 12, 15)"), required: true },
                    rackField("mice", ""), positionField(null),
                    { key: "owner", label: t("Owner"), value: view.owner || "" }];
      ask(t("Set up mating"), fields, function (values) {
        var v = keyed(fields, values);
        v.mice = v.mice.split(/[,，、\s]+/).filter(Boolean);
        return record("mating_new", null, v).then(function () { openCageNumbered(v.cage_id); });
      });
    },
    genotyping: function () {
      var c = cageNow(), list = littersOf(c).filter(function (l) { return !l.litter; });
      if (!list.length) throw new Error(t("Record the litter first: Litter born."));
      var first = list[0];
      var fields = [{ key: "males", label: t("Males"), type: "number" }, { key: "females", label: t("Females"), type: "number" },
                    { key: "father", label: t("Father"), value: first.sire || "" }, { key: "mother", label: t("Mother"), value: first.dam || "" }];
      if (list.length > 1) fields.push(Object.assign(whichLitter(list, first), { key: "litter" }));
      ask(t("Genotyping: the pups in cage %(cage)s", { cage: c.cage_id }), fields, function (values) {
        var v = keyed(fields, values);
        if (!(Number(v.males) + Number(v.females) >= 1)) throw new Error(t("Between 1 and 40 pups."));
        return record("litter_genotyping", ref("cage", c.id), v);
      });
    },
    wean: function () {
      var c = cageNow(), list = littersOf(c);
      if (!list.length) throw new Error(t("This cage has no litter to wean."));
      var pups = living(c.id).filter(function (m) { return list.length === 1 ? m.litter === list[0].litter && m.litter : m.litter; });
      var count = function (sex) { return pups.filter(function (m) { return sex ? m.sex === sex : m.sex !== "M" && m.sex !== "F"; }).length; };
      var males = count("M"), females = count("F"), others = count("");
      var next = Number(BMLab.nextCageNumber(lab));
      var cages = view.cages.map(function (x) { return x.cage_id; });
      var fields = [];
      if (list.length > 1) fields.push(Object.assign(whichLitter(list, list[0]), { key: "litter" }));
      fields.push({ type: "note", label: pups.length ? t("%(m)s males, %(f)s females, %(o)s not sexed.", { m: males, f: females, o: others })
                                                     : t("No pups recorded at Genotyping: weaning closes the litter.") });
      if (males || list.length > 1) fields.push({ key: "males_to", label: t("Males go to cage"), value: males ? String(next++) : "", list: cages });
      if (females || list.length > 1) fields.push({ key: "females_to", label: t("Females go to cage"), value: females ? String(next++) : "", list: cages });
      if (others) fields.push({ key: "others_to", label: t("Pups with no sex go to cage"), value: "", list: cages });
      fields.push({ key: "early", label: t("Wean early (before P18)"), type: "checkbox" });
      ask(t("Wean cage %(cage)s", { cage: c.cage_id }), fields, function (values) {
        var v = keyed(fields, values);
        v.early = !!v.early;
        return record("wean", ref("cage", c.id), v);
      });
    },
    "new-task": function () {
      var fields = [{ key: "title", label: t("What"), required: true }, { key: "due", label: t("Due"), type: "date" },
                    { key: "notes", label: t("Notes") }];
      ask(t("New to-do"), fields, function (values) { return record("task_new", null, keyed(fields, values)); });
    },
    "edit-task": function (id) {
      var x = byId(lab.tasks, Number(id));
      var fields = [{ key: "title", label: t("What"), value: x.title, required: true },
                    { key: "due", label: t("Due"), type: "date", value: x.due }, { key: "notes", label: t("Notes"), value: x.notes }];
      ask(t("To-do"), fields, function (values) { return record("task_change", ref("task", x.id), keyed(fields, values)); });
    },
    "new-tank": function () {
      var fields = tankFields(null);
      ask(t("New tank"), fields, function (values) { return record("tank_new", null, keyed(fields, values)); });
    },
    "edit-tank": function (id) {
      var x = byId(lab.tanks, Number(id)), fields = tankFields(x);
      ask(t("Tank %(tank)s", { tank: x.tank_id }), fields, function (values) {
        return record("tank_change", ref("tank", x.id), keyed(fields, values));
      });
    },
    "retire-tank": function (id) {
      var x = byId(lab.tanks, Number(id));
      ask(t("Retire tank %(tank)s?", { tank: x.tank_id }), [], function () { return record("tank_retire", ref("tank", x.id), {}); },
          t("Retire"));
    },
    "new-vial": function (_, module) {
      var fields = vialFields(null, module);
      ask(module === "worms" ? t("New worm plate") : t("New fly vial"), fields, function (values) {
        return record("vial_new", null, Object.assign({ module: module }, keyed(fields, values)));
      });
    },
    "edit-vial": function (id) {
      var u = byId(lab.stock_units, Number(id)), fields = vialFields(u, u.module);
      ask(t("No. %(n)s", { n: u.number }), fields, function (values) {
        return record("vial_change", ref("stock_unit", u.id), keyed(fields, values));
      });
    },
    "export": function () {
      var files = BMLab.exportSheets(lab);
      if (!files.length) throw new Error(t("There is nothing to export yet."));
      return store.files(files).then(function (answer) {
        if (answer && answer.saved) note(t("Saved %(n)s sheets.", { n: answer.saved }));
      });
    },
    backup: function () {
      return store.files([BMLab.backup(lab, today())]).then(function (answer) {
        if (answer && answer.saved) note(t("The lab is backed up."));
      });
    },
    restore: function () {
      ask(t("Restore a backup?"), [{ type: "note", label: t("Everything in this phone's lab is replaced by the backup.") }], function () {
        return store.restore().then(function (answer) {
          if (!answer || answer.cancelled) return;
          var restored;
          try {
            restored = BMLab.check(JSON.parse(answer.text));
          } catch (e) {
            throw new Error(e.refused ? e.message : t("This isn't a backup of a phone's lab."));
          }
          return store.save(restored).then(function () {
            lab = restored;
            rebuild();
            render();
            note(t("The backup is restored."));
          });
        });
      }, t("Restore"));
    }
  };

  function startLocal(saved) {
    LOCAL = true;
    document.body.classList.add("local");
    var first = !saved;
    lab = saved ? BMLab.check(saved) : BMLab.empty({ today: today() });
    tab = lab.keeps.mice ? "cages" : lab.keeps.fish ? "tanks" : "vials";
    return (first ? store.save(lab) : Promise.resolve()).then(function () {
      rebuild();
      if (first) tab = "settings";
      render();
      if (first) LOCAL_ACTS.settings();
    });
  }

  // ------------------------------------------------------------ events
  document.addEventListener("click", function (e) {
    var el = e.target.closest("[data-open-cage], [data-act], [data-home], [data-tab], [data-change-server]");
    if (!el) return;
    if (el.hasAttribute("data-change-server")) {
      e.preventDefault();
      store.changeServer().catch(function (err) { note(err.message); });
      return;
    }
    if (el.dataset.tab) { tab = el.dataset.tab; document.getElementById("find").value = ""; location.hash = ""; render(); return; }
    if (el.hasAttribute("data-home")) { location.hash = ""; return; }
    if (el.dataset.openCage) {
      hit = el.dataset.hit || null;
      document.getElementById("find").value = "";
      location.hash = "cage/" + el.dataset.openCage;
      return;
    }
    var act = ACTS[el.dataset.act] || (LOCAL && LOCAL_ACTS[el.dataset.act]);
    if (act) Promise.resolve(act(el.dataset.id, el.dataset.kind)).catch(function (err) { note(err.message); });
  });
  document.addEventListener("change", function (e) {
    var box = e.target.closest("[data-task]");
    if (!box || !box.checked) return;
    var raw = box.dataset.task, id = /^\d+$/.test(raw) ? Number(raw) : raw;
    record("task_done", ref("task", id), {}, {}).catch(function (err) { box.checked = false; note(err.message); });
  });
  document.getElementById("find").addEventListener("input", function () { location.hash = ""; render(); });
  // A card scanned in the phone app: its link names the cage (…#cage-12).
  window.bmScanned = function (value) {
    var link = String(value || "").match(/#cage-(\d+)/);
    if (link) { document.getElementById("find").value = ""; location.hash = "cage/" + link[1]; return; }
    document.getElementById("find").value = String(value || "");
    location.hash = "";
    render();
  };
  window.addEventListener("hashchange", render);

  // Back online: send what waits, then go back to the lab's own pages.
  var retry = document.getElementById("retry");
  retry.onclick = function () { check(true); };
  function check(byHand) {
    if (LOCAL) return Promise.resolve();
    retry.disabled = true;
    return store.status().then(function (s) {
      if (!s.online) {
        if (byHand) {
          note(t("The lab's server still can't be reached. Everything you do here is kept and sent later."));
          // A lab that moved to a new address never answers here again.
          if (store.changeServer) {
            document.getElementById("online-note").insertAdjacentHTML("beforeend", " " + esc(t("Has it moved?")) +
              ' <a href="#" data-change-server>' + esc(t("Change server")) + "</a>");
          }
        }
        return;
      }
      note(t("Back online: sending what waits…"));
      return store.sync().then(function (answer) {
        status = answer.status || status;
        return store.load().then(function (data) {
          snap = data.snapshot; queue = data.queue || []; status = data.status || status;
          rebuild(); render();
          if (!queue.length) {
            var el = document.getElementById("online-note");
            el.hidden = false;
            el.innerHTML = esc(t("Back online, and the lab has everything done here.")) +
              (status.held ? " " + esc(t("%(n)s changes need your decision.", { n: status.held })) : "") +
              ' <a href="#" id="go-back">' + esc(t("Open the lab")) + "</a>";
            document.getElementById("go-back").onclick = function (e) { e.preventDefault(); store.backOnline(); };
          }
        });
      });
    }).catch(function () {}).then(function () { retry.disabled = false; });
  }
  function note(text) {
    var el = document.getElementById("online-note");
    el.hidden = false;
    el.textContent = text;
  }

  // ------------------------------------------------------------ start
  store.strings().catch(function () { return {}; }).then(function (s) {
    WORDS = (s && s.words) || {}; LANG = (s && s.lang) || "en";
    translatePage();
    if (window.BMLab) BMLab.useWords(t);
    return store.load();
  }).then(function (data) {
    status = data.status || {};
    if (status.local && window.BMLab) return startLocal(data.snapshot);
    snap = data.snapshot; queue = data.queue || [];
    rebuild();
    var link = from.match(/#cage-(\d+)/);
    if (link && !location.hash) location.hash = "cage/" + link[1];
    render();
    setInterval(function () { check(false); }, 15000);
  }).catch(function (err) {
    main.innerHTML = '<p class="empty">' + esc(t("This device has no copy of the lab yet.")) + " " + esc(err.message) + "</p>";
  });
})();
