"""Home page views: Overview (the cards), Timeline and By place.

Overview is the dashboard of cards. The other two draw the same work in
another shape:

- Timeline ("tracks") lays everything with a date on one shared row of
  days, a row per kind of work.
- By place ("freezer") starts from where things sit: the racks holding
  something that needs doing, and a list in the order you would walk the
  room.

The keys are the names the views had first (classic, tracks, freezer), as
each person's choice is saved under them.

Both read one agenda (`build_agenda`): every dated piece of work across the
lab's databases, with where it lives. Each person's choice is kept in
app_settings as "home_layout:<username>", so it follows them between
browsers and needs no schema change.
"""
from __future__ import annotations

from collections import defaultdict, namedtuple
from datetime import date, timedelta

from flask import url_for
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from . import i18n, inventory_service, organism_service, plain_records, positions, stock_service
from .i18n import gettext, translate_value
from .icons import resolve as resolve_icon
from .models import CageRecord, CalendarEvent, InventoryItem, LitterRecord, MouseRack, MouseRecord, StockRack, StockUnit
from . import litters
from .services import crowded, mouse_active_clause, mouse_is_active, slot_cages
from .litter_dates import cage_litter_json, weaning_offset, weaning_due, weaning_title

LAYOUTS = {
    "classic": ("Overview", "columns"),
    "tracks": ("Timeline", "calendar-clock"),
    "freezer": ("By place", "grid"),
}
DEFAULT_LAYOUT = "classic"
SPANS = (7, 14, 28)
DEFAULT_SPAN = 14
# Freezer's pull list: overdue work and the next few days.
PULL_DAYS = 3
SAC_AGE_DAYS = 30 * 7

SEVERITY = {"overdue": 0, "today": 1, "soon": 2, "later": 3}


# ---------------------------------------------------------------- the choice

def _key(username: str) -> str:
    return f"home_layout:{username}"


def get_layout(session, username: str) -> str:
    value = inventory_service.get_setting(session, _key(username), DEFAULT_LAYOUT)
    return value if value in LAYOUTS else DEFAULT_LAYOUT


def set_layout(session, username: str, value: str) -> str:
    value = value if value in LAYOUTS else DEFAULT_LAYOUT
    inventory_service.set_setting(session, _key(username), value)
    return value


# ---------------------------------------------------------------- the cards

# Classic's cards: key, name, icon, whether it starts full width, and what
# the lab must keep for it to be offered (a feature, or one of the has_*
# flags home_dashboard works out). Each fly, worm and animal database also
# has a card of its own ("stock:<key>", "org:<key>"; lab_cards).
CARDS = [
    ("for_you", "For you (unread notices)", "bell", True, None),
    ("databases", "Your databases", "database", True, None),
    ("stats", "Counts", "chart", True, None),
    ("welfare", "Animals that may need a look", "heart-pulse", False, "has_animals"),
    ("sac", "Mice older than 30 weeks", "warning", False, "colony"),
    ("weanings", "Upcoming weanings", "baby", False, "colony"),
    ("geno", "Genotyping queue", "microscope", False, "colony"),
    ("zebrafish", "Zebrafish", "fish", False, "zebrafish"),
    ("plasmids", "Recent plasmids", "plasmid", False, "plasmids"),
    ("restock", "Expiring & low stock", "flask", False, "has_restock"),
    ("bookings", "Your bookings", "calendar-clock", False, "calendar"),
    ("notebook", "Recent notebook pages", "notebook", False, "notebook"),
    ("utilities", "Calculators", "calculator", False, None),
    ("orders", "Recent orders", "cart", True, "has_orders"),
]
CARD_KEYS = [c[0] for c in CARDS]
# Your to-dos and Next 14 days were cards too; the daily brief (week_view)
# holds both now, and a saved arrangement naming them simply skips them.
# Home starts with these, then each database's cards in the sidebar's order,
# then the rest.
TOP_CARDS = ("for_you", "databases", "stats")
# The cards a built-in database brings, and the kind of inventory whose
# first database in the sidebar places the others.
# Animals that may need a look (app/welfare.py) leads the first animal database's cards.
BUILTIN_CARDS = {"colony": ("welfare", "sac", "weanings", "geno"), "zebrafish": ("welfare", "zebrafish"),
                 "plasmids": ("plasmids",)}
INVENTORY_CARDS = {"orders": "orders", **{kind: "restock" for kind in inventory_service.RESTOCK_KINDS}}
# The cards there were before each database had its own, and the prefix of
# the cards that took their place (a saved arrangement keeps their spot).
SPLIT_CARDS = {"stocks": "stock:", "organisms": "org:"}
# Cards a new person doesn't see until they add them in Customize. Your
# databases repeats the sidebar and the Counts tiles, which open each one too.
# Overview's bento always shows these, so Customize does not offer them.
BENTO_FIXED = {"databases", "notebook"}
OFF_AT_FIRST = {"databases", "bookings", "notebook", "utilities"}
# How many of the Counts tiles show until someone chooses.
TILES_AT_FIRST = 5


def lab_databases(session, features: dict) -> list[dict]:
    """The databases this person has in the sidebar, in its order:
    {"key": the sidebar's key, "kind": colony, zebrafish, plasmids, stock,
    organism or inventory, "module": the row, for the last three}. The
    inventories kept as tabs of Plasmids are left out, as the sidebar does."""
    from . import lab
    out = [{"key": key, "kind": key, "module": None}
           for key in ("colony", "zebrafish", "plasmids") if features.get(key, True)]
    for kind, prefix, modules in (
            ("stock", "stock", stock_service.list_modules(session)),
            ("organism", "organism", organism_service.list_modules(session)),
            ("inventory", "inventory", inventory_service.list_modules(session))):
        for module in modules:
            if not lab.in_sidebar(module):
                continue
            if kind == "inventory" and module.kind in inventory_service.PLASMID_TAB_KINDS:
                continue
            out.append({"key": f"{prefix}:{module.key}", "kind": kind, "module": module})
    return lab.in_database_order(lab.database_order(session), out)


