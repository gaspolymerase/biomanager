"""What the AI panel draws under a step: a tool's answer as blocks (a table,
a record's card, a checklist, numbers, bars, a plate, a family, a
timeline), and the blocks the model asks for with the show tool.

Built here, on the server, from what the tool answered, so the numbers are
BioManager's own and not the model's copy of them; the panel
(static/ai-panel.js, block()) draws them and makes them work: sort and
filter a table, outline a record on the page, tick a job to tell the AI.

A block is a dict with a "type" and only plain values; every string is
escaped where it is drawn. Labels are English and said in the page's
language by the panel (t(), translations/zh/js-ai.json), so a column the
panel knows reads in Chinese too.

    table      title, columns [{key, label, kind}], rows [{key: value, _ref}], more
               kind: text | number | date | status | record | sex
    record     title, ref, fields [{label, value, kind}], href
    stats      title, items [{label, value, note, tone}]
    checklist  title, groups [{label, tone, items [{text, note, ref, say}]}]
    bars       title, unit, items [{label, value, note, tone}]
    plate      title, rows, cols, wells {A1: number}, unit
    family     title, groups [{label, items [{label, note, ref}]}]
    timeline   title, items [{when, text, who}]
    memory     text: the remember tool's Remember this? (not one show may send)
"""
from __future__ import annotations

import math
import re

MAX_ROWS = 60           # a table shows this many; the rest is counted in "more"
MAX_BLOCKS = 6          # the show tool's blocks in one call
TONES = ("ok", "warn", "bad", "info", "")
KINDS = ("text", "number", "date", "status", "record", "sex")
TYPES = ("table", "record", "stats", "checklist", "bars", "plate", "family", "timeline")


# ---------------------------------------------------------------- small helpers

def _s(v, n: int = 160) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        return f"{v:g}"
    if isinstance(v, (list, tuple)):
        return ", ".join(_s(x, n) for x in v if x not in (None, ""))[:n]
    return str(v)[:n]


def _ref(v) -> dict | None:
    """A {kind, id, label} the page can outline, or None."""
    if not isinstance(v, dict):
        return None
    kind, rid = v.get("kind"), v.get("id")
    if not (isinstance(kind, str) and re.fullmatch(r"[a-z_]{1,40}", kind)):
        return None
    if not isinstance(rid, int) or isinstance(rid, bool):
        return None
    return {"kind": kind, "id": rid, "label": _s(v.get("label"), 120)}


HREFS = {"mouse": "/colony?view=mice&scope=all&q={id}", "experiment": "/experiments/{id}",
         "litter": "", "cage": ""}


def _rec(label, ref, href: str = "") -> dict:
    """A record named in a block: its words, its ref (outlined on the page), and
    where it opens when it isn't on the page."""
    r = _ref(ref)
    if not href and r and HREFS.get(r["kind"]):
        href = HREFS[r["kind"]].format(id=r["id"])
    return {"label": _s(label, 120), "ref": r, "href": _local(href)}


def _mouse(m: dict) -> dict:
    """A mouse named by its number, outlined by its ref."""
    num = m.get("mouse", m.get("mouse_id"))
    return _rec(f"#{num}" if num not in (None, "") else "", {**(m.get("ref") or {}), "label": f"#{num}"})


def _table(title: str, columns: list[tuple[str, str, str]], rows: list[dict], total: int | None = None,
           href: str = "") -> dict | None:
    if not rows:
        return None
    total = len(rows) if total is None else total
    shown = rows[:MAX_ROWS]
    used = [c for c in columns if any(r.get(c[0]) not in (None, "", []) for r in shown)]
    return {"type": "table", "title": title, "count": total,
            "columns": [{"key": k, "label": label, "kind": kind} for k, label, kind in used],
            "rows": shown, "more": max(0, total - len(shown)), "href": href if href.startswith("/") else ""}


def _age_weeks(row: dict):
    w = row.get("age_weeks")
    return round(w, 1) if isinstance(w, (int, float)) else None


