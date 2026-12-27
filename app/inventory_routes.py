"""Routes for lab inventories (samples, orders, reagents, antibodies, viruses, custom).

One page per inventory with three layouts: a sheet (edit in place), a box
grid for anything stored in freezer boxes or on shelves, and a status board
for workflows such as orders. Each inventory can be renamed and reshaped in
Configure, and a lab can keep as many as it needs.

Who may do what (see access.py for the general rule):
  * a personal item: its owner or an admin;
  * a lab-common item: anyone may edit it, but only its owner or an admin
    may delete it, change its owner or make it personal again;
  * a new item belongs to whoever creates it; only an admin may create one
    for someone else;
  * Configure and deleting an inventory: an admin or whoever created it;
  * editing or deleting a box: an admin or whoever created it.
"""

from __future__ import annotations

import json
import re
import zlib
from collections import defaultdict
from datetime import date, datetime, timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from werkzeug.datastructures import ImmutableMultiDict
from flask import (
    Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for,
)
from sqlalchemy import select

from . import access, audit, cell_text, database_keys, i18n, plain_records, positions, rack_layout
from . import inventory as presets
from . import inventory_service as svc
from .db import SessionLocal
from . import lab
from .lab import lab_audience
from .i18n import gettext, ngettext
from . import groups as project_groups
from . import already, primer_records
from . import bulk as bulk_actions, stewardship
from .inventory_items import MOUSE_SOURCE_KINDS, Refused, _and, _column_value, _manage_denied, _mouse_number, _tr
from .inventory_items import item_from_form as _item_from_form
from . import order_spending as spending
from .models import InventoryItem, InventoryModule, InventoryRack

bp = Blueprint("inventory", __name__, url_prefix="/inventory")


@bp.before_request
def require_login():
    if g.get("user") is None:
        return redirect(url_for("login", next=request.path))


def _sentences(*parts: str) -> str:
    """Sentences one after another: a space between them in English, none
    in Chinese."""
    return ("" if i18n.current() == "zh" else " ").join(p for p in parts if p)


def _int(raw, default: int, low: int, high: int) -> int:
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return max(low, min(high, value))


def _module_or_404(session, key: str) -> InventoryModule:
    module = svc.get_module(session, key)
    # Someone else's personal database does not exist, as far as this
    # person can tell (app/lab.py).
    if module is None or not lab.can_see(module):
        abort(404)
    lab.opened(module)
    database_keys.to_current(module, key)   # an address it had before a rename
    return module


def _wants_json() -> bool:
    return request.headers.get("X-Autosave") == "1"


def _done(key: str, message: str = "", error: str = ""):
    """Answer a save: JSON for inline edits, a redirect back otherwise."""
    if _wants_json():
        if error:
            return jsonify({"ok": False, "error": error}), 409
        return jsonify({"ok": True})
    if error:
        flash(error, "error")
    elif message:
        flash(message, "success")
    return redirect(_back(key))


# Query parameters that open something once when the page loads.
ONE_SHOT_PARAMS = ("reorder", "offer", "open", "from_order", "shared")


def _back(key: str, **params) -> str:
    """The page the form was on (without its one-shot parameters), or the
    inventory; `params` are added."""
    referrer = request.referrer or ""
    if not referrer.startswith(request.host_url):
        return url_for("inventory.module", key=key, **params)
    parts = urlsplit(referrer)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in ONE_SHOT_PARAMS]
    query += [(k, str(v)) for k, v in params.items()]
    return urlunsplit(parts._replace(query=urlencode(query)))


# ---------------------------------------------------------------------------
# Permissions
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Creating an inventory
# ---------------------------------------------------------------------------


@bp.route("/")
def index():
    return redirect(url_for("organisms.index"))


@bp.route("/new", methods=["GET", "POST"])
def new_module():
    with SessionLocal() as session:
        if not lab.may_create_database(session):
            flash(gettext("An admin has turned off adding databases for members. Ask a lab admin."), "error")
            return redirect(url_for("organisms.index"))
        if request.method == "POST":
            preset = request.form.get("preset", "custom")
            label = (request.form.get("label") or "").strip()
            if not label:
                flash(gettext("Give the inventory a name."), "error")
                return redirect(url_for("inventory.new_module", preset=preset))
            clash = database_keys.name_clash(session, label)
            if clash:
                flash(gettext("There is already a database called %(name)s; give this one a name of its own.",
                              name=clash), "error")
                return redirect(url_for("inventory.new_module", preset=preset))
            module = svc.create_module(session, preset, label, created_by=g.user.username)
            lab.set_audience_for_new(session, module, request.form.get("audience", ""))
            if request.form.get("blurb", "").strip():
                module.blurb = request.form["blurb"].strip()
            # New database sends the features switched on (features_sent=1).
            if request.form.get("features_sent"):
                settings = json.loads(module.settings or "{}")
                settings["features"] = [f for f in request.form.getlist("features") if f in presets.FEATURES]
                module.settings = json.dumps(settings)
            session.commit()
            flash(gettext("Created %(name)s.", name=module.label), "success")
            return redirect(url_for("inventory.module", key=module.key))
        preset = request.args.get("preset", "")
        return render_template("inventory/new.html", presets=presets.PRESETS, preset=preset,
                               features=presets.FEATURES, audience=lab_audience(session))


# ---------------------------------------------------------------------------
# The inventory page
# ---------------------------------------------------------------------------


def _item_payload(mv, item: InventoryItem) -> dict:
    attrs = item.attrs_dict
    payload = {
        "id": item.id, "_number": item.number, "_label": item.name or f"#{item.number}",
        "_locked": not access.can_edit_item(item), "_manage": access.can_manage(item),
        "name": item.name, "category": item.category, "status": item.status, "owner": item.owner,
        "is_shared": project_groups.record_value(item), "quantity": item.quantity, "unit": item.unit,
        "low_at": svc.number_text(item.low_at), "pack_size": item.pack_size or "",
        "vendor": item.vendor, "catalog_number": item.catalog_number, "lot": item.lot,
        "rack_id": item.rack_id_fk or "", "position": svc.rack_label(item),
        "location_note": item.location_note,
        "received_on": item.received_on.isoformat() if item.received_on else "",
        "expires_on": item.expires_on.isoformat() if item.expires_on else "",
        "notes": item.notes,
    }
    for field in mv.fields:
        value = attrs.get(field["key"], "")
        if field["type"] == "source":
            value = value if isinstance(value, dict) else {}
            payload[f"attr_{field['key']}_kind"] = value.get("kind", "")
            payload[f"attr_{field['key']}_ref"] = value.get("ref", "")
        else:
            payload[f"attr_{field['key']}"] = value
    return payload


# Cells the server may change behind the user's back (a status that stamps
# a received date, a grid move, a refused owner change); an answer to a
# save carries their stored values so the row and its "_was" copies match.
ROW_VALUES = ("status", "owner", "is_shared", "rack_id", "position", "received_on", "expires_on", "low_at",
              "pack_size")


def _row_json(mv, item: InventoryItem) -> dict:
    """What sheet.js and the page need after a save: the availability dot,
    the cells above, and a fresh payload for the Open dialog."""
    payload = _item_payload(mv, item)
    row = {"values": {k: payload[k] for k in ROW_VALUES}}
    # Columns the server works out: a primer's length, GC and Tm, and the
    # Stored at a box gives.
    stored = svc.stored_at_field(mv)
    for key in (*svc.PRIMER_DERIVED, *([stored["key"]] if stored else [])):
        if f"attr_{key}" in payload:
            row["values"][f"attr_{key}"] = payload[f"attr_{key}"]
    active = svc.is_available(mv, item.status)
    if active is not None:
        row["active"] = active
    return {"ok": True, "row": row, "payload": payload, "id": item.id,
            "position": payload["position"], "rack_id": payload["rack_id"]}


def _rack_edit(r) -> str:
    """What a box's dialog opens with (Boxes above the sheet, the grid's Edit)."""
    return json.dumps({"id": r.id, "_label": r.name, "name": r.name, "rows": r.rows, "cols": r.cols,
                       "kind": r.kind, "stored_at": r.stored_at, "place": r.place or "",
                       "also_holds": ",".join(str(m) for m in svc.also_holds(r)),
                       **{f"naming_{k}": v for k, v in positions.scheme(r.naming).items()}})


def _grid_payload(mv, racks, items, tab: str = "", neighbours=()) -> dict:
    return {
        # "group": the fridge or cabinet it is kept in, the grid's first picker.
        "racks": [{"id": r.id, "name": r.name, "rows": r.rows, "cols": r.cols, "group": (r.place or "").strip(),
                   "naming": positions.scheme(r.naming),
                   **({"edit": {"data-record-payload": _rack_edit(r)}}
                      if r.module_id_fk == mv.id and access.can_edit_rack(r) else {})}
                  for r in racks],
        "items": [{
            "id": i.id, "label": i.name or f"#{i.number}",
            "sub": " · ".join(filter(None, [i.category, i.attrs_dict.get("conjugate") or i.attrs_dict.get("host") or ""])),
            "tone": "stock" if i.is_shared else "", "flag": svc.expiry_state(i) == "expired",
            "badge": i.quantity or "",
            "rack": i.rack_id_fk, "row": i.rack_row, "col": i.rack_col,
            "title": " · ".join(filter(None, [i.name, i.category, _tr(i.status or ""), i.owner, project_groups.label(i.is_shared, i.share_group_id, personal="", lab=gettext("lab common"))])),
            "search": " ".join(filter(None, [i.name, i.category, i.status, i.owner, i.vendor, i.catalog_number,
                                             svc.box_label(i.rack),
                                             *[str(v) for v in i.attrs_dict.values() if isinstance(v, str)]])).lower(),
            "edit": {"data-record-edit": "item-dialog", "data-record-payload": json.dumps(_item_payload(mv, i))},
        } for i in items
            # A tube used up or thrown out left its box: not waiting to be placed.
            if i.rack_id_fk or (i.status or "").lower() not in svc.GONE_FROM_BOX]
        # Tubes of other databases in a shared box: they take their cells,
        # and open in their own database; one you may not see only shows taken.
        + [_neighbour_tile(i, m) for i, m in neighbours],
        "create": {"attrs": {"data-record-edit": "item-dialog"},
                   "payload": {"owner": g.user.username, "status": mv.statuses[0] if mv.statuses else "",
                               "is_shared": "0", **({"category": tab} if tab else {})},
                   "rack_field": "rack_id", "text_field": "position"},
    }


def _box_width(racks) -> int:
    """The sheet's Box column, wide enough for "Explosion-proof cabinet ›
    Flammables 1" when boxes say where they are kept (a Chinese character
    is about twice a Latin letter); as before when none does."""
    if not any((r.place or "").strip() for r in racks):
        return 104
    widest = max(sum(6 if ord(ch) < 0x2E80 else 12 for ch in svc.box_label(r)) for r in racks)
    return max(104, min(widest + 36, 320))


def _mouse_links(session, rows_attrs: list[dict], fields: list[dict]) -> dict[str, dict]:
    """{mouse ID typed as a source: {"row", "ear_tag", "genotype"}} — the row
    to link to in the colony, what is written on that mouse, so a sample
    says which animal it came from in the terms the bench uses, and its
    genotype, which a sample's empty Genotype shows. Read from the mouse
    every time, so changing a tag or genotype in the colony changes it here."""
    from .models import MouseRecord

    refs = set()
    for attrs in rows_attrs:
        for f in fields:
            src = attrs.get(f["key"])
            if f["type"] == "source" and isinstance(src, dict) and src.get("kind") in MOUSE_SOURCE_KINDS:
                number = _mouse_number(src.get("ref"))
                if number is not None:
                    refs.add(number)
    if not refs:
        return {}
    return {str(mid): {"row": rid, "ear_tag": tag or "", "genotype": genotype or ""}
            for mid, rid, tag, genotype in session.execute(
                select(MouseRecord.mouse_id, MouseRecord.id, MouseRecord.ear_tag, MouseRecord.genotype)
                .where(MouseRecord.mouse_id.in_(refs)))}


GENOTYPE_KEY = "genotype"


def _source_genotype(attrs: dict, fields: list[dict], links: dict) -> str:
    """The genotype of the mouse a sample came from, as the colony has it."""
    for f in fields:
        src = attrs.get(f["key"])
        if isinstance(src, dict) and src.get("kind") in MOUSE_SOURCE_KINDS:
            found = links.get(str(src.get("ref") or "").strip())
            if found and found["genotype"]:
                return found["genotype"]
    return ""


RECENT_DAYS = 90


def _recent_items(mv, items: list) -> tuple[list, int]:
    """(the items to list, how many older ended ones are left out)."""
    cutoff = (date.today() - timedelta(days=RECENT_DAYS)).isoformat()
    keep, hidden = [], 0
    for item in items:
        status = (item.status or "").lower()
        ended_on = ""
        if status in svc.TERMINAL_STATUSES:
            ended_on = str(item.attrs_dict.get(svc.ENDED_ATTR) or "")
        elif mv.row.kind == "orders" and status == "received" and item.received_on:
            ended_on = item.received_on.isoformat()
        if ended_on and ended_on[:10] < cutoff:
            hidden += 1
        else:
            keep.append(item)
    return keep, hidden


@bp.route("/<key>/order-sheet.<fmt>")
def order_sheet(key: str, fmt: str):
    """The ticked primers (selected_ids) for ordering: a CSV (Name, Sequence,
    Scale, Purification) or Name<TAB>sequence lines for a supplier's
    bulk-entry box (app/primer_records.py)."""
    from flask import Response
    from . import primer_records

    if fmt not in ("csv", "txt"):
        abort(404)
    ids = {int(x) for x in request.args.getlist("selected_ids") if str(x).isdigit()}
    with SessionLocal() as session:
        module = _module_or_404(session, key)
        items = [i for i in session.scalars(select(InventoryItem).where(InventoryItem.module_id_fk == module.id)
                                            .order_by(InventoryItem.number)) if not ids or i.id in ids]
        if fmt == "txt":
            return Response(primer_records.order_lines(items), mimetype="text/plain; charset=utf-8")
        body = primer_records.order_sheet(items)
        name = re.sub(r"[^\w\-.]+", "_", module.label).strip("_") or "primers"
    return Response(body, mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}-order.csv"'})