def _has_schedule(module) -> bool:
    mv = organism_service.view(module)
    return mv.has("schedule") and bool(mv.schedule_rules)


def lab_cards(databases: list[dict]) -> list[tuple]:
    """Every card this lab has, in Home's usual order: the general ones,
    then each database's own, as the sidebar lists the databases, then the
    rest. Cards whose database the lab doesn't keep stay in the list (in
    CARDS's order), so a saved arrangement keeps their place."""
    by_key = {c[0]: c for c in CARDS}
    placed = list(TOP_CARDS)
    for db in databases:
        if db["kind"] in BUILTIN_CARDS:
            placed += [key for key in BUILTIN_CARDS[db["kind"]] if key not in placed]
        elif db["kind"] == "stock":
            mv = stock_service.view(db["module"])
            by_key[f"stock:{mv.key}"] = (f"stock:{mv.key}", mv.label, resolve_icon(mv.icon), False, None)
            placed.append(f"stock:{mv.key}")
        elif db["kind"] == "organism" and _has_schedule(db["module"]):
            module = db["module"]
            by_key[f"org:{module.key}"] = (f"org:{module.key}", module.label, resolve_icon(module.icon or "paw"), False, None)
            placed.append(f"org:{module.key}")
        elif db["kind"] == "inventory":
            card = INVENTORY_CARDS.get(db["module"].kind)
            if card and card not in placed:
                placed.append(card)
    placed += [key for key in CARD_KEYS if key not in placed]
    return [by_key[key] for key in placed]


def _cards_key(username: str) -> str:
    return f"home_cards:{username}"


def _saved(session, username: str) -> dict:
    import json
    try:
        saved = json.loads(inventory_service.get_setting(session, _cards_key(username), "") or "{}")
    except ValueError:
        saved = {}
    return saved if isinstance(saved, dict) else {}


def get_cards(session, username: str, cards: list[tuple] | None = None) -> dict:
    """{"order": [...every key...], "hidden": [...], "wide": [...],
    "tiles": [...] or None}, as this person arranged Home (kept in
    app_settings, like the layout); a card added since (a new database, or
    one new to the app) goes in its usual place, off if OFF_AT_FIRST.
    `cards` is lab_cards(); without it, CARDS."""
    cards = cards or CARDS
    keys = [c[0] for c in cards]
    saved = _saved(session, username)

    def split(names):
        # The old shared fly-and-worm and animal cards: each database's own now.
        out = []
        for key in names:
            out += [k for k in keys if k.startswith(SPLIT_CARDS[key])] if key in SPLIT_CARDS else [key]
        return [k for k in dict.fromkeys(out) if k in keys]

    order = split(saved.get("order", []))
    known = set(order)
    for i, key in enumerate(keys):               # new cards: after the one before them
        if key not in known:
            before = next((keys[j] for j in range(i - 1, -1, -1) if keys[j] in order), None)
            order.insert(order.index(before) + 1 if before else 0, key)
            known.add(key)
    seen = set(saved.get("seen", []))
    hidden = split(saved.get("hidden", []))
    hidden += [k for k in OFF_AT_FIRST if k not in seen and k not in hidden]
    wide = split(saved.get("wide", [])) if "wide" in saved else [c[0] for c in cards if c[3]]
    tiles = saved.get("tiles")
    return {"order": order, "hidden": hidden, "wide": wide,
            "tiles": [str(k) for k in tiles] if isinstance(tiles, list) else None}


def set_cards(session, username: str, order, hidden, wide, tiles=None, cards: list[tuple] | None = None) -> dict:
    import json
    cards = cards or CARDS
    keys = {c[0] for c in cards}
    clean = lambda names: [k for k in dict.fromkeys(names) if k in keys]  # noqa: E731
    value = {"order": clean(order), "hidden": clean(hidden), "wide": clean(wide), "seen": CARD_KEYS}
    if tiles is not None:
        value["tiles"] = [str(k)[:120] for k in dict.fromkeys(tiles)][:50]
    else:
        old = _saved(session, username).get("tiles")
        if isinstance(old, list):
            value["tiles"] = old
    inventory_service.set_setting(session, _cards_key(username), json.dumps(value))
    return get_cards(session, username, cards)


def reset_cards(session, username: str) -> None:
    inventory_service.set_setting(session, _cards_key(username), "")


def offered_cards(features: dict, flags: dict, cards: list[tuple] | None = None) -> list[dict]:
    """The cards this lab can show, for Customize."""
    out = []
    for key, label, icon, _wide, needs in cards or CARDS:
        if key in BENTO_FIXED:
            continue
        if needs and not (flags.get(needs) if needs.startswith("has_") else features.get(needs, True)):
            continue
        out.append({"key": key, "label": label, "icon": icon})
    return out


def shown_tiles(tiles: list[dict], chosen: list[str] | None) -> list[dict]:
    """The Counts tiles to draw: the ones this person ticked, or the first
    few until they choose."""
    if chosen is None:
        return tiles[:TILES_AT_FIRST]
    return [t for t in tiles if t["key"] in chosen]


_Living = namedtuple("MouseRecord", ("date_of_death", "status"))


