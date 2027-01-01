"""Small helpers for reading submitted forms."""

from __future__ import annotations


def form_changed(form, *names) -> bool:
    """True when any of `names` was edited in this form.

    A value that appears in several places (a cage's rack on every mouse row
    of that cage, an item's box on its row and on the rack grid) can go
    stale. Each form also sends `<name>_was`, the value it was showing; a
    field only counts as edited when it differs. Without this, saving any
    other cell of a stale row would post the old value and undo a change
    made elsewhere. Forms without `_was` fields (dialogs) always count as
    edited."""
    for name in names:
        if name not in form:
            continue
        was = form.get(f"{name}_was")
        if was is None or form.get(name, "").strip() != was.strip():
            return True
    return False


def edits(form, keep=()):
    """The form without the cells a sheet row sent unchanged.

    A sheet row's form sends every cell it has (each one opened on that
    page, and those always live: Owner, a menu), and with each a
    "<name>_was" copy of what the row showed (the dialog payload, written
    into the row form; `sheet.html`'s was_copies). A cell that still shows
    its copy is left out here, so a handler that changes whatever the form
    sends changes only what was edited, and a row open since before a
    colleague's edit doesn't write its old values back over it. `keep`:
    names the handler compares itself (a box and position, read together).
    A form without copies (a dialog, an import) comes back whole."""
    from werkzeug.datastructures import MultiDict
    if not any(name.endswith("_was") for name in form):
        return form
    out = MultiDict()
    for name, values in form.lists():
        was = form.get(f"{name}_was")
        if (was is not None and name not in keep and len(values) == 1
                and (values[0] or "").strip() == was.strip()):
            continue
        out.setlist(name, values)
    return out


def like_pattern(text: str) -> str:
    """ "%text%" for .ilike(…, escape="\\"), with the text's own % and _
    kept literal: a search for "50%" is not a search for everything."""
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def attr_value_pattern(text: str) -> str:
    """For .ilike(…, escape="\\") on a record's `attrs` JSON: one of its
    values starts with the text (so "DM" finds a chemical abbreviated DMF,
    and "con" does not find every record with a concentration column).
    The text is written as json.dumps writes it, non-Latin letters escaped."""
    import json
    return '%": "' + like_pattern(json.dumps(text)[1:-1])[1:]


MAX_ID = 2**31 - 1


def arg_int(name: str, default=0):
    """A whole number from the address (?page=12), or `default` when it is
    missing, not a number, or beyond what the database holds, so a mangled
    link gets the page, not an error."""
    from flask import request
    raw = (request.args.get(name) or "").strip()
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if -MAX_ID <= value <= MAX_ID else default


def _record_number(query: str) -> int | None:
    """What typed after @ is a record's number: digits, and not "0012", which
    is a lot or catalogue number (record numbers have no leading zero)."""
    if query.isdigit() and len(query) <= 12 and not (len(query) > 1 and query.startswith("0")):
        return int(query)
    return None