# A sheet of more than LAZY_OVER items is paged by the server: the page
# carries its first FIRST_PAGE rows (the sheet's first page) and, for each
# other item, only what search, sort, the chips and the counts read
# (_row_stubs); static/data-table.js fetches a page's rows from
# /<key>/rows when it is turned to. Thousands of rows of fields took the
# server seconds to write and the browser seconds more to read. Paged as
# soon as there is a second page: in WebKit (the Mac app's window) each
# editable row cost about 12 ms to draw, and the 300 rows a sheet of 400
# mice kept hidden past its first page another 0.5 s.
LAZY_OVER = 100
FIRST_PAGE = 100
ROWS_AT_ONCE = 500   # the most rows one /rows request returns


@bp.route("/<key>")
def module(key: str):
    with SessionLocal() as session:
        context = _sheet_context(session, key)
        return render_template("inventory/module.html", **context)


@bp.route("/<key>/rows")
def sheet_rows(key: str):
    """Rows of the sheet by id (?ids=3,1,2, with the page's own ?type= and
    ?ended=), as the page would have drawn them, and their row forms."""
    ids = [int(x) for x in request.args.get("ids", "").split(",") if x.strip().isdigit()][:ROWS_AT_ONCE]
    with SessionLocal() as session:
        context = _sheet_context(session, key, only=ids)
        if request.args.get("as") == "text":
            # An export: each row's cells' words only, read as the page reads
            # a drawn row (cell_text), not the rows themselves. Drawn with
            # their fields, which read the same as text cells and draw in half the time.
            drawn = render_template("inventory/_sheet_rows.html", fragment=True, **dict(context, text_cells=False))
            texts = cell_text.row_texts(drawn)
            return jsonify({"texts": {str(i): texts[i] for i in texts}, "ids": list(texts)})
        return jsonify({"rows": render_template("inventory/_sheet_rows.html", fragment=True, **context),
                        "forms": render_template("inventory/_row_forms.html", **context),
                        "ids": [r["item"].id for r in context["sheet_rows"]]})


@bp.route("/<key>/sources")
def source_ids(key: str):
    """Each colony's identifiers (services.sample_sources), in the order the
    page's source menus list the colonies: asked for when a source cell's ID
    box is first used. A mouse colony's alone run to 100,000, which read for
    every page took a fifth of the samples sheet's time."""
    from .services import sample_sources
    with SessionLocal() as session:
        row = _module_or_404(session, key)
        if not any(f["type"] == "source" for f in svc.view(row).fields):
            abort(404)
        return jsonify({"refs": [source["refs"] for source in sample_sources(session)]})


@bp.route("/<key>/board")
def board(key: str):
    """The Board's columns and cards (_board.html), for the page's ?type=
    and ?ended=, asked for when the Board is first shown: each card carries
    its record's dialog, megabytes on a long inventory."""
    with SessionLocal() as session:
        context = _sheet_context(session, key)
        if not (context["module"].has("board") and context["module"].statuses):
            abort(404)
        return render_template("inventory/_board.html", m=context["module"], **context)


def _spends(row: InventoryModule) -> bool:
    """Whether a database has the Spending view: orders with a Price."""
    return row.kind == "orders" and any(f["key"] == "price" for f in svc.view(row).fields)


def _cost_of(session, row: InventoryModule, item: InventoryItem) -> float | None:
    if not _spends(row):
        return None
    return spending.cost(item.attrs_dict, item.quantity, spending.settings_of(session, row)["price_is"])


def _limit_notes(session, row: InventoryModule, item: InventoryItem, cost_was, creating: bool) -> list[str]:
    """What an order that now costs more takes past: the lab's limit, its
    asker's or their project group's (order_spending.over_limits)."""
    if not _spends(row) or item.status and spending.state_of(item.status, svc.view(row).statuses) is None:
        return []
    now = _cost_of(session, row, item)
    if now is None or (not creating and now <= (cost_was or 0)):
        return []
    over = spending.over_limits(session, row, item.owner)
    if not over:
        return []
    # Taken past it by this save (not over already): the admins are told too.
    rise = now - (0 if creating else (cost_was or 0))
    crossed = [r for r in over if r["used"] - rise <= r["limit"]]
    if crossed:
        spending.tell_admins(session, row, crossed, g.user.username, url_for("inventory.module", key=row.key))
        session.commit()
    return [spending.over_message(over, spending.settings_of(session, row))]


def _vendor_details(session, mv) -> dict:
    """What the lab keeps about each vendor (app/vendors.py), for the
    dialog to show beside a record's Vendor."""
    if not mv.has("supplier"):
        return {}
    from . import vendors
    return vendors.details_map(session)


def _spend_people(session, row: InventoryModule) -> dict:
    """Who and which project groups a limit can be set for, in the
    Spending view's settings: an admin's only."""
    if not _spends(row) or not spending.can_set_limits():
        return {"people": [], "groups": [], "months": []}
    from .lab_calendar import people as lab_people
    return {"people": lab_people(session),
            "groups": [{"id": gid, "name": name} for gid, name in spending.people_of(session).groups.items()],
            "months": [i18n.strftime(date(2000, n, 1), "%B") for n in range(1, 13)]}


def _spending_range(settings: dict) -> tuple[date, date]:
    """The months asked for (?from=YYYY-MM&to=YYYY-MM); the last twelve
    without them."""
    today = date.today()
    last = spending.month_of(request.args.get("to"), date(today.year, today.month, 1))
    first = spending.month_of(request.args.get("from"), spending.add_months(last, -11))
    if first > last:
        first, last = last, first
    return first, last


@bp.route("/<key>/spending")
def spending_data(key: str):
    """The Spending view's numbers (order_spending.summary) for ?from, ?to
    and ?by (person, group, vendor or category), asked for when the view is
    shown and each time its choices change."""
    with SessionLocal() as session:
        row = _module_or_404(session, key)
        if not _spends(row):
            abort(404)
        settings = spending.settings_of(session, row)
        first, last = _spending_range(settings)
        orders = spending.orders_of(session, row, settings)
        if request.args.get("from") == "all" and orders:
            first = date(min(o.day for o in orders).year, min(o.day for o in orders).month, 1)
        answer = spending.summary(orders, request.args.get("by", "person"), first, last,
                                  spending.people_of(session), settings)
        answer["settings"] = settings
        answer["can_set_limits"] = spending.can_set_limits()
        return jsonify(answer)


@bp.route("/<key>/spending.csv")
def spending_csv(key: str):
    """The Spending view's table, for a spreadsheet: one row per person
    (group, vendor or category) and one column per month."""
    import csv
    import io
    from flask import Response

    with SessionLocal() as session:
        row = _module_or_404(session, key)
        if not _spends(row):
            abort(404)
        settings = spending.settings_of(session, row)
        first, last = _spending_range(settings)
        orders = spending.orders_of(session, row, settings)
        if request.args.get("from") == "all" and orders:
            first = date(min(o.day for o in orders).year, min(o.day for o in orders).month, 1)
        data = spending.summary(orders, request.args.get("by", "person"), first, last,
                                spending.people_of(session), settings)
        heading = {"person": gettext("Person"), "group": gettext("Project group"), "vendor": gettext("Vendor"),
                   "category": gettext("Category")}[data["by"]]
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow([heading, gettext("Number of orders"), gettext("Spent"), gettext("Asked for, not yet ordered"),
                         gettext("Total"), *data["months"]])
        def figure(v: float) -> str:
            return f"{v:.2f}".rstrip("0").rstrip(".")
        for s in data["series"]:
            writer.writerow([s["label"], s["orders"], figure(s["spent"]), figure(s["asked"]), figure(s["total"]),
                             *[figure(v) for v in s["months"]]])
        name = re.sub(r"[^\w\-.]+", "_", row.label).strip("_") or "orders"
        body = "\ufeff" + out.getvalue()   # a byte-order mark, so Excel reads the names as UTF-8
    return Response(body, mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}-spending-{data["first"]}-{data["last"]}.csv"'})


@bp.route("/<key>/spending/settings", methods=["POST"])
def spending_settings(key: str):
    """The Spending view's settings and limits; an admin's to change."""
    with SessionLocal() as session:
        row = _module_or_404(session, key)
        if not _spends(row):
            abort(404)
        if not spending.can_set_limits():
            return jsonify({"ok": False, "error": gettext("Only an admin can set spending limits.")}), 403
        settings = spending.save_settings(session, row, request.form)
        session.commit()
        return jsonify({"ok": True, "settings": settings})


@bp.route("/<key>/grid")
def grid_data(key: str):
    """The box grid's boxes and tiles (rack-grid.js), for the page's ?type=
    and ?ended=, asked for when the grid is first shown."""
    with SessionLocal() as session:
        row = _module_or_404(session, key)
        mv = svc.view(row)
        if not mv.has("storage"):
            abort(404)
        chosen = _chosen(session, row, mv)
        return jsonify(_grid_payload(mv, chosen["racks"], chosen["all_items"], chosen["tab"],
                                     _neighbours(session, row, chosen["racks"])))


def _neighbours(session, row, racks) -> list[tuple]:
    """(item, its inventory) for each entry of another inventory that sits
    in one of these boxes, which are shared."""
    shared = {r.id: r for r in racks if len(svc.rack_holders(r)) > 1}
    if not shared:
        return []
    items = plain_records.inventory_items(session, InventoryItem.rack_id_fk.in_(sorted(shared)),
                                          InventoryItem.module_id_fk != row.id,
                                          order_by=[InventoryItem.id], racks=shared)
    ids = {i.module_id_fk for i in items}
    modules = {m.id: m for m in session.scalars(select(InventoryModule).where(InventoryModule.id.in_(ids)))} if ids else {}
    return [(i, modules.get(i.module_id_fk)) for i in items]


def _neighbour_tile(i, module) -> dict:
    """A box grid tile for another database's entry: its name and where it
    opens if the person sees that database, otherwise only that the cell
    is taken."""
    where = {"rack": i.rack_id_fk, "row": i.rack_row, "col": i.rack_col, "locked": True}
    if module is None or not lab.can_see(module):
        return {"id": i.id, "label": gettext("Taken"), "title": gettext("Taken, by a database you don’t see."),
                "search": "", "taken": True, **where}
    database = _tr(module.label)
    return {"id": i.id, "label": i.name or f"#{i.number}", "sub": database, "from": database,
            "title": " · ".join(filter(None, [i.name, i.category, database])),
            "search": " ".join(filter(None, [i.name, i.category, module.label])).lower(),
            "href": url_for("inventory.module", key=module.key, open=i.id), **where}


def _lenders(session, row, racks) -> dict[int, str]:
    """{box id: the database it belongs to} for boxes another database lends this one."""
    ids = {r.module_id_fk for r in racks if r.module_id_fk != row.id}
    names = {m.id: _tr(m.label) for m in session.scalars(select(InventoryModule).where(InventoryModule.id.in_(ids)))} if ids else {}
    return {r.id: names.get(r.module_id_fk, "") for r in racks if r.module_id_fk != row.id}


def _box_holders(session, row) -> list[dict]:
    """The other databases a box of this one may also hold: those with
    boxes of their own (storage) that the person sees."""
    return [{"id": m.id, "label": _tr(m.label)} for m in svc.list_modules(session)
            if m.id != row.id and lab.can_see(m) and svc.view(m).has("storage")]


def _chosen(session, row, mv, only: list[int] | None = None) -> dict:
    """The items the sheet lists (items), what its box grid shows
    (all_items, racks), for the page's ?type= and ?ended=."""
    # By the fridge or cabinet each is kept in, then by name.
    racks = svc.racks_for(session, row.id)
    where = [InventoryItem.module_id_fk == row.id]
    if only is not None:
        # Only those asked for: whether the sheet lists each is decided below.
        where.append(InventoryItem.id.in_(only))
    # Read as plain records (app/plain_records.py): the ORM's objects took
    # half the page's time over a long inventory's thousands.
    items = plain_records.inventory_items(session, *where, order_by=[InventoryItem.number.desc()],
                                          racks={r.id: r for r in racks})
    # An inventory keeps what it ever held: what was used up, discarded or
    # cancelled (or, for orders, received) over RECENT_DAYS ago waits
    # behind "Show them", as on the colony's sheets.
    show_ended = request.args.get("ended") == "all"
    hidden_old = 0
    all_items = items
    if not show_ended:
        listed, hidden_old = _recent_items(mv, items)
        # The box grid still shows whatever sits in a box, however old.
        kept = {i.id for i in listed}
        all_items = [i for i in items if i.id in kept or i.rack_id_fk]
        items = listed
    # A type's tab (?type=tissue): its entries, the columns used for it,
    # and the boxes that hold it or nothing yet; a box keeps showing
    # all it holds, so no cell taken by another type looks free.
    tab = mv.tab(request.args.get("type"))
    tab_counts = {t: 0 for t in mv.tabs}
    for i in items:
        found = mv.tab(i.category)
        if found:
            tab_counts[found] += 1
    listed_all = len(items)
    if tab:
        mine = lambda i: (i.category or "").strip().casefold() == tab.casefold()
        items = [i for i in items if mine(i)]
        holding = {i.rack_id_fk for i in all_items if i.rack_id_fk}
        racks = [r for r in racks if r.id not in holding or any(i.rack_id_fk == r.id and mine(i) for i in all_items)]
        shown = {r.id for r in racks}
        all_items = [i for i in all_items if ((i.rack_id_fk in shown) if i.rack_id_fk else mine(i))]
    return {"items": items, "all_items": all_items, "racks": racks, "tab": tab, "tab_counts": tab_counts,
            "listed_all": listed_all, "hidden_old": hidden_old, "show_ended": show_ended}