def _local(url) -> str:
    """A link BioManager gave, as a path on this server (the panel's own origin)."""
    if not isinstance(url, str):
        return ""
    m = re.match(r"^https?://[^/]+(/.*)$", url)
    path = m.group(1) if m else url
    return path if path.startswith("/") and not path.startswith("//") else ""


# ---------------------------------------------------------------- a tool's answer

def for_result(name: str, args: dict, result) -> list[dict]:
    """The blocks a tool's answer makes, or [] (an error, an answer with
    nothing to draw, a tool that only says how to work)."""
    if not isinstance(result, dict) or "error" in result:
        return []
    make = BUILDERS.get(name)
    if make is None:
        return []
    try:
        blocks = make(args or {}, result)
    except (KeyError, TypeError, ValueError, AttributeError):
        return []        # an answer of a shape not drawn: the words still say it
    return [b for b in blocks if b]


MOUSE_COLUMNS = [("mouse", "Mouse", "record"), ("sex", "Sex", "sex"), ("genotype", "Genotype", "text"),
                 ("age", "Age (weeks)", "number"), ("born", "Born", "date"), ("cage", "Cage", "text"),
                 ("status", "Status", "status"), ("owner", "Owner", "text")]


def _mouse_row(m: dict) -> dict:
    num = m.get("mouse_id", m.get("mouse"))
    ref = m.get("ref") or ({"kind": "mouse", "id": num} if isinstance(num, int) else None)
    return {"mouse": _rec(f"#{num}", ref), "sex": _s(m.get("sex")), "genotype": _s(m.get("genotype")),
            "age": _age_weeks(m), "born": _s(m.get("date_of_birth") or m.get("born")), "cage": _s(m.get("cage")),
            "status": _s(m.get("status") if m.get("alive", True) else "dead"), "owner": _s(m.get("owner"))}


def _get(args, r):
    path = str(args.get("path") or "")
    if "mouse_id" in r:
        num = r["mouse_id"]
        fields = [("Sex", r.get("sex"), "sex"), ("Genotype", r.get("genotype"), "text"),
                  ("Born", r.get("date_of_birth"), "date"), ("Cage", r.get("cage"), "text"),
                  ("Litter", r.get("litter"), "text"), ("Status", r.get("status") if r.get("alive") else "dead", "status"),
                  ("Owner", r.get("owner"), "text"), ("Note", r.get("note"), "text")]
        card = {"type": "record", "title": f"Mouse #{num}", "ref": _ref({"kind": "mouse", "id": num, "label": f"#{num}"}),
                "fields": [{"label": a, "value": _s(b), "kind": c} for a, b, c in fields if b not in (None, "")],
                "href": f"/colony?view=mice&scope=all&q={num}"}
        out = [card]
        weights = [w for w in (r.get("weights") or []) if isinstance(w, dict)]
        if weights:
            out.append({"type": "bars", "title": f"#{num}'s weights", "unit": "g", "items": [
                {"label": _s(w.get("date") or w.get("on") or w.get("at"), 20), "value": w.get("grams") or w.get("weight_g")
                 or w.get("weight")} for w in weights[-12:] if isinstance(w.get("grams") or w.get("weight_g") or w.get("weight"), (int, float))]})
        return out
    if "cage_id" in r:
        code = r["cage_id"]
        where = " · ".join(x for x in (_s(r.get("rack")), _s(r.get("position")), _s(r.get("room"))) if x)
        mice = [n for n in (r.get("mice") or []) if isinstance(n, int)]
        fields = [("Where", where, "text"), ("Purpose", r.get("purpose"), "status"), ("Owner", r.get("owner"), "text"),
                  ("Card", r.get("card_id"), "text"), ("Notes", r.get("notes"), "text")]
        card = {"type": "record", "title": f"Cage {code}", "ref": None,
                "fields": [{"label": a, "value": _s(b), "kind": c} for a, b, c in fields if b not in (None, "")],
                "chips": [_rec(f"#{n}", {"kind": "mouse", "id": n}) for n in mice[:40]],
                "chips_label": "Mice", "href": f"/colony?view=cages&q={code}"}
        return [card]
    if path.startswith("experiments/") and "name" in r:
        fields = [("Status", r.get("status"), "status"), ("Owner", r.get("owner"), "text"),
                  ("Started", r.get("start_date"), "date"), ("Ends", r.get("end_date"), "date"),
                  ("Readout", r.get("readout"), "text"), ("About", r.get("description"), "text")]
        return [{"type": "record", "title": _s(r.get("name")), "ref": _ref({"kind": "experiment", "id": r.get("id")}),
                 "fields": [{"label": a, "value": _s(b), "kind": c} for a, b, c in fields if b not in (None, "")],
                 "href": f"/experiments/{r['id']}" if isinstance(r.get("id"), int) else ""}]
    return []