def colony_counts(session, username: str) -> dict:
    """The mouse colony's numbers on Home: its active mice (alive and not in
    an end status, as the mouse sheet's green dot: services.mouse_is_active)
    and how many of them are `username`'s. Only living mice count; the
    colony's history is not a number anyone works from."""
    active = mine = 0
    for status, owner in session.execute(select(MouseRecord.status, MouseRecord.owner)
                                         .where(MouseRecord.date_of_death.is_(None))):
        if mouse_is_active(_Living(None, status)):
            active += 1
            mine += owner == username
    return {"active_mice": active, "my_mice": mine}


def colony_due(agenda: list[dict], today: date) -> dict:
    """The colony panel's work (build_agenda's colony items): how much falls
    due from today to Sunday, and how much is already overdue, apart, so a
    cage long past 30 weeks doesn't count as this week's."""
    week_end = today + timedelta(days=6 - today.weekday())
    colony = [item for item in agenda if item["track"].startswith("colony:")]
    return {"week": sum(1 for item in colony if today <= item["due"] <= week_end),
            "overdue": sum(1 for item in colony if item["due"] < today)}


def count_tiles(session, databases: list[dict], username: str, labels: dict, counts: dict,
                due: dict, notebook: bool) -> list[dict]:
    """One Counts tile per database, in the sidebar's order, then the
    notebook: {"key", "label", "icon", "value", "sub", "url"}, in the page's
    language. `counts` has the mice and notebook numbers home_dashboard
    already worked out; `due` is the number of things due soon by database
    key (the same as the database's card lists)."""
    from sqlalchemy import func
    from .models import Organism, PlasmidRecord, TankRecord
    out = []
    items = dict(session.execute(select(InventoryItem.module_id_fk, func.count(InventoryItem.id))
                                 .group_by(InventoryItem.module_id_fk)).all())
    attention = defaultdict(int)
    for a in inventory_service.attention_items(session, limit=10_000):
        attention[a["key"]] += 1
    for db in databases:
        kind, module, key = db["kind"], db["module"], db["key"]
        tile = {"key": key, "label": translate_value(labels.get(kind, "")), "icon": "", "value": 0, "sub": "", "url": ""}
        if kind == "colony":
            tile.update(icon="mouse", value=counts["active_mice"], url=url_for("colony", view="mice"),
                        sub=gettext("active mice · %(mine)s yours", mine=counts["my_mice"]))
        elif kind == "zebrafish":
            active = select(func.count(TankRecord.id)).where(TankRecord.active.is_(True))
            tile.update(icon="fish", value=session.scalar(active) or 0, url=url_for("zebrafish", view="tanks"),
                        sub=gettext("tanks · %(n)s mating",
                                    n=session.scalar(active.where(TankRecord.purpose == "mating")) or 0))
        elif kind == "plasmids":
            total = select(func.count(PlasmidRecord.id))
            tile.update(icon="plasmid", label=gettext("Plasmids"), value=session.scalar(total) or 0,
                        url=url_for("plasmids"),
                        sub=gettext("plasmids · %(mine)s yours",
                                    mine=session.scalar(total.where(PlasmidRecord.owner == username)) or 0))
        elif kind == "stock":
            mv = stock_service.view(module)
            live = select(func.count(StockUnit.id)).where(StockUnit.module_id_fk == module.id,
                                                          StockUnit.active.is_(True))
            tile.update(label=translate_value(mv.label), icon=resolve_icon(module.icon), value=session.scalar(live) or 0,
                        url=url_for("stocks.module", key=mv.key),
                        sub=gettext("%(things)s · %(n)s due", things=translate_value(mv.units), n=due.get(key, 0)))
        elif kind == "organism":
            mv = organism_service.view(module)
            alive = select(func.coalesce(func.sum(Organism.count), 0)).where(
                Organism.module_id_fk == module.id, organism_service.alive_clause(mv))
            sub = (gettext("%(things)s · %(n)s due", things=translate_value(mv.organism_noun_plural), n=due.get(key, 0))
                   if _has_schedule(module) else translate_value(mv.organism_noun_plural))
            tile.update(label=translate_value(module.label), icon=resolve_icon(module.icon or "paw"),
                        value=session.scalar(alive) or 0, sub=sub,
                        url=url_for("organisms.module", key=module.key))
        else:
            mv = inventory_service.view(module)
            tile.update(label=translate_value(module.label), icon=resolve_icon(module.icon), value=items.get(module.id, 0),
                        url=url_for("inventory.module", key=module.key), sub=gettext("items"))
            if module.kind == "orders":
                statuses = mv.open_statuses
                tile.update(value=session.scalar(select(func.count(InventoryItem.id)).where(
                    InventoryItem.module_id_fk == module.id, InventoryItem.status.in_(statuses))) or 0
                    if statuses else 0, sub=gettext("still open"))
            elif module.kind in inventory_service.RESTOCK_KINDS:
                tile["sub"] = gettext("items · %(n)s low or expiring", n=attention.get(module.key, 0))
        out.append(tile)
    if notebook:
        out.append({"key": "notebook", "label": gettext("Notebook pages"), "icon": "notebook",
                    "value": counts["notebook_pages"], "sub": gettext("your pages"), "url": url_for("notebook")})
    return out


def span_arg(raw) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_SPAN
    return value if value in SPANS else DEFAULT_SPAN


# ---------------------------------------------------------------- the agenda

def _status(due: date, today: date) -> str:
    if due < today:
        return "overdue"
    if due == today:
        return "today"
    return "soon" if due <= today + timedelta(days=PULL_DAYS) else "later"