def _sheet_context(session, key: str, only: list[int] | None = None) -> dict:
    """What the sheet's page draws, or with `only` (item ids) what its rows
    of those items need, in that order."""
    from .services import current_lab_usernames, sample_sources, sample_source_label

    row = _module_or_404(session, key)
    mv = svc.view(row)
    chosen = _chosen(session, row, mv, only)
    items, all_items, racks, tab = chosen["items"], chosen["all_items"], chosen["racks"], chosen["tab"]
    tab_counts, listed_all, hidden_old, show_ended = (chosen["tab_counts"], chosen["listed_all"],
                                                      chosen["hidden_old"], chosen["show_ended"])
    table_fields = [f for f in mv.fields_for(tab) if f["in_table"]]
    me = g.user.username
    listed_items = items
    if only is not None:
        # The rows asked for, in the order asked, of those the sheet lists.
        by_id = {i.id: i for i in items}
        items = [by_id[i] for i in dict.fromkeys(only) if i in by_id]
        # The columns that offer earlier values, as the page found them
        # (?rem= in its rows URL): finding them reads every item.
        remembered = {"suggest": {c: True for c in request.args.get("rem", "").split(",") if c}}
    else:
        remembered = svc.remembered(session, mv, listed_items)
    source_fields = [f for f in mv.fields if f["type"] == "source"]
    # Each colony's identifiers come when an ID box is first used (source_ids).
    sources = sample_sources(session, refs=False) if source_fields else []
    mouse_links = _mouse_links(session, [i.attrs_dict for i in items], source_fields) if source_fields else {}
    # A plasmid column: each cell links to its plasmid; the dialog offers the lab's plasmids.
    plasmid_keys = [f["key"] for f in svc.plasmid_fields(mv)]
    plasmid_links = svc.plasmid_links(session, [i.attrs_dict.get(k, "") for i in items for k in plasmid_keys])
    plasmid_options = _plasmid_options(session) if plasmid_keys and only is None else []
    rows = []
    for item in items:
        attrs = item.attrs_dict
        rows.append({
            "item": item, "attrs": attrs,
            "editable": access.can_edit_item(item),
            "manageable": access.can_manage(item),
            "mine": item.owner == me,
            "position": svc.rack_label(item),
            "expiry": svc.expiry_state(item),
            "available": svc.is_available(mv, item.status),
            "ended_on": attrs.get(svc.ENDED_ATTR, ""),
            "source_labels": {f["key"]: sample_source_label((attrs.get(f["key"]) or {}).get("kind", ""), sources)
                              for f in source_fields if isinstance(attrs.get(f["key"]), dict)},
            "payload": _item_payload(mv, item),
            # Its source mouse's genotype, which an empty Genotype shows.
            "mouse_genotype": (_source_genotype(attrs, source_fields, mouse_links)
                               if not attrs.get(GENOTYPE_KEY) else ""),
            # Columns not used for its type (All's tab shows them all).
            "unused": {f["key"] for f in table_fields if not presets.used_for(f, item.category)},
        })
    # Saved column widths / hidden columns are by position, so a
    # reconfigured sheet starts fresh instead of hiding the wrong ones.
    layout = json.dumps([mv.settings["features"], [f["key"] for f in table_fields], bool(mv.statuses), 2]
                        + (["low_at"] if svc.tracks_low(mv) else [])
                        + (["pack_size"] if svc.has_pack_size(mv) else []))
    stock_targets = _stock_targets(session) if row.kind == "orders" else []
    order_module = _order_module(session) if row.kind in STOCK_KINDS else None
    box_labels = {r.id: svc.box_label(r) for r in racks}
    common = {
        "module": mv, "low_stock": svc.tracks_low(mv), "tab": tab, "table_fields": table_fields,
        "pack_sizes": svc.has_pack_size(mv), "box_labels": box_labels, "sources": sources,
        "mouse_links": mouse_links, "plasmid_links": plasmid_links,
        "stock_targets": stock_targets, "order_module": order_module,
        "target_categories": _target_categories(mv.categories, stock_targets),
        "stock_links": _order_stock_links(session, row, items),
        "on_order": ({i: gettext("Already on order: %(orders)s", orders=gettext("; ").join(_on_order_text(o) for o in found[:3]))
                      for i, found in _open_orders_of(session, row, items).items()}
                     if row.kind in STOCK_KINDS else {}),
        "remembered": remembered,
        "derived_fields": svc.PRIMER_DERIVED if row.kind == "primers" else (),
        "text_cells": cell_text.text_cells_on(),
    }
    if only is not None:
        return {**common, "rows": rows, "sheet_rows": rows}
    lazy = len(rows) > LAZY_OVER
    reorder = (_reorder_payload(session, mv, items, request.args.get("reorder", ""))
               if row.kind == "orders" and request.args.get("reorder") else None)
    if row.kind in STOCK_TARGET_KINDS and request.args.get("from_order"):
        reorder = _from_order_payload(session, mv, request.args["from_order"],
                                      shared=request.args.get("shared") == "1")
    redraw_url = url_for("inventory.sheet_rows", key=key, rem=",".join(c for c, v in remembered["suggest"].items() if v),
                         cells=request.args.get("cells"))
    context = {
        **common,
        # rows: every row the sheet lists (the board's cards, the counts);
        # sheet_rows: those drawn in the table; stubs: the others (lazy).
        "rows": rows, "sheet_rows": rows[:FIRST_PAGE] if lazy else rows,
        "stubs": _row_stubs(mv, rows[FIRST_PAGE:], table_fields, box_labels, mouse_links, plasmid_links)
        if lazy else [],
        "rows_url": redraw_url if lazy else "",
        # Rows redrawn where they are after a batch change (data-table.js, BioSheets.redraw).
        "redraw_url": redraw_url,
        "racks": racks,
        "tab_counts": tab_counts, "listed_all": listed_all,
        "can_add_type": mv.has("tabs"),
        # What a new entry of each numbered type is named (the New dialog).
        "type_codes": svc.type_codes(session, mv) if mv.prefixes else {},
        "col_sig": format(zlib.crc32(layout.encode()), "x"),
        # A box another database lends this one is changed in its own.
        "manageable_racks": {r.id for r in racks if r.module_id_fk == row.id and access.can_edit_rack(r)},
        "lent_racks": _lenders(session, row, racks),
        "places": svc.places_in_use(session) if mv.has("storage") else [],
        "box_width": _box_width(racks),
        # The box grid's tiles come when the grid is first shown (grid_data):
        # a tile carries its item's whole dialog, megabytes on a long inventory.
        "grid_url": url_for("inventory.grid_data", key=key, type=request.args.get("type"),
                            ended=request.args.get("ended")) if mv.has("storage") else "",
        "rack_edits": {r.id: _rack_edit(r) for r in racks if r.module_id_fk == row.id and access.can_edit_rack(r)},
        "box_holders": _box_holders(session, row) if mv.has("storage") else [],
        "hidden_old": hidden_old, "show_ended": show_ended, "recent_days": RECENT_DAYS,
        "usernames": current_lab_usernames(session),
        "plasmid_options": plasmid_options,
        "next_number": svc.next_number(session, row.id),
        "reorder": reorder,
        "can_configure": access.can_configure(row), "is_admin": access.is_admin(),
        "spends": _spends(row), "spend_people": _spend_people(session, row),
        "vendor_details": _vendor_details(session, mv),
        "bulk_fields": bulk_fields(mv),
        "stored_at_field": svc.stored_at_field(mv),
        "terminal_statuses": sorted(svc.TERMINAL_STATUSES),
        "counts": {
            "all": len(items),
            "mine": sum(1 for i in items if i.owner == me),
            "lab": sum(1 for i in items if i.is_shared),
            "open": sum(1 for i in items if i.status in mv.open_statuses),
            "expired": sum(1 for r in rows if r["expiry"] == "expired"),
            "soon": sum(1 for r in rows if r["expiry"] == "soon"),
            "status": {st: sum(1 for i in items if (i.status or "").lower() == st.lower()) for st in mv.statuses},
        },
    }
    return context


def _row_stubs(mv, rows: list[dict], table_fields: list[dict], box_labels: dict, mouse_links: dict,
               plasmid_links: dict) -> list[dict]:
    """The rows the page does not draw, as the sheet's script reads one: its
    data-* (the chips), each sortable cell's value ("k", as the cell holds
    it: a box by its id) and the text a search looks in ("s", what the row
    shows and holds, lower-cased). The keys are the row's own (data-table.js).
    What the rows share (which column is which, the words for a status, a
    kind or a choice) is worked out once: a long inventory has thousands."""
    keys = ["name", "category", "status", "is_shared", "owner", "vendor", "catalog_number", "lot", "quantity",
            "low_at", "rack_id", "position", "location_note", "received_on", "expires_on"]
    keys += [f"attr_{f['key']}" for f in table_fields if f["type"] != "source"]
    several = {f"attr_{f['key']}" for f in table_fields if f["type"] == "multiselect"}
    field_of: dict[str, dict] = {}
    for f in table_fields:
        field_of.setdefault(f"attr_{f['key']}", f)
    open_statuses, statuses, categories = mv.open_statuses, set(mv.statuses), set(mv.categories)
    personal, lab = i18n.translate_value("Personal", ""), i18n.translate_value("Lab common", "")
    said: dict[tuple, str] = {}

    def say(how: str, value: str) -> str:
        """`value` in the page's words, as _tr ("tr"), as a kind ("kind")
        or as a source's colony ("source") reads it: each word worked out once."""
        key = (how, value)
        if key not in said:
            said[key] = (_tr(value) if how == "tr" else i18n.translate_value(value, mv.kind) if how == "kind"
                         else i18n.translate_value(value, ""))
        return said[key]

    groups: dict[tuple, str] = {}
    out = []
    for r in rows:
        item, payload, attrs = r["item"], r["payload"], r["attrs"]
        status = item.status or ""
        data = {
            "number": str(item.number), "mine": "true" if r["mine"] else "false",
            "shared": "true" if item.is_shared else "false",
            "open": "true" if item.status in open_statuses else "false", "status": status.lower(),
            "active": "false" if r["available"] is False else "true",
            "expired": "true" if r["expiry"] == "expired" else "false",
            "expiring": "true" if r["expiry"] == "soon" else "false",
        }
        if r["mouse_genotype"]:
            data["mouseGenotype"] = r["mouse_genotype"]
        sort = {}
        for k in keys:
            value = payload.get(k)
            if value in (None, "") or isinstance(value, (dict, list)):
                continue
            if k in several:
                value = str(value).split(",")[0].strip()    # the cell's first ticked choice
            sort[k] = str(value)
        # As data-table.js reads a drawn row (_rowText): its text, its data-*,
        # then each cell's value and, for a menu, the choice it shows.
        words = [str(item.number)]
        for f in table_fields:
            value = attrs.get(f["key"])
            if f["type"] == "multiselect" and value:
                words.append(", ".join(say("tr", v.strip()) for v in str(value).split(",") if v.strip()))
            elif f["type"] == "source" and isinstance(value, dict):
                tagged = mouse_links.get(str(value.get("ref", "")))
                if tagged and tagged.get("ear_tag"):
                    words.append(tagged["ear_tag"])
                words += [value.get("kind", ""), say("source", r["source_labels"].get(f["key"], "")),
                          str(value.get("ref", ""))]
            elif f["type"] == "plasmid" and value:
                plasmid = plasmid_links.get(str(value))
                if plasmid:
                    words.append(plasmid["name"] or f"#{plasmid['number']}")
        words += [str(item.id), *data.values()]
        for k, value in payload.items():
            if k.startswith("_") or k == "id" or not isinstance(value, (str, int, float)) or value == "":
                continue
            if k in several:
                continue    # ticked in a menu: its shown text, above
            words.append(str(value))
            field = field_of.get(k)
            if k == "status":
                words.append(say("tr", value) if value in statuses else str(value))
            elif k == "category":
                words.append(say("kind", value) if value in categories else str(value))
            elif field and field["type"] == "select":
                words.append(say("tr", value) if value in field["options"] else str(value))
        group = (item.is_shared, item.share_group_id)
        if group not in groups:
            groups[group] = project_groups.label(item.is_shared, item.share_group_id, personal=personal, lab=lab)
        words.append(groups[group])
        words.append(box_labels.get(item.rack_id_fk, ""))
        out.append({"id": item.id, "e": f"item-{item.id}", "d": data, "k": sort,
                    "s": " ".join(w for w in words if w).lower()})
    return out


def _same_thing(order: InventoryItem, stock: InventoryItem, source: InventoryModule) -> bool:
    """An order for this stock item: made from it with Order again, or the
    same catalog number (the same name when it has none)."""
    notes, made_from = order.notes or "", f"Reorder of {source.label} #{stock.number}"
    if notes.startswith(made_from) and not notes[len(made_from):len(made_from) + 1].isdigit():
        return True     # #1's, not #12's
    cat = (stock.catalog_number or "").strip().lower()
    if cat:
        return (order.catalog_number or "").strip().lower() == cat
    name = (stock.name or "").strip().lower()
    return bool(name) and (order.name or "").strip().lower() == name