def _list(args, r):
    rows = r.get("data")
    if not isinstance(rows, list) or not rows:
        return []
    path = str(args.get("path") or "")
    first = rows[0] if isinstance(rows[0], dict) else {}
    if "mouse_id" in first:
        return [_table("Mice", MOUSE_COLUMNS, [_mouse_row(m) for m in rows], href="/colony?view=mice")]
    if "cage_id" in first:
        cols = [("cage", "Cage", "text"), ("purpose", "Purpose", "status"), ("where", "Where", "text"),
                ("mice", "Mice", "number"), ("owner", "Owner", "text")]
        return [_table("Cages", cols, [{"cage": _s(c.get("cage_id")), "purpose": _s(c.get("purpose")),
                                        "where": " · ".join(x for x in (_s(c.get("rack")), _s(c.get("position"))) if x),
                                        "mice": len(c.get("mice") or []), "owner": _s(c.get("owner"))} for c in rows],
                       href="/colony?view=cages")]
    if path.startswith("experiments"):
        cols = [("name", "Experiment", "record"), ("status", "Status", "status"), ("owner", "Owner", "text"),
                ("start", "Started", "date")]
        return [_table("Experiments", cols, [{"name": _rec(e.get("name"), {"kind": "experiment", "id": e.get("id")}),
                                              "status": _s(e.get("status")), "owner": _s(e.get("owner")),
                                              "start": _s(e.get("start_date"))} for e in rows])]
    # Any other list: its plain fields, the first few.
    keys = [k for k, v in first.items() if isinstance(v, (str, int, float)) and not isinstance(v, bool)
            and k not in ("created_at", "updated_at", "version", "updated_by")][:6]
    if not keys:
        return []
    cols = [(k, k.replace("_", " ").capitalize(), "number" if isinstance(first[k], (int, float)) else
             "status" if k == "status" else "text") for k in keys]
    return [_table(path.split("?")[0].split("/")[-1].replace("_", " ").capitalize() or "Records", cols,
                   [{k: row.get(k) if isinstance(row.get(k), (int, float)) else _s(row.get(k)) for k in keys}
                    for row in rows if isinstance(row, dict)])]


def _search(args, r):
    rows = [m for m in (r.get("matches") or []) if isinstance(m, dict)]
    cols = [("title", "Found", "record"), ("kind", "Kind", "status"), ("about", "About", "text")]
    return [_table("Found", cols, [{"title": _rec(m.get("title"), {**(m.get("ref") or {}), "label": m.get("title")},
                                                  m.get("url") or ""),
                                    "kind": _s(m.get("kind")).replace("_", " "), "about": _s(m.get("snippet"))}
                                   for m in rows])]


def _resolve(args, r):
    rows = [m for m in (r.get("matches") or []) if isinstance(m, dict)]
    if len(rows) < 2:
        return []        # one match: its chip on the step says it
    cols = [("what", "Match", "record"), ("database", "Database", "text")]
    return [_table("Which one?", cols, [{"what": _rec(m.get("label"), m.get("ref")), "database": _s(m.get("database"))}
                                        for m in rows])]


DUE_GROUPS = (("overdue", "Overdue", "bad"), ("today", "Today", "warn"), ("soon", "Coming up", ""))