def _item(track, due, title, today, url, *, detail="", loc=None, owner="", status=None, ref=None, propose=None):
    """One piece of work. `ref` is the record it is about and `propose` the
    change that records it done (app/actions.py), for /api/v1/due."""
    return {"track": track, "due": due, "title": title, "detail": detail, "url": url,
            "loc": loc, "owner": owner or "", "status": status or _status(due, today),
            "ref": ref, "propose": propose}


def _ref(kind: str, row) -> dict | None:
    return {"kind": kind, "id": row.id} if row is not None else None


def _done(action: str, ref: dict | None, **fields) -> dict | None:
    return {"action": action, "target": ref, "fields": fields} if ref is not None else None


def _cage_loc(cage: CageRecord | None) -> dict | None:
    if cage is None:
        return None
    rack = cage.rack
    if rack is not None and cage.rack_row and cage.rack_col:
        pos = positions.label(cage.rack_row, cage.rack_col, rack.naming, rack.cols)
        return {"kind": "mouse", "rack_id": rack.id, "row": cage.rack_row, "col": cage.rack_col,
                "text": gettext("cage %(cage)s · %(rack)s · %(pos)s", cage=cage.cage_id, rack=rack.name, pos=pos),
                "order": (0, rack.position or 0, positions.place_order(rack.name), cage.rack_row, cage.rack_col)}
    text = (gettext("cage %(cage)s · %(where)s", cage=cage.cage_id, where=cage.cage_location) if cage.cage_location
            else gettext("cage %(cage)s", cage=cage.cage_id))
    return {"kind": "mouse", "rack_id": None, "row": None, "col": None,
            "text": text, "order": (3, 0, positions.natural(cage.cage_id), 0, 0)}


def _stock_loc(unit: StockUnit | None, rack: StockRack | None) -> dict | None:
    rack = rack or (unit.rack if unit is not None else None)
    if rack is None:
        return None
    where = rack.name
    if rack.incubator is not None:
        temp = rack.incubator.temperature
        temp = f" {temp} °C" if temp and temp not in rack.incubator.name else ""
        where = f"{rack.incubator.name}{temp} · {rack.name}"
    row = unit.rack_row if unit is not None else None
    col = unit.rack_col if unit is not None else None
    if row and col:
        where += f" · {positions.label(row, col, rack.naming, rack.cols)}"
    return {"kind": "stock", "rack_id": rack.id, "row": row, "col": col, "text": where,
            "order": (1, rack.incubator_id_fk or 0, positions.place_order(rack.name), row or 0, col or 0)}


def _mouse_ids(mice) -> str:
    ids = [f"#{m.mouse_id}" for m in sorted(mice, key=lambda m: m.mouse_id)]
    return ", ".join(ids[:4]) + (f" +{len(ids) - 4}" if len(ids) > 4 else "")


def _mouse_refs(mice) -> list[dict]:
    """Each mouse an item names, as /api/v1/due gives them: its number and
    reference, in the order the title lists them."""
    return [{"mouse": m.mouse_id, "ref": {"kind": "mouse", "id": m.id}}
            for m in sorted(mice, key=lambda m: m.mouse_id)]


def _by_cage(mice):
    groups = defaultdict(list)
    for m in mice:
        groups[m.cage_id_fk].append(m)
    return groups.values()