def _open_orders_of(session, source: InventoryModule, stock: list[InventoryItem]) -> dict[int, list[InventoryItem]]:
    """Stock item id → the orders for it still open (requested, ordered)."""
    orders = _order_module(session)
    if orders is None or not stock:
        return {}
    omv = svc.view(orders)
    open_orders = list(session.scalars(select(InventoryItem).where(
        InventoryItem.module_id_fk == orders.id, InventoryItem.status.in_(omv.open_statuses))
        .order_by(InventoryItem.number.desc())))
    # As _same_thing, each order indexed by what it is matched on, rather
    # than every order tried against every stock item (a lab's thousands of
    # reagents against its open orders took most of the sheet's time).
    reorder_of = f"Reorder of {source.label} #"
    by_number, by_catalog, by_name = defaultdict(set), defaultdict(set), defaultdict(set)
    for n, order in enumerate(open_orders):
        notes = order.notes or ""
        if notes.startswith(reorder_of):
            rest = notes[len(reorder_of):]
            digits = len(rest) - len(rest.lstrip("0123456789"))
            by_number[rest[:digits]].add(n)
        by_catalog[(order.catalog_number or "").strip().lower()].add(n)
        by_name[(order.name or "").strip().lower()].add(n)
    found = {}
    for item in stock:
        hits = set(by_number.get(str(item.number), ()))
        cat, name = (item.catalog_number or "").strip().lower(), (item.name or "").strip().lower()
        if cat:
            hits |= by_catalog.get(cat, set())
        elif name:
            hits |= by_name.get(name, set())
        if hits:
            found[item.id] = [open_orders[n] for n in sorted(hits)]
    return found


def _on_order_text(order: InventoryItem) -> str:
    """"#14, ordered, asked for by sasha on 28 Sep"."""
    values = {"number": order.number, "status": _tr(order.status or "requested"),
              "who": order.owner or gettext("someone")}
    if order.created_at:
        return gettext("#%(number)s, %(status)s, asked for by %(who)s on %(day)s",
                       day=i18n.strftime(order.created_at, "%d %b"), **values)
    return gettext("#%(number)s, %(status)s, asked for by %(who)s", **values)


def _reorder_payload(session, mv, orders: list[InventoryItem], ref: str) -> dict | None:
    """A new order for something in stock ("reagents:12"), for the dialog
    to open with: what it is and who sells it, and how many, what it cost
    and which grant paid the last time it was ordered."""
    key, _, raw_id = ref.partition(":")
    source = svc.get_module(session, key)
    stock = session.get(InventoryItem, int(raw_id)) if raw_id.isdigit() else None
    if (source is None or source.kind not in STOCK_KINDS or not source.enabled or not lab.can_see(source)
            or stock is None or stock.module_id_fk != source.id):
        flash(gettext("That record is gone, so there is nothing to order again."), "warning")
        return None
    payload = {"owner": g.user.username, "status": mv.statuses[0] if mv.statuses else "", "is_shared": "0",
               "name": stock.name, "vendor": stock.vendor, "catalog_number": stock.catalog_number,
               "notes": f"Reorder of {source.label} #{stock.number}"}
    category = STOCK_CATEGORY[source.kind]
    if category in mv.categories or not mv.categories:
        payload["category"] = category

    def same(order: InventoryItem, column: str) -> bool:
        mine, theirs = (getattr(order, column) or "").strip().lower(), (getattr(stock, column) or "").strip().lower()
        return bool(mine) and mine == theirs

    stocked = f"{source.key}:{stock.number}"
    last = (next((o for o in orders if o.attrs_dict.get("stocked_as") == stocked), None)
            or next((o for o in orders if same(o, "catalog_number")), None)
            or next((o for o in orders if same(o, "name") and not stock.catalog_number), None))
    where = {"database": i18n.translate_value(source.label), "number": stock.number}
    hint = (gettext("Ordering %(name)s again from %(database)s #%(number)s.", name=stock.name, **where) if stock.name
            else gettext("Ordering it again from %(database)s #%(number)s.", **where))
    already = [o for o in orders if o.status in mv.open_statuses and _same_thing(o, stock, source)]
    if already:
        hint = _sentences(gettext("Already on order: %(orders)s. Save only if you need more.",
                                  orders=gettext("; ").join(_on_order_text(o) for o in already[:3])), hint)
        payload["_warn"] = True
    if last is not None:
        payload.update(quantity=last.quantity, unit=last.unit)
        attrs = last.attrs_dict
        payload.update({f"attr_{f['key']}": attrs[f["key"]] for f in mv.fields
                        if f["type"] != "source" and attrs.get(f["key"]) and f["key"] not in NOT_COPIED_ATTRS})
        hint = _sentences(hint, gettext("Quantity and the rest come from %(noun)s #%(number)s: check them.",
                                        noun=_tr(mv.item_noun), number=last.number))
    else:
        hint = _sentences(hint, gettext("Say how many to order."))
    payload["_hint"] = hint
    return payload


# ---------------------------------------------------------------------------
# Items
# ---------------------------------------------------------------------------


def _plasmid_options(session) -> list[tuple[int, str]]:
    """(number, name) of every plasmid, newest first, for a plasmid column's
    suggestions. None when the lab has no Plasmids database."""
    from .models import PlasmidRecord

    if not lab.request_features().get("plasmids", True):
        return []
    return [(n, name or "") for n, name in session.execute(
        select(PlasmidRecord.plasmid_id, PlasmidRecord.name).order_by(PlasmidRecord.plasmid_id.desc()).limit(2000))]


def several_values(value) -> list[str]:
    return [part.strip() for part in str(value or "").split(",") if part.strip()]


@bp.route("/<key>/items/save", methods=["POST"])
def save_item(key: str):
    """Create an item, or update one from the dialog (id in the form)."""
    with SessionLocal() as session:
        row = _module_or_404(session, key)
        mv = svc.view(row)
        item_id = request.form.get("id", "").strip()
        creating = not item_id.isdigit()
        if not creating:
            item = session.get(InventoryItem, int(item_id))
            if item is None or item.module_id_fk != row.id:
                abort(404)
            if not access.can_edit_item(item):
                return _done(key, error=access.reason_denied(item, noun=mv.item_noun))
        else:
            if (request.form.get("names") or "").strip() or (request.form.get("count") or "1").strip() != "1":
                return _create_many(session, row, mv, request.form)
            item = InventoryItem(module_id_fk=row.id, number=svc.next_number(session, row.id),
                                 owner=g.user.username, status=mv.statuses[0] if mv.statuses else "")
            session.add(item)
        status_was = "" if creating else item.status
        cost_was = None if creating else _cost_of(session, row, item)
        seq_was = "" if creating else item.attrs_dict.get("sequence", "")
        try:
            error, notes = _item_from_form(session, mv, item, request.form, creating=creating)
        except Refused as refused:
            session.rollback()
            return _done(key, error=str(refused))
        if error:
            # A position that can't be taken (another tube is there): nothing
            # is saved, and the dialog says why and keeps what was typed. It
            # used to save the record without its box and leave the dialog
            # open, so pressing Create again made a second one.
            session.rollback()
            return _done(key, error=gettext("Not saved: %(reason)s", reason=error))
        item.updated_at, item.updated_by = datetime.utcnow(), g.user.username
        if creating and row.kind in STOCK_TARGET_KINDS and request.form.get("from_order"):
            # Made from a received order's "Add to stock": the order now
            # points at this record, and is not offered for stock again.
            order, _ov = _order_for_stock(session, request.form["from_order"])
            if order is not None:
                session.flush()
                order_attrs = order.attrs_dict
                order_attrs["stocked_as"] = f"{row.key}:{item.number}"
                order.attrs = json.dumps(order_attrs)
        session.commit()
        notes += _limit_notes(session, row, item, cost_was, creating)
        notes += _same_primer_notes(session, row, item, seq_was, request.form.get("seen_sequence", ""))
        label = item.name or f"#{item.number}"
        for note in notes:
            flash(note, "warning")
        if not _wants_json() and _offers_stock(session, mv, item, status_was):
            flash(gettext("Saved %(name)s.", name=label), "success")
            return redirect(_back(key, offer=item.id))
        return _done(key, message=gettext("Saved %(name)s.", name=label))


def _same_primer_notes(session, row: InventoryModule, item: InventoryItem, seq_was="", seen="", skip=None) -> list:
    """already.saved_primer_notes, as Markup with links."""
    return already.saved_primer_notes(session, row, item, seq_was, seen, skip, html=True)


@bp.route("/<key>/same-sequence")
def same_sequence(key: str):
    """The line under a primer's Sequence as it is typed or pasted (#163):
    {"notes": [HTML, …]}, the primers this person may see with the same
    sequence, or its reverse complement; `id` is the record being edited,
    left out. Never blocks saving."""
    with SessionLocal() as session:
        row = svc.get_module(session, key)
        if row is None or not lab.can_see(row) or row.kind != "primers":
            abort(404)
        skip = {int(i) for i in request.args.getlist("id") if i.isdigit()}
        found = primer_records.same_sequence(session, request.args.get("q", ""), skip=skip)
        return jsonify({"notes": [str(n) for n in already.primer_notes(session, found, here=row, html=True)]})


MAX_AT_ONCE = 50

# Fields a batch of new items does not copy from the dialog as they are.
MANY_ONLY = ("id", "count", "names", "rack_id", "position")


@bp.route("/<key>/items/pair", methods=["POST"])
def add_primer_pair(key: str):
    """A primer pair in one go: "<name>-F" and "<name>-R", each with its own
    sequence and the other as its Pair, sharing everything else the dialog
    gave (use, target, box, owner). One batch; nothing is made if either
    is refused."""
    form = request.form
    with SessionLocal() as session:
        row = _module_or_404(session, key)
        mv = svc.view(row)
        if row.kind != "primers":
            abort(404)
        base = (form.get("name") or "").strip()[:190]
        seqs = {"F": svc.clean_sequence(form.get("forward")), "R": svc.clean_sequence(form.get("reverse"))}
        if not base:
            return _done(key, error=gettext("Give the pair a name, e.g. GAPDH qPCR."))
        if not seqs["F"] or not seqs["R"]:
            return _done(key, error=gettext("Paste both sequences, forward and reverse."))
        names = {end: f"{base}-{end}" for end in seqs}
        made = []
        try:
            with audit.batch(session, "create", f"add primer pair {base}"[:200], "inventory_items"):
                for end, mate in (("F", "R"), ("R", "F")):
                    fields = form.to_dict()
                    for gone in ("forward", "reverse", "names", "count"):
                        fields.pop(gone, None)
                    fields.update({"name": names[end], "attr_sequence": seqs[end],
                                   "attr_direction": "forward" if end == "F" else "reverse",
                                   "attr_pair": names[mate]})
                    item = InventoryItem(module_id_fk=row.id, number=svc.next_number(session, row.id),
                                         owner=g.user.username, status=mv.statuses[0] if mv.statuses else "")
                    session.add(item)
                    error, _notes = _item_from_form(session, mv, item, ImmutableMultiDict(fields), creating=True)
                    if error:
                        raise Refused(error)
                    item.updated_at, item.updated_by = datetime.utcnow(), g.user.username
                    session.flush()                     # so the reverse takes the next free cell
                    made.append(item)
        except Refused as refused:
            session.rollback()
            return _done(key, error=gettext("Not saved: %(reason)s", reason=refused))
        session.commit()
        for item, end in zip(made, ("forward", "reverse")):
            for note in _same_primer_notes(session, row, item, "", form.get(f"seen_{end}", "")):
                flash(note, "warning")
        return _done(key, message=gettext("Added %(forward)s (#%(f)s) and %(reverse)s (#%(r)s).",
                                          forward=names["F"], f=made[0].number, reverse=names["R"], r=made[1].number))


def _create_many(session, row: InventoryModule, mv, form):
    """How many > 1, or pasted names: identical items with consecutive
    numbers (one per pasted name, named after it), side by side in the
    chosen box from the given position, taking the next free cells. One
    batch, so Batch history can undo them; nothing is created when any of
    them would be refused."""
    key = row.key
    names = [x.strip()[:200] for x in (form.get("names") or "").splitlines() if x.strip()]
    if names:
        count = len(names)
        if count > MAX_AT_ONCE:
            return _done(key, error=gettext("Paste at most %(max)s names at a time (%(n)s given).",
                                            max=MAX_AT_ONCE, n=count))
    else:
        count = _int(form.get("count"), 0, -1, 10_000)
        if not 1 <= count <= MAX_AT_ONCE:
            return _done(key, error=gettext("Add between 1 and %(max)s %(nouns)s at a time.",
                                            max=MAX_AT_ONCE, nouns=_tr(mv.item_noun_plural)))

    rack, cells, pos = None, [], (form.get("position") or "").strip()
    rack_raw = (form.get("rack_id") or "").strip() if mv.has("storage") else ""
    if rack_raw:
        rack = session.get(InventoryRack, int(rack_raw)) if rack_raw.isdigit() else None
        if not svc.may_hold(rack, row.id):
            return _done(key, error=gettext("That box is not part of this inventory."))
        start = None
        if pos:
            start = positions.parse(pos, rack.naming, rack.rows, rack.cols)
            if start is None:
                return _done(key, error=gettext(
                    "“%(position)s” is not a position in %(box)s (%(first)s–%(last)s).", position=pos, box=rack.name,
                    first=positions.label(1, 1, rack.naming, rack.cols),
                    last=positions.label(rack.rows, rack.cols, rack.naming, rack.cols)))
        cells = svc.free_cells(session, rack, count, start)

    fresh = {k: v for k, v in form.items() if not k.endswith("_was") and k not in MANY_ONLY}
    number = svc.next_number(session, row.id)
    first_status = mv.statuses[0] if mv.statuses else ""
    created, notes = [], []
    try:
        with audit.batch(session, "create", f"New {mv.item_noun_plural} ×{count}", "inventory_items"):
            for i in range(count):
                item = InventoryItem(module_id_fk=row.id, number=number + i, owner=g.user.username, status=first_status)
                session.add(item)
                data = dict(fresh, name=names[i]) if names else fresh
                _, item_notes = _item_from_form(session, mv, item, data, creating=True)
                notes += [n for n in item_notes if n not in notes]
                if rack is not None:
                    item.rack_id_fk = rack.id
                    if i < len(cells):
                        item.rack_row, item.rack_col = cells[i]
                item.updated_at, item.updated_by = datetime.utcnow(), g.user.username
                created.append(item)
            session.flush()
    except Refused as refused:
        session.rollback()
        return _done(key, error=str(refused))
    session.commit()
    notes += _same_primer_notes(session, row, created[0], "", form.get("seen_sequence", ""),
                                skip={i.id for i in created})
    for note in notes:
        flash(note, "warning")
    first, last = created[0].number, created[-1].number
    if count == 1:
        made = (gettext("Created #%(number)s in %(box)s.", number=first, box=svc.box_label(rack)) if rack is not None
                else gettext("Created #%(number)s.", number=first))
    else:
        many = {"first": first, "last": last, "n": count, "nouns": _tr(mv.item_noun_plural)}
        made = (gettext("Created #%(first)s–#%(last)s (%(n)s %(nouns)s) in %(box)s.", box=svc.box_label(rack), **many)
                if rack is not None else gettext("Created #%(first)s–#%(last)s (%(n)s %(nouns)s).", **many))
    flash(made, "success")
    unplaced = created[len(cells):] if rack is not None else []
    if unplaced:
        labels = ", ".join(i.name or f"#{i.number}" for i in unplaced[:5]) + ("…" if len(unplaced) > 5 else "")
        room = {"box": rack.name, "room": len(cells), "count": count, "n": len(unplaced), "items": labels}
        if pos:
            return _done(key, error=gettext("%(box)s had room for %(room)s of %(count)s from %(position)s: %(n)s did not fit (%(items)s) and are in it without a position.",
                                            position=pos, **room))
        return _done(key, error=gettext("%(box)s had room for %(room)s of %(count)s: %(n)s did not fit (%(items)s) and are in it without a position.", **room))
    return _done(key)