def _due_items(rows: list) -> list[dict]:
    groups = {key: [] for key, _l, _t in DUE_GROUPS}
    for d in rows:
        if not isinstance(d, dict):
            continue
        st = d.get("status") if d.get("status") in groups else "soon"
        note = " · ".join(x for x in (_s(d.get("where")), _s(d.get("owner")),
                                      _s(d.get("due")) if st != "today" else "") if x)
        title = _s(d.get("title"))
        groups[st].append({"text": title, "note": note, "ref": _ref({**(d.get("ref") or {}), "label": title}),
                           "href": _local(d.get("url")),
                           "say": f"Done: {title}" + (f" ({_s(d.get('where'))})" if d.get("where") else "")})
    return [{"label": label, "tone": tone, "items": groups[key]} for key, label, tone in DUE_GROUPS if groups[key]]


def _whats_due(args, r):
    rows = r.get("due") if isinstance(r.get("due"), list) else []
    groups = _due_items(rows)
    return [{"type": "checklist", "title": "What's due", "count": len(rows), "groups": groups}] if groups else []


def _lab_checks(args, r):
    groups = []
    for c in r.get("checks") or []:
        if not isinstance(c, dict) or not c.get("count"):
            continue
        tone = {"high": "bad", "medium": "warn"}.get(c.get("severity"), "")
        items = []
        for it in (c.get("items") or [])[:20]:
            if not isinstance(it, dict):
                continue
            text = _s(it.get("title") or it.get("name") or (f"#{it['mouse']}" if it.get("mouse") else ""))
            note = " · ".join(x for x in (_s(it.get("where") or it.get("database")), _s(it.get("due") or it.get("expires_on")),
                                          _s(it.get("quantity"))) if x)
            items.append({"text": text, "note": note, "ref": _ref({**(it.get("ref") or {}), "label": text}),
                          "href": _local(it.get("url")),
                          "say": f"Done: {text}"})
        if items:
            groups.append({"label": _s(c.get("title")), "tone": tone, "items": items})
    count = sum(len(g["items"]) for g in groups)
    return [{"type": "checklist", "title": "The week's checks", "count": count, "groups": groups}] if groups else []


def _availability(args, r):
    if not isinstance(r.get("animals"), list):
        return []
    animals = [a for a in r["animals"] if isinstance(a, dict)]
    stats = {"type": "stats", "title": "", "items": [{"label": "Available", "value": r.get("count", len(animals)), "tone": "ok"}]}
    for sex, n in (r.get("by_sex") or {}).items():
        stats["items"].append({"label": {"F": "Female", "M": "Male"}.get(sex, _s(sex)), "value": n})
    left = r.get("left_out") or {}
    held = sum(v for v in left.values() if isinstance(v, int))
    if held:
        stats["items"].append({"label": "Left out", "value": held, "note": ", ".join(
            f"{k.replace('_', ' ')} {v}" for k, v in left.items() if v), "tone": "warn"})
    rows = [{**_mouse_row(a), "weight": a.get("weight_g")} for a in animals]
    cols = MOUSE_COLUMNS[:4] + [("weight", "Weight (g)", "number")] + MOUSE_COLUMNS[5:6] + MOUSE_COLUMNS[7:]
    return [stats, _table("Mice you can use", cols, rows, total=r.get("count"))]


def _breeding_plan(args, r):
    out = []
    crosses = [c for c in (r.get("crosses") or []) if isinstance(c, dict)]
    if crosses:
        cols = [("cross", "Cross (♀ × ♂)", "text"), ("matings", "Matings", "number"), ("females", "Females free", "number"),
                ("males", "Males free", "number"), ("short", "Still needed", "status")]
        rows = []
        for c in crosses:
            short = []
            if c.get("females_short"):
                short.append(f"{c['females_short']} ♀")
            if c.get("males_short"):
                short.append(f"{c['males_short']} ♂")
            rows.append({"cross": f"{_s(c.get('female'))} × {_s(c.get('male'))}", "matings": c.get("matings"),
                         "females": c.get("females"), "males": c.get("males"),
                         "short": ("short " + ", ".join(short)) if short else "ready"})
        out.append(_table("Crosses", cols, rows))
    best = [b for b in (r.get("best_possible") or []) if isinstance(b, dict) and isinstance(b.get("odds"), (int, float))]
    if best:
        out.append({"type": "bars", "title": "Chance a pup is what you want", "unit": "%", "items": [
            {"label": f"{_s(b.get('female'))} × {_s(b.get('male'))}", "value": round(b["odds"] * 100, 1)} for b in best[:8]]})
    nums = [("Pups wanted", r.get("count")), ("Litter size", r.get("litter_size")),
            ("Weaned a litter", r.get("pups_weaned_per_litter"))]
    items = [{"label": a, "value": b} for a, b in nums if isinstance(b, (int, float))]
    if items:
        out.insert(0, {"type": "stats", "title": "", "items": items})
    return out