def _colony_items(session, today, until) -> list[dict]:
    out = []
    mice_url = url_for("colony", view="mice")
    # The mice are read as plain rows (app/plain_records.py), each with its
    # cage, rack and litter: in a big colony thousands are past 30 weeks or
    # waiting on genotyping, and building them as ORM objects was most of
    # Home's time.
    # 30 weeks and older (one entry per cage), and anyone turning 30 weeks
    # inside the window (per cage and day).
    crossing = plain_records.mice(
        session, mouse_active_clause(), LitterRecord.date_of_birth.is_not(None),
        LitterRecord.date_of_birth <= until - timedelta(days=SAC_AGE_DAYS))
    by_day_cage = defaultdict(list)
    for m in crossing:
        crosses = m.litter.date_of_birth + timedelta(days=SAC_AGE_DAYS)
        by_day_cage[(None if crosses < today else crosses, m.cage_id_fk)].append(m)
    for (when, _cage), group in by_day_cage.items():
        due = when or min(m.litter.date_of_birth for m in group) + timedelta(days=SAC_AGE_DAYS)
        weeks = max((today - m.litter.date_of_birth).days // 7 for m in group)
        past = due < today
        title = (gettext("Past 30 w: %(mice)s", mice=_mouse_ids(group)) if past
                 else gettext("Turns 30 w: %(mice)s", mice=_mouse_ids(group)))
        out.append(_item("colony:age", due, title, today,
                         mice_url, detail=gettext("oldest %(n)s w", n=weeks) if past else "",
                         loc=_cage_loc(group[0].cage), owner=group[0].owner, ref=_ref("cage", group[0].cage)))
        out[-1]["mice"] = _mouse_refs(group)

    # Weanings at P21, from a week overdue to the end of the window: the
    # same list as Home's and the calendar's (litter_dates.weaning_due).
    for wean in weaning_due(session, today - timedelta(days=7), until):
        cage, litter = wean["cage"], wean["litter"]
        bits = [b for b in (litter.cohort_name if litter else "",
                            gettext("%(n)s pups", n=wean["pups"]) if wean["pups"] else "") if b]
        url = (url_for("colony", view="cages", scope="all") + f"#cage-{cage.id}") if cage is not None \
            else url_for("colony", view="litters")
        out.append(_item("colony:wean", wean["due"], gettext("Wean %(what)s", what=weaning_title(wean)), today, url,
                         detail=" · ".join(bits), loc=_cage_loc(cage),
                         owner=cage.owner if cage is not None else "", ref=_ref("cage", cage),
                         # Weaning is a Breeding cage's (app/litters.py):
                         # elsewhere the litter is weaned by hand.
                         propose=_done("wean", _ref("cage", cage),
                                       **({"litter": wean["born"].isoformat()} if wean["several"] else {}))
                         if litters.may_have_litters(cage) else None))
        if wean["cage_litter"] is not None:
            # Which of the cage's litters (a cage can have two): for
            # /api/v1/due, and the assistant's due list.
            out[-1]["litter"] = cage_litter_json(wean["cage_litter"])

    # Waiting on genotyping: due now.
    geno = plain_records.mice(session, MouseRecord.date_of_death.is_(None), MouseRecord.status == "geno")
    # One item a litter: a cage with two litters genotypes each on its own.
    by_litter = defaultdict(list)
    for m in geno:
        by_litter[(m.cage_id_fk, m.litter_id_fk)].append(m)
    for group in by_litter.values():
        out.append(_item("colony:geno", today, gettext("Genotype %(mice)s", mice=_mouse_ids(group)), today, mice_url,
                         loc=_cage_loc(group[0].cage), owner=group[0].owner, ref=_ref("cage", group[0].cage)))
        out[-1]["mice"] = _mouse_refs(group)
    return out


def _calendar_items(session, today, until) -> list[dict]:
    from .lab_calendar import event_visible_clause
    events = session.scalars(select(CalendarEvent).where(
        event_visible_clause(), CalendarEvent.event_date >= today, CalendarEvent.event_date <= until)
        .order_by(CalendarEvent.event_date)).all()
    return [_item("calendar", e.event_date, e.title, today, url_for("calendar"), detail=e.event_type or "")
            for e in events]


def _zebrafish_items(summary: dict, today) -> list[dict]:
    out = []
    for t in summary.get("mating", []):
        tank = {"kind": "tank", "id": t["id"]}
        out.append(_item("zebrafish", t["due"], gettext("Return mating tank %(tank)s", tank=t["tank_id"]), today,
                         url_for("zebrafish", view="tanks") + f"#tank-{t['id']}", owner=t.get("owner", ""),
                         ref=tank, propose=_done("mating_returned", tank)))
    for t in summary.get("geno", []):
        out.append(_item("zebrafish", today, gettext("Genotype tank %(tank)s", tank=t["tank_id"]), today,
                         url_for("zebrafish", view="tanks", mode="geno"), detail=t.get("line", ""),
                         owner=t.get("owner", ""), ref={"kind": "tank", "id": t["id"]}))
    return out


# A fly or worm schedule item, and what marks it done (actions.stock_event).
STOCK_EVENTS = {"collect": "collect", "ready": "ready_done", "shift": "shifted", "score": "scored"}


def _stock_items(session, today, horizon) -> tuple[list[dict], dict]:
    out, tracks = [], {}
    for module in stock_service.list_modules(session):
        mv = stock_service.view(module)
        track = f"stock:{mv.key}"
        work = gettext("Chunks & picks") if module.kind == "worm" else gettext("Flips & collections")
        tracks[track] = (translate_value(mv.label), work, url_for("stocks.module", key=mv.key, view="schedule"))
        for it in stock_service.schedule(session, mv, today, horizon=horizon):
            unit = it.get("unit")
            if it["kind"] == "flip":
                ref = _ref("stock_rack", it.get("rack"))
                propose = _done("rack_flipped", ref)
            else:
                ref = _ref("stock_unit", unit)
                event = STOCK_EVENTS.get(it["kind"])
                propose = _done("stock_event", ref, event=event) if event else None
            out.append(_item(track, it["due"], it["title"], today, tracks[track][2], detail=it.get("detail", ""),
                             loc=_stock_loc(unit, it.get("rack")), owner=unit.owner if unit is not None else "",
                             ref=ref, propose=propose))
    return out, tracks


def _organism_items(session, horizon, today) -> tuple[list[dict], dict]:
    out, tracks = [], {}
    for it in organism_service.home_due(session, horizon_days=horizon):
        track = f"org:{it['key']}"
        tracks[track] = (translate_value(it["module"]), gettext("Schedule"),
                         url_for("organisms.module", key=it["key"], view="schedule"))
        due = {"kind": "org_due", "id": it["id"]} if it.get("id") else None
        out.append(_item(track, it["due"], it["title"], today, tracks[track][2], ref=due,
                         propose=_done("org_due_done", due)))
    return out, tracks


def _supply_items(session, today, horizon) -> list[dict]:
    attention = inventory_service.attention_items(session, days=horizon, limit=40)
    rows = {i.id: i for i in session.scalars(select(InventoryItem).options(selectinload(InventoryItem.rack))
                                             .where(InventoryItem.id.in_([a["id"] for a in attention])))}
    out = []
    for a in attention:
        item = rows.get(a["id"])
        loc = None
        if item is not None and (item.rack is not None or item.location_note):
            where = " · ".join(b for b in (inventory_service.where_label(item), item.location_note) if b)
            loc = {"kind": "inventory", "rack_id": None, "row": None, "col": None, "text": where,
                   "order": (2, 0, positions.place_order(where), 0, 0)}
        url = url_for("inventory.module", key=a["key"], q=a["name"])
        owner = item.owner if item is not None else ""
        ref = {"kind": "inventory_item", "id": a["id"]}
        module = translate_value(a["module"])
        if a["expiry"] in ("expired", "soon") and a["expires_on"]:
            expired = a["expiry"] == "expired"
            title = (gettext("Expired: %(name)s", name=a["name"]) if expired
                     else gettext("Expires: %(name)s", name=a["name"]))
            if a["low"]:   # both: the detail says so, not only the low half
                detail = (gettext("%(module)s · expired and low", module=module) if expired
                          else gettext("%(module)s · expiring and low", module=module))
            else:
                detail = module
            out.append(_item("supplies", a["expires_on"], title, today, url, detail=detail, loc=loc, owner=owner,
                             ref=ref))
        else:
            # Low stock has no date of its own: it is on today's list, but it is
            # not as pressing as something due today.
            out.append(_item("supplies", today, gettext("Low: %(name)s", name=a["name"]), today, url,
                             detail=" · ".join(filter(None, [module, a.get("quantity", "")])),
                             loc=loc, owner=owner, status="soon", ref=ref))
        out[-1]["database"] = module   # the inventory's own name, for /api/v1/due
    return out


def build_agenda(session, today: date, horizon: int, features: dict, zebrafish: dict | None,
                 colony_label: str = "Mouse colony") -> tuple[list[dict], dict]:
    """Every dated piece of work up to `horizon` days ahead (and anything
    overdue), with the tracks it belongs to: ({track: (group, name, url)}),
    in the page's language."""
    until = today + timedelta(days=horizon)
    colony_label = translate_value(colony_label)
    tracks: dict[str, tuple[str, str, str]] = {}
    items: list[dict] = []
    if features.get("calendar", True):
        tracks["calendar"] = (gettext("Calendar"), gettext("Events"), url_for("calendar"))
        items += _calendar_items(session, today, until)
    if features.get("colony", True):
        tracks["colony:age"] = (colony_label, gettext("30 weeks and older"), url_for("colony", view="breeders"))
        tracks["colony:wean"] = (colony_label, gettext("Weaning · P%(days)s", days=weaning_offset(session)),
                                 url_for("colony", view="litters"))
        tracks["colony:geno"] = (colony_label, gettext("Genotyping"), url_for("colony", view="mice"))
        items += _colony_items(session, today, until)
    if features.get("zebrafish", True) and zebrafish and zebrafish.get("any"):
        tracks["zebrafish"] = (gettext("Zebrafish"), gettext("Tanks"), url_for("zebrafish", view="tanks"))
        items += _zebrafish_items(zebrafish, today)
    stock_items, stock_tracks = _stock_items(session, today, horizon)
    tracks.update(stock_tracks)
    items += stock_items
    org_items, org_tracks = _organism_items(session, horizon, today)
    tracks.update(org_tracks)
    items += org_items
    if any(m.kind in inventory_service.RESTOCK_KINDS for m in inventory_service.list_modules(session)):
        tracks["supplies"] = (gettext("Supplies"), gettext("Expiry & low stock"), "")
        items += _supply_items(session, today, horizon)
    order = {key: n for n, key in enumerate(tracks)}
    items.sort(key=lambda i: (i["due"], SEVERITY[i["status"]], order.get(i["track"], 99), i["title"]))
    return items, tracks


def daily_brief(agenda: list[dict], today: date, animals: int = 0) -> dict:
    """Home's daily brief, from the agenda (build_agenda): what is due today,
    the first few by name, how many are overdue, and how many animals may
    need a look (app/welfare.py). The page puts it into words."""
    due_today = [item for item in agenda if item["due"] == today and item["status"] != "overdue"]
    overdue = [item for item in agenda if item["status"] == "overdue"]
    return {"today": [{"title": item["title"], "url": item["url"] or ""} for item in due_today[:3]],
            "more": max(0, len(due_today) - 3), "overdue": len(overdue), "animals": animals,
            "quiet": not due_today and not overdue and not animals}


# ---------------------------------------------------------------- Overview's bento

# The colour a day's dot and a row's pill take: what kind of work it is.
_TONES = (("calendar", "event"), ("colony", "colony"), ("zebrafish", "fish"), ("stock", "stock"),
          ("org", "stock"), ("supplies", "supply"))


def _tone(track: str) -> str:
    return next((tone for prefix, tone in _TONES if track == prefix or track.startswith(prefix + ":")), "other")


def week_view(agenda: list[dict], tracks: dict, today: date, todos: list[dict] | None = None) -> dict:
    """Overview's This week: Monday to Sunday, each day a dot for each kind
    of work due on it (overdue work on today), and today's list: what is due
    today or overdue, then the to-dos due today, each with its kind."""
    start = today - timedelta(days=today.weekday())
    end = start + timedelta(days=6)
    per_day: dict[date, list[str]] = defaultdict(list)
    for item in agenda:
        day = today if item["status"] == "overdue" else item["due"]
        if start <= day <= end:
            tone = _tone(item["track"])
            if tone not in per_day[day]:
                per_day[day].append(tone)
    for t in todos or []:
        due = t.get("due")
        day = today if due and due < today else due
        if day and start <= day <= end and "todo" not in per_day[day]:
            per_day[day].append("todo")
    days = []
    for i in range(7):
        d = start + timedelta(days=i)
        weekday = i18n.strftime(d, "%a")
        days.append({"date": d, "dow": weekday if i18n.current() == i18n.DEFAULT else weekday[-1], "n": d.day,
                     "today": d == today, "past": d < today, "dots": per_day[d][:3]})
    # Your own to-dos lead, so a busy colony doesn't push them past the fifth row.
    rows = [{"title": t["title"], "url": t.get("url", ""), "overdue": bool(t.get("overdue")),
             "kind": gettext("To-do"), "tone": "todo"}
            for t in todos or [] if t.get("due") and t["due"] <= today]
    rows += [{"title": item["title"], "url": item["url"] or "", "overdue": item["status"] == "overdue",
              "kind": tracks.get(item["track"], ("",))[0], "tone": _tone(item["track"])}
             for item in agenda if item["due"] <= today or item["status"] == "overdue"]
    rows.sort(key=lambda r: r["overdue"])       # today's first, then what is overdue
    return {"days": days, "today": rows[:5], "more": max(0, len(rows) - 5),
            "week_due": sum(1 for item in agenda if item["due"] <= end)}


def needs_look(welfare_view: dict | None, limit: int = 4) -> list[dict]:
    """Overview's Needs a look: the first few animals of the welfare checks
    (app/welfare.py), each its number, what is wrong, and a short tag."""
    if not welfare_view:
        return []
    out = []
    for group in welfare_view["groups"]:
        for it in group["rows"]:
            ident = (f"#{it['mouse']}" if it.get("mouse") else it.get("label") or
                     " · ".join(str(x) for x in (it.get("tank"), it.get("fish")) if x))
            if group["id"] == "weight_loss":
                text, tag = gettext("Losing weight"), f"−{it['loss_pct']:g}%"
            elif group["id"] == "not_weighed":
                text = gettext("Not weighed in %(experiment)s", experiment=it.get("experiment", ""))
                tag = gettext("%(n)s d", n=it["days"]) if it.get("days") is not None else "–"
            elif group["id"] == "welfare_notes":
                text, tag = f"“{it.get('line', '')}”", gettext("note")
            else:
                text, tag = gettext("Status and experiment disagree"), gettext("status")
            out.append({"id": ident, "text": text, "tag": tag, "url": it.get("url", ""),
                        "high": group["id"] == "weight_loss"})
            if len(out) >= limit:
                return out
    return out


def _when(due: date, today: date) -> str:
    days = (due - today).days
    if days < 0:
        return gettext("overdue")
    if days == 0:
        return gettext("today")
    if days == 1:
        return gettext("tomorrow")
    return i18n.strftime(due, "%a %d") if days < 7 else i18n.strftime(due, "%b %d")


# ---------------------------------------------------------------- Timeline (tracks)

# Label widths are estimated to stack features that would overlap: about
# 6.6px per character of the 11px mono label, on a track area near 640px.
_CHAR_PX = 6.6
_TRACK_PX = 640
_LABEL_MAX = 26


def tracks_view(agenda: list[dict], track_meta: dict, today: date, span: int) -> dict:
    day_px = _TRACK_PX / span
    days = []
    for i in range(span):
        d = today + timedelta(days=i)
        # One letter of the weekday ("M"), or its last character in Chinese ("一" of 周一).
        weekday = i18n.strftime(d, "%a")
        days.append({"date": d, "weekday": weekday[0] if i18n.current() == i18n.DEFAULT else weekday[-1],
                     "num": d.day, "month": i18n.strftime(d, "%b") if (i == 0 or d.day == 1) else "",
                     "weekend": d.weekday() >= 5, "today": i == 0, "left": i * 100 / span})

    per_track: dict[str, dict[int, list[dict]]] = {key: defaultdict(list) for key in track_meta}
    for item in agenda:
        if item["track"] not in per_track:
            continue
        slot = max(0, (item["due"] - today).days)
        if slot < span:
            per_track[item["track"]][slot].append(item)

    tracks = []
    for key, (group, name, url) in track_meta.items():
        features, row_ends = [], []
        count = 0
        for slot in sorted(per_track[key]):
            group_items = per_track[key][slot]
            count += len(group_items)
            first = min(group_items, key=lambda i: SEVERITY[i["status"]])
            label = first["title"]
            if len(label) > _LABEL_MAX:
                label = label[:_LABEL_MAX - 1] + "…"
            if len(group_items) > 1:
                label += f" +{len(group_items) - 1}"
            span_days = max(1.0, (len(label) * _CHAR_PX + 14) / day_px)
            # Near the right edge the label reads leftwards instead of running off.
            flip = slot + span_days > span
            start, end = (slot + 1 - span_days, slot + 1) if flip else (slot, slot + span_days)
            row = next((r for r, taken in enumerate(row_ends) if taken <= start), len(row_ends))
            if row == len(row_ends):
                row_ends.append(0)
            row_ends[row] = end
            features.append({
                "left": slot * 100 / span, "width": 100 / span, "row": row, "label": label, "flip": flip,
                "status": first["status"], "over": first["status"] == "overdue",
                "url": first["url"] if len(group_items) == 1 else (url or first["url"]),
                "tooltip": "\n".join(f"{i['title']}" + (f" · {i['detail']}" if i["detail"] else "")
                                     + (f" · {i['loc']['text']}" if i["loc"] else "") for i in group_items),
            })
        tracks.append({"key": key, "group": group, "name": name, "url": url, "count": count,
                       "features": features, "rows": max(1, len(row_ends))})

    now = [i for i in agenda if i["status"] in ("overdue", "today")]
    busy = []
    for i, d in enumerate(days):
        on_day = [a for a in agenda if a["due"] == d["date"]]
        if len(on_day) >= 3:
            busy.append({"date": d["date"], "count": len(on_day), "titles": [a["title"] for a in on_day[:3]]})

    counts = {s: sum(1 for i in agenda if i["status"] == s and (i["due"] - today).days < span) for s in SEVERITY}
    return {"span": span, "spans": SPANS, "days": days, "tracks": tracks, "now": now[:8], "now_total": len(now),
            "counts": counts, "total": sum(counts.values()),
            "busy": busy[:3], "until": today + timedelta(days=span - 1),
            "list": _day_list(agenda, today, span)}


def _day_list(agenda: list[dict], today: date, span: int) -> list[dict]:
    """The same agenda as a list of days, for phones."""
    groups: dict[str, dict] = {}
    for item in agenda:
        if (item["due"] - today).days >= span:
            continue
        key = "overdue" if item["status"] == "overdue" else item["due"].isoformat()
        label = gettext("Overdue") if key == "overdue" else _when(item["due"], today).capitalize()
        groups.setdefault(key, {"label": label, "items": []})["items"].append(item)
    return list(groups.values())


# ---------------------------------------------------------------- By place (freezer)

def _hue(name: str) -> int | None:
    if not name:
        return None
    from .web import _name_color
    return _name_color(name)[0]


def freezer_view(session, agenda: list[dict], today: date, username: str = "") -> dict:
    last = today + timedelta(days=PULL_DAYS)
    pull = [i for i in agenda if i["track"] != "calendar" and i["due"] <= last]
    pull.sort(key=lambda i: ((i["loc"] or {}).get("order", (9,)), SEVERITY[i["status"]], i["due"]))

    flags: dict[tuple, tuple[int, str]] = {}
    mine: dict[tuple, int] = defaultdict(int)
    for n, item in enumerate(pull, start=1):
        item["num"] = n
        item["when"] = _when(item["due"], today)
        item["hue"] = _hue(item["owner"])
        loc = item["loc"]
        if loc and loc.get("rack_id"):
            key = (loc["kind"], loc["rack_id"], loc.get("row"), loc.get("col"))
            if username and item["owner"] == username:
                mine[(loc["kind"], loc["rack_id"])] += 1
            if key not in flags or SEVERITY[item["status"]] < SEVERITY[flags[key][1]]:
                flags[key] = (flags.get(key, (n,))[0], item["status"])

    def rack_flags(kind, rack_id):
        return sum(1 for k in flags if k[0] == kind and k[1] == rack_id)

    mouse_racks = sorted(session.scalars(select(MouseRack)).all(),
                         key=lambda r: (r.position or 0, positions.place_order(r.name)))
    stock_racks = sorted(session.scalars(select(StockRack).options(selectinload(StockRack.incubator))).all(),
                         key=lambda r: positions.place_order(r.name))
    candidates = [("mouse", r, rack_flags("mouse", r.id)) for r in mouse_racks]
    candidates += [("stock", r, rack_flags("stock", r.id)) for r in stock_racks]
    # The racks with the most to do, your own work first.
    chosen = [c for c in candidates if c[2]]
    chosen.sort(key=lambda c: (-mine[(c[0], c[1].id)], -c[2]))
    if not chosen and mouse_racks:
        chosen = [("mouse", mouse_racks[0], 0)]
    chosen = chosen[:3]

    stock_keys = {m.id: m.key for m in stock_service.list_modules(session)}
    boxes = []
    for kind, rack, _n in chosen:
        cells: dict[tuple[int, int], dict] = {}
        if kind == "mouse":
            # A position may hold more than one cage: it shows the latest in
            # use, with "!" when two or more there have living mice.
            placed = slot_cages(session.scalars(select(CageRecord).options(selectinload(CageRecord.mice)).where(
                CageRecord.rack_id_fk == rack.id, CageRecord.rack_row.is_not(None))))
            for (_rack, row, col), here in placed.items():
                cage = here[0]
                cells[(row, col)] = {"label": cage.cage_id, "hue": _hue(cage.owner),
                                     "title": " · ".join(gettext("Cage %(cage)s", cage=c.cage_id)
                                                         + (f" ({c.owner})" if c.owner else "") for c in here),
                                     "crowd": crowded(here)}
            sub = rack.room or gettext("mouse rack")
            url = url_for("colony", view="cages")
        else:
            for unit in session.scalars(select(StockUnit).where(
                    StockUnit.rack_id_fk == rack.id, StockUnit.active.is_(True), StockUnit.rack_row.is_not(None))):
                cells[(unit.rack_row, unit.rack_col)] = {"label": str(unit.number), "hue": _hue(unit.owner),
                                                         "title": gettext("No. %(n)s · %(genotype)s", n=unit.number,
                                                                          genotype=unit.genotype)}
            sub = rack.incubator.name if rack.incubator is not None else gettext("rack")
            key = stock_keys.get(rack.module_id_fk)
            url = url_for("stocks.module", key=key) if key else ""
        grid = []
        for r in range(1, rack.rows + 1):
            for c in range(1, rack.cols + 1):
                cell = dict(cells.get((r, c), {}))
                cell["pos"] = positions.label(r, c, rack.naming, rack.cols)
                flag = flags.get((kind, rack.id, r, c))
                if flag:
                    cell["num"], cell["sev"] = flag[0], "red" if flag[1] in ("overdue", "today") else "amber"
                grid.append(cell)
        rack_flag = flags.get((kind, rack.id, None, None))
        temp = ""
        if kind == "stock" and rack.incubator is not None and rack.incubator.temperature:
            temp = f"{rack.incubator.temperature} °C"
        boxes.append({"name": rack.name, "sub": sub, "rows": rack.rows, "cols": rack.cols, "cells": grid,
                      "filled": len(cells), "url": url, "temp": temp,
                      "rack_flag": rack_flag[0] if rack_flag else None})

    owners = sorted({i["owner"] for i in pull if i["owner"]})
    return {"pull": pull, "boxes": boxes, "has_racks": bool(mouse_racks or stock_racks),
            "places": len({(i["loc"] or {}).get("order", (9,))[:3] for i in pull if i["loc"]}),
            "owners": [{"name": o, "hue": _hue(o)} for o in owners[:6]], "pull_days": PULL_DAYS}