@bp.route("/<key>/items/<int:item_id>/sequence")
def item_sequence(key: str, item_id: int):
    """The sequence and map of the plasmid a record names, to read but not
    edit: a virus's payload, a glycerol stock's plasmid. The plasmid's own
    page is where it is edited."""
    from .models import PlasmidRecord

    with SessionLocal() as session:
        module = _module_or_404(session, key)
        mv = svc.view(module)
        item = session.get(InventoryItem, item_id)
        if item is None or item.module_id_fk != module.id:
            abort(404)
        attrs = item.attrs_dict
        number = next((str(attrs.get(f["key"], "")).strip() for f in svc.plasmid_fields(mv)
                       if str(attrs.get(f["key"], "")).strip().isdigit()), "")
        plasmid = session.scalar(select(PlasmidRecord).where(PlasmidRecord.plasmid_id == int(number))) if number else None
        if plasmid is None or not (plasmid.full_sequence or ""):
            flash(gettext("%(name)s doesn’t name a plasmid with a sequence.", name=item.name or f"#{item.number}"), "info")
            return redirect(url_for("inventory.module", key=key, open=item.id))
        from . import primer_records
        return render_template(
            "inventory/sequence.html", key=key, m=mv, item=item,
            item_label=item.name or f"#{item.number}",
            plasmid={"row_id": plasmid.id, "number": plasmid.plasmid_id, "name": plasmid.name or "",
                     "length_bp": len(plasmid.full_sequence or ""), "is_circular": bool(plasmid.is_circular),
                     "url": url_for("plasmid_page", number=plasmid.plasmid_id),
                     # Find saved primers, as on the plasmid's page.
                     "can_scan": bool(primer_records.visible_primer_databases(session)),
                     "scan_url": url_for("plasmid_primer_sites", row_id=plasmid.id, all=1)})


@bp.route("/<key>/items/<int:item_id>/update", methods=["POST"])
def update_item(key: str, item_id: int):
    """Inline edit from the sheet; answers JSON (see _row_json)."""
    with SessionLocal() as session:
        row = _module_or_404(session, key)
        mv = svc.view(row)
        item = session.get(InventoryItem, item_id)
        if item is None or item.module_id_fk != row.id:
            return jsonify({"ok": False, "error": gettext("That record no longer exists.")}), 404
        if not access.can_edit_item(item):
            return jsonify({"ok": False, "error": access.reason_denied(item, noun=mv.item_noun)}), 403
        status_was = item.status
        cost_was = _cost_of(session, row, item)
        seq_was = item.attrs_dict.get("sequence", "")
        try:
            error, notes = _item_from_form(session, mv, item, request.form)
        except Refused as refused:
            session.rollback()
            return jsonify({"ok": False, "error": str(refused)}), refused.status
        if error:
            session.rollback()
            return jsonify({"ok": False, "error": error}), 409
        item.updated_at, item.updated_by = datetime.utcnow(), g.user.username
        session.commit()
        notes += _limit_notes(session, row, item, cost_was, False)
        notes += _same_primer_notes(session, row, item, seq_was)
        answer = _row_json(mv, item)
        if notes:
            # Markup (a note with links) goes as HTML, the rest as text.
            answer["notes"] = [{"html": str(n)} if hasattr(n, "__html__") else {"text": n} for n in notes]
        if _offers_stock(session, mv, item, status_was):
            answer["offer_stock"] = True
        return jsonify(answer)


@bp.route("/<key>/items/<int:item_id>/delete", methods=["POST"])
def delete_item(key: str, item_id: int):
    with SessionLocal() as session:
        row = _module_or_404(session, key)
        mv = svc.view(row)
        item = session.get(InventoryItem, item_id)
        if item is not None and item.module_id_fk == row.id:
            if not access.can_manage(item):
                return _done(key, error=_manage_denied(mv, item, "delete"))
            label = item.name or f"#{item.number}"
            session.delete(item)
            session.commit()
            return _done(key, message=gettext("Deleted %(name)s.", name=label))
    return _done(key)


# attrs that describe one physical item, not what it is: a copy starts
# without them.
NOT_COPIED_ATTRS = ("stocked_as", svc.ENDED_ATTR)


@bp.route("/<key>/items/<int:item_id>/duplicate", methods=["POST"])
def duplicate_item(key: str, item_id: int):
    """A copy for the next aliquot or re-order: same details, no position,
    owned by whoever made the copy."""
    with SessionLocal() as session:
        row = _module_or_404(session, key)
        item = session.get(InventoryItem, item_id)
        if item is None or item.module_id_fk != row.id:
            abort(404)
        attrs = {k: v for k, v in item.attrs_dict.items() if k not in NOT_COPIED_ATTRS}
        copy = InventoryItem(
            module_id_fk=row.id, number=svc.next_number(session, row.id), name=item.name,
            category=item.category, status=(svc.view(row).statuses or [""])[0], owner=g.user.username,
            is_shared=item.is_shared, share_group_id=item.share_group_id, quantity=item.quantity, unit=item.unit,
            low_at=item.low_at, pack_size=item.pack_size, vendor=item.vendor,
            catalog_number=item.catalog_number, lot="", attrs=json.dumps(attrs), notes=item.notes)
        session.add(copy)
        session.commit()
        return _done(key, message=gettext("Duplicated %(name)s as #%(number)s.",
                                          name=item.name or "#" + str(item.number), number=copy.number))


@bp.route("/<key>/items/<int:item_id>/place", methods=["POST"])
def place_item(key: str, item_id: int):
    """Move on the box grid; no rack unplaces. Dropping on an occupied cell
    swaps the two, but only when the moved item has a cell to give back:
    an unplaced item cannot push another out of its place."""
    with SessionLocal() as session:
        row = _module_or_404(session, key)
        mv = svc.view(row)
        item = session.get(InventoryItem, item_id)
        if item is None or item.module_id_fk != row.id:
            return jsonify({"ok": False, "error": gettext("That record no longer exists.")}), 404
        if not access.can_edit_item(item):
            return jsonify({"ok": False, "error": access.reason_denied(item, noun=mv.item_noun)}), 403
        rack_id = request.form.get("rack_id", "").strip()
        if not rack_id:
            item.rack_id_fk = item.rack_row = item.rack_col = None
            session.commit()
            return jsonify(_row_json(mv, item))
        rack = session.get(InventoryRack, int(rack_id)) if rack_id.isdigit() else None
        try:
            r, c = int(request.form.get("row", "")), int(request.form.get("col", ""))
        except ValueError:
            return jsonify({"ok": False, "error": gettext("Missing row or column.")}), 400
        if not svc.may_hold(rack, row.id) or not (1 <= r <= rack.rows and 1 <= c <= rack.cols):
            return jsonify({"ok": False, "error": gettext("That position is not in the box.")}), 400
        holder = session.scalar(select(InventoryItem).where(
            InventoryItem.rack_id_fk == rack.id, InventoryItem.rack_row == r,
            InventoryItem.rack_col == c, InventoryItem.id != item.id))
        if holder is not None:
            holder_label = holder.name or f"#{holder.number}"
            if holder.module_id_fk != row.id:
                # A tube of another database in a shared box moves from there.
                return jsonify({"ok": False, "error": gettext("That cell holds %(item)s from another database. Drop it on an empty cell.",
                                                              item=holder_label)}), 409
            if item.rack_id_fk is None or item.rack_row is None or item.rack_col is None:
                return jsonify({"ok": False, "error": gettext("That cell holds %(item)s. Drop it on an empty cell, or move %(item)s out first.", item=holder_label)}), 409
            if not access.can_edit_item(holder):
                return jsonify({"ok": False, "error": gettext("That cell holds %(item)s, which you may not move.",
                                                              item=holder_label)}), 403
            holder.rack_id_fk, holder.rack_row, holder.rack_col = item.rack_id_fk, item.rack_row, item.rack_col
        item.rack_id_fk, item.rack_row, item.rack_col = rack.id, r, c
        session.commit()
        return jsonify(_row_json(mv, item))


@bp.route("/<key>/items/<int:item_id>/status", methods=["POST"])
def set_status(key: str, item_id: int):
    """Board drag; answers JSON like an inline save."""
    with SessionLocal() as session:
        row = _module_or_404(session, key)
        mv = svc.view(row)
        item = session.get(InventoryItem, item_id)
        if item is None or item.module_id_fk != row.id:
            return jsonify({"ok": False, "error": gettext("That record no longer exists.")}), 404
        if not access.can_edit_item(item):
            return jsonify({"ok": False, "error": access.reason_denied(item, noun=mv.item_noun)}), 403
        status_was = item.status
        problem = svc.apply_status(mv, item, request.form.get("status"))
        if problem:
            session.rollback()
            return jsonify({"ok": False, "error": problem}), 400
        item.updated_at, item.updated_by = datetime.utcnow(), g.user.username
        session.commit()
        answer = _row_json(mv, item)
        if _offers_stock(session, mv, item, status_was):
            answer["offer_stock"] = True
        return jsonify(answer)


STOCK_KINDS = svc.RESTOCK_KINDS
# What "Add to stock" offers: those, and the lab's own lists (consumables).
STOCK_TARGET_KINDS = svc.ORDER_TARGET_KINDS
# The order category that belongs in each kind of stock, and back.
STOCK_CATEGORY = {"reagents": "reagent", "chemicals": "reagent", "antibodies": "antibody", "viruses": "virus"}


def _stock_targets(session) -> list[InventoryModule]:
    """The reagent, chemical, antibody and virus inventories, and the lab's
    own lists (consumables, equipment), this person can add an order to."""
    return [m for m in svc.list_modules(session) if m.kind in STOCK_TARGET_KINDS]


def _target_categories(categories: list[str], targets: list[InventoryModule]) -> dict[str, str]:
    """A lab's own list → the order categories its name says it holds
    ("Consumables" or "耗材" takes consumable orders), "|"-joined: where the
    offer to add a received order to stock points first."""
    found: dict[str, str] = {}
    for target in targets:
        if target.kind != "custom":
            continue
        name = (target.label or "").lower()
        said = [c for c in categories if c and any(w and w.lower() in name for w in (c, i18n.catalog("zh").get(c, "")))]
        if said:
            found[target.key] = "|".join(c.lower() for c in said)
    return found


def _order_stock_links(session, row: InventoryModule, items: list[InventoryItem]) -> dict[int, dict]:
    """Item id → the record on the other side of "To stock": on an order,
    the reagent it became ("stocked_as": "reagents:8"); on a reagent or
    antibody, the order it came from. Each with a label and a link that
    opens it."""
    links: dict[int, dict] = {}
    if row.kind == "orders":
        wanted: dict[tuple[str, int], int] = {}
        for item in items:
            key, _, number = (item.attrs_dict.get("stocked_as") or "").partition(":")
            if key and number.isdigit():
                wanted[(key, int(number))] = item.id
        modules = {m.key: m for m in svc.list_modules(session) if m.key in {k for k, _n in wanted}}
        for (key, number), order_id in wanted.items():
            target = modules.get(key)
            stock = target and session.scalar(select(InventoryItem).where(
                InventoryItem.module_id_fk == target.id, InventoryItem.number == number))
            if stock is not None:
                record = f"{i18n.translate_value(target.label)} #{number}"
                links[order_id] = {"label": record, "icon": "flask",
                                   "title": gettext("In stock as %(record)s: open it", record=record),
                                   "url": url_for("inventory.module", key=key, open=stock.id)}
    elif row.kind in STOCK_TARGET_KINDS:
        numbers = {item.number: item.id for item in items}
        for orders in (m for m in svc.list_modules(session) if m.kind == "orders"):
            for order in session.scalars(select(InventoryItem).where(
                    InventoryItem.module_id_fk == orders.id, InventoryItem.attrs.like('%"stocked_as"%'))):
                key, _, number = (order.attrs_dict.get("stocked_as") or "").partition(":")
                if key == row.key and number.isdigit() and int(number) in numbers:
                    record = f"{i18n.translate_value(orders.label)} #{order.number}"
                    links[numbers[int(number)]] = {
                        "label": record, "icon": "cart",
                        "title": gettext("Came from %(record)s: open the order", record=record),
                        "url": url_for("inventory.module", key=orders.key, open=order.id)}
    return links


def _order_module(session) -> InventoryModule | None:
    """Where "Order again" puts an order: the lab's orders, else one's own."""
    lab_orders = svc.first_of_kind(session, "orders")
    if lab_orders is not None and lab_orders.enabled and lab.can_see(lab_orders):
        return lab_orders
    return next((m for m in svc.list_modules(session) if m.kind == "orders"), None)