def _randomize(args, r):
    groups = [g for g in (r.get("allocation") or []) if isinstance(g, dict)]
    if not groups:
        return []
    rows = []
    for g in groups:
        mice = [m for m in (g.get("animals") or []) if isinstance(m, dict)] or \
               [{"mouse": n, "ref": {"kind": "mouse", "id": n}} for n in (g.get("mice") or []) if isinstance(n, int)]
        rows.append({"group": _s(g.get("group")), "n": len(mice),
                     "mice": [_mouse(m) for m in mice][:40]})
    cols = [("group", "Group", "text"), ("n", "Animals", "number"), ("mice", "Mice", "record")]
    return [_table("Groups", cols, rows)]


def _power(args, r):
    items = [("Per group", r.get("n_per_group"), "ok"), ("In all", r.get("total"), ""),
             ("Enrol per group", r.get("enrol_per_group"), ""),
             ("Power", f"{round(r['achieved_power'] * 100)}%" if isinstance(r.get("achieved_power"), (int, float)) else None, "")]
    effect = (r.get("effect") or {}).get("cohens_d")
    if isinstance(effect, (int, float)):
        items.append(("Effect (d)", round(effect, 2), ""))
    shown = [{"label": a, "value": b, "tone": t} for a, b, t in items if b is not None]
    return [{"type": "stats", "title": "Animals per group", "items": shown, "note": _s(r.get("test"), 200)}] if shown else []


def _reorder(args, r):
    items = [i for i in (r.get("items") or []) if isinstance(i, dict)]
    cols = [("item", "Item", "record"), ("left", "Left", "text"), ("days", "Days left", "number"),
            ("by", "Reorder by", "date")]
    rows = [{"item": _rec(i.get("name"), {**(i.get("ref") or {}), "label": i.get("name")}),
             "left": _s(i.get("quantity")), "days": i.get("days_left"), "by": _s(i.get("reorder_by"))} for i in items]
    return [_table("Running out", cols, rows)]


def _spending(args, r):
    out = []
    months, totals = r.get("months") or [], r.get("month_totals") or []
    cur = _s(r.get("currency") or "")
    if months and len(months) == len(totals):
        out.append({"type": "bars", "title": "Spent each month", "unit": cur, "prefix": True, "items": [
            {"label": _s(m, 10), "value": round(t, 2)} for m, t in zip(months, totals) if isinstance(t, (int, float))]})
    series = [s for s in (r.get("series") or []) if isinstance(s, dict)]
    if series:
        cols = [("who", "Whose", "text"), ("spent", f"Spent ({cur})", "number"), ("orders", "Orders", "number"),
                ("asked", f"Waiting ({cur})", "number")]
        by = {"vendor": "By vendor", "group": "By group", "inventory": "By inventory"}.get(r.get("by"), "By person")
        out.append(_table(by, cols, [
            {"who": _s(s.get("label")), "spent": s.get("spent"), "orders": s.get("orders"), "asked": s.get("asked") or None}
            for s in series]))
    limits = [x for x in ((r.get("limits") or {}).get("rows") or []) if isinstance(x, dict)]
    if limits:
        cols = [("who", "Limit", "text"), ("used", f"Used ({cur})", "number"), ("limit", f"Of ({cur})", "number"),
                ("state", "", "status")]
        out.append(_table("Limits", cols, [{"who": _s(x.get("label")), "used": x.get("used"), "limit": x.get("limit"),
                                            "state": _s(x.get("state"))} for x in limits]))
    return out


