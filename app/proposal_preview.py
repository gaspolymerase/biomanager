"""What a pending proposal (app/proposals.py) would do, shown before it is
approved: the records it will change, for the AI panel to outline on the
page (static/ai-panel.js), and the dated things it would put on the
calendar, as a "Proposed" layer there (static/calendar-page.js).

Nothing here runs a change: the records come from the proposal's preview
(each change's records_json, the change history rows the rolled-back
preview wrote), the calendar items from each change's own request.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from sqlalchemy import select

from .i18n import gettext
from .models import Proposal, ProposalChange

COLOR = "#af52de"          # the AI's own tint, as the panel's button
MAX_ITEMS = 200            # calendar items from one person's proposals
# Tables whose records the panel can find on a page, by the kind a
# reference names (app/actions.py KINDS; the API's references).
_EXTRA_KINDS = {"experiments": "experiment", "notebook_pages": "page", "calendar_events": "event", "tasks": "task",
                "plasmids": "plasmid"}


def _table_kinds() -> dict[str, str]:
    from . import actions
    out = {model.__tablename__: kind for kind, (model, *_rest) in actions.KINDS.items()}
    return {**_EXTRA_KINDS, **out}


def will_change(session, p: Proposal) -> list[dict]:
    """The records the proposal changes or deletes, as references
    ({kind, id, label}); records it would make have no id yet."""
    kinds = _table_kinds()
    seen, out = set(), []
    rows = session.scalars(select(ProposalChange).where(ProposalChange.proposal_id_fk == p.id)
                           .order_by(ProposalChange.position))
    records = [r for c in rows for r in json.loads(c.records_json or "[]")]
    # A record the proposal makes, then fills in (a plasmid and its
    # sequence), was only in the preview: its id may be someone else's later.
    made = {(r.get("table"), r.get("id")) for r in records if r.get("action") == "create"}
    for r in records:
        kind = kinds.get(r.get("table", ""))
        rid = r.get("id")
        if not kind or (r.get("table"), rid) in made or not isinstance(rid, int) or (kind, rid) in seen:
            continue
        seen.add((kind, rid))
        out.append({"kind": kind, "id": rid, "label": str(r.get("label") or f"#{rid}")[:80]})
    return out


def panel_card(session, p: Proposal, review_url: str = "") -> dict:
    """A proposal as the AI panel draws it: its changes, what it will
    change on the page, and what can be done with it now."""
    from . import proposals
    rows = proposals.changes_of(session, p)
    return {"role": "proposal", "id": p.id, "status": p.status, "summary": p.summary, "replaces": p.replaces_id,
            "review_url": review_url or proposals._review_link(p), "reason": p.reason or "",
            "changes": [{"summary": c.summary or c.action, "ok": c.ok,
                         "errors": json.loads(c.errors_json or "[]"),
                         "warnings": json.loads(c.warnings_json or "[]")} for c in rows],
            "warnings": [w for c in rows for w in json.loads(c.warnings_json or "[]")],
            "errors": [e for c in rows for e in json.loads(c.errors_json or "[]")],
            "will_change": will_change(session, p) if p.status in ("pending", "invalid") else []}


# ---------------------------------------------------------------- the calendar

def _day(text) -> date | None:
    try:
        return date.fromisoformat(str(text or "")[:10])
    except ValueError:
        return None


def _when(v: dict) -> tuple[datetime, datetime, bool] | None:
    """(start, end, all day) of a change's date, time, end_time, end_date."""
    first = _day(v.get("date"))
    if first is None:
        return None
    start_t, end_t = str(v.get("time") or ""), str(v.get("end_time") or "")
    try:
        if not start_t:                                     # whole days: one, or through end_date
            return (datetime.combine(first, datetime.min.time()),
                    datetime.combine(max(first, _day(v.get("end_date")) or first), datetime.max.time()), True)
        start = datetime.fromisoformat(f"{first.isoformat()}T{start_t[:5]}")
        last = _day(v.get("end_date")) or first
        end = datetime.fromisoformat(f"{last.isoformat()}T{end_t[:5]}") if end_t else start + timedelta(hours=1)
    except ValueError:
        return None
    return start, max(end, start + timedelta(minutes=15)), False


def _dated(change: ProposalChange) -> list[tuple[str, datetime, datetime, bool]]:
    """(title, start, end, all day) for each dated thing a change would make."""
    try:
        raw = json.loads(change.request_json or "{}")
    except ValueError:
        return []
    v = raw.get("fields") if isinstance(raw, dict) else None
    if not isinstance(v, dict):
        return []
    out = []
    if change.action in ("task_new", "calendar_event_new", "equipment_booking_new"):
        span = _when(v)
        if span:
            title = str(v.get("title") or v.get("purpose") or change.summary or change.action)
            out.append((title, *span))
    elif change.action == "experiment_new":
        first = _day(v.get("start_date"))
        if first is None:
            return []
        from .experiment_steps import parse_days
        name = str(v.get("name") or "")
        for st in v.get("steps") or []:
            if not isinstance(st, dict):
                continue
            try:
                days = parse_days(str(st.get("days") or ""))
            except ValueError:
                continue
            what = " ".join(x for x in (str(st.get("agent") or ""), str(st.get("kind") or "")) if x).strip()
            group = f" ({st['group']})" if st.get("group") else ""
            for d in days[:60]:
                day = first + timedelta(days=d - 1)
                title = gettext("%(name)s: %(what)s%(group)s, day %(day)s", name=name,
                                what=what or gettext("step"), group=group, day=d)
                out.append((title, datetime.combine(day, datetime.min.time()),
                            datetime.combine(day, datetime.max.time()), True))
        if isinstance(v.get("readout_day"), int):
            day = first + timedelta(days=v["readout_day"] - 1)
            out.append((gettext("%(name)s: readout, day %(day)s", name=name, day=v["readout_day"]),
                        datetime.combine(day, datetime.min.time()), datetime.combine(day, datetime.max.time()), True))
    return out


def calendar_items(session, username: str, start: date, end: date) -> list[dict]:
    """The dated things in this person's pending proposals, between two
    dates, as calendar items of kind "proposed": read-only, opened by
    their proposal."""
    from . import proposals
    now = datetime.utcnow()
    pending = session.scalars(select(Proposal).where(
        Proposal.owner_username == username, Proposal.status == "pending",
        (Proposal.expires_at.is_(None)) | (Proposal.expires_at >= now)).order_by(Proposal.id))
    lo, hi = datetime.combine(start, datetime.min.time()), datetime.combine(end, datetime.max.time())
    items = []
    for p in pending:
        for c in proposals.changes_of(session, p):
            for k, (title, s, e, allday) in enumerate(_dated(c)):
                if e < lo or s > hi:
                    continue
                items.append({
                    "id": f"proposed-{p.id}-{c.position}-{k}", "kind": "proposed", "calendarId": "proposed",
                    "title": title[:200], "category": "allday" if allday else "time", "isAllday": allday,
                    "start": s.isoformat(), "end": e.isoformat(), "backgroundColor": COLOR, "borderColor": COLOR,
                    "body": p.summary[:300], "isReadOnly": True,
                    "raw": {"proposal": p.id, "href": proposals._review_link(p), "icon": "sparkle"}})
                if len(items) >= MAX_ITEMS:
                    return items
    return items