def _offers_stock(session, mv, item: InventoryItem, status_was: str) -> bool:
    """This save is what marked an order received, it is not in stock yet,
    and there is somewhere to put it: ask whether to add it."""
    return (mv.row.kind == "orders" and (item.status or "").lower() == "received"
            and (status_was or "").lower() != "received" and not item.attrs_dict.get("stocked_as")
            and access.can_edit_item(item) and bool(_stock_targets(session)))


@bp.route("/<key>/items/<int:item_id>/to-reagents", methods=["POST"])
def order_to_reagents(key: str, item_id: int):
    """A received order becomes a reagent (or antibody) in stock, once, with
    its vendor, catalogue number and quantity carried over."""
    target_key = request.form.get("target", "")
    with SessionLocal() as session:
        row = _module_or_404(session, key)
        mv = svc.view(row)
        order = session.get(InventoryItem, item_id)
        if order is None or order.module_id_fk != row.id or row.kind != "orders":
            return _done(key, error=gettext("That order no longer exists."))
        if not access.can_edit_item(order):
            return _done(key, error=access.reason_denied(order, noun="order"))
        if (order.status or "").lower() != "received":
            if order.name:
                return _done(key, error=gettext("Mark %(name)s received before adding it to stock.", name=order.name))
            return _done(key, error=gettext("Mark the order received before adding it to stock."))
        stocked = order.attrs_dict.get("stocked_as")
        if stocked:
            where = stocked.replace(":", " #")
            if order.name:
                return _done(key, error=gettext("%(name)s is already in stock (%(where)s).", name=order.name, where=where))
            return _done(key, error=gettext("That order is already in stock (%(where)s).", where=where))
        target = svc.get_module(session, target_key) if target_key else svc.first_of_kind(session, "reagents")
        if target is None or target.kind not in STOCK_TARGET_KINDS or not lab.can_see(target):
            return _done(key, error=gettext("Pick an inventory to add it to: reagents, chemicals, antibodies, viruses or a list of the lab's own."))
        tv = svc.view(target)
        attrs = order.attrs_dict
        draft = _stock_from_order(session, mv, tv, order, shared=request.form.get("shared") == "1")
        missing = [_tr(label) for k, label in tv.required_labels.items() if not _column_value(draft, k)]
        if missing:
            # The stock inventory needs things the order doesn't say (its
            # Configure → Needed for a new item): open its new-item dialog,
            # filled in from the order, and link the two when it is saved.
            flash(gettext("Fill in %(fields)s to add it to %(database)s.", fields=_and(missing),
                          database=i18n.translate_value(target.label)), "warning")
            return redirect(url_for("inventory.module", key=target.key, from_order=f"{key}:{order.id}",
                                    shared="1" if draft.is_shared else "0"))
        with audit.batch(session, "mixed", f"order #{order.number} to {target.label}", "inventory_items"):
            stock = draft
            stock.number = svc.next_number(session, target.id)
            session.add(stock)
            attrs["stocked_as"] = f"{target.key}:{stock.number}"
            order.attrs = json.dumps(attrs)
        session.commit()
        added = {"name": stock.name, "database": i18n.translate_value(target.label), "number": stock.number}
        flash(gettext("Added %(name)s to %(database)s as #%(number)s. Add where it is kept and when it expires.", **added)
              if tv.has("expiry") else
              gettext("Added %(name)s to %(database)s as #%(number)s. Add where it is kept.", **added), "success")
        # Its dialog opens there, for the details only the shelf knows.
        return redirect(url_for("inventory.module", key=target.key, open=stock.id))


def _stock_from_order(session, mv, tv, order: InventoryItem, shared: bool) -> InventoryItem:
    """A stock record (not yet added) made from a received order: what it
    is, who sells it, how much, lot, dates, and any column both have."""
    attrs = order.attrs_dict
    return InventoryItem(
        module_id_fk=tv.id, number=0, name=order.name,
        status=tv.statuses[0] if tv.statuses else "", owner=g.user.username,
        is_shared=shared, quantity=order.quantity, unit=order.unit,
        vendor=order.vendor, catalog_number=order.catalog_number, lot=order.lot,
        received_on=order.received_on or date.today(), expires_on=order.expires_on,
        # Columns both inventories have (a custom one added to each) come along.
        attrs=json.dumps({f["key"]: attrs[f["key"]] for f in tv.fields
                          if attrs.get(f["key"]) and f["key"] not in NOT_COPIED_ATTRS}),
        notes=f"From {mv.item_noun} #{order.number}" + (f". {order.notes}" if order.notes else ""))


def _order_for_stock(session, ref: str):
    """The received, not yet stocked order named by "orders:12" that this
    person may stock, with its inventory's view; else (None, None)."""
    key, _, raw = (ref or "").partition(":")
    source = svc.get_module(session, key)
    order = session.get(InventoryItem, int(raw)) if raw.isdigit() else None
    if (source is None or source.kind != "orders" or not lab.can_see(source) or order is None
            or order.module_id_fk != source.id or not access.can_edit_item(order)
            or (order.status or "").lower() != "received" or order.attrs_dict.get("stocked_as")):
        return None, None
    return order, svc.view(source)


def _from_order_payload(session, tv, ref: str, shared: bool) -> dict | None:
    order, mv = _order_for_stock(session, ref)
    if order is None:
        flash(gettext("That order can't be added to stock (it's gone, not received, or already in stock)."), "warning")
        return None
    payload = _item_payload(tv, _stock_from_order(session, mv, tv, order, shared))
    payload.pop("id", None)
    payload.update(from_order=ref, _hint=gettext(
        "Adding %(noun)s #%(number)s to %(database)s: fill in what is starred, then Create.",
        noun=_tr(mv.item_noun), number=order.number, database=i18n.translate_value(tv.row.label)))
    return payload


# ---------------------------------------------------------------------------
# Batch actions on ticked rows
# ---------------------------------------------------------------------------


BULK_ACTIONS = {
    # action: who may (what it did is said by _bulk_message)
    "status": "edit",
    "rack": "edit",
    "owner": "manage",
    "shared": "manage",
    "field": "edit",
    "split_notes": "edit",
    "delete": "manage",
}

# Built-in columns "Set field" offers, and the feature each needs.
BULK_FIELD_NEEDS = {"vendor": "supplier", "catalog_number": "supplier", "lot": "supplier", "quantity": "quantity",
                    "unit": "quantity", "received_on": "received", "expires_on": "expiry", "location_note": "storage"}


def bulk_fields(mv) -> list[dict]:
    """What the bulk bar's "Set field" can set on the ticked rows: the
    built-in columns this database uses and every custom one, as the form
    field the item dialog posts."""
    out = [{"name": "category", "label": mv.category_label, "type": "text", "options": mv.categories}]
    labels = {"vendor": "Vendor", "catalog_number": "Catalog number", "lot": "Lot", "quantity": "Quantity",
              "unit": "Unit", "received_on": "Received", "expires_on": "Expires", "location_note": "Location"}
    for name, label in labels.items():
        if mv.has(BULK_FIELD_NEEDS[name]):
            out.append({"name": name, "label": label, "type": "date" if name.endswith("_on") else "text", "options": []})
        if name == "unit" and svc.has_pack_size(mv):
            out.append({"name": "pack_size", "label": "Pack size", "type": "text", "options": []})
    derived = svc.PRIMER_DERIVED if mv.row.kind == "primers" else ()
    for field in mv.fields:
        if field["key"] in derived:
            continue
        # A source is two values — which colony, and the ID in it — so the
        # bar shows a second box for it (see `bulk`, which pairs them up).
        out.append({"name": f"attr_{field['key']}", "label": field["label"],
                    "type": field["type"], "options": field.get("options") or []})
    out.append({"name": "notes", "label": "Notes", "type": "text", "options": []})
    return out


def _bulk_value(field: dict, value: str, form) -> dict:
    """What the item form would have sent for this one column. A source
    needs both halves — the colony it came from and the ID in it — so the
    bar's own "from" box is carried across with the value."""
    if field["type"] != "source":
        return {field["name"]: value}
    return {f"{field['name']}_kind": (form.get("source_kind") or "").strip(),
            f"{field['name']}_ref": value}


def _bulk_message(action: str, n: int, noun: str, field: str = "") -> str:
    """What a batch action did, as one sentence."""
    if action == "status":
        return gettext("Set the status of %(n)s %(noun)s.", n=n, noun=noun)
    if action == "rack":
        return gettext("Moved %(n)s %(noun)s.", n=n, noun=noun)
    if action == "owner":
        return gettext("Changed the owner of %(n)s %(noun)s.", n=n, noun=noun)
    if action == "shared":
        return gettext("Changed who can edit %(n)s %(noun)s.", n=n, noun=noun)
    if action == "field":
        return gettext("Set %(field)s on %(n)s %(noun)s.", field=field, n=n, noun=noun)
    if action == "split_notes":
        return gettext("Moved what the notes said into its columns on %(n)s %(noun)s.", n=n, noun=noun)
    return gettext("Deleted %(n)s %(noun)s.", n=n, noun=noun)


@bp.route("/<key>/items/bulk", methods=["POST"])
def bulk(key: str):
    """Set status, move to a box, set owner, personal / lab common, delete.
    One batch, so it can be undone; rows the user may not change are
    skipped and counted."""
    action = request.form.get("action", "")
    value = (request.form.get("value") or "").strip()
    if action == "rack" and value == "unplace":     # the Move picker's "Unplace"
        value = ""
    ids = [int(i) for i in request.form.getlist("selected_ids") if i.isdigit()]
    with SessionLocal() as session:
        row = _module_or_404(session, key)
        mv = svc.view(row)
        if action not in BULK_ACTIONS:
            return _done(key, error=gettext("Pick what to do with them."))
        share_group = project_groups.parse(value)[1] if action == "shared" else None
        if share_group is not None and not project_groups.may_share_with(share_group):
            return _done(key, error=project_groups.refusal(share_group))
        items = list(session.scalars(select(InventoryItem).where(
            InventoryItem.module_id_fk == row.id, InventoryItem.id.in_(ids)).order_by(InventoryItem.number)))
        if not items:
            return _done(key, error=gettext("No %(nouns)s selected.", nouns=_tr(mv.item_noun_plural)))
        rack = None
        if action == "status" and mv.statuses and svc.match_status(mv, value) is None:
            return _done(key, error=gettext("“%(value)s” is not a status here.", value=value))
        if action == "owner" and not value:
            return _done(key, error=gettext("Type whose they should be."))
        if action == "rack" and value:
            rack = session.get(InventoryRack, int(value)) if value.isdigit() else None
            if not svc.may_hold(rack, row.id):
                return _done(key, error=gettext("That box is not part of this inventory."))
        field = None
        if action == "field":
            field = next((f for f in bulk_fields(mv) if f["name"] == request.form.get("field")), None)
            if field is None:
                return _done(key, error=gettext("Pick the column to set."))
            if not value.strip() and request.form.get("clear") != "1":
                return _done(key, error=gettext("Type what to set %(field)s to. (To empty it on those rows, leave it blank and confirm.)", field=_tr(field["label"])))
        need = BULK_ACTIONS[action]
        members = stewardship.lab_members(session) if action == "owner" else set()
        if action == "owner" and value[:80] not in members:
            return _done(key, error=stewardship.batch_owner_refused(members, value[:80]))
        unsplit = 0
        notes: list[str] = []
        no_column: list[str] = []

        def apply(item):
            nonlocal unsplit
            if action == "delete":
                session.delete(item)
                return None
            if action == "status":
                svc.apply_status(mv, item, value)
            elif action == "owner":
                refused = stewardship.change_owner(session, item, value[:80], mv.item_noun, item.name, members)
                if refused:
                    return refused
            elif action == "shared":
                project_groups.apply(item, value)
            elif action == "field":
                # Through the dialog's own checks (a number column takes
                # numbers, a date a date), one column only.
                kept = {c.key: getattr(item, c.key) for c in InventoryItem.__table__.columns}
                try:
                    # What the save wants to say — a source that names no
                    # mouse in the colony — is worth hearing once here too,
                    # not thirty times.
                    _problem, said = _item_from_form(
                        session, mv, item, ImmutableMultiDict(_bulk_value(field, value, request.form)))
                    notes.extend(n for n in said if n not in notes)
                except Refused as problem:
                    for column, old in kept.items():     # this one stays as it was
                        setattr(item, column, old)
                    return str(problem)
            elif action == "split_notes":
                moved, left, unknown = svc.split_notes(mv, item)
                no_column.extend(h for h in unknown if h not in no_column)
                if not moved:
                    unsplit += 1
                    return bulk_actions.UNCHANGED
                attrs = item.attrs_dict
                for column, found in moved.items():
                    if column == "category":
                        item.category = found
                    else:
                        attrs[column] = found
                item.attrs = json.dumps(attrs)
                item.notes = left
            elif action == "rack":
                if rack is None:
                    item.rack_id_fk = item.rack_row = item.rack_col = None
                elif item.rack_id_fk != rack.id:
                    cell = svc.free_cell(session, rack)
                    item.rack_id_fk = rack.id
                    item.rack_row, item.rack_col = cell if cell else (None, None)
                    if cell is None:
                        notes.append(gettext("%(box)s is full: %(item)s is in it without a position.",
                                             box=rack.name, item=item.name or "#" + str(item.number)))
                    session.flush()  # the next item sees this cell as taken
            item.updated_at, item.updated_by = datetime.utcnow(), g.user.username
            return None

        result = bulk_actions.run(session, items, apply, may_edit=access.can_edit_item if need == "edit" else access.can_manage,
                          action="delete" if action == "delete" else "update",
                          what=f"{action} ×{len(items)} {mv.item_noun_plural}", table="inventory_items")
        done, skipped, refused = result.changed, result.skipped, result.blocked
        noun = _tr(mv.item_noun if done == 1 else mv.item_noun_plural)
        item_ids = [item.id for item in items]
        session.commit()
        # The type tabs' counts, when the batch changed them (a delete, a
        # new Type): the page shows them without coming back.
        tabs = None
        if _wants_json() and (action == "delete" or (field and field["name"] == "category")):
            chosen = _chosen(session, row, mv, None)
            tabs = {"all": chosen["listed_all"], **chosen["tab_counts"]}
    message = _bulk_message(action, done, noun, _tr(field["label"]) if field else "")
    # Asked from the page (selection-bar.js, a form marked
    # data-selection-inplace): the answer in words, and the page redraws
    # the ticked rows where they are rather than coming back from the top.
    said: list[tuple[str, str]] = []
    if refused:
        said.append((gettext("Not set on %(n)s: %(reason)s", n=len(refused), reason=refused[0]), "error"))
    if skipped:
        message = _sentences(message, gettext("%(n)s left alone: only their owner or an admin can do that.", n=skipped)
                             if need == "manage" else gettext("%(n)s belong to someone else and were left alone.", n=skipped))
    if unsplit and not done:
        message = ngettext("%(num)s had nothing in its notes for a column.",
                           "%(num)s had nothing in their notes for a column.", unsplit)
    elif unsplit:
        message = _sentences(message, ngettext("%(num)s had nothing in its notes for a column.",
                                               "%(num)s had nothing in their notes for a column.", unsplit))
    if no_column:
        notes.append(gettext("No column is called %(names)s, so those stay in the notes: add them in Configure and split again.",
                             names=gettext(", ").join(f"“{h}”" for h in no_column[:6])))
    said.extend((note, "info") for note in notes[:5])
    if _wants_json():
        return jsonify({"ok": bool(done), "message": message, "said": [{"text": text, "kind": kind} for text, kind in said],
                        "ids": item_ids, "tabs": tabs})
    for text, kind in said:
        flash(text, kind)
    if not done:
        return _done(key, error=message)
    return _done(key, message=message)