def _lineage(args, r):
    me = r.get("mouse") if isinstance(r.get("mouse"), dict) else None
    if not me:
        return []

    def item(m, note=""):
        bits = " · ".join(x for x in (_s(m.get("sex")), _s(m.get("genotype")), _s(note)) if x)
        return {**_mouse(m), "note": bits}

    groups = []
    parents = r.get("parents") or {}
    ps = [item(p, role) for role, p in (("mother", parents.get("mother")), ("father", parents.get("father")))
          if isinstance(p, dict)]
    if ps:
        groups.append({"label": "Parents", "items": ps})
    groups.append({"label": "This mouse", "items": [item(me, f"born {_s(me.get('born'))}" if me.get("born") else "")]})
    litter = r.get("litter") or {}
    mates = [item(m) for m in (litter.get("littermates") or []) if isinstance(m, dict)]
    if mates:
        groups.append({"label": f"Littermates ({_s(litter.get('litter'))})" if litter.get("litter") else "Littermates",
                       "items": mates[:30]})
    kids = [item(m) for m in (r.get("offspring") or []) if isinstance(m, dict)]
    if kids:
        groups.append({"label": "Offspring", "items": kids[:30]})
    num = me.get("mouse")
    return [{"type": "family", "title": f"#{num}'s family", "groups": groups}]


def _history(args, r):
    rows = [e for e in (r.get("entries") or []) if isinstance(e, dict)]
    items = []
    for e in rows[:30]:
        changes = e.get("changes") if isinstance(e.get("changes"), dict) else {}
        said = "; ".join(f"{k}: {_s(v.get('from') if isinstance(v, dict) else '', 40)} → "
                         f"{_s(v.get('to') if isinstance(v, dict) else v, 40)}" for k, v in list(changes.items())[:4])
        items.append({"when": _s(e.get("at"), 16).replace("T", " "), "who": _s(e.get("by")),
                      "text": _s(e.get("action")) + (f" — {said}" if said else "") +
                              (f" — {_s(e.get('details'))}" if e.get("details") else "")})
    return [{"type": "timeline", "title": "History", "items": items}] if items else []


def _plate(args, r):
    wells = r.get("wells") if isinstance(r.get("wells"), dict) else None
    if not wells:
        return []
    values = {}
    for k, v in wells.items():
        val = v.get("value") if isinstance(v, dict) else v
        if re.fullmatch(r"[A-P]\d{1,2}", str(k)) and isinstance(val, (int, float)) and math.isfinite(val):
            values[str(k)] = val
    if not values:
        return []
    rows = max(ord(k[0]) - 64 for k in values)
    cols = max(int(k[1:]) for k in values)
    rows, cols = (8, 12) if rows <= 8 and cols <= 12 else (16, 24)
    return [{"type": "plate", "title": _s(r.get("measure") or r.get("target") or "Plate readout"), "rows": rows, "cols": cols,
             "wells": values, "unit": _s(r.get("unit"))}]


BUILDERS = {"get": _get, "list": _list, "search": _search, "resolve": _resolve, "whats_due": _whats_due,
            "lab_checks": _lab_checks, "availability": _availability, "breeding_plan": _breeding_plan,
            "randomize": _randomize, "power_analysis": _power, "reorder_forecast": _reorder,
            "spending": _spending, "lineage": _lineage, "history": _history, "plate_readout": _plate,
            "show": lambda args, r: checked(args.get("blocks"))[0],
            # Remember this? with Remember / Only now (app/ai_memory.py); only the remember tool makes one.
            "remember": lambda args, r: [{"type": "memory", "text": _s(r.get("asked"), 400)}] if r.get("asked") else []}


# ---------------------------------------------------------------- the show tool

