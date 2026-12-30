"""Settings → Lab: what its panes show (templates/settings.html).

General, Databases and What members may do (the lab's setup, app/lab.py),
People & access (accounts, guests, project groups and what each group's
members may do, app/groups.py) and Racks & boxes (how full each is, and who
may change it). Everyone sees them; only admins (and a group's leads, for
their group) change them.
"""
from __future__ import annotations

from datetime import datetime

from flask import g
from sqlalchemy import func, select

from . import groups, lab


# ---------------------------------------------------------------- Racks & boxes

def racks(session) -> list[dict]:
    """Every rack, box and incubator by kind: how full, and who may change
    it (its creator; nobody: admins only), as Racks & boxes listed them."""
    from . import positions
    from .admin_racks import CONTAINERS
    out = []
    for kind in CONTAINERS:
        rows = []
        for row in sorted(session.scalars(select(kind.model)), key=lambda r: positions.place_order(r.name)):
            places = (getattr(row, "rows", None) or 0) * (getattr(row, "cols", None) or 0)
            used = kind.count(session, row)
            rows.append({"id": row.id, "name": row.name, "database": kind.database(session, row),
                         "where": kind.where(session, row), "count": used, "places": places,
                         "full": min(100, round(100 * used / places)) if places else None,
                         "creator": (row.created_by or "").strip()})
        if rows:
            out.append({"kind": kind, "rows": rows, "unassigned": sum(1 for r in rows if not r["creator"])})
    return out


# ---------------------------------------------------------------- People & access

def people(session) -> dict:
    """Accounts (waiting, members, guests) for People & access."""
    from .guests import is_active
    from .models import GuestPass, UserAccount
    now = datetime.utcnow()
    users = list(session.scalars(select(UserAccount).order_by(UserAccount.display_name, UserAccount.username)))
    passes = {p.user_id_fk: p for p in session.scalars(select(GuestPass).order_by(GuestPass.created_at))}
    waiting, members, guests = [], [], []
    for u in users:
        row = {"id": u.id, "username": u.username, "name": u.display_name or u.username, "job": u.role_title or "",
               "role": u.role, "disabled": bool(u.disabled), "email": u.email or "",
               "me": u.id == g.user.id}
        if u.role == "pending":
            row["since"] = u.created_at
            waiting.append(row)
        elif u.expires_at is not None:
            gp = passes.get(u.id)
            row.update({"pass_id": gp.id if gp else None, "until": u.expires_at,
                        "active": bool(gp and is_active(gp, now)) and u.expires_at > now})
            guests.append(row)
        else:
            members.append(row)
    members.sort(key=lambda r: (r["disabled"], r["role"] != "admin", r["name"].lower()))
    guests.sort(key=lambda r: (not r["active"], r["name"].lower()))
    return {"waiting": waiting, "members": members, "guests": guests,
            "admins": sum(1 for m in members if m["role"] == "admin" and not m["disabled"])}


def project_groups(session) -> list[dict]:
    """Each group: its people and their part, its switches, what is shared
    with it, and whether this person may change it."""
    from . import models
    from .models import LabGroup, NotebookShare, UserAccount
    shown = {u.username: u.display_name or u.username for u in session.scalars(select(UserAccount))}
    out = []
    for group in session.scalars(select(LabGroup).order_by(LabGroup.name)):
        people = []
        for m in group.members:
            part = "lead" if m.lead else ("member" if m.can_edit is not False else "viewer")
            people.append({"username": m.username, "name": shown.get(m.username, m.username), "part": part})
        people.sort(key=lambda p: (p["part"] != "lead", p["name"].lower()))
        shared = []
        for table, noun in (("CageRecord", "cages"), ("TankRecord", "tanks"), ("StockUnit", "vials and plates"),
                            ("PlasmidRecord", "plasmids"), ("InventoryItem", "stock items"), ("TaskItem", "to-dos")):
            model = getattr(models, table)
            n = session.scalar(select(func.count(model.id)).where(
                model.share_group_id == group.id, model.is_shared.is_(True))) if hasattr(model, "is_shared") \
                else session.scalar(select(func.count(model.id)).where(model.share_group_id == group.id))
            if n:
                shared.append((n, noun))
        pages = session.scalar(select(func.count(NotebookShare.id)).where(
            NotebookShare.username == f"{groups.PAGE_SHARE_PREFIX}{group.id}")) or 0
        if pages:
            shared.append((pages, "notebook pages"))
        databases = [m["label"] for m in lab.custom_databases(session)
                     if m.get("share_group_id") == group.id and not m.get("private_to")]
        out.append({"id": group.id, "name": group.name, "description": group.description or "",
                    "people": people, "leads": [p["name"] for p in people if p["part"] == "lead"],
                    "switches": {key: bool(getattr(group, column)) for key, (column, *_r) in groups.SWITCHES.items()},
                    "shared": shared, "databases": databases,
                    "mine": groups.in_group(group.id), "manage": groups.can_manage(group.id),
                    "my_part": groups.part_of(group.id)})
    return out


# ------------------------------------------------------------ Configure

def configure_links(session) -> list[dict]:
    """Every database in the sidebar, in its order, with the page that sets
    it up (its columns, its choices, what it tracks), so Settings → Databases
    reaches each one's configuration from one list."""
    from flask import url_for

    from . import home_layouts, inventory_service
    from .i18n import translate_value
    from .icons import resolve as resolve_icon
    labels = inventory_service.builtin_labels(session)
    builtin = {"colony": ("Mouse colony", "mouse"), "zebrafish": ("Zebrafish", "fish"), "plasmids": ("Plasmids", "plasmid")}
    out = []
    for db in home_layouts.lab_databases(session, lab.features_on(session)):
        kind, module = db["kind"], db["module"]
        # "switch" names the database's switch in the Databases pane: a
        # survey switch (feature:, stock:, inventory:) or a module's own.
        if kind in builtin:
            label, icon = labels.get(kind, builtin[kind][0]), builtin[kind][1]
            url = url_for("organisms.configure_builtin", key=kind)
            switch = f"feature:{kind}"
        elif kind == "stock":
            label, icon = module.label, resolve_icon(module.icon or "vials")
            url = url_for("stocks.module", key=module.key, view="settings")
            covered = module.kind in lab.STOCK_CHOICES and not lab.is_personal(module)
            switch = f"stock:{module.kind}" if covered else f"stocks/{module.key}"
        elif kind == "organism":
            label, icon = module.label, resolve_icon(module.icon or "paw")
            url = url_for("organisms.module", key=module.key, view="settings")
            switch = f"organisms/{module.key}"
        else:
            label, icon = module.label, resolve_icon(module.icon or "box")
            url = url_for("inventory.configure", key=module.key)
            covered = module.kind in lab.INVENTORY_CHOICES and not lab.is_personal(module)
            switch = f"inventory:{module.kind}" if covered else f"inventory/{module.key}"
        out.append({"key": db["key"], "label": translate_value(label), "icon": icon, "url": url,
                    "switch": switch})
    return out


def panes(session) -> dict:
    """Everything the Lab panes show."""
    state = lab.survey_state(session)
    people_view = people(session)
    custom = lab.custom_databases(session)
    configure = configure_links(session)
    return {
        "stats": {"racks": racks(session)},
        "state": state,
        "custom": custom,
        "people": people_view,
        "groups": project_groups(session),
        "configure": configure,
        # A line under each pane's name in the list: what it is set to now.
        "summary": {
            "general": " · ".join(x for x in (state.get("lab_name") or "", state.get("lab_timezone") or "") if x),
            "databases": len(configure),
            "people": len(people_view.get("members", [])),
        },
    }