# ---------------------------------------------------------------------------
# Boxes and shelves
# ---------------------------------------------------------------------------


@bp.route("/<key>/racks/save", methods=["POST"])
def save_rack(key: str):
    form = request.form
    with SessionLocal() as session:
        row = _module_or_404(session, key)
        mv = svc.view(row)
        rack_id = form.get("id", "").strip()
        rack = session.get(InventoryRack, int(rack_id)) if rack_id.isdigit() else None
        if rack is not None and rack.module_id_fk != row.id:
            abort(404)
        if rack is not None and not access.can_edit_rack(rack):
            flash(gettext("Only %(who)s or an admin can change %(box)s.", who=rack.created_by, box=rack.name)
                  if rack.created_by else gettext("Only an admin can change %(box)s.", box=rack.name), "error")
            return redirect(url_for("inventory.module", key=key))
        rows = _int(form.get("rows"), rack.rows if rack else 9, 1, 26)
        cols = _int(form.get("cols"), rack.cols if rack else 9, 1, 40)
        # A new layout that renames the places of items in the box, or leaves
        # some out, says whether each keeps its name or its cell (app/rack_layout.py).
        change, refused = rack_layout.check(session, rack_layout.kind("inventory_box"), rack,
                                            rack_layout.Layout(rows, cols, rack_layout.form_naming(form, rack)),
                                            form.get(rack_layout.FIELD))
        if refused:
            flash(refused, "error")
            return redirect(url_for("inventory.module", key=key))
        count = _int(form.get("count"), 1, 1, MAX_BOXES_AT_ONCE) if rack is None else 1
        if count > 1:
            return _create_boxes(session, row, mv, form, rows, cols, count)
        if rack is None:
            rack = InventoryRack(module_id_fk=row.id, created_by=g.user.username)
            session.add(rack)
        if "also_holds_sent" in form:
            refused = _share_box(session, row, rack, form.getlist("also_holds"))
            if refused:
                session.rollback()
                flash(refused, "error")
                return redirect(url_for("inventory.module", key=key))
        with rack_layout.batch(session, change):
            rack.name = (form.get("name") or "").strip()[:120] or "Box"
            rack.kind = (form.get("kind") or "box").strip()[:40]
            if "place" in form:   # where it is kept; what is in it goes along
                rack.place = (form.get("place") or "").strip()[:120]
            if "stored_at" in form:
                stored_at = form.get("stored_at", "").strip()[:40]
                moved = rack.id is not None and stored_at != (rack.stored_at or "")
                rack.stored_at = stored_at
                if moved:  # the box went somewhere else, and its tubes with it
                    for item in session.scalars(select(InventoryItem).where(InventoryItem.rack_id_fk == rack.id)):
                        svc.follow_box(session, item)
            rack.rows, rack.cols = rows, cols
            rack.naming = json.dumps(rack_layout.form_naming(form, rack))
            rack_layout.apply(session, change)
        session.commit()
        flash(gettext("Saved %(name)s.", name=rack.name) + rack_layout.outcome(change), "success")
    return redirect(url_for("inventory.module", key=key))


MAX_BOXES_AT_ONCE = 50


def _share_box(session, row, rack, chosen) -> str | None:
    """Set the other databases a box also holds, from those the person may
    pick (any they don't see stays as it was). A database whose entries are
    still in the box keeps it: why not, in words, or None."""
    offered = {d["id"] for d in _box_holders(session, row)}
    before = svc.also_holds(rack)
    wanted = {int(v) for v in chosen if str(v).isdigit()} & offered
    kept = [m for m in before if m not in offered or m in wanted] + sorted(wanted - set(before))
    dropped = set(before) - set(kept)
    if rack.id is not None and dropped:
        left = session.scalars(select(InventoryModule).where(InventoryModule.id.in_(dropped), InventoryModule.id.in_(
            select(InventoryItem.module_id_fk).where(InventoryItem.rack_id_fk == rack.id)))).all()
        if left:
            return gettext("Not saved: %(databases)s still have entries in %(box)s. Move them out of it first.",
                           databases=gettext(", ").join(_tr(m.label) for m in left), box=rack.name)
    rack.also_holds = json.dumps(kept) if kept else ""
    return None


def _create_boxes(session, row, mv, form, rows: int, cols: int, count: int):
    """Several boxes alike at once ("Tower A" × 13 → Tower A 1 … Tower A 13),
    numbered on from any already named so."""
    base = (form.get("name") or "").strip()[:110] or "Box"
    taken = set(session.scalars(select(InventoryRack.name).where(InventoryRack.module_id_fk == row.id)))
    naming = json.dumps(positions.scheme_from_form(form))
    offered = {d["id"] for d in _box_holders(session, row)}
    shared = sorted({int(v) for v in form.getlist("also_holds") if str(v).isdigit()} & offered)
    also = json.dumps(shared) if shared else ""
    made, n = [], 1
    while len(made) < count:
        name = f"{base} {n}"
        n += 1
        if name in taken:
            continue
        session.add(InventoryRack(module_id_fk=row.id, created_by=g.user.username, name=name,
                                  kind=(form.get("kind") or "box").strip()[:40], rows=rows, cols=cols, naming=naming,
                                  stored_at=(form.get("stored_at") or "").strip()[:40],
                                  place=(form.get("place") or "").strip()[:120], also_holds=also))
        made.append(name)
    session.commit()
    flash(ngettext("Made %(num)s box: %(first)s to %(last)s.", "Made %(num)s boxes: %(first)s to %(last)s.", count,
                   first=made[0], last=made[-1]), "success")
    return redirect(url_for("inventory.module", key=row.key))


@bp.route("/<key>/racks/<int:rack_id>/delete", methods=["POST"])
def delete_rack(key: str, rack_id: int):
    with SessionLocal() as session:
        row = _module_or_404(session, key)
        rack = session.get(InventoryRack, rack_id)
        if rack is not None and rack.module_id_fk == row.id:
            if not access.can_edit_rack(rack):
                flash(gettext("Only %(who)s or an admin can delete %(box)s.", who=rack.created_by, box=rack.name)
                      if rack.created_by else gettext("Only an admin can delete %(box)s.", box=rack.name), "error")
                return redirect(url_for("inventory.module", key=key))
            with audit.batch(session, "mixed", f"delete box {rack.name}", "inventory_racks"):
                for item in session.scalars(select(InventoryItem).where(InventoryItem.rack_id_fk == rack.id)):
                    item.rack_id_fk = item.rack_row = item.rack_col = None
                session.flush()
                name = rack.name
                session.delete(rack)
            session.commit()
            flash(gettext("Deleted %(name)s. What was in it is now unplaced.", name=name), "success")
    return redirect(url_for("inventory.module", key=key))


# ---------------------------------------------------------------------------
# Configure: rename, features, columns, delete
# ---------------------------------------------------------------------------


ICON_CHOICES = ["vial", "vials", "flask", "flask-vial", "antibody", "cart", "box", "dna", "plasmid",
                "snowflake", "microscope", "syringe", "droplet", "bacterium", "virus", "seedling",
                "list", "tag", "archive", "file"]


def _fields_from_form(form, categories: list[str] | None = None, renamed: dict | None = None) -> list[dict]:
    """The Columns table; every column gets a key of its own, even two new
    ones with the same name. A column's "Used for" keeps the types it names
    in the list's own spelling, following a type renamed in the same save
    (`renamed`: {old: new}); one that isn't a type is dropped."""
    from .organism_service import slugify

    fields, used = [], set()
    for i in range(_int(form.get("field_count"), 0, 0, 200)):
        flabel = (form.get(f"field_{i}_label") or "").strip()
        if not flabel or form.get(f"field_{i}_remove"):
            continue
        base = (form.get(f"field_{i}_key") or "").strip()
        if not base:
            slug = slugify(flabel)
            base = slug if slug != "organism" or flabel.lower() == "organism" else f"field_{i}"
        key, n = base, 2
        while key in used:
            key, n = f"{base}_{n}", n + 1
        used.add(key)
        fields.append({
            "key": key, "label": flabel, "type": form.get(f"field_{i}_type") or "text",
            "options": [o.strip() for o in (form.get(f"field_{i}_options") or "").split(",") if o.strip()],
            "icon": form.get(f"field_{i}_icon") or "",
            "width": _int(form.get(f"field_{i}_width"), 130, 60, 400),
            "in_table": form.get(f"field_{i}_in_table") == "1",
            "types": _used_for(form.get(f"field_{i}_types") or "", categories or [], renamed or {}),
        })
    return fields


def _used_for(raw: str, categories: list[str], renamed: dict) -> list[str]:
    known = {c.casefold(): c for c in categories}
    out = []
    for typed in raw.split(","):
        typed = typed.strip()
        typed = renamed.get(typed, typed)
        found = known.get(typed.casefold())
        if found and found not in out:
            out.append(found)
    # Every type named is the same as none: used for all.
    return [] if len(out) == len(categories) else out


@bp.route("/<key>/renumber", methods=["GET", "POST"])
def renumber(key: str):
    """Give every item a new #, by one of its columns or the number in its
    name (app/inventory_renumber.py): a preview of each change, then one
    batch, undone as one."""
    from . import inventory_renumber as rn
    by = (request.values.get("by") or rn.NAME_NUMBER).strip()
    order = (request.values.get("order") or "ascending").strip()
    with SessionLocal() as session:
        row = _module_or_404(session, key)
        if not access.can_configure(row):
            flash(gettext("Only an admin, or whoever created %(name)s, can renumber it.",
                          name=i18n.translate_value(row.label)), "error")
            return redirect(url_for("inventory.module", key=key))
        plan = rn.plan(session, row, by, order)
        locked = rn.locked_mentions(session, row, plan.mapping) if plan.moves else []
        if request.method == "GET":
            return render_template("inventory/renumber.html", module=row, plan=plan, columns=rn.columns(row), by=by,
                                   order=order, locked=locked, choose="by" not in request.args)
        if plan.problems:
            for problem in plan.problems:
                flash(problem, "error")
            return redirect(url_for("inventory.renumber", key=key, by=by, order=order))
        mv = svc.view(row)
        with audit.batch(session, "update", f"renumber {row.label} by {by}", "inventory_items"):
            changed = rn.apply(session, row, plan)
        session.commit()
        flash(ngettext("Renumbered %(num)s %(noun)s. Batch history can undo it.",
                       "Renumbered %(num)s %(nouns)s. Batch history can undo it.", changed,
                       noun=_tr(mv.item_noun), nouns=_tr(mv.item_noun_plural)), "success")
        for warning in renumber_warnings(locked):
            flash(warning, "warning")
        return redirect(url_for("inventory.module", key=key))


def renumber_warnings(locked: list[str]) -> list[str]:
    """What a renumber leaves with the old numbers."""
    out = [gettext("Labels printed before show the old numbers; their QR codes still open the right items.")]
    if locked:
        out.append(gettext("Signed pages keep the old numbers in their links: %(pages)s.", pages=", ".join(locked[:10])
                           + ("…" if len(locked) > 10 else "")))
    return out