def checked(blocks) -> tuple[list[dict], list[str]]:
    """The blocks the model sent with show, kept to what the panel draws:
    each one's known fields, plain values, within its sizes; and what was
    wrong, said so the model can send them again."""
    if not isinstance(blocks, list) or not blocks:
        return [], ["blocks: send a list of one to six blocks."]
    out, problems = [], []
    for i, b in enumerate(blocks[:MAX_BLOCKS]):
        where = f"blocks[{i}]"
        if not isinstance(b, dict) or b.get("type") not in TYPES:
            problems.append(f"{where}: type must be one of {', '.join(TYPES)}.")
            continue
        try:
            block = CHECKS[b["type"]](b)
        except (KeyError, TypeError, ValueError) as e:
            problems.append(f"{where} ({b['type']}): {e}")
            continue
        out.append(block)
    if len(blocks) > MAX_BLOCKS:
        problems.append(f"Only the first {MAX_BLOCKS} blocks are shown.")
    return out, problems


def _value(v):
    if isinstance(v, bool) or v is None:
        return _s(v)
    if isinstance(v, (int, float)):
        if not math.isfinite(v):
            raise ValueError("a number must be finite")
        return v
    if isinstance(v, dict) and ("ref" in v or "label" in v):
        return _rec(v.get("label"), v.get("ref"))
    if isinstance(v, list):
        return [_value(x) for x in v[:40]]
    return _s(v, 300)


def _tone(t) -> str:
    return t if t in TONES else ""


def _check_table(b):
    cols = b.get("columns")
    if not isinstance(cols, list) or not cols or len(cols) > 10:
        raise ValueError("columns: a list of 1 to 10 {key, label, kind}")
    columns = []
    for c in cols:
        if isinstance(c, str):
            c = {"key": c, "label": c}
        if not isinstance(c, dict) or not isinstance(c.get("key"), str):
            raise ValueError("each column needs a key")
        columns.append({"key": c["key"][:40], "label": _s(c.get("label") or c["key"], 60),
                        "kind": c.get("kind") if c.get("kind") in KINDS else "text"})
    rows = b.get("rows")
    if not isinstance(rows, list):
        raise ValueError("rows: a list of {key: value}")
    keys = [c["key"] for c in columns]
    clean = []
    for row in rows[:MAX_ROWS]:
        if isinstance(row, list):
            row = dict(zip(keys, row))
        if not isinstance(row, dict):
            raise ValueError("each row: {key: value} or a list in the columns' order")
        clean.append({k: _value(row.get(k)) for k in keys})
    return {"type": "table", "title": _s(b.get("title"), 80), "count": len(rows), "columns": columns, "rows": clean,
            "more": max(0, len(rows) - MAX_ROWS), "href": ""}


def _check_stats(b):
    items = b.get("items")
    if not isinstance(items, list) or not 1 <= len(items) <= 8:
        raise ValueError("items: 1 to 8 {label, value}")
    return {"type": "stats", "title": _s(b.get("title"), 80), "note": _s(b.get("note"), 200), "items": [
        {"label": _s(i.get("label"), 40), "value": _value(i.get("value")), "note": _s(i.get("note"), 80),
         "tone": _tone(i.get("tone"))} for i in items if isinstance(i, dict)]}


def _check_record(b):
    fields = b.get("fields")
    if not isinstance(fields, list) or not fields:
        raise ValueError("fields: a list of {label, value}")
    return {"type": "record", "title": _s(b.get("title"), 80), "ref": _ref(b.get("ref")), "href": "",
            "fields": [{"label": _s(f.get("label"), 40), "value": _s(f.get("value"), 300),
                        "kind": f.get("kind") if f.get("kind") in KINDS else "text"}
                       for f in fields[:16] if isinstance(f, dict)]}


def _check_checklist(b):
    groups = b.get("groups")
    if groups is None and isinstance(b.get("items"), list):
        groups = [{"label": "", "items": b["items"]}]
    if not isinstance(groups, list) or not groups:
        raise ValueError("groups: [{label, items: [{text, note, ref}]}], or items")
    out = []
    for g in groups[:8]:
        if not isinstance(g, dict):
            continue
        items = [{"text": _s(i.get("text"), 160), "note": _s(i.get("note"), 120), "ref": _ref(i.get("ref")),
                  "say": f"Done: {_s(i.get('text'), 160)}"}
                 for i in (g.get("items") or [])[:30] if isinstance(i, dict) and i.get("text")]
        if items:
            out.append({"label": _s(g.get("label"), 60), "tone": _tone(g.get("tone")), "items": items})
    if not out:
        raise ValueError("no item has text")
    return {"type": "checklist", "title": _s(b.get("title"), 80), "count": sum(len(g["items"]) for g in out), "groups": out}


