/* A lab on this phone (app/static/offline/lab.js).
 *
 * The phone apps can keep a lab of their own, with no server: the phone's
 * counterpart of the desktop's "No, start a new lab" (docs/adr/0011). This is
 * that lab: its records, in the shapes of the server's snapshot (app/sync.py)
 * so the offline screens show them as they show a server's copy, and every
 * change to them. The screens (offline.js) apply a change here and hand the
 * whole lab to the phone's store to keep (its "save"); nothing is sent
 * anywhere. A lab leaves the phone by Export sheets: CSV files the desktop
 * app's Import from Excel reads (app/sheet_import.py). Labs are never merged.
 *
 * Plain functions on plain JSON, so Node can check them
 * (tests/js/phone-lab.check.mjs): window.BMLab in the screens, module.exports there.
 */
(function (root, factory) {
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.BMLab = api;
})(this, function () {
  "use strict";

  var KIND = "biomanager-phone-lab";
  var VERSION = 1;
  var TABLES = ["racks", "cages", "mice", "litters", "weights", "tasks", "tanks", "fish_racks", "stock_units",
                "stock_racks"];
  var PURPOSES = ["Breeder", "Breeding", "Experiment"];          // a new lab's, as startup.py's
  var STATUSES = ["breeder", "experiment", "geno", "transfer", "sac"];   // models.MOUSE_STATUS_OPTIONS
  var WEAN_DAYS = 21, GENO_DAYS = 28, MIN_WEAN_AGE = 18;          // app/litter_dates.py
  var DUE_AHEAD = 14, DUE_BEHIND = 7;                             // sync.TASK_DAYS, its weaning window
  var MAX_PUPS = 40;

  // ------------------------------------------------------------ words
  // The screens give their t() (the bundle's words, js-offline.json).
  var t = function (text, values) {
    var out = text;
    if (values) Object.keys(values).forEach(function (k) { out = out.split("%(" + k + ")s").join(values[k]); });
    return out;
  };
  function useWords(fn) { t = fn; }

  function refuse(message) { var e = new Error(message); e.refused = true; throw e; }

  // ------------------------------------------------------------ days
  function iso(d) {
    return d.getUTCFullYear() + "-" + String(d.getUTCMonth() + 1).padStart(2, "0") + "-" +
      String(d.getUTCDate()).padStart(2, "0");
  }
  function parseDay(text) {
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(text || ""));
    if (!m) return null;
    var d = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3]));
    return iso(d) === text ? d : null;
  }
  function addDays(day, n) {
    var d = parseDay(day);
    d.setUTCDate(d.getUTCDate() + n);
    return iso(d);
  }
  function daysBetween(a, b) { return Math.round((parseDay(b) - parseDay(a)) / 86400000); }
  function day(value, fallback, what) {
    if (value === undefined || value === null || value === "") return fallback;
    if (!parseDay(value)) refuse(t("%(what)s isn't a date.", { what: what || value }));
    return value;
  }

  // ------------------------------------------------------------ the lab
  function empty(options) {
    var o = options || {};
    var lab = { kind: KIND, version: VERSION, lab: o.lab || "", owner: o.owner || "", created: o.today || "",
                keeps: { mice: true, fish: false, flies: false, worms: false },
                options: { purpose: PURPOSES.slice(), status: STATUSES.slice() },
                wean_days: WEAN_DAYS, geno_days: GENO_DAYS, next_id: 1 };
    TABLES.forEach(function (k) { lab[k] = []; });
    if (o.keeps) Object.keys(lab.keeps).forEach(function (k) { if (k in o.keeps) lab.keeps[k] = !!o.keeps[k]; });
    return lab;
  }

  /** A lab read back (Restore, or the store's file): whole, or refused. */
  function check(value) {
    if (!value || typeof value !== "object" || value.kind !== KIND) refuse(t("This isn't a backup of a phone's lab."));
    if (value.version > VERSION) refuse(t("This backup is from a newer BioManager: update the app first."));
    var lab = empty();
    Object.keys(value).forEach(function (k) { lab[k] = value[k]; });
    TABLES.forEach(function (k) { if (!Array.isArray(lab[k])) lab[k] = []; });
    lab.keeps = Object.assign(empty().keeps, value.keeps || {});
    lab.options = Object.assign(empty().options, value.options || {});
    var top = 0;
    TABLES.forEach(function (k) { lab[k].forEach(function (r) { if (typeof r.id === "number" && r.id > top) top = r.id; }); });
    lab.next_id = Math.max(Number(lab.next_id) || 1, top + 1);
    lab.version = VERSION;
    return lab;
  }

  function newId(lab) { return lab.next_id++; }
  function byId(list, id) {
    for (var i = 0; i < list.length; i++) if (list[i].id === id) return list[i];
    return null;
  }
  function idOf(r) { return r && typeof r === "object" ? r.id : r; }
  function text(value) { return value === undefined || value === null ? "" : String(value).trim(); }
  function same(a, b) { return text(a).toLowerCase() === text(b).toLowerCase(); }
  function isBreeding(purpose) { return text(purpose).toLowerCase() === "breeding"; }

  function need(list, id, missing) {
    var rec = byId(list, idOf(id));
    if (!rec) refuse(missing);
    return rec;
  }
  function mouseOf(lab, id) { return need(lab.mice, id, t("That mouse isn't in this lab.")); }
  function cageOf(lab, id) { return need(lab.cages, id, t("That cage isn't in this lab.")); }

  function living(lab, cageId) {
    return lab.mice.filter(function (m) { return m.cage === cageId && !m.date_of_death && m.status !== "sac"; });
  }
  function nextMouseNumber(lab) {
    return lab.mice.reduce(function (top, m) { return Math.max(top, Number(m.number) || 0); }, 0) + 1;
  }
  function nextCageNumber(lab) {
    var top = lab.cages.reduce(function (n, c) {
      var d = /(\d+)\s*$/.exec(c.cage_id || "");
      return Math.max(n, d ? Number(d[1]) : 0);
    }, 0);
    var n = top + 1;
    while (lab.cages.some(function (c) { return same(c.cage_id, String(n)); })) n++;
    return String(n);
  }
  function nextVialNumber(lab, module) {
    return lab.stock_units.filter(function (u) { return u.module === module; })
      .reduce(function (top, u) { return Math.max(top, Number(u.number) || 0); }, 0) + 1;
  }
  function cageByNumber(lab, number) {
    return lab.cages.find(function (c) { return same(c.cage_id, number); }) || null;
  }
  function mouseByNumber(lab, number) {
    var n = text(number).replace(/^#/, "");
    return lab.mice.find(function (m) { return String(m.number) === n; }) || null;
  }

  // ------------------------------------------------------------ racks and places
  var LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ";
  /** "B3" (row B, column 3), or "2-3": {row, col}, counted from 1. */
  function parsePlace(value) {
    var s = text(value).toUpperCase();
    if (!s) return null;
    var m = /^([A-Z])\s*[-.:/ ]?\s*(\d{1,3})$/.exec(s);
    if (m) return { row: LETTERS.indexOf(m[1]) + 1, col: Number(m[2]) };
    m = /^(\d{1,3})\s*[-.:/,]\s*(\d{1,3})$/.exec(s);
    if (m) return { row: Number(m[1]), col: Number(m[2]) };
    refuse(t("Write the position as a row letter and a column number, like B3."));
  }
  function place(row, col) {
    if (!row || !col) return "";
    return (row <= 26 ? LETTERS[row - 1] : row + "-") + col;
  }
  function racksOf(lab, kind) {
    return kind === "fish" ? lab.fish_racks : (kind === "flies" || kind === "worms")
      ? lab.stock_racks.filter(function (r) { return r.module === kind; }) : lab.racks;
  }
  function rackByName(lab, kind, name) {
    return racksOf(lab, kind).find(function (r) { return same(r.name, name); }) || null;
  }
  /** Where a record goes: {rack, row, col}, checked against the rack and what is there already. */
  function placed(lab, kind, rackName, position, self, holders) {
    if (!text(rackName)) {
      if (text(position)) refuse(t("Choose the rack the position is in."));
      return { rack: null, row: null, col: null };
    }
    var rack = rackByName(lab, kind, rackName);
    if (!rack) refuse(t("There is no rack %(rack)s.", { rack: rackName }));
    var at = parsePlace(position);
    if (!at) return { rack: rack.id, row: null, col: null };
    if (rack.rows && rack.cols && (at.row > rack.rows || at.col > rack.cols)) {
      refuse(t("%(rack)s has %(rows)s rows and %(cols)s columns.", { rack: rack.name, rows: rack.rows, cols: rack.cols }));
    }
    var taken = holders.find(function (r) {
      return r !== self && r.rack === rack.id && r.row === at.row && r.col === at.col && r.active !== false && !r.retired;
    });
    if (taken) refuse(t("%(place)s in %(rack)s is taken.", { place: place(at.row, at.col), rack: rack.name }));
    return { rack: rack.id, row: at.row, col: at.col };
  }

  // ------------------------------------------------------------ litters and due days
  function cageLitters(c) { return Array.isArray(c.litters) ? c.litters : (c.litters = []); }
  function sortLitters(c) {
    cageLitters(c).sort(function (a, b) { return a.born < b.born ? -1 : a.born > b.born ? 1 : 0; });
  }
  /** The litter named (its birth date), else the oldest not yet genotyped, else the oldest. */
  function chosenLitter(c, born, forGenotyping) {
    var list = cageLitters(c);
    if (born) {
      var named = list.find(function (l) { return l.born === born; });
      if (!named) refuse(t("This cage has no litter born %(day)s.", { day: born }));
      return named;
    }
    return (forGenotyping && list.find(function (l) { return !l.litter; })) || list[0] || null;
  }

  /** What is due between today − 7 days and today + 14: weaning and genotyping, soonest first. */
  function due(lab, today) {
    var from = addDays(today, -DUE_BEHIND), to = addDays(today, DUE_AHEAD), out = [];
    lab.cages.forEach(function (c) {
      if (c.retired) return;
      cageLitters(c).forEach(function (l) {
        var wean = addDays(l.born, lab.wean_days || WEAN_DAYS);
        var geno = addDays(l.born, lab.geno_days || GENO_DAYS);
        if (wean <= to && wean >= from) out.push({ what: "wean", cage: c.id, cage_id: c.cage_id, born: l.born, due: wean, pups: l.pups || 0 });
        if (!l.litter && geno <= to && geno >= from) out.push({ what: "genotyping", cage: c.id, cage_id: c.cage_id, born: l.born, due: geno, pups: l.pups || 0 });
      });
    });
    out.sort(function (a, b) { return a.due < b.due ? -1 : a.due > b.due ? 1 : 0; });
    return out;
  }

  /**
   * The lab as the screens read it: the server snapshot's shape, with what the
   * server works out (a cage's breeding, its oldest birth date, each litter's
   * due days, the weaning list) worked out here.
   */
  function view(lab, today) {
    var v = JSON.parse(JSON.stringify(lab));
    v.local = true;
    v.taken = "";
    v.cages = v.cages.filter(function (c) { return !c.retired; });
    v.cages.forEach(function (c) {
      c.breeding = isBreeding(c.purpose);
      c.edit = true;
      sortLitters(c);
      c.litters.forEach(function (l) {
        l.wean_due = addDays(l.born, lab.wean_days || WEAN_DAYS);
        l.genotyping_due = addDays(l.born, lab.geno_days || GENO_DAYS);
      });
      c.date_give_birth = c.litters.length ? c.litters[0].born : null;
      c.place = place(c.row, c.col);
    });
    v.tasks.forEach(function (x) { x.edit = true; });
    v.weights.sort(function (a, b) { return a.date < b.date ? 1 : a.date > b.date ? -1 : b.id - a.id; });
    v.due = due(lab, today);
    v.weaning_due = v.due.filter(function (d) { return d.what === "wean"; });
    return v;
  }

  // ------------------------------------------------------------ changes
  function setNumber(value, what, low, high) {
    var s = text(value);
    if (s === "") return null;
    var n = Number(s);
    if (!isFinite(n) || n < low || (high !== undefined && n > high)) {
      refuse(high === undefined ? t("%(what)s must be a number of at least %(low)s.", { what: what, low: low })
                                : t("%(what)s must be between %(low)s and %(high)s.", { what: what, low: low, high: high }));
    }
    return n;
  }
  function sexOf(value) {
    var s = text(value).toLowerCase();
    if (!s) return "";
    if (s === "m" || s === "male" || s === "公" || s === "雄" || s === "♂") return "M";
    if (s === "f" || s === "female" || s === "母" || s === "雌" || s === "♀") return "F";
    refuse(t("Sex is M or F."));
  }
  function appendNote(old, add) { return !add ? old || "" : old ? old + "; " + add : add; }

  var CAGE_KEYS = ["cage_id", "purpose", "owner", "notes", "rack", "position", "room"];
  function fillCage(lab, c, f, fresh) {
    if (fresh || "cage_id" in f) {
      var number = text(f.cage_id);
      if (!number) refuse(t("Give the cage a number."));
      var other = cageByNumber(lab, number);
      if (other && other !== c && !other.retired) refuse(t("There is a cage %(cage)s already.", { cage: number }));
      if (other && other !== c && other.retired) other.cage_id = other.cage_id + " (" + t("retired") + ")";
      c.cage_id = number;
    }
    if ("purpose" in f) c.purpose = text(f.purpose);
    if ("owner" in f) c.owner = text(f.owner);
    if ("notes" in f) c.notes = text(f.notes);
    if ("room" in f) c.room = text(f.room);
    if ("rack" in f || "position" in f) {
      var rackName = "rack" in f ? f.rack : (byId(lab.racks, c.rack) || {}).name;
      var spot = placed(lab, "mice", rackName, "position" in f ? f.position : place(c.row, c.col), c, lab.cages);
      c.rack = spot.rack; c.row = spot.row; c.col = spot.col;
    }
  }
  function newCage(lab, f) {
    var c = { id: newId(lab), cage_id: "", purpose: "", owner: lab.owner || "", notes: "", room: "", card_id: "",
              rack: null, row: null, col: null, litters: [], v: 1 };
    fillCage(lab, c, f, true);
    lab.cages.push(c);
    return c;
  }
  /** A cage by its number, made when there is none (weaning into a new cage). */
  function cageFor(lab, number, owner) {
    var c = cageByNumber(lab, number);
    if (c && !c.retired) return c;
    return newCage(lab, { cage_id: number, owner: owner });
  }

  function fillMouse(lab, m, f, fresh) {
    if (fresh || "number" in f) {
      var n = text(f.number).replace(/^#/, "");
      if (!n) n = String(nextMouseNumber(lab));
      if (!/^\d+$/.test(n) || Number(n) < 1) refuse(t("A mouse number is a whole number."));
      var other = mouseByNumber(lab, n);
      if (other && other !== m) refuse(t("There is a mouse #%(n)s already.", { n: n }));
      m.number = Number(n);
    }
    if ("ear_tag" in f) m.ear_tag = text(f.ear_tag);
    if ("sex" in f) m.sex = sexOf(f.sex);
    if ("strain" in f) m.strain = text(f.strain);
    if ("transgenes" in f) {
      var genes = (Array.isArray(f.transgenes) ? f.transgenes : [f.transgenes]).map(text).slice(0, 4);
      while (genes.length < 4) genes.push("");
      m.transgenes = genes;
    }
    if ("genotype" in f) m.genotype = text(f.genotype);
    if ("born" in f) m.born = day(f.born, null, t("Born"));
    if ("status" in f) m.status = text(f.status);
    if ("owner" in f) m.owner = text(f.owner);
    if ("note" in f) m.note = text(f.note);
    if ("date_of_death" in f) m.date_of_death = day(f.date_of_death, null, t("Died on"));
  }

  function fillTank(lab, x, f, fresh) {
    if (fresh || "tank_id" in f) {
      var number = text(f.tank_id);
      if (!number) refuse(t("Give the tank a number."));
      var other = lab.tanks.find(function (o) { return o !== x && o.active && same(o.tank_id, number); });
      if (other) refuse(t("There is a tank %(tank)s already.", { tank: number }));
      x.tank_id = number;
    }
    ["line", "genotype", "purpose", "owner", "notes"].forEach(function (k) { if (k in f) x[k] = text(f[k]); });
    if ("sex" in f) x.sex = text(f.sex);
    if ("count" in f) x.count = setNumber(f.count, t("Count"), 0, 10000);
    if ("fertilised" in f) x.fertilised = day(f.fertilised, null, t("Fertilised"));
    if ("rack" in f || "position" in f) {
      var rackName = "rack" in f ? f.rack : (byId(lab.fish_racks, x.rack) || {}).name;
      var spot = placed(lab, "fish", rackName, "position" in f ? f.position : place(x.row, x.col), x, lab.tanks);
      x.rack = spot.rack; x.row = spot.row; x.col = spot.col;
    }
  }

  function fillVial(lab, u, f) {
    ["genotype", "purpose", "owner", "notes"].forEach(function (k) { if (k in f) u[k] = text(f[k]); });
    if ("set_up_on" in f) u.set_up_on = day(f.set_up_on, u.set_up_on, t("Set up on"));
    if ("rack" in f || "position" in f) {
      var rackName = "rack" in f ? f.rack : (byId(lab.stock_racks, u.rack) || {}).name;
      var spot = placed(lab, u.module, rackName, "position" in f ? f.position : place(u.row, u.col), u,
                        lab.stock_units.filter(function (o) { return o.module === u.module; }));
      u.rack = spot.rack; u.row = spot.row; u.col = spot.col;
    }
  }

  function pick(f, keys) {
    var out = {};
    keys.forEach(function (k) { if (k in f) out[k] = f[k]; });
    return out;
  }

  var MOUSE_KEYS = ["number", "ear_tag", "sex", "strain", "transgenes", "genotype", "born", "status", "owner", "note",
                    "date_of_death"];
  var TANK_KEYS = ["tank_id", "line", "genotype", "count", "sex", "fertilised", "purpose", "owner", "notes", "rack",
                   "position"];
  var VIAL_KEYS = ["genotype", "purpose", "owner", "notes", "set_up_on", "rack", "position"];

  /**
   * One change, as the screens record it ({op, made_at, action, target, fields}):
   * made to the lab, or refused with a reason (nothing changes then: the screens
   * apply it to a copy). Returns what it made, if anything.
   */
  function apply(lab, op, today) {
    var f = op.fields || {}, target = idOf(op.target), now = today || (op.made_at || "").slice(0, 10);
    var made = {};
    switch (op.action) {
      // -------- the lab itself
      case "lab_settings": {
        if ("lab" in f) lab.lab = text(f.lab);
        if ("owner" in f) lab.owner = text(f.owner);
        if (f.keeps) Object.keys(lab.keeps).forEach(function (k) { if (k in f.keeps) lab.keeps[k] = !!f.keeps[k]; });
        if (!lab.keeps.mice && !lab.keeps.fish && !lab.keeps.flies && !lab.keeps.worms) {
          refuse(t("Keep at least one kind of animal."));
        }
        if ("purposes" in f) {
          var list = (Array.isArray(f.purposes) ? f.purposes : String(f.purposes).split(/[,，、;\n]/))
            .map(text).filter(Boolean);
          if (!list.length) refuse(t("Give at least one cage purpose."));
          lab.options.purpose = list.filter(function (p, i) {
            return list.findIndex(function (q) { return same(p, q); }) === i;
          });
        }
        if ("wean_days" in f) lab.wean_days = setNumber(f.wean_days, t("Weaning day"), MIN_WEAN_AGE, 60) || WEAN_DAYS;
        if ("geno_days" in f) lab.geno_days = setNumber(f.geno_days, t("Genotyping day"), 1, 120) || GENO_DAYS;
        break;
      }
      case "rack_new": {
        var kind = f.kind || "mice";
        var name = text(f.name);
        if (!name) refuse(t("Give the rack a name."));
        if (rackByName(lab, kind, name)) refuse(t("There is a rack %(rack)s already.", { rack: name }));
        var rows = setNumber(f.rows, t("Rows"), 1, 26), cols = setNumber(f.cols, t("Columns"), 1, 99);
        var rack = { id: newId(lab), name: name, rows: rows || null, cols: cols || null, room: text(f.room), v: 1 };
        if (kind === "fish") lab.fish_racks.push(rack);
        else if (kind === "flies" || kind === "worms") { rack.module = kind; lab.stock_racks.push(rack); }
        else lab.racks.push(rack);
        made.rack = rack.id;
        break;
      }
      // -------- cages
      case "cage_new": made.cage = newCage(lab, pick(f, CAGE_KEYS)).id; break;
      case "cage_change": fillCage(lab, cageOf(lab, target), pick(f, CAGE_KEYS), false); break;
      case "cage_retire": {
        var gone = cageOf(lab, target);
        if (living(lab, gone.id).length) refuse(t("Move or record the mice in cage %(cage)s first.", { cage: gone.cage_id }));
        if (cageLitters(gone).length) refuse(t("Wean cage %(cage)s first.", { cage: gone.cage_id }));
        gone.rack = null; gone.row = null; gone.col = null; gone.purpose = ""; gone.retired = true;
        break;
      }
      case "mating_new": {
        var mice = (f.mice || []).map(function (n) {
          var m = typeof n === "number" ? byId(lab.mice, n) : mouseByNumber(lab, n);
          if (!m) refuse(t("There is no mouse #%(n)s.", { n: text(n).replace(/^#/, "") }));
          if (m.date_of_death || m.status === "sac") refuse(t("Mouse #%(n)s has died.", { n: m.number }));
          return m;
        });
        if (mice.length < 2) refuse(t("A mating needs at least two mice."));
        var mating = cageByNumber(lab, f.cage_id);
        if (mating && !mating.retired) {
          if (living(lab, mating.id).some(function (m) { return mice.indexOf(m) < 0; })) {
            refuse(t("Cage %(cage)s has other mice in it.", { cage: mating.cage_id }));
          }
          mating.purpose = "Breeding";
        } else {
          mating = newCage(lab, Object.assign(pick(f, CAGE_KEYS), { purpose: "Breeding", owner: f.owner || lab.owner }));
        }
        mice.forEach(function (m) { m.cage = mating.id; if (!m.status || m.status === "geno") m.status = "breeder"; });
        made.cage = mating.id;
        break;
      }
      // -------- mice
      case "mouse_new": {
        var m0 = { id: newId(lab), number: null, ear_tag: "", strain: "", sex: "", transgenes: ["", "", "", ""],
                   genotype: "", status: "", owner: lab.owner || "", note: "", cage: null, litter: null, born: null,
                   date_of_death: null, v: 1 };
        fillMouse(lab, m0, pick(f, MOUSE_KEYS), true);
        if (f.cage !== undefined && f.cage !== null && f.cage !== "") {
          var into = typeof f.cage === "number" ? cageOf(lab, f.cage) : cageByNumber(lab, f.cage);
          if (!into || into.retired) refuse(t("There is no cage %(cage)s.", { cage: f.cage }));
          m0.cage = into.id;
        }
        lab.mice.push(m0);
        made.mouse = m0.id;
        break;
      }
      case "mouse_change": fillMouse(lab, mouseOf(lab, target), pick(f, MOUSE_KEYS), false); break;
      case "mouse_weight": {
        var w = setNumber(f.grams, t("Grams"), 0.01, 500);
        if (w === null) refuse(t("Type a weight in grams."));
        mouseOf(lab, target);
        lab.weights.push({ id: newId(lab), mouse: idOf(target), date: day(f.date, now, t("Weighed on")), grams: w,
                           notes: text(f.notes), v: 1 });
        break;
      }
      case "mice_died": {
        var when = day(f.date, now, t("Died on"));
        (f.mice || []).forEach(function (id) {
          var m = mouseOf(lab, id);
          m.status = "sac";
          m.date_of_death = when;
          if (text(f.reason)) m.note = appendNote(m.note, text(f.reason));
        });
        break;
      }
      case "mice_move": {
        var dest = cageOf(lab, target);
        if (dest.retired) refuse(t("Cage %(cage)s is retired.", { cage: dest.cage_id }));
        (f.mice || []).forEach(function (id) { mouseOf(lab, id).cage = dest.id; });
        break;
      }
      case "note_add": {
        var kindOf = op.target && op.target.kind || "mouse";
        if (!text(f.text)) refuse(t("Write the note first."));
        if (kindOf === "cage") { var nc = cageOf(lab, target); nc.notes = appendNote(nc.notes, text(f.text)); }
        else { var nm = mouseOf(lab, target); nm.note = appendNote(nm.note, text(f.text)); }
        break;
      }
      // -------- litters
      case "litter_born": {
        var cage = cageOf(lab, target);
        if (!isBreeding(cage.purpose)) refuse(t("Only a Breeding cage has litters."));
        var born = day(f.date, now, t("Born on"));
        if (born > now) refuse(t("A litter can't be born after today."));
        var list = cageLitters(cage);
        var pups = setNumber(f.pups, t("How many pups"), 1, MAX_PUPS);
        if (list.some(function (l) { return l.born === born; })) break;   // that day's litter is there already
        if (list.length && f.another === false) {
          var fixed = f.litter ? chosenLitter(cage, f.litter) : list[0];
          fixed.born = born;
          if (pups !== null) fixed.pups = pups;
          if (text(f.mother)) fixed.dam = text(f.mother);
        } else {
          list.push({ born: born, pups: pups, dam: text(f.mother), sire: text(f.father), litter: null });
        }
        sortLitters(cage);
        break;
      }
      case "litter_genotyping": {
        var gcage = cageOf(lab, target);
        var which = chosenLitter(gcage, f.litter, true);
        if (!which) refuse(t("Cage %(cage)s has no litter to genotype.", { cage: gcage.cage_id }));
        if (which.litter) refuse(t("The litter born %(day)s is genotyped already.", { day: which.born }));
        var males = setNumber(f.males, t("Males"), 0, MAX_PUPS) || 0;
        var females = setNumber(f.females, t("Females"), 0, MAX_PUPS) || 0;
        var unsexed = f.pups !== undefined && (f.males === undefined && f.females === undefined)
          ? setNumber(f.pups, t("How many pups"), 1, MAX_PUPS) : 0;
        var count = males + females + unsexed;
        if (count < 1 || count > MAX_PUPS) refuse(t("Between 1 and 40 pups."));
        var litter = { id: newId(lab), litter_id: "", date_of_birth: which.born, father: text(f.father) || which.sire || "",
                       mother: text(f.mother) || which.dam || "", pups: count, notes: "", weaned_on: null, v: 1 };
        litter.litter_id = "L" + litter.id;
        lab.litters.push(litter);
        which.litter = litter.id;
        which.pups = count;
        if (text(f.mother)) which.dam = text(f.mother);
        if (text(f.father)) which.sire = text(f.father);
        var made_mice = [];
        var sexes = [];
        for (var i = 0; i < males; i++) sexes.push("M");
        for (i = 0; i < females; i++) sexes.push("F");
        for (i = 0; i < unsexed; i++) sexes.push("");
        sexes.forEach(function (sex) {
          var pup = { id: newId(lab), number: nextMouseNumber(lab), ear_tag: "", strain: "", sex: sex,
                      transgenes: ["", "", "", ""], genotype: "", status: "geno", owner: gcage.owner || lab.owner || "",
                      note: "", cage: gcage.id, litter: litter.id, born: which.born, date_of_death: null, v: 1 };
          lab.mice.push(pup);
          made_mice.push(pup.id);
        });
        made.litter = litter.id;
        made.mice = made_mice;
        break;
      }
      case "wean": {
        var wcage = cageOf(lab, target);
        var open = chosenLitter(wcage, f.litter, false);
        if (!open) refuse(t("Cage %(cage)s has no litter to wean.", { cage: wcage.cage_id }));
        var age = daysBetween(open.born, now);
        if (age < MIN_WEAN_AGE && !f.early) {
          refuse(t("These pups are %(n)s days old: tick Wean early to wean them before P18.", { n: age }));
        }
        var pupsHere = open.litter ? living(lab, wcage.id).filter(function (m) { return m.litter === open.litter; }) : [];
        var to = { M: text(f.males_to), F: text(f.females_to), "": text(f.others_to) };
        var asked = { M: t("Say which cage the males go to."), F: t("Say which cage the females go to."),
                      "": t("Say which cage the pups with no sex go to.") };
        pupsHere.forEach(function (m) {
          var key = m.sex === "M" || m.sex === "F" ? m.sex : "";
          if (!to[key]) refuse(asked[key]);
          if (same(to[key], wcage.cage_id)) return;   // staying
          var into = cageFor(lab, to[key], wcage.owner || lab.owner);
          m.cage = into.id;
        });
        cageLitters(wcage).splice(cageLitters(wcage).indexOf(open), 1);
        if (open.litter) { var rec = byId(lab.litters, open.litter); if (rec) rec.weaned_on = now; }
        break;
      }
      // -------- to-dos
      case "task_new": {
        if (!text(f.title)) refuse(t("Say what is to be done."));
        var task = { id: newId(lab), title: text(f.title), due: day(f.due, null, t("Due")), notes: text(f.notes),
                     done: false, owner: lab.owner || "", v: 1 };
        lab.tasks.push(task);
        made.task = task.id;
        break;
      }
      case "task_change": {
        var tk = need(lab.tasks, target, t("That to-do isn't in this lab."));
        if ("title" in f) { if (!text(f.title)) refuse(t("Say what is to be done.")); tk.title = text(f.title); }
        if ("due" in f) tk.due = day(f.due, null, t("Due"));
        if ("notes" in f) tk.notes = text(f.notes);
        break;
      }
      case "task_done": {
        var done = need(lab.tasks, target, t("That to-do isn't in this lab."));
        done.done = true;
        done.done_at = now;
        break;
      }
      // -------- tanks
      case "tank_new": {
        var x = { id: newId(lab), tank_id: "", line: "", genotype: "", count: null, sex: "", fertilised: null,
                  purpose: "", owner: lab.owner || "", rack: null, row: null, col: null, active: true, notes: "", v: 1 };
        fillTank(lab, x, pick(f, TANK_KEYS), true);
        lab.tanks.push(x);
        made.tank = x.id;
        break;
      }
      case "tank_change": fillTank(lab, need(lab.tanks, target, t("That tank isn't in this lab.")), pick(f, TANK_KEYS), false); break;
      case "tank_retire": {
        var old = need(lab.tanks, target, t("That tank isn't in this lab."));
        old.active = false; old.rack = null; old.row = null; old.col = null;
        break;
      }
      // -------- vials
      case "vial_new": {
        var module = f.module === "worms" ? "worms" : "flies";
        if (!lab.keeps[module]) refuse(t("This lab doesn't keep them: turn them on in Settings."));
        var u = { id: newId(lab), module: module, number: nextVialNumber(lab, module), genotype: "", purpose: "",
                  active: true, rack: null, row: null, col: null, set_up_on: now, owner: lab.owner || "", notes: "",
                  flips: 0, v: 1 };
        if (!text(f.genotype)) refuse(t("Write the genotype."));
        fillVial(lab, u, pick(f, VIAL_KEYS));
        lab.stock_units.push(u);
        made.vial = u.id;
        break;
      }
      case "vial_change": fillVial(lab, need(lab.stock_units, target, t("That vial isn't in this lab.")), pick(f, VIAL_KEYS)); break;
      case "stock_event": {
        var unit = need(lab.stock_units, target, t("That vial isn't in this lab."));
        if (f.event === "discard") { unit.active = false; unit.rack = null; unit.row = null; unit.col = null; }
        else if (f.event === "copy") { unit.set_up_on = day(f.date, now, t("Flipped")); unit.flips = (unit.flips || 0) + 1; }
        else refuse(t("Flip or discard."));
        break;
      }
      default:
        refuse(t("This phone can't do that yet."));
    }
    return made;
  }

  // ------------------------------------------------------------ Export sheets
  function cell(value) {
    var s = value === undefined || value === null ? "" : String(value);
    // A cell Excel would read as a formula stays text.
    if (/^[=+\-@]/.test(s) && !/^-?\d/.test(s)) s = "'" + s;
    return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  }
  function csv(header, rows) {
    // A byte-order mark: Excel then reads the Chinese as UTF-8.
    return "﻿" + [header].concat(rows).map(function (r) { return r.map(cell).join(","); }).join("\r\n") + "\r\n";
  }
  function rackName(list, id) { var r = byId(list, id); return r ? r.name : ""; }

  /**
   * The lab as sheets: [{name, text}]. Mice, fish and vials in the columns the
   * desktop app's Import from Excel matches (app/sheet_import.py: a mouse's
   * cage, rack and position make its cage there); cages, litters, weights and
   * to-dos to read and keep.
   */
  function exportSheets(lab) {
    var files = [];
    var cageOfId = function (id) { return byId(lab.cages, id); };
    var litterName = function (id) { var l = byId(lab.litters, id); return l ? l.litter_id : ""; };
    var numberOf = function (id) { var m = byId(lab.mice, id); return m ? m.number : ""; };
    if (lab.mice.length || lab.cages.length) {
      files.push({ name: "mice.csv", text: csv(
        ["Mouse ID", "Custom tag", "Strain", "Sex", "Genotype", "Transgene 2", "Transgene 3", "Transgene 4",
         "Date of birth", "Cage", "Rack", "Position in the rack", "Room", "Litter", "Status", "Owner", "Date of death",
         "Notes"],
        lab.mice.slice().sort(function (a, b) { return a.number - b.number; }).map(function (m) {
          var c = cageOfId(m.cage) || {};
          var genes = m.transgenes || [];
          return [m.number, m.ear_tag, m.strain, m.sex, genes[0] || m.genotype || "", genes[1], genes[2], genes[3],
                  m.born, c.cage_id, rackName(lab.racks, c.rack), place(c.row, c.col), c.room, litterName(m.litter),
                  m.status, m.owner, m.date_of_death, m.note];
        })) });
      files.push({ name: "cages.csv", text: csv(
        ["Cage", "Purpose", "Owner", "Rack", "Position", "Room", "Living mice", "Litters not yet weaned", "Notes"],
        lab.cages.filter(function (c) { return !c.retired; }).map(function (c) {
          return [c.cage_id, c.purpose, c.owner, rackName(lab.racks, c.rack), place(c.row, c.col), c.room,
                  living(lab, c.id).map(function (m) { return "#" + m.number; }).join(" "),
                  cageLitters(c).map(function (l) { return l.born + (l.pups ? " (" + l.pups + ")" : ""); }).join("; "),
                  c.notes];
        })) });
    }
    if (lab.litters.length) {
      files.push({ name: "litters.csv", text: csv(["Litter", "Born", "Pups", "Mother", "Father", "Weaned on", "Notes"],
        lab.litters.map(function (l) {
          return [l.litter_id, l.date_of_birth, l.pups, l.mother, l.father, l.weaned_on, l.notes];
        })) });
    }
    if (lab.weights.length) {
      files.push({ name: "weights.csv", text: csv(["Mouse ID", "Date", "Grams", "Notes"],
        lab.weights.slice().sort(function (a, b) { return a.date < b.date ? -1 : a.date > b.date ? 1 : 0; })
          .map(function (w) { return [numberOf(w.mouse), w.date, w.grams, w.notes]; })) });
    }
    var tanks = lab.tanks.filter(function (x) { return x.active; });
    if (tanks.length) {
      files.push({ name: "fish.csv", text: csv(
        ["Tank", "Line", "Genotype", "Count", "Sex", "Status", "Fertilised", "Rack", "Position", "Owner", "Notes"],
        tanks.map(function (x) {
          return [x.tank_id, x.line, x.genotype, x.count, x.sex, "alive", x.fertilised, rackName(lab.fish_racks, x.rack),
                  place(x.row, x.col), x.owner, appendNote(x.notes, x.purpose ? t("Purpose") + ": " + x.purpose : "")];
        })) });
    }
    ["flies", "worms"].forEach(function (module) {
      var units = lab.stock_units.filter(function (u) { return u.module === module && u.active; });
      if (!units.length) return;
      files.push({ name: module + ".csv", text: csv(["Genotype", "Purpose", "Set up", "Rack", "Position", "Owner", "Notes"],
        units.map(function (u) {
          return [u.genotype, u.purpose, u.set_up_on, rackName(lab.stock_racks, u.rack), place(u.row, u.col), u.owner,
                  appendNote(u.notes, t("No. %(n)s on the phone", { n: u.number }))];
        })) });
    });
    var tasks = lab.tasks.filter(function (x) { return !x.done; });
    if (tasks.length) {
      files.push({ name: "todos.csv", text: csv(["Title", "Due", "Notes"],
        tasks.map(function (x) { return [x.title, x.due, x.notes]; })) });
    }
    return files;
  }

  /** Back up: the whole lab, one file to keep and Restore. */
  function backup(lab, today) {
    return { name: "biomanager-phone-lab-" + (today || "") + ".json", text: JSON.stringify(lab) };
  }

  return {
    KIND: KIND, VERSION: VERSION, WEAN_DAYS: WEAN_DAYS, GENO_DAYS: GENO_DAYS, MIN_WEAN_AGE: MIN_WEAN_AGE,
    useWords: useWords, empty: empty, check: check, view: view, due: due, apply: apply,
    exportSheets: exportSheets, backup: backup, parsePlace: parsePlace, place: place,
    nextCageNumber: nextCageNumber, nextMouseNumber: nextMouseNumber, addDays: addDays
  };
});