@bp.route("/<key>/configure", methods=["GET", "POST"])
def configure(key: str):
    with SessionLocal() as session:
        row = _module_or_404(session, key)
        if not access.can_configure(row):
            flash(gettext("Only an admin, or whoever created %(name)s, can configure it.",
                          name=i18n.translate_value(row.label)), "error")
            return redirect(url_for("inventory.module", key=key))
        if request.method == "POST":
            form = request.form
            label = (form.get("label") or "").strip()
            if not label:
                flash(gettext("An inventory needs a name."), "error")
                return redirect(url_for("inventory.configure", key=key))
            clash = database_keys.name_clash(session, label[:120], "inventory", row)
            if clash and label[:120].casefold() != (row.label or "").casefold():
                flash(gettext("There is already a database called %(name)s; give this one a name of its own.",
                              name=clash), "error")
                return redirect(url_for("inventory.configure", key=key))
            row.label = label[:120]
            row.blurb = (form.get("blurb") or "").strip()
            row.item_noun = (form.get("item_noun") or "item").strip()[:60]
            row.item_noun_plural = (form.get("item_noun_plural") or row.item_noun + "s").strip()[:60]
            if form.get("icon") in ICON_CHOICES:
                row.icon = form["icon"]
            row.enabled = "1" in form.getlist("enabled")
            lines = lambda name: [x.strip() for x in (form.get(name) or "").replace(",", "\n").split("\n") if x.strip()]
            choices, plans, choice_rows = {}, {}, {}
            for name, (column, limit) in svc.CHOICE_COLUMNS.items():
                rows = choice_rows[name] = _choice_rows(form, name, limit)
                if rows is None:  # an older form: a plain list, nothing relabelled
                    choices[name] = lines(name)
                    continue
                plan = svc.plan_choices(rows, svc.choice_counts(session, row.id, column))
                choices[name], plans[column] = plan.values, plan
            prefixes = _prefixes_from(choice_rows.get("categories"), choices["categories"],
                                      presets.normalise_settings(row.settings)["prefixes"])
            prefix_problems = presets.prefix_problems(prefixes)
            if prefix_problems:
                session.rollback()
                flash(gettext("Not saved: %(reason)s", reason=_sentences(*prefix_problems)), "error")
                return redirect(url_for("inventory.configure", key=key))
            problems = [(column, old) for column, plan in plans.items() for old in plan.problems]
            if problems:
                session.rollback()
                counts = {column: svc.choice_counts(session, row.id, column) for column, _ in problems}
                mv = svc.view(row)
                flash(gettext("Not saved: %(reason)s", reason=_sentences(*(
                    ngettext("%(items)s still has the %(column)s “%(value)s”. Pick what it should become, or keep it.",
                             "%(items)s still have the %(column)s “%(value)s”. Pick what they should become, or keep it.",
                             counts[column][old], items=_n(counts[column][old], mv), value=old,
                             column=gettext("status") if column == "status" else _tr(mv.category_label).lower())
                    for column, old in problems))), "error")
                return redirect(url_for("inventory.configure", key=key))
            settings = json.dumps(presets.normalise_settings({
                "features": form.getlist("features"),
                "category_label": (form.get("category_label") or "Category").strip(),
                "categories": choices["categories"], "prefixes": prefixes, "statuses": choices["statuses"],
                "resistances": _resistances_from(choice_rows.get("categories"), choices["categories"],
                                                 presets.normalise_settings(row.settings)["resistances"],
                                                 svc.view(row).resistances),
                "fields": _fields_from_form(form, choices["categories"],
                                            {old: new for old, (new, _how) in plans["category"].relabel.items()}
                                            if "category" in plans else {}),
                # An older form without the Required card keeps what was chosen.
                "required": (form.getlist("required") if "required_sent" in form
                             else presets.normalise_settings(row.settings)["required"]),
            }))
            category_label = presets.normalise_settings(settings)["category_label"]
            changes, said = [], []   # for Batch history (kept in English), and for the message
            for column, plan in plans.items():
                counts = svc.choice_counts(session, row.id, column)
                what = "status" if column == "status" else category_label.lower()
                shown = gettext("status") if column == "status" else _tr(category_label).lower()
                for old, (new, how) in plan.relabel.items():
                    if counts.get(old):
                        verb = "Rename" if how == "rename" else "Replace"
                        changes.append(f"{verb} {what} ‘{old}’ → ‘{new}’ ({counts[old]} "
                                       f"{row.item_noun if counts[old] == 1 else row.item_noun_plural})")
                        relabel = {"column": shown, "old": old, "new": new, "items": _n(counts[old], row)}
                        said.append(gettext("Rename %(column)s ‘%(old)s’ → ‘%(new)s’ (%(items)s)", **relabel)
                                    if how == "rename" else
                                    gettext("Replace %(column)s ‘%(old)s’ → ‘%(new)s’ (%(items)s)", **relabel))
            if changes:
                # One batch with the new settings, so Batch history puts the
                # list and the items back together.
                with audit.batch(session, "update", "; ".join(changes), "inventory_items"):
                    row.settings = settings
                    for column, plan in plans.items():
                        svc.relabel_items(session, row.id, column, plan.relabel)
            else:
                row.settings = settings
            moved = database_keys.rekey(session, "inventory", row)    # its address follows its name
            session.commit()
            flash(_sentences(gettext("Saved %(name)s.", name=row.label),
                             gettext("%(changes)s.", changes=gettext("; ").join(said)) if said else "",
                             gettext("Its address is now /inventory/%(key)s; links to the old one still work.", key=moved)
                             if moved else ""),
                  "success")
            return redirect(url_for("inventory.module", key=row.key))
        mv = svc.view(row)
        return render_template("inventory/configure.html", module=mv, features=presets.FEATURES,
                               field_types=presets.FIELD_TYPES, icons=ICON_CHOICES,
                               status_counts=svc.choice_counts(session, row.id, "status"),
                               category_counts=svc.choice_counts(session, row.id, "category"),
                               item_count=len(list(session.scalars(select(InventoryItem.id).where(InventoryItem.module_id_fk == row.id)))))


@bp.route("/<key>/types/add", methods=["POST"])
def add_type(key: str):
    """A new type from the + at the end of the type tabs: anyone who uses
    the database may add one (renaming or removing one is Configure's, as
    that changes entries). It goes last in the list, with no columns of its
    own yet: its tab shows the columns used for every type."""
    name = " ".join((request.form.get("name") or "").split())[:80]
    with SessionLocal() as session:
        row = _module_or_404(session, key)
        mv = svc.view(row)
        if not mv.has("tabs"):
            return _done(key, error=gettext("%(name)s has no type tabs.", name=_tr(row.label)))
        if not name:
            return _done(key, error=gettext("Type the name of the new %(label)s.", label=_tr(mv.category_label).lower()))
        found = mv.tab(name)
        if found:
            flash(gettext("%(type)s is already one of them.", type=_tr(found)), "info")
            return redirect(url_for("inventory.module", key=row.key, type=found))
        prefix = presets.clean_prefix(request.form.get("prefix"))
        prefixes = {**mv.prefixes, **({name: prefix} if prefix else {})}
        problems = presets.prefix_problems(prefixes)
        if problems:
            return _done(key, error=gettext("Not saved: %(reason)s", reason=_sentences(*problems)))
        settings = presets.load(row.settings)
        settings["categories"] = [*mv.categories, name]
        settings["prefixes"] = prefixes
        row.settings = json.dumps(settings)
        session.commit()
        flash(gettext("Added %(type)s. Its tab shows the columns every type has; Configure can give it columns of its own.", type=name), "success")
        return redirect(url_for("inventory.module", key=row.key, type=name))


@bp.route("/<key>/types/prefix", methods=["POST"])
def type_prefix(key: str):
    """One type's prefix, as Configure's Prefix column sets it (an
    assistant's inventory_type sends this): its entries left without a name
    are numbered after it, from one past the highest already there; an
    empty one stops numbering it. Configure's, so an admin's or whoever
    created the database."""
    name = request.form.get("type")
    with SessionLocal() as session:
        row = _module_or_404(session, key)
        if not access.can_configure(row):
            return _done(key, error=gettext("Only an admin, or whoever created %(name)s, can change a prefix.",
                                            name=_tr(row.label)))
        mv = svc.view(row)
        if not mv.has("tabs"):
            return _done(key, error=gettext("%(name)s has no type tabs.", name=_tr(row.label)))
        found = mv.tab(name)
        if not found:
            return _done(key, error=gettext("%(type)s is not one of the types of %(name)s.",
                                            type=" ".join(str(name or "").split()), name=_tr(row.label)))
        prefix = presets.clean_prefix(request.form.get("prefix"))
        prefixes = {c: p for c, p in mv.prefixes.items() if c != found}
        if prefix:
            prefixes[found] = prefix
        problems = presets.prefix_problems(prefixes)
        if problems:
            return _done(key, error=gettext("Not saved: %(reason)s", reason=_sentences(*problems)))
        settings = presets.load(row.settings)
        settings["prefixes"] = prefixes
        row.settings = json.dumps(settings)
        upcoming = svc.next_code(session, row.id, prefix) if prefix else ""
        session.commit()
        if prefix:
            flash(gettext("%(type)s is numbered after %(prefix)s: the next one left without a %(name)s is %(code)s.",
                          type=_tr(found), prefix=prefix, name=_tr(mv.name_label), code=upcoming), "success")
        else:
            flash(gettext("%(type)s is not numbered any more: you name its %(nouns)s yourself.",
                          type=_tr(found), nouns=_tr(mv.item_noun_plural)), "success")
        return redirect(url_for("inventory.module", key=row.key, type=found))


MAX_TYPES = 40


@bp.route("/<key>/types/choose", methods=["POST"])
def choose_types(key: str):
    """The types a new Samples starts with: it has none until someone who
    uses it ticks the kinds the lab keeps (each with the prefix its numbers
    go after) and adds any of its own. Afterwards + adds one and Configure
    changes them."""
    form = request.form
    with SessionLocal() as session:
        row = _module_or_404(session, key)
        mv = svc.view(row)
        if not mv.has("tabs"):
            return _done(key, error=gettext("%(name)s has no type tabs.", name=_tr(row.label)))
        if mv.categories:
            return _done(key, error=gettext("%(name)s has its types already: + adds one, Configure changes them.",
                                            name=_tr(row.label)))
        chosen: dict[str, str] = {}
        for i in range(_int(form.get("types_count"), 0, 0, MAX_TYPES)):
            name = " ".join((form.get(f"types_{i}_name") or "").split())[:80]
            if not name or not form.get(f"types_{i}_on") or name.casefold() in {c.casefold() for c in chosen}:
                continue
            chosen[name] = presets.clean_prefix(form.get(f"types_{i}_prefix"))
        if not chosen:
            return _done(key, error=gettext("Tick at least one %(label)s, or add one of your own.",
                                            label=_tr(mv.category_label).lower()))
        problems = presets.prefix_problems(chosen)
        if problems:
            return _done(key, error=gettext("Not saved: %(reason)s", reason=_sentences(*problems)))
        settings = presets.load(row.settings)
        settings["categories"] = list(chosen)
        settings["prefixes"] = {name: prefix for name, prefix in chosen.items() if prefix}
        row.settings = json.dumps(settings)
        session.commit()
        flash(gettext("Your %(label)s tabs: %(types)s. + adds another; Configure renames them or changes a prefix.",
                      label=_tr(mv.category_label).lower(), types=gettext(", ").join(chosen)), "success")
        return redirect(url_for("inventory.module", key=row.key))


def _n(count: int, mv) -> str:
    return gettext("%(n)s %(noun)s", n=count, noun=_tr(mv.item_noun if count == 1 else mv.item_noun_plural))


def _choice_rows(form, name: str, limit: int) -> list[dict] | None:
    """The Configure rows of a choice list (statuses_0_value, _was, _remove,
    _replace…), or None when the form sent the list as plain text."""
    if f"{name}_count" not in form:
        return None
    return [{"value": (form.get(f"{name}_{i}_value") or "").strip()[:limit],
             "was": (form.get(f"{name}_{i}_was") or "").strip(),
             "remove": bool(form.get(f"{name}_{i}_remove")),
             "replace": (form.get(f"{name}_{i}_replace") or "").strip(),
             "prefix": presets.clean_prefix(form.get(f"{name}_{i}_prefix")),
             "has_prefix": f"{name}_{i}_prefix" in form,
             "resistance": presets.clean_resistance(form.get(f"{name}_{i}_resistance")),
             "has_resistance": f"{name}_{i}_resistance" in form}
            for i in range(_int(form.get(f"{name}_count"), 0, 0, 200))]


def _prefixes_from(rows: list[dict] | None, categories: list[str], before: dict[str, str]) -> dict[str, str]:
    """{type: prefix} from Configure's type rows: a renamed type keeps its
    prefix unless the row changes it; a form without the prefix column
    (an inventory without type tabs) keeps the ones it had."""
    if rows is None:
        return {c: p for c, p in before.items() if c in categories}
    out = {}
    for r in rows:
        if r["remove"] or not r["value"] or r["value"] not in categories or r["value"] in out:
            continue
        prefix = r["prefix"] if r["has_prefix"] else svc.prefix_for(before, r["was"] or r["value"])
        if prefix:
            out[r["value"]] = prefix
    return out


def _resistances_from(rows: list[dict] | None, categories: list[str], stored: dict | None,
                      shown: dict[str, str]) -> dict | None:
    """{strain: what it resists} from Configure's rows, as `_prefixes_from`:
    a row without the column keeps what its strain had (renamed too); a
    form without it changes nothing (None stays None, so the preset's
    still apply)."""
    if rows is None or not any(r["has_resistance"] for r in rows):
        return stored
    folded = {c.casefold(): v for c, v in shown.items()}
    out = {}
    for r in rows:
        if r["remove"] or not r["value"] or r["value"] not in categories or r["value"] in out:
            continue
        value = r["resistance"] if r["has_resistance"] else folded.get((r["was"] or r["value"]).casefold(), "")
        if value:
            out[r["value"]] = value
    return out


@bp.route("/<key>/delete", methods=["POST"])
def delete_module(key: str):
    with SessionLocal() as session:
        row = _module_or_404(session, key)
        if not access.can_configure(row):
            flash(gettext("Only an admin, or whoever created it, can delete an inventory."), "error")
            return redirect(url_for("inventory.module", key=key))
        if (request.form.get("confirm") or "").strip() != row.label:
            flash(gettext("Type the name “%(name)s” to confirm deleting it.", name=row.label), "error")
            return redirect(url_for("inventory.configure", key=key))
        for item in session.scalars(select(InventoryItem).where(InventoryItem.module_id_fk == row.id)):
            session.delete(item)
        svc.forget_boxes_of(session, row.id)
        label = row.label
        session.delete(row)
        session.commit()
        flash(gettext("Deleted %(name)s and everything in it.", name=label), "success")
    return redirect(url_for("organisms.index"))