def _check_bars(b):
    items = b.get("items")
    if not isinstance(items, list) or not 1 <= len(items) <= 24:
        raise ValueError("items: 1 to 24 {label, value}")
    clean = []
    for i in items:
        if isinstance(i, dict) and isinstance(i.get("value"), (int, float)) and not isinstance(i.get("value"), bool) \
                and math.isfinite(i["value"]):
            clean.append({"label": _s(i.get("label"), 40), "value": i["value"], "note": _s(i.get("note"), 80),
                          "tone": _tone(i.get("tone"))})
    if not clean:
        raise ValueError("each item's value must be a number")
    return {"type": "bars", "title": _s(b.get("title"), 80), "unit": _s(b.get("unit"), 12), "items": clean}


def _check_plate(b):
    built = _plate({}, {"wells": b.get("wells"), "measure": b.get("title"), "unit": b.get("unit")})
    if not built:
        raise ValueError("wells: {\"A1\": number, …}")
    return built[0]


def _check_family(b):
    groups = b.get("groups")
    if not isinstance(groups, list) or not groups:
        raise ValueError("groups: [{label, items: [{label, note, ref}]}]")
    return {"type": "family", "title": _s(b.get("title"), 80), "groups": [
        {"label": _s(g.get("label"), 60), "items": [{**_rec(i.get("label"), i.get("ref")), "note": _s(i.get("note"), 120)}
                                                    for i in (g.get("items") or [])[:30] if isinstance(i, dict)]}
        for g in groups[:6] if isinstance(g, dict)]}


def _check_timeline(b):
    items = b.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError("items: [{when, text, who}]")
    return {"type": "timeline", "title": _s(b.get("title"), 80), "items": [
        {"when": _s(i.get("when"), 24), "text": _s(i.get("text"), 240), "who": _s(i.get("who"), 40)}
        for i in items[:30] if isinstance(i, dict)]}


CHECKS = {"table": _check_table, "stats": _check_stats, "record": _check_record, "checklist": _check_checklist,
          "bars": _check_bars, "plate": _check_plate, "family": _check_family, "timeline": _check_timeline}

SHOW_DESCRIPTION = (
    "Only in BioManager's AI panel: show the person a table, numbers, a checklist, bars, a record's card, a plate, "
    "a family or a timeline that you put together, drawn under your step. Use it instead of writing a table or a "
    "list of numbers in your reply, when the answer combines what several tools said; a single tool's answer is "
    "already shown by itself. It changes nothing. Then say in a sentence or two what matters. Each block: "
    "{type, title, …}: table {columns: [{key, label, kind: text|number|date|status|record|sex}], rows: [{key: "
    "value}]} (a record cell is {label, ref} with the ref from resolve or search); stats {items: [{label, value, "
    "note, tone: ok|warn|bad|info}]}; checklist {groups: [{label, tone, items: [{text, note, ref}]}]}; bars "
    "{unit, items: [{label, value}]}; record {ref, fields: [{label, value, kind}]}; plate {wells: {A1: number}, "
    "unit}; family {groups: [{label, items: [{label, note, ref}]}]}; timeline {items: [{when, text, who}]}.")

SHOW_SCHEMA = {"type": "object", "properties": {"blocks": {
    "type": "array", "description": "One to six blocks, drawn in order", "items": {"type": "object"}}},
    "required": ["blocks"]}


def show(blocks) -> dict:
    """The show tool: the blocks as drawn, or what to fix."""
    kept, problems = checked(blocks)
    if not kept:
        return {"error": " ".join(problems) or "Nothing to show."}
    out = {"shown": len(kept), "note": "Drawn in the panel under this step; don't repeat it in your reply."}
    if problems:
        out["problems"] = problems
    return out
