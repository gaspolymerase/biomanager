"""Already in the lab (GitHub #163, #167): a primer whose sequence, or a
plasmid whose name, the lab already has, and a paper already in the
person's Reading. Said quietly where it is typed, and again when it is
saved; never a refusal, since a second tube of a primer or two plasmids
sharing a name may be meant.

A finder gives entries {"label", "url", "detail"}; `note` words them under
a heading, as plain text (a flash, the assistant's warning) or as HTML with
each entry a link (the line under a field, a toast)."""
from __future__ import annotations

from markupsafe import Markup, escape

from .i18n import gettext, translate_value

SHOWN = 3                  # entries named; the rest are counted


def _owner_names(session, usernames) -> dict[str, str]:
    from .lab_notebook import display_names
    return display_names(session, usernames)


def primer_entries(session, found: list[dict], here=None) -> list[dict]:
    """primer_records.same_sequence's records as entries: "#12 GFP-F", with
    the database's name when it is not `here`, and whose, in what state
    and where."""
    from flask import url_for

    from . import inventory_service as inventories

    names = _owner_names(session, [f["item"].owner for f in found])
    out = []
    for f in found:
        module, item = f["module"], f["item"]
        label = f"#{item.number}" + (f" {item.name}" if item.name else "")
        if here is not None and module.id != here.id:
            label = f"{translate_value(module.label)} {label}"
        where = inventories.where_label(item) or (item.location_note or "").strip()
        detail = [names.get(item.owner, item.owner),
                  translate_value(item.status, "inventory").capitalize() if item.status else "", where]
        out.append({"label": label, "url": url_for("inventory.module", key=module.key, open=item.id),
                    "detail": " · ".join(d for d in detail if d), "reverse": f["reverse"]})
    return out


def primer_notes(session, found: list[dict], here=None, html: bool = False) -> list:
    """What to say about a primer sequence already in the lab: one note for
    the same sequence, one for its reverse complement; [] for neither."""
    entries = primer_entries(session, found, here)
    same = [e for e in entries if not e["reverse"]]
    reverse = [e for e in entries if e["reverse"]]
    out = []
    if same:
        out.append(note(gettext("Already in the lab:"), same, html))
    if reverse:
        out.append(note(gettext("Its reverse complement is in the lab, binding the same site on the other strand:"),
                        reverse, html))
    return out


def saved_primer_notes(session, module, item, seq_was="", seen="", skip=None, html: bool = False) -> list:
    """A primer saved with a sequence the lab already has (#163): what to
    say. Nothing outside a Primers database, when the sequence didn't
    change, or when it is the one the dialog's line already showed
    (`seen`). `skip`: the records just made with it (the item if not given)."""
    from . import inventory_service as inventories
    from . import primer_records

    if module.kind != "primers":
        return []
    seq = inventories.clean_sequence(item.attrs_dict.get("sequence"))
    if not seq or seq in (inventories.clean_sequence(seq_was), inventories.clean_sequence(seen)):
        return []
    found = primer_records.same_sequence(session, seq, skip=skip or {item.id})
    return primer_notes(session, found, here=module, html=html)


def name_key(name) -> str:
    """A name as two names are compared: spaces collapsed, case folded."""
    return " ".join(str(name or "").split()).casefold()


def plasmids_named(session, name, *, skip=(), only=None) -> list:
    """The lab's plasmids with this name (every member sees every plasmid),
    by number; those numbered in `skip` left out (the ones just made), and
    with `only`, those numbered in it alone (the lab before an import). In
    Python, not SQL: SQLite's lower() leaves "Δ" as it is."""
    from sqlalchemy import select

    from .models import PlasmidRecord

    key = name_key(name)
    if not key:
        return []
    rows = session.execute(select(PlasmidRecord.id, PlasmidRecord.name, PlasmidRecord.plasmid_id)).all()
    ids = [r.id for r in rows if r.plasmid_id not in skip and (only is None or r.plasmid_id in only)
           and name_key(r.name) == key]
    if not ids:
        return []
    return list(session.scalars(select(PlasmidRecord).where(PlasmidRecord.id.in_(ids))
                                .order_by(PlasmidRecord.plasmid_id)))


def plasmid_entries(session, plasmids: list) -> list[dict]:
    """Plasmids as entries: "#45 pAAV-CAG-GFP", whose and where it is."""
    from flask import url_for

    from . import plasmid_service as boxes
    from .models import PlasmidBox

    names = _owner_names(session, [p.owner for p in plasmids])
    out = []
    for p in plasmids:
        box = session.get(PlasmidBox, p.box_id_fk) if p.box_id_fk else None
        where = " · ".join(filter(None, [box.name if box else (p.storage_box or "").strip(),
                                         boxes.label(p, box)])) or (p.location or "").strip()
        detail = [names.get(p.owner, p.owner), where]
        out.append({"label": f"#{p.plasmid_id}" + (f" {p.name}" if p.name else ""),
                    "url": url_for("plasmid_page", number=p.plasmid_id),
                    "detail": " · ".join(d for d in detail if d)})
    return out


def plasmid_notes(session, name, *, skip=(), only=None, html: bool = False) -> list:
    """What to say when a plasmid is named as one the lab already has."""
    found = plasmids_named(session, name, skip=skip, only=only)
    if not found:
        return []
    return [note(gettext("The lab already has a plasmid named “%(name)s”:", name=" ".join(str(name).split())),
                 plasmid_entries(session, found), html)]


def paper_notes(session, pages: list, html: bool = False) -> list:
    """What to say about a DOI already in the person's Reading: its papers
    by title, and whose when not theirs."""
    from . import access
    from .lab_notebook import page_url
    from .models import NotebookTab

    if not pages:
        return []
    me = access.username()
    owners = {p.id: getattr(session.get(NotebookTab, p.tab_id_fk), "owner_username", "") for p in pages}
    names = _owner_names(session, [o for o in owners.values() if o != me])
    entries = [{"label": p.title or gettext("Untitled page"), "url": page_url(p.id),
                "detail": names.get(owners[p.id], "") if owners[p.id] != me else ""} for p in pages]
    return [note(gettext("Already in your Reading:"), entries, html)]


def note(heading: str, entries: list[dict], html: bool = False):
    """“Already in the lab: #12 GFP-F (Wang · In stock · Box 3 · A2); #40 …
    and 2 more”, as text, or as Markup with each entry a link."""
    shown, more = entries[:SHOWN], len(entries) - SHOWN

    def one(e):
        detail = f" ({e['detail']})" if e.get("detail") else ""
        if not html:
            return e["label"] + detail
        link = Markup('<a href="{}">{}</a>').format(e["url"], e["label"]) if e.get("url") else escape(e["label"])
        return link + escape(detail)

    parts = [one(e) for e in shown]
    joined = Markup("; ").join(parts) if html else "; ".join(parts)
    if more > 0:
        before, _, after = gettext("%(entries)s and %(n)s more", entries="\x00", n=more).partition("\x00")
        joined = escape(before) + joined + escape(after) if html else before + joined + after
    if html:
        return escape(heading) + Markup(" ") + joined
    return f"{heading} {joined}"
