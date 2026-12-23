"""The lab notebook's own features, beside the tabs, pages and templates in
app/notebook_routes.py:

- Kinds of page: notes, experiments (planned, running, done, with a start
  and finish stamp), protocols (numbered versions), meeting and seminar
  notes, and a daily log page made for each day.
- Sharing: a page is its owner's; they can let a lab mate (or the whole
  lab) view or edit it. Everyone who may edit can type in it at the same
  time: the editors exchange Yjs updates through this server (kept in
  notebook_sync_updates, fetched by polling), so no extra server is needed.
- Version history: edits by one person within a few minutes fold into one
  version; any version can be viewed, compared and restored.
- Comments on a page or a passage of it, with @people who get notified.
- Tags and search across every page someone may open.
- Protocols: an experiment started from one copies its steps as a
  checklist and records which version it followed.
- Meetings: a rotation of who presents next, notes made for the next
  meeting and shared with everyone in it, and action items (tasks naming
  @someone) sent to the calendar as their to-dos.
- A lab library of buffer recipes, with a set of common ones built in.
- A protocol library: the lab's protocol pages and common protocols built
  in (app/notebook_protocols.py), to insert into a page or copy and edit.

A page's rows in these tables go when the page does (delete_page_rows).
"""
from __future__ import annotations

import base64
import binascii
import json
import re
from datetime import date, datetime, timedelta, timezone

from flask import Blueprint, Response, abort, g, has_request_context, jsonify, redirect, request, url_for
from sqlalchemy import and_, delete, func, or_, select, update

from .formutil import like_pattern
from . import access, citations, groups, i18n, notebook_protocols, notify
from .db import SessionLocal
from .i18n import gettext
from .models import (CalendarEvent, NotebookComment, NotebookFavorite, NotebookFolder, NotebookMeetingSeries, NotebookPage,
                     NotebookPageInfo,
                     NotebookPendingInsert, NotebookPresence, NotebookRecipe, NotebookShare, NotebookSyncUpdate,
                     NotebookTab, NotebookTopicShare,
                     NotebookTemplate, NotebookVersion, TaskItem, UserAccount, ZoteroLink)

bp = Blueprint("nb", __name__, url_prefix="/notebook")

KINDS = {
    "note": "Note",
    "experiment": "Experiment",
    "protocol": "Protocol",
    "reading": "Reading",
    "meeting": "Meeting",
    "seminar": "Seminar",
    "daily": "Daily log",
}
STATUSES = {"": "", "planned": "Planned", "running": "Running", "done": "Done", "failed": "Failed"}
# What each kind does that the others don't, for the menu under the page's
# icon and the New page dialog. A kind never chooses the page's topic
# (folder_for).
KIND_HINTS = {
    "note": "Just the page, nothing added",
    "experiment": "Status, Start and Finish times, the protocol it follows",
    "protocol": "Numbered versions; Run steps; start experiments from it",
    "reading": "A paper: authors, DOI, Zotero link, cover and PDF; in Reading",
    "meeting": "Presenter rotation; @name tasks go to their calendars",
    "seminar": "Speaker and affiliation; in Reading beside papers",
    "daily": "One page a day; the Log box adds lines with the time",
}
KIND_ICONS = {"note": "file", "experiment": "flask", "protocol": "protocol", "reading": "book-open",
              "meeting": "users", "seminar": "person-chalkboard", "daily": "calendar-clock"}
# The details a kind of page keeps under its title, in the page's
# properties ([{"key", "value"}], notebook_pages.properties): key -> label.
# Any page may also have a "cover" (an uploaded picture's address); a
# reading page its paper's PDF ("pdf", the upload's address, and "pdf_name",
# the file's name as it was uploaded: the Paper slot, notebook-page.js).
KIND_FIELDS = {
    "reading": {"authors": "Authors", "journal": "Journal", "year": "Year", "doi": "DOI", "url": "Link",
                "zotero": "Zotero"},
    "seminar": {"speaker": "Speaker", "affiliation": "Affiliation", "url": "Link"},
}
# Reading lists papers and talks: the kinds with a library of their own.
READING_KINDS = ("reading", "seminar")
ROLES = ("view", "edit")
EVERYONE = "*"

# Edits by the same person this close together fold into one version, up to
# an hour of editing.
VERSION_FOLD = timedelta(minutes=10)
VERSION_SPAN = timedelta(hours=1)
# Someone whose editor has not been heard from for this long has left.
PRESENCE_TTL = timedelta(seconds=45)
SYNC_BATCH = 400
MAX_UPDATE_BYTES = 4 * 1024 * 1024
MAX_TAGS = 20

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

MENTION_RE = re.compile(r"(?<![\w@])@([A-Za-z0-9][A-Za-z0-9_.-]{0,79})")
TASK_RE = re.compile(r"^\s*[-*+]\s+\[ \]\s+(.+?)\s*$")
DUE_RE = re.compile(r"\b(?:due|by)\s*:?\s*(\d{4}-\d{2}-\d{2})\b", re.I)


@bp.before_request
def require_login():
    if g.get("user") is None:
        if request.path.startswith("/notebook/api/"):
            return jsonify({"ok": False, "error": gettext("Sign in first.")}), 401
        return redirect(url_for("login", next=request.path))
    return None


# ---------------------------------------------------------------- helpers

def _me() -> str:
    return access.username()


def _now() -> datetime:
    return datetime.utcnow()


def _iso(value) -> str:
    return value.isoformat() if value else ""


def _json_body() -> dict:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _fail(message: str, status: int = 400):
    return jsonify({"ok": False, "error": message}), status


def _int(raw) -> int | None:
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _date(raw) -> date | None:
    try:
        return date.fromisoformat(str(raw or "").strip()[:10]) if raw else None
    except ValueError:
        return None


def display_names(session, usernames) -> dict[str, str]:
    names = {u for u in usernames if u and u != EVERYONE}
    if not names:
        return {}
    rows = session.execute(select(UserAccount.username, UserAccount.display_name)
                           .where(UserAccount.username.in_(names))).all()
    found = {u: (d or u) for u, d in rows}
    return {u: found.get(u, u) for u in names}


def people(session) -> list[dict]:
    """Everyone in the lab who can be shared with or mentioned."""
    rows = session.scalars(select(UserAccount).where(UserAccount.disabled.is_(False),
                                                     UserAccount.role != "pending")
                           .order_by(UserAccount.display_name, UserAccount.username)).all()
    return [{"username": u.username, "name": u.display_name or u.username,
             "guest": u.expires_at is not None} for u in rows]


def _is_guest(user) -> bool:
    return getattr(user, "expires_at", None) is not None


def owner_of(page: NotebookPage) -> str:
    return page.tab.owner_username if page.tab else ""


def role_for(session, page: NotebookPage, user=None) -> str | None:
    """owner, edit, view or None. "*" shares (the whole lab) leave guests out."""
    user = user or access.current_user()
    me = access.username(user)
    if not me or page is None:
        return None
    if owner_of(page) == me:
        return "owner"
    names = _share_names(user)
    roles = set()
    for share_name, role in session.execute(select(NotebookShare.username, NotebookShare.role).where(
            NotebookShare.page_id_fk == page.id, NotebookShare.username.in_(names))).all():
        roles.add(_share_role(share_name, role, user))
    # Its topic shared, or a topic it sits in.
    topic_role = topic_shares(session, user).get(page.tab_id_fk)
    if topic_role:
        roles.add(topic_role)
    if "edit" in roles:
        return "edit"
    return "view" if roles else None


def can_edit_role(role: str | None) -> bool:
    return role in ("owner", "edit")


def _share_names(user) -> list[str]:
    """The names a share may name this person by: theirs, the lab's ("*",
    not for a guest), and their project groups'."""
    me = access.username(user)
    return ([me] if _is_guest(user) else [me, EVERYONE]) + groups.page_share_names(user)


def _share_role(share_name: str, role: str, user) -> str:
    """Shared with a group to edit: only if the group lets its members."""
    group_id = groups.page_share_group(share_name)
    if role == "edit" and group_id is not None and not groups.member_may(group_id, "pages", user):
        return "view"
    return role


def topic_shares(session, user=None) -> dict[int, str]:
    """topic id -> how it is shared with this person, edit or view: the
    topics shared with them and every topic inside one. Worked out once a
    request."""
    user = user or access.current_user()
    me = access.username(user)
    if not me:
        return {}
    cache = g.setdefault("_nb_topic_shares", {}) if has_request_context() else {}
    if me in cache:
        return cache[me]
    own = session is None
    s = SessionLocal() if own else session
    try:
        direct: dict[int, str] = {}
        for tab_id, name, role in s.execute(select(NotebookTopicShare.tab_id_fk, NotebookTopicShare.username,
                                                   NotebookTopicShare.role)
                                            .where(NotebookTopicShare.username.in_(_share_names(user)))).all():
            if direct.get(tab_id) != "edit":
                direct[tab_id] = _share_role(name, role, user)
        out = dict(direct)
        if direct:
            owners = select(NotebookTab.owner_username).where(NotebookTab.id.in_(list(direct)))
            inside: dict[int | None, list[int]] = {}
            for tab_id, parent in s.execute(select(NotebookTab.id, NotebookTab.parent_tab_id)
                                            .where(NotebookTab.owner_username.in_(owners))).all():
                inside.setdefault(parent, []).append(tab_id)
            stack = list(direct.items())
            while stack:
                tab_id, role = stack.pop()
                for child in inside.get(tab_id, []):
                    if out.get(child) == "edit" or out.get(child) == role:
                        continue
                    out[child] = role
                    stack.append((child, role))
    finally:
        if own:
            s.close()
    cache[me] = out
    return out


def topic_role(session, tab: NotebookTab | None, user=None) -> str | None:
    """owner, edit, view or None, for a topic."""
    if tab is None:
        return None
    user = user or access.current_user()
    if tab.owner_username == access.username(user):
        return "owner"
    return topic_shares(session, user).get(tab.id)


def shared_page_ids(session, user=None):
    """A select of the ids of pages shared with this person (not their own):
    one by one, or in a topic shared with them."""
    user = user or access.current_user()
    stmt = select(NotebookShare.page_id_fk).where(NotebookShare.username.in_(_share_names(user)))
    topics = list(topic_shares(session, user))
    if topics:
        stmt = stmt.union(select(NotebookPage.id).where(NotebookPage.tab_id_fk.in_(topics)))
    return stmt


def accessible_filter(stmt, user=None):
    """Narrow a select that already joins NotebookTab to pages this person
    may open: their own and those shared with them."""
    me = access.username(user)
    return stmt.where(or_(NotebookTab.owner_username == me,
                          NotebookPage.id.in_(shared_page_ids(None, user))))


def load_page(session, page_id: int, need: str = "view"):
    """(page, role), or aborts: 404 when it cannot be seen, 403 when it can
    be seen but not changed."""
    page = session.get(NotebookPage, page_id)
    role = role_for(session, page) if page is not None else None
    if role is None:
        abort(404)
    if need == "edit" and not can_edit_role(role):
        abort(403)
    if need == "edit":
        from .signatures import is_locked
        if is_locked(session, page.id):
            abort(423)          # signed: its owner amends it to change it (app/signatures.py)
    if need == "owner" and role != "owner":
        abort(403)
    return page, role


def info_for(session, page_id: int, create: bool = False) -> NotebookPageInfo | None:
    info = session.scalar(select(NotebookPageInfo).where(NotebookPageInfo.page_id_fk == page_id))
    if info is None and create:
        info = NotebookPageInfo(page_id_fk=page_id, kind="note", status="", tags="", presenter="",
                                edited_by="", collab_generation=0)
        session.add(info)
        session.flush()
    return info


def normalize_tags(raw) -> str:
    if isinstance(raw, str):
        raw = raw.split(",")
    tags: list[str] = []
    for item in raw or []:
        tag = re.sub(r"\s+", " ", str(item).replace(",", " ").strip().lstrip("#").lower())[:40]
        if tag and tag not in tags:
            tags.append(tag)
    return ("," + ",".join(tags[:MAX_TAGS]) + ",") if tags else ""


def tag_list(stored: str) -> list[str]:
    return [t for t in (stored or "").split(",") if t]


def delete_page_rows(session, page_ids) -> None:
    """Everything here that belongs to these pages, before the pages go."""
    ids = list(page_ids)
    if not ids:
        return
    for model in (NotebookPageInfo, NotebookShare, NotebookVersion, NotebookSyncUpdate, NotebookPresence,
                  NotebookComment, NotebookFavorite):
        session.execute(delete(model).where(model.page_id_fk.in_(ids)))
    # Their sub-pages stay, as pages of their topic (a new page given a
    # reused id must not adopt them).
    session.execute(update(NotebookPageInfo).where(NotebookPageInfo.parent_page_id.in_(ids)).values(parent_page_id=None))


def _next_position(session, tab_id: int) -> int:
    return (session.scalar(select(func.max(NotebookPage.position)).where(NotebookPage.tab_id_fk == tab_id)) or 0) + 1


def tab_named(session, owner: str, title: str) -> NotebookTab:
    tab = session.scalar(select(NotebookTab).where(NotebookTab.owner_username == owner, NotebookTab.title == title)
                         .order_by(NotebookTab.id).limit(1))
    if tab is None:
        top = session.scalar(select(func.max(NotebookTab.position)).where(NotebookTab.owner_username == owner)) or 0
        tab = NotebookTab(owner_username=owner, title=title, position=top + 1)
        session.add(tab)
        session.flush()
    return tab


def folder_for(session, owner: str, page: NotebookPage | None = None, open_tab: NotebookTab | None = None) -> NotebookTab:
    """Where a new page goes. Topics are folders and a page's kind never
    chooses one: the folder of the page it was made from (when that page is
    in this person's notebook), else the folder they have open, else Inbox."""
    if page is not None and page.tab is not None and page.tab.owner_username == owner:
        return page.tab
    if open_tab is not None and open_tab.owner_username == owner:
        return open_tab
    return tab_named(session, owner, "Inbox")


def first_tab(session, owner: str) -> NotebookTab:
    tab = session.scalar(select(NotebookTab).where(NotebookTab.owner_username == owner)
                         .order_by(NotebookTab.position, NotebookTab.id).limit(1))
    return tab or tab_named(session, owner, "Inbox")


def new_page(session, tab: NotebookTab, title: str, body: str = "", kind: str = "note", **info_fields) -> NotebookPage:
    page = NotebookPage(tab_id_fk=tab.id, title=(title or "Untitled page")[:200], body=body or "",
                        position=_next_position(session, tab.id), entry_date=date.today(),
                        properties="", created_at=_now(), updated_at=_now())
    session.add(page)
    session.flush()
    info = info_for(session, page.id, create=True)
    info.kind = kind if kind in KINDS else "note"
    info.edited_by = _me()
    for key, value in info_fields.items():
        setattr(info, key, value)
    return page


def page_url(page_id: int) -> str:
    return url_for("notebook", page=page_id)


def _clock(moment: datetime | None = None) -> str:
    return (moment or datetime.now()).strftime("%Y-%m-%d %H:%M")


# ---------------------------------------------------------------- versions and live editing

def record_edit(session, page: NotebookPage, who: str | None = None) -> None:
    """Keep the page's current state as a version (folding quick edits by
    the same person into the version they are already in)."""
    who = who or _me()
    now = _now()
    latest = session.scalar(select(NotebookVersion).where(NotebookVersion.page_id_fk == page.id)
                            .order_by(NotebookVersion.saved_at.desc(), NotebookVersion.id.desc()).limit(1))
    if latest is not None and latest.body == (page.body or "") and latest.title == (page.title or ""):
        return
    if (latest is not None and latest.kind == "auto" and latest.saved_by == who
            and now - latest.saved_at < VERSION_FOLD and now - (latest.opened_at or latest.saved_at) < VERSION_SPAN):
        latest.body, latest.title, latest.saved_at = page.body or "", page.title or "", now
        return
    session.add(NotebookVersion(page_id_fk=page.id, title=page.title or "", body=page.body or "", kind="auto",
                                label="", saved_by=who, saved_at=now, opened_at=now))
    info = info_for(session, page.id, create=True)
    info.edited_by = who


def last_editor(session, page_id: int) -> str | None:
    """Who sent the latest live-editing change: the author of a save that
    an open editor makes on their behalf."""
    return session.scalar(select(NotebookSyncUpdate.username).where(NotebookSyncUpdate.page_id_fk == page_id)
                          .order_by(NotebookSyncUpdate.id.desc()).limit(1)) or None


def reset_collab(session, page_id: int) -> int:
    """The body was replaced from outside the live editor: drop the editing
    state so every editor starts again from the saved text."""
    info = info_for(session, page_id, create=True)
    session.execute(delete(NotebookSyncUpdate).where(NotebookSyncUpdate.page_id_fk == page_id))
    info.collab_generation = (info.collab_generation or 0) + 1
    info.body_state = ""
    return info.collab_generation


def _state_vector(raw: str) -> dict[int, int] | None:
    """A Yjs state vector (base64): {client id: clock}; None if unreadable."""
    try:
        data = base64.b64decode(raw or "", validate=True)
    except (ValueError, TypeError):
        return None
    pos = 0

    def varuint() -> int:
        nonlocal pos
        value, shift = 0, 0
        while True:
            if pos >= len(data) or shift > 63:
                raise ValueError("truncated")
            byte = data[pos]
            pos += 1
            value |= (byte & 0x7F) << shift
            if byte < 0x80:
                return value
            shift += 7

    try:
        count = varuint()
        if count > 100_000:
            return None
        vector = {}
        for _ in range(count):
            client = varuint()
            vector[client] = varuint()
        return vector if pos == len(data) else None
    except ValueError:
        return None


def behind(saved_state: str, new_state: str) -> bool:
    """Whether a save from an editor at `new_state` holds less than the body
    already saved at `saved_state`: every edit it has, the saved one has, and
    more. Saves that each hold something the other lacks both go through;
    the editors meet, and the next save holds everything."""
    saved, new = _state_vector(saved_state), _state_vector(new_state)
    if not saved or new is None:
        return False
    return all(saved.get(c, 0) >= clock for c, clock in new.items()) and any(
        clock > new.get(c, 0) for c, clock in saved.items())


def collab_generation(session, page_id: int) -> int:
    info = info_for(session, page_id)
    return info.collab_generation if info else 0


def _lock_page_info(session, page_id: int) -> NotebookPageInfo:
    """Take the write lock for this page's editing state: an UPDATE on
    SQLite (one writer at a time), a row lock on PostgreSQL."""
    info = info_for(session, page_id, create=True)
    session.execute(NotebookPageInfo.__table__.update().where(NotebookPageInfo.page_id_fk == page_id)
                    .values(collab_generation=NotebookPageInfo.collab_generation))
    if session.bind.dialect.name == "postgresql":
        session.execute(select(NotebookPageInfo.id).where(NotebookPageInfo.page_id_fk == page_id).with_for_update())
    return info


def _b64_ok(data) -> bool:
    if not isinstance(data, str) or not data:
        return False
    try:
        base64.b64decode(data, validate=True)
        return True
    except (binascii.Error, ValueError):
        return False


@bp.get("/api/pages/<int:page_id>/sync")
def sync_pull(page_id: int):
    since = request.args.get("since", default=0, type=int)
    gen = request.args.get("gen", default=-1, type=int)
    client = (request.args.get("client") or "")[:40]
    with SessionLocal() as s:
        page, role = load_page(s, page_id)
        current = collab_generation(s, page_id)
        reset = gen != current
        start = 0 if reset else since
        rows = s.execute(select(NotebookSyncUpdate.id, NotebookSyncUpdate.client_id, NotebookSyncUpdate.data)
                         .where(NotebookSyncUpdate.page_id_fk == page_id,
                                NotebookSyncUpdate.generation == current,
                                NotebookSyncUpdate.id > start)
                         .order_by(NotebookSyncUpdate.id).limit(SYNC_BATCH)).all()
        empty = start == 0 and not rows
        updates = [{"id": r.id, "data": r.data} for r in rows if reset or r.client_id != client]
        last = rows[-1].id if rows else start
        cutoff = _now() - PRESENCE_TTL
        peers = s.scalars(select(NotebookPresence).where(NotebookPresence.page_id_fk == page_id,
                                                         NotebookPresence.updated_at >= cutoff,
                                                         NotebookPresence.client_id != client)).all()
        names = display_names(s, [p.username for p in peers])
        inserts = _claim_inserts(s, page_id, client) if client and can_edit_role(role) and not empty else []
        return jsonify({
            "ok": True, "gen": current, "reset": reset, "empty": empty, "updates": updates, "last": last,
            "inserts": inserts,
            "more": len(rows) == SYNC_BATCH, "role": role,
            "peers": [{"client": p.client_id, "username": p.username, "name": names.get(p.username, p.username),
                       "state": p.state} for p in peers],
            "title": page.title, "updated_at": _iso(page.updated_at),
        })


@bp.post("/api/pages/<int:page_id>/sync")
def sync_push(page_id: int):
    data = _json_body()
    client = str(data.get("client") or "")[:40]
    if not client:
        return _fail("client required")
    updates = data.get("updates") or []
    if not isinstance(updates, list) or not all(_b64_ok(u) for u in updates):
        return _fail("updates must be base64 strings")
    if sum(len(u) for u in updates) > MAX_UPDATE_BYTES:
        return _fail("too large", 413)
    with SessionLocal() as s:
        page, role = load_page(s, page_id)
        me = _me()
        last = None
        if updates or data.get("init"):
            if not can_edit_role(role):
                return _fail(gettext("This page is view only."), 403)
            from .signatures import refuse_if_locked
            refused = refuse_if_locked(s, page_id)
            if refused:
                return refused
            info = _lock_page_info(s, page_id)
            if data.get("gen") != info.collab_generation:
                s.rollback()
                return jsonify({"ok": False, "reset": True, "gen": collab_generation(s, page_id)}), 409
            if data.get("init"):
                exists = s.scalar(select(NotebookSyncUpdate.id).where(
                    NotebookSyncUpdate.page_id_fk == page_id,
                    NotebookSyncUpdate.generation == info.collab_generation).limit(1))
                if exists is not None:
                    s.rollback()
                    return jsonify({"ok": False, "initialised": True}), 409
            for chunk in updates:
                row = NotebookSyncUpdate(page_id_fk=page_id, generation=info.collab_generation, client_id=client,
                                         username=me, data=chunk, created_at=_now())
                s.add(row)
                s.flush()
                last = row.id
        awareness = data.get("awareness")
        presence = s.scalar(select(NotebookPresence).where(NotebookPresence.page_id_fk == page_id,
                                                           NotebookPresence.client_id == client))
        if data.get("leaving"):
            if presence is not None:
                s.delete(presence)
        elif awareness is not None or presence is not None or updates:
            if presence is None:
                presence = NotebookPresence(page_id_fk=page_id, client_id=client, username=me, state="")
                s.add(presence)
            if isinstance(awareness, str) and _b64_ok(awareness) and len(awareness) < 64 * 1024:
                presence.state = awareness
            presence.updated_at = _now()
        s.execute(delete(NotebookPresence).where(NotebookPresence.updated_at < _now() - timedelta(minutes=10)))
        s.commit()
        return jsonify({"ok": True, "last": last})


# A pending line is this editor's to add for this long; then another may.
CLAIM_FOR = timedelta(seconds=60)


def _claim_inserts(session, page_id: int, client: str) -> list[dict]:
    """Lines waiting to be added to this page (add_note), handed to one
    editor at a time: this one, unless another claimed them a moment ago."""
    now = _now()
    rows = session.scalars(select(NotebookPendingInsert).where(
        NotebookPendingInsert.page_id_fk == page_id, NotebookPendingInsert.done_at.is_(None))
        .order_by(NotebookPendingInsert.id)).all()
    mine = [r for r in rows if r.claimed_by in ("", client) or (r.claimed_at and now - r.claimed_at > CLAIM_FOR)]
    if not mine:
        return []
    claimed = session.execute(update(NotebookPendingInsert).where(
        NotebookPendingInsert.id.in_([r.id for r in mine]), NotebookPendingInsert.done_at.is_(None),
        (NotebookPendingInsert.claimed_by.in_(("", client))) | (NotebookPendingInsert.claimed_at < now - CLAIM_FOR))
        .values(claimed_by=client, claimed_at=now))
    session.commit()
    if not claimed.rowcount:
        return []
    rows = session.scalars(select(NotebookPendingInsert).where(
        NotebookPendingInsert.page_id_fk == page_id, NotebookPendingInsert.done_at.is_(None),
        NotebookPendingInsert.claimed_by == client).order_by(NotebookPendingInsert.id)).all()
    return [{"id": r.id, "text": r.text, "time": r.time, "via": r.via} for r in rows]


@bp.post("/api/pages/<int:page_id>/inserts/done")
def inserts_done(page_id: int):
    """The editor added these lines to the page."""
    data = _json_body()
    client = str(data.get("client") or "")[:40]
    ids = [i for i in data.get("ids") or [] if isinstance(i, int)]
    with SessionLocal() as s:
        load_page(s, page_id, need="edit")
        s.execute(update(NotebookPendingInsert).where(
            NotebookPendingInsert.page_id_fk == page_id, NotebookPendingInsert.id.in_(ids or [0]),
            NotebookPendingInsert.claimed_by == client, NotebookPendingInsert.done_at.is_(None))
            .values(done_at=_now()))
        s.commit()
        return jsonify({"ok": True})


LOG_HEADING = re.compile(r"^#{1,6}\s+log\s*$", re.I | re.M)


def append_log_line(markdown: str, line: str) -> str:
    """The page's Markdown with `line` (already "- **10:42** text") at the end
    of its Log section, the way the editor's Log button adds one (made at
    the end of the page if there is none)."""
    text = (markdown or "").rstrip("\n")
    heading = LOG_HEADING.search(text)
    if heading is None:
        return f"{text}\n\n## Log\n\n{line}\n" if text else f"## Log\n\n{line}\n"
    following = re.search(r"^#{1,6}\s", text[heading.end():], re.M)
    end = heading.end() + following.start() if following else len(text)
    section, rest = text[:end].rstrip("\n"), text[end:].strip("\n")
    last = section.splitlines()[-1]
    joiner = "\n" if re.match(r"\s*[-*] ", last) else "\n\n"     # the Log's list goes on
    return f"{section}{joiner}{line}\n" + (f"\n{rest}\n" if rest else "")


@bp.post("/api/notes")
def add_note():
    """A line for the Log of a page: today's daily log (made if it doesn't
    exist yet, as /today does) or a page the person may edit. A page nobody
    has open in the live editor gets it at once; one that is open gets it
    from the next editor that polls it (_claim_inserts)."""
    data = _json_body() if request.is_json else request.form.to_dict()
    text = " ".join(str(data.get("text") or "").split())[:2000]
    if not text:
        return _fail(gettext("Write the note to add."))
    when = str(data.get("time") or "").strip()
    if when and not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", when):
        return _fail(gettext("time is a time of day, like 14:30."))
    via = " ".join(str(data.get("via") or "").split())[:80]
    with SessionLocal() as s:
        me = _me()
        if data.get("page_id"):
            page, _role = load_page(s, _int(data["page_id"]) or 0, need="edit")
        else:
            page = _daily_page(s, me, date.today())
        if not when:
            from .web import local_time
            when = local_time(datetime.utcnow()).strftime("%H:%M")
        gen = collab_generation(s, page.id)
        live = s.scalar(select(NotebookSyncUpdate.id).where(NotebookSyncUpdate.page_id_fk == page.id,
                                                            NotebookSyncUpdate.generation == gen).limit(1))
        if live is None:
            line = f"- **{when}** {text}" + (f" _(via {via})_" if via else "")
            page.body = append_log_line(page.body or "", line)
            page.updated_at = _now()
            record_edit(s, page, me)
        else:
            s.add(NotebookPendingInsert(page_id_fk=page.id, text=text, time=when, via=via, created_by=me))
        s.commit()
        return jsonify({"ok": True, "page_id": page.id, "pending": live is not None, "title": page.title,
                        "url": page_url(page.id)})


def _daily_page(session, me: str, day: date) -> NotebookPage:
    page = session.scalar(select(NotebookPage)
                          .join(NotebookTab, NotebookPage.tab_id_fk == NotebookTab.id)
                          .join(NotebookPageInfo, NotebookPageInfo.page_id_fk == NotebookPage.id)
                          .where(NotebookTab.owner_username == me, NotebookPageInfo.kind == "daily",
                                 NotebookPageInfo.day == day).limit(1))
    if page is None:
        tab = folder_for(session, me)
        page = new_page(session, tab, _today_label(day), daily_body(session, me, day), kind="daily", day=day)
        page.entry_date = day
        session.flush()
    return page


# ---------------------------------------------------------------- the daily log's Plan (GitHub #181)

DAILY_PLACEHOLDER = "What to get done today"
PLAN_HEADING = re.compile(r"^#{1,6}\s+plan\s*$", re.I | re.M)
PLAN_TASK = re.compile(r"[-*] \[([ xX])\] ?(.*)")


def unticked_plan(markdown: str) -> list[str]:
    """A daily log's Plan lines still to do: each unticked task, with the
    lines indented under it; a ticked one goes with what is under it."""
    heading = PLAN_HEADING.search(markdown or "")
    if heading is None:
        return []
    rest = markdown[heading.end():]
    following = re.search(r"^#{1,6}\s", rest, re.M)
    out, keep = [], False
    for line in (rest[:following.start()] if following else rest).splitlines():
        if not line.strip():
            continue
        if line[0] in " \t":
            if keep:
                out.append(line)
            continue
        task = PLAN_TASK.fullmatch(line)
        keep = bool(task) and task.group(1) == " " and task.group(2).strip() not in ("", DAILY_PLACEHOLDER)
        if keep:
            out.append(line)
    return out


def _plan_text(title: str) -> str:
    return re.sub(r"([\[\]])", r"\\\1", " ".join(str(title or "").split()))


def due_today_lines(session, me: str, day: date) -> list[str]:
    """The day's own things from the calendar as Plan lines: events and
    to-dos, experiment and protocol steps, equipment booked, fly or supply
    dates. The whole-day ones first, then by time; each that has a page is
    a link to it. Not to-dos without a day, done ones or days away."""
    from .calendar_routes import calendar_items
    undated = set(session.scalars(select(TaskItem.id).where(
        TaskItem.owner == me, TaskItem.due_date.is_(None), TaskItem.start_at.is_(None))))
    whole_day, timed = [], []
    for item in calendar_items(session, day, day, owner=me, external=False):
        raw = item.get("raw") or {}
        if item.get("kind") == "away" or raw.get("done") or (item.get("kind") == "task" and raw.get("rowId") in undated):
            continue
        text = _plan_text(item.get("title"))
        if not text:
            continue
        if raw.get("href"):
            text = f"[{text}]({raw['href']})"
        start = str(item.get("start") or "")
        if item.get("isAllday") or start[:10] != day.isoformat():
            whole_day.append(f"- [ ] {text}")
        else:
            timed.append((start, f"- [ ] {start[11:16]} {text}"))
    return whole_day + [line for _start, line in sorted(timed, key=lambda t: t[0])]


def daily_body(session, me: str, day: date) -> str:
    """A new daily log: its Plan holds what is due that day and the lines
    left unticked in the last log before it."""
    try:
        due = due_today_lines(session, me, day)
    except Exception:   # the day's log opens whatever the calendar does
        from flask import current_app
        current_app.logger.exception("Could not list what is due for the daily log")
        due = []
    last = session.scalar(select(NotebookPage)
                          .join(NotebookTab, NotebookPage.tab_id_fk == NotebookTab.id)
                          .join(NotebookPageInfo, NotebookPageInfo.page_id_fk == NotebookPage.id)
                          .where(NotebookTab.owner_username == me, NotebookPageInfo.kind == "daily",
                                 NotebookPageInfo.day < day)
                          .order_by(NotebookPageInfo.day.desc()).limit(1))
    carried = unticked_plan(last.body) if last is not None else []
    seen = set(due)
    carried = [line for line in carried if line not in seen]
    plan = due + carried
    body = STARTERS["daily"]["body"]
    return body.replace(f"- [ ] {DAILY_PLACEHOLDER}", "\n".join(plan)) if plan else body


def daily_start_key(username: str) -> str:
    return f"notebook.daily-start.{username}"


def opens_on_daily_log(session, username: str) -> bool:
    """Whether the person has the notebook open on each day's log."""
    from . import inventory_service
    return inventory_service.get_setting(session, daily_start_key(username), "") == "1"


def daily_log_waiting(session, me: str) -> bool:
    """The notebook opened with nothing asked for, by someone who keeps a
    daily log this way, before today's is made: it opens on today's."""
    if not opens_on_daily_log(session, me):
        return False
    return session.scalar(select(NotebookPage.id)
                          .join(NotebookTab, NotebookPage.tab_id_fk == NotebookTab.id)
                          .join(NotebookPageInfo, NotebookPageInfo.page_id_fk == NotebookPage.id)
                          .where(NotebookTab.owner_username == me, NotebookPageInfo.kind == "daily",
                                 NotebookPageInfo.day == date.today()).limit(1)) is None


@bp.post("/api/daily-start")
def daily_start():
    """Open the notebook on each day's log, the first time it is opened
    that day, or not."""
    from . import inventory_service
    on = bool(_json_body().get("on"))
    with SessionLocal() as s:
        inventory_service.set_setting(s, daily_start_key(_me()), "1" if on else "")
        s.commit()
    return jsonify({"ok": True, "on": on})


@bp.post("/api/pages/<int:page_id>/sync/compact")
def sync_compact(page_id: int):
    """Replace the updates up to `upto` with one update holding the whole
    state (sent by an editor that has them all), so the log stays short."""
    data = _json_body()
    state, upto = data.get("state"), data.get("upto")
    if not _b64_ok(state) or not isinstance(upto, int):
        return _fail("state and upto required")
    with SessionLocal() as s:
        load_page(s, page_id, need="edit")
        info = _lock_page_info(s, page_id)
        if data.get("gen") != info.collab_generation:
            s.rollback()
            return jsonify({"ok": False, "reset": True}), 409
        s.execute(delete(NotebookSyncUpdate).where(NotebookSyncUpdate.page_id_fk == page_id,
                                                   NotebookSyncUpdate.generation == info.collab_generation,
                                                   NotebookSyncUpdate.id <= upto))
        s.add(NotebookSyncUpdate(page_id_fk=page_id, generation=info.collab_generation,
                                 client_id=str(data.get("client") or "")[:40], username=_me(), data=state))
        s.commit()
        return jsonify({"ok": True})


# ---------------------------------------------------------------- one page

def _pdf_text(session, page: NotebookPage, info) -> str:
    """What a paper note's PDF has to search (app/paper_files.state), read
    now if it hasn't been; "" for a page with no PDF."""
    if not info or info.kind != "reading":
        return ""
    from . import paper_files
    upload = paper_files.upload_of(property_map(page.properties).get(PDF, ""), session)
    if not upload:
        return ""
    found = paper_files.state(session, upload)
    if found == "reading":
        paper_files.read_soon([upload])
    return found


def page_payload(session, page: NotebookPage, role: str) -> dict:
    info = info_for(session, page.id)
    owner = owner_of(page)
    names = display_names(session, [owner, info.presenter if info else "", info.edited_by if info else ""])
    shares = session.scalars(select(NotebookShare).where(NotebookShare.page_id_fk == page.id)).all()
    open_comments = session.scalar(select(func.count(NotebookComment.id)).where(
        NotebookComment.page_id_fk == page.id, NotebookComment.parent_id.is_(None),
        NotebookComment.resolved.is_(False))) or 0
    release = session.scalar(select(func.max(NotebookVersion.number)).where(
        NotebookVersion.page_id_fk == page.id, NotebookVersion.kind == "release"))
    protocol = None
    if info and info.protocol_page_id:
        source = session.get(NotebookPage, info.protocol_page_id)
        if source is not None and role_for(session, source) is not None:
            protocol = {"id": source.id, "title": source.title, "version": info.protocol_version}
    try:
        props = json.loads(page.properties) if page.properties else []
    except ValueError:
        props = []
    from . import signatures
    locked = signatures.is_locked(session, page.id)
    last_sign = next((r for r in reversed(signatures.history(session, page.id)) if r.action == "sign"), None)
    return {
        "signed_by": {"name": last_sign.name or last_sign.username, "at": _iso(last_sign.signed_at),
                      "local": last_sign.signed_at.replace(tzinfo=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")}
        if last_sign else None,
        # Signed and locked: everyone reads it as a viewer; "real_role" keeps
        # what the person may do otherwise (the owner still shares it).
        "locked": locked, "signed": signatures.is_signed(session, page.id), "real_role": role,
        "id": page.id, "tab_id": page.tab_id_fk, "title": page.title, "body": page.body or "",
        "entry_date": _iso(page.entry_date), "properties": props if isinstance(props, list) else [],
        "cover": property_map(page.properties).get(COVER, ""),
        "pdf_text": _pdf_text(session, page, info),
        "created_at": _iso(page.created_at), "updated_at": _iso(page.updated_at),
        "role": "view" if locked else role, "owner": owner, "owner_name": names.get(owner, owner),
        "kind": info.kind if info else "note", "status": info.status if info else "",
        "tags": tag_list(info.tags if info else ""),
        "started_at": _iso(info.started_at if info else None),
        "finished_at": _iso(info.finished_at if info else None),
        "presenter": info.presenter if info else "",
        "presenter_name": names.get(info.presenter, "") if info and info.presenter else "",
        "series_id": info.series_id if info else None,
        "day": _iso(info.day if info else None),
        # A daily log: whether its owner has the notebook open on each day's.
        "daily_start": bool(info and info.kind == "daily" and opens_on_daily_log(session, owner)),
        "edited_by": info.edited_by if info else "",
        "edited_by_name": names.get(info.edited_by, "") if info and info.edited_by else "",
        "gen": info.collab_generation if info else 0,
        "shared": bool(shares), "share_count": len(shares),
        "shared_with_lab": any(sh.username == EVERYONE for sh in shares),
        "open_comments": open_comments,
        "release": release,
        "protocol": protocol,
        # A protocol: the library folder it is in, and the folders there are.
        "folder_id": info.folder_id if info else None,
        "folders": folder_list(session, "protocol") if info and info.kind == "protocol" else [],
        # Where it is, for the breadcrumb: its topic (folder) and the pages
        # it sits under, nearest last.
        "tab_title": page.tab.title if page.tab else "",
        "tab_icon": topic_icon(page.tab) if page.tab else "folder",
        # The topics that topic sits in, outermost first (only its owner's).
        "tab_path": topic_path(session, page.tab) if page.tab and role == "owner" else [],
        "parents": parents_of(session, page),
        "favorite": session.scalar(select(NotebookFavorite.id).where(
            NotebookFavorite.username == _me(), NotebookFavorite.page_id_fk == page.id)) is not None,
    }


def topic_path(session, tab: NotebookTab) -> list[dict]:
    """The topics a topic sits in, outermost first (not itself)."""
    mine = session.scalars(select(NotebookTab).where(NotebookTab.owner_username == tab.owner_username)).all()
    up, by_id = topic_parents(mine), {t.id: t for t in mine}
    chain, here = [], up.get(tab.id)
    while here is not None:
        chain.append({"id": here, "title": by_id[here].title, "icon": topic_icon(by_id[here])})
        here = up.get(here)
    return list(reversed(chain))


def parents_of(session, page: NotebookPage, limit: int = 4) -> list[dict]:
    """The pages a sub-page sits under, outermost first, as far as this
    person can open them (and no further than `limit`, or round a loop)."""
    chain, seen = [], {page.id}
    info = info_for(session, page.id)
    while info is not None and info.parent_page_id and info.parent_page_id not in seen and len(chain) < limit:
        parent = session.get(NotebookPage, info.parent_page_id)
        if parent is None or role_for(session, parent) is None:
            break
        chain.append({"id": parent.id, "title": parent.title or "Untitled page"})
        seen.add(parent.id)
        info = info_for(session, parent.id)
    return list(reversed(chain))


def with_subpages(session, page: NotebookPage) -> list[NotebookPage]:
    """A page and the sub-pages under it (at any depth) in the same folder."""
    out, queue, seen = [page], [page], {page.id}
    while queue:
        here = queue.pop(0)
        ids = session.scalars(select(NotebookPageInfo.page_id_fk).where(NotebookPageInfo.parent_page_id == here.id)).all()
        for child in session.scalars(select(NotebookPage).where(NotebookPage.id.in_(ids))) if ids else []:
            if child.id not in seen and child.tab_id_fk == page.tab_id_fk:
                seen.add(child.id)
                out.append(child)
                queue.append(child)
    return out


def parent_ids(page_ids: list[int]) -> dict[int, int]:
    """page id -> the page it was made in, for those that have one."""
    if not page_ids:
        return {}
    with SessionLocal() as s:
        return {pid: parent for pid, parent in s.execute(
            select(NotebookPageInfo.page_id_fk, NotebookPageInfo.parent_page_id)
            .where(NotebookPageInfo.page_id_fk.in_(page_ids), NotebookPageInfo.parent_page_id.is_not(None)))}


def page_tree(pages: list[dict]) -> list[dict]:
    """A folder's pages with each sub-page under its parent (as "children"),
    in their order; one whose parent is elsewhere stays at the top."""
    by_id = {p["id"]: dict(p, children=[]) for p in pages}
    top = []
    for p in pages:
        node = by_id[p["id"]]
        parent = by_id.get(p.get("parent_id"))
        # Never under itself or its own sub-page (a loop is shown flat).
        seen, up = {p["id"]}, parent
        while up is not None and up["id"] not in seen:
            seen.add(up["id"])
            up = by_id.get(up.get("parent_id"))
        if parent is not None and up is None:
            parent["children"].append(node)
        else:
            top.append(node)
    return top


def page_link_pattern(page_id: int) -> str:
    """How a page is linked in another page's Markdown: [title](/notebook?page=12)."""
    return f"%/notebook?page={int(page_id)})%"


def linked_from(session, page_id: int) -> list[dict]:
    """The pages this person can open whose text links this one."""
    stmt = accessible_filter(select(NotebookPage.id, NotebookPage.title, NotebookTab.owner_username)
                             .join(NotebookTab, NotebookPage.tab_id_fk == NotebookTab.id)
                             .where(NotebookPage.id != page_id,
                                    or_(NotebookPage.body.like(page_link_pattern(page_id)),
                                        # a paper cited there: (Smith et al., 2024)
                                        NotebookPage.body.like(f"%/notebook?page={int(page_id)}&cite=1)%"))))
    rows = session.execute(stmt.order_by(NotebookPage.updated_at.desc()).limit(50)).all()
    names = display_names(session, [r.owner_username for r in rows])
    return [{"id": r.id, "title": r.title or "Untitled page", "owner_name": names.get(r.owner_username, r.owner_username),
             "url": page_url(r.id)} for r in rows]


def sidebar(session, user=None) -> dict:
    """What the notebook's sidebar lists beside the person's own topics."""
    me = access.username(user)
    shared_rows = session.execute(
        select(NotebookPage.id, NotebookPage.title, NotebookPage.updated_at, NotebookTab.owner_username)
        .join(NotebookTab, NotebookPage.tab_id_fk == NotebookTab.id)
        .where(NotebookPage.id.in_(shared_page_ids(session, user)), NotebookTab.owner_username != me,
               NotebookPage.tab_id_fk.not_in(list(topic_shares(session, user)) or [0]))
        .order_by(NotebookPage.updated_at.desc()).limit(40)).all()
    names = display_names(session, [r.owner_username for r in shared_rows])
    kinds = dict(session.execute(accessible_filter(
        select(NotebookPageInfo.page_id_fk, NotebookPageInfo.kind)
        .join(NotebookPage, NotebookPageInfo.page_id_fk == NotebookPage.id)
        .join(NotebookTab, NotebookPage.tab_id_fk == NotebookTab.id), user)).all())
    base = accessible_filter(select(NotebookPage.id, NotebookPage.title, NotebookPage.updated_at,
                                    NotebookTab.owner_username, NotebookPageInfo.kind, NotebookPageInfo.status)
                             .join(NotebookTab, NotebookPage.tab_id_fk == NotebookTab.id)
                             .join(NotebookPageInfo, NotebookPageInfo.page_id_fk == NotebookPage.id), user)
    protocols = session.execute(base.where(NotebookPageInfo.kind == "protocol")
                                .order_by(NotebookPage.title).limit(60)).all()
    running = session.execute(base.where(NotebookPageInfo.kind == "experiment",
                                         NotebookPageInfo.status.in_(["planned", "running"]))
                              .order_by(NotebookPage.updated_at.desc()).limit(20)).all()
    names.update(display_names(session, [r.owner_username for r in protocols]))
    starred = favorite_ids(session, user)
    titles = dict(session.execute(select(NotebookPage.id, NotebookPage.title)
                                  .where(NotebookPage.id.in_(starred))).all()) if starred else {}
    return {
        "shared": [{"id": r.id, "title": r.title, "owner": r.owner_username,
                    "owner_name": names.get(r.owner_username, r.owner_username), "kind": kinds.get(r.id, "note"),
                    "updated_at": _iso(r.updated_at)} for r in shared_rows],
        "protocols": [{"id": r.id, "title": r.title, "owner": r.owner_username,
                       "owner_name": names.get(r.owner_username, r.owner_username)} for r in protocols],
        "running": [{"id": r.id, "title": r.title, "status": r.status} for r in running],
        "favorites": [{"id": pid, "title": titles.get(pid) or "Untitled page", "kind": kinds.get(pid, "note")}
                      for pid in starred],
        "tags": tag_counts(session, user)[:30],
        "kinds_by_page": kinds,
    }


def tag_counts(session, user=None) -> list[dict]:
    stmt = accessible_filter(select(NotebookPageInfo.tags)
                             .join(NotebookPage, NotebookPageInfo.page_id_fk == NotebookPage.id)
                             .join(NotebookTab, NotebookPage.tab_id_fk == NotebookTab.id)
                             .where(NotebookPageInfo.tags != ""), user)
    counts: dict[str, int] = {}
    for stored in session.scalars(stmt).all():
        for tag in tag_list(stored):
            counts[tag] = counts.get(tag, 0) + 1
    return [{"tag": t, "count": c} for t, c in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]


# ---------------------------------------------------------------- topics, their order, favourites

# Inbox holds what has no place yet. A page that one of the notebook's
# libraries lists has one: a protocol (Protocols), a paper or a talk
# (Reading), a meeting series' note (Meetings). Inbox leaves those to it; a
# meeting note of no series stays, as no library lists it.
INBOX = "Inbox"


def library_page_ids(session, page_ids) -> set[int]:
    """Of these pages, those a library of the notebook lists."""
    ids = list(page_ids)
    if not ids:
        return set()
    return set(session.scalars(select(NotebookPageInfo.page_id_fk).where(
        NotebookPageInfo.page_id_fk.in_(ids),
        or_(NotebookPageInfo.kind.in_(("protocol",) + READING_KINDS),
            and_(NotebookPageInfo.kind == "meeting", NotebookPageInfo.series_id.is_not(None))))).all())


def is_inbox(tab: NotebookTab) -> bool:
    return tab.title == INBOX and tab.parent_tab_id is None


def topic_icon(tab: NotebookTab) -> str:
    if is_inbox(tab):
        return "archive"
    # One of ours, an emoji or an SVG of their own (app/topic_icons.py).
    from . import topic_icons
    return tab.icon if tab.icon and topic_icons.valid(tab.icon, FOLDER_ICONS) else "folder"


def topic_parents(tabs) -> dict[int, int | None]:
    """topic id -> the topic it sits in, among these (one person's topics):
    None for one at the top, or whose topic has gone, or round a loop."""
    by_id = {t.id: t for t in tabs}
    out = {}
    for tab in tabs:
        parent, seen = by_id.get(tab.parent_tab_id), {tab.id}
        up = parent
        while up is not None and up.id not in seen:
            seen.add(up.id)
            up = by_id.get(up.parent_tab_id)
        out[tab.id] = parent.id if parent is not None and up is None else None
    return out


def topic_tree(session, tabs, kinds: dict[int, str], parents: dict[int, int] | None = None) -> list[dict]:
    """One person's topics, in the sidebar's order, as a list where each
    comes after the topic it sits in ("depth" deep, "path" the titles down
    to it), with its pages ("pages" nested as sub-pages, "flat" all) and the
    topics inside it ("topics", the same dicts). Inbox leaves out what a
    library lists."""
    tabs = sorted(tabs, key=lambda t: (t.position or 0, t.id))
    up = topic_parents(tabs)
    hidden = library_page_ids(session, [p.id for t in tabs if is_inbox(t) for p in t.pages])
    nodes = {}
    for tab in tabs:
        flat = [{"id": page.id, "title": page.title, "tab_id": tab.id, "updated_at": _iso(page.updated_at),
                 "kind": kinds.get(page.id, "note"), "parent_id": (parents or {}).get(page.id)}
                for page in tab.pages if page.id not in hidden]
        nodes[tab.id] = {"id": tab.id, "title": tab.title, "icon": topic_icon(tab), "inbox": is_inbox(tab),
                         "parent_id": up[tab.id], "pages": page_tree(flat), "flat": flat, "topics": []}
    roots = []
    for tab in tabs:
        node = nodes[tab.id]
        (nodes[node["parent_id"]]["topics"] if node["parent_id"] else roots).append(node)
    out = []

    def walk(node, depth, path):
        node["depth"], node["path"] = depth, path + [node["title"]]
        node["indent"] = "\u2003" * depth        # em spaces, to indent it in a menu
        out.append(node)
        for child in node["topics"]:
            walk(child, depth + 1, node["path"])
    for node in roots:
        walk(node, 0, [])
    return out


def _my_topic(session, raw) -> NotebookTab:
    tab = session.get(NotebookTab, _int(raw) or 0)
    if tab is None or tab.owner_username != _me():
        abort(404)
    return tab


def _place(items, item, before=None, after=None) -> list:
    """The items with `item` taken out and put back before `before`, after
    `after`, or at the end."""
    rest = [x for x in items if x is not item]
    if before is not None and before in rest:
        rest.insert(rest.index(before), item)
    elif after is not None and after in rest:
        rest.insert(rest.index(after) + 1, item)
    else:
        rest.append(item)
    return rest


def move_page(session, page: NotebookPage, tab: NotebookTab) -> None:
    """Put a page in a topic, at its end, with the pages made inside it. A
    sub-page moved on its own is a page of its new topic, unless the page
    it was made in is there too."""
    if page.tab_id_fk == tab.id:
        return
    top = _next_position(session, tab.id)
    for n, moving in enumerate(with_subpages(session, page)):
        moving.tab_id_fk = tab.id
        moving.position = top + n
    info = info_for(session, page.id)
    if info is not None and info.parent_page_id:
        parent = session.get(NotebookPage, info.parent_page_id)
        if parent is None or parent.tab_id_fk != tab.id:
            info.parent_page_id = None


@bp.post("/api/topics/<int:tab_id>")
def topic_edit(tab_id: int):
    """A topic's name and icon."""
    data = _json_body()
    with SessionLocal() as s:
        tab = _my_topic(s, tab_id)
        if "title" in data:
            title = " ".join(str(data.get("title") or "").split())[:160]
            if not title:
                return _fail(gettext("A topic needs a name."))
            tab.title = title
        if "icon" in data:
            from . import topic_icons
            icon = topic_icons.from_form(data.get("icon"), FOLDER_ICONS)
            if icon is None:
                return _fail(gettext("Choose one of the icons shown, an emoji or an SVG."))
            tab.icon = icon
        s.commit()
        return jsonify({"ok": True, "id": tab.id, "title": tab.title, "icon": topic_icon(tab)})


@bp.post("/api/topic-icons")
def topic_icon_upload():
    """An SVG of one's own for a topic's icon: cleaned, kept as an upload,
    and its value for the topic ("svg:uploads/…", app/topic_icons.py)."""
    from pathlib import Path
    from . import topic_icons, uploads
    upload = request.files.get("svg")
    data = upload.read(topic_icons.SVG_MAX + 1) if upload else b""
    if len(data) > topic_icons.SVG_MAX:
        return _fail(gettext("That SVG is too big: up to 100 KB."))
    value = topic_icons.save_svg(data, Path(uploads.UPLOAD_DIR))
    if value is None:
        return _fail(gettext("That isn't an SVG drawing BioManager can show."))
    with SessionLocal() as s:
        uploads.note_uploader(s, value[len(topic_icons.SVG):], _me())
        s.commit()
    return jsonify({"ok": True, "icon": value, "url": "/static/" + value[len(topic_icons.SVG):]})


@bp.post("/api/topics/<int:tab_id>/place")
def topic_place(tab_id: int):
    """Put a topic inside another ("parent_id"; none: at the top), before or
    after one beside it there ("before_id", "after_id"; neither: last).
    Inbox stays at the top, and holds no topics."""
    data = _json_body()
    with SessionLocal() as s:
        tab = _my_topic(s, tab_id)
        mine = s.scalars(select(NotebookTab).where(NotebookTab.owner_username == _me())).all()
        up = topic_parents(mine)
        parent = _my_topic(s, data["parent_id"]) if data.get("parent_id") else None
        if parent is not None:
            if is_inbox(tab) or is_inbox(parent):
                return _fail(gettext("Inbox stays at the top, with no topics inside it."))
            here = parent.id
            while here is not None:
                if here == tab.id:
                    return _fail(gettext("A topic cannot go inside itself or a topic inside it."))
                here = up.get(here)
        tab.parent_tab_id = parent.id if parent is not None else None
        up[tab.id] = tab.parent_tab_id
        siblings = sorted((t for t in mine if up[t.id] == tab.parent_tab_id),
                          key=lambda t: (t.position or 0, t.id))
        by_id = {t.id: t for t in siblings}
        order = _place(siblings, tab, by_id.get(_int(data.get("before_id"))), by_id.get(_int(data.get("after_id"))))
        for n, sibling in enumerate(order, start=1):
            sibling.position = n
        s.commit()
        return jsonify({"ok": True, "id": tab.id, "parent_id": tab.parent_tab_id})


@bp.post("/api/pages/<int:page_id>/place")
def page_place(page_id: int):
    """Put a page of one's own in a topic ("tab_id"), before or after a page
    there ("before_id", "after_id"; neither: last), under the page it then
    sits beside ("parent_page_id"; none: a page of the topic itself). The
    pages made inside it come along."""
    data = _json_body()
    with SessionLocal() as s:
        page = s.get(NotebookPage, page_id)
        if page is None or owner_of(page) != _me():
            abort(404)
        tab = _my_topic(s, data.get("tab_id") or page.tab_id_fk)
        move_page(s, page, tab)
        s.flush()
        info = info_for(s, page.id, create=True)
        parent_id = _int(data.get("parent_page_id"))
        if "parent_page_id" in data:
            block = {p.id for p in with_subpages(s, page)}
            parent = s.get(NotebookPage, parent_id or 0)
            info.parent_page_id = parent.id if parent is not None and parent.tab_id_fk == tab.id and parent.id not in block else None
        pages = s.scalars(select(NotebookPage).where(NotebookPage.tab_id_fk == tab.id)
                          .order_by(NotebookPage.position, NotebookPage.id)).all()
        by_id = {p.id: p for p in pages}
        order = _place(pages, page, by_id.get(_int(data.get("before_id"))), by_id.get(_int(data.get("after_id"))))
        for n, each in enumerate(order, start=1):
            each.position = n
        s.commit()
        return jsonify({"ok": True, "tab_id": tab.id, "page_id": page.id})


def page_cards(session, pages, user=None) -> list[dict]:
    """Pages as the topic view and the notebook's home show them: kind,
    status, first words, when, whose, starred, how many pages inside."""
    pages = list(pages)
    ids = [p.id for p in pages]
    if not ids:
        return []
    infos = {i.page_id_fk: i for i in session.scalars(select(NotebookPageInfo).where(NotebookPageInfo.page_id_fk.in_(ids)))}
    inside = dict(session.execute(select(NotebookPageInfo.parent_page_id, func.count(NotebookPageInfo.id))
                                  .where(NotebookPageInfo.parent_page_id.in_(ids))
                                  .group_by(NotebookPageInfo.parent_page_id)).all())
    starred = set(favorite_ids(session, user))
    me = access.username(user)
    owners = {p.id: owner_of(p) for p in pages}
    tab_icons = dict(session.execute(select(NotebookTab.id, NotebookTab.icon)
                                     .where(NotebookTab.id.in_({p.tab_id_fk for p in pages}))).all())
    names = display_names(session, [o for o in owners.values() if o != me])
    out = []
    for page in pages:
        info = infos.get(page.id)
        owner = owners[page.id]
        out.append({"id": page.id, "title": page.title or "Untitled page", "kind": info.kind if info else "note",
                    "status": info.status if info else "", "gist": _gist(page.body),
                    "cover": property_map(page.properties).get(COVER, ""),
                    "updated_at": _iso(page.updated_at), "entry_date": _iso(page.entry_date),
                    "favorite": page.id in starred, "inside": inside.get(page.id, 0),
                    "owner_name": "" if owner == me else names.get(owner, owner),
                    "shape": page_shape(page.body), "tab_icon": tab_icons.get(page.tab_id_fk) or ""})
    return out


_STEP_LINE = re.compile(r"^\s*(?:\d+[.)]|[-*+]\s+\[[ xX]\])\s+\S")


def page_shape(body: str) -> str:
    """What a page's card sketches: "sheet" for a data sheet or a table,
    "steps" for numbered steps or a checklist, else "text"."""
    body = body or ""
    if "```sheet" in body or re.search(r"^\s*\|.*\|\s*$\n^\s*\|[\s:|-]+\|\s*$", body, re.M):
        return "sheet"
    if sum(1 for line in body.split("\n") if _STEP_LINE.match(line)) >= 2:
        return "steps"
    return "text"


def favorite_ids(session, user=None) -> list[int]:
    """The pages this person starred that they may still open, in their order."""
    me = access.username(user)
    rows = session.execute(accessible_filter(
        select(NotebookFavorite.page_id_fk).join(NotebookPage, NotebookFavorite.page_id_fk == NotebookPage.id)
        .join(NotebookTab, NotebookPage.tab_id_fk == NotebookTab.id)
        .where(NotebookFavorite.username == me), user)
        .order_by(NotebookFavorite.position, NotebookFavorite.id)).all()
    return [r[0] for r in rows]


@bp.post("/api/pages/<int:page_id>/favorite")
def page_favorite(page_id: int):
    """Star a page, to keep it under Favorites ("on": false takes it off)."""
    data = _json_body()
    with SessionLocal() as s:
        page, _role = load_page(s, page_id)
        me = _me()
        row = s.scalar(select(NotebookFavorite).where(NotebookFavorite.username == me,
                                                      NotebookFavorite.page_id_fk == page.id))
        on = bool(data.get("on", True))
        if on and row is None:
            top = s.scalar(select(func.max(NotebookFavorite.position)).where(NotebookFavorite.username == me)) or 0
            s.add(NotebookFavorite(username=me, page_id_fk=page.id, position=top + 1, created_at=_now()))
        elif not on and row is not None:
            s.delete(row)
        s.commit()
        return jsonify({"ok": True, "page_id": page.id, "favorite": on})


@bp.post("/api/favorites/<int:page_id>/place")
def favorite_place(page_id: int):
    """Move a starred page before or after another in Favorites."""
    data = _json_body()
    with SessionLocal() as s:
        rows = s.scalars(select(NotebookFavorite).where(NotebookFavorite.username == _me())
                         .order_by(NotebookFavorite.position, NotebookFavorite.id)).all()
        by_page = {r.page_id_fk: r for r in rows}
        if page_id not in by_page:
            abort(404)
        order = _place(rows, by_page[page_id], by_page.get(_int(data.get("before_id"))),
                       by_page.get(_int(data.get("after_id"))))
        for n, row in enumerate(order, start=1):
            row.position = n
        s.commit()
        return jsonify({"ok": True})


@bp.get("/api/pages/<int:page_id>")
def page_get(page_id: int):
    with SessionLocal() as s:
        page, role = load_page(s, page_id)
        return jsonify({"ok": True, "page": page_payload(s, page, role)})


@bp.post("/api/pages/<int:page_id>/meta")
def page_meta(page_id: int):
    data = _json_body()
    with SessionLocal() as s:
        page, _role = load_page(s, page_id, need="edit")
        info = info_for(s, page.id, create=True)
        if "kind" in data and data["kind"] in KINDS:
            info.kind = data["kind"]
        if "status" in data and data["status"] in STATUSES:
            info.status = data["status"]
            if info.status == "running" and info.started_at is None:
                info.started_at = _now()
            if info.status in ("done", "failed") and info.finished_at is None:
                info.finished_at = _now()
            if info.status in ("", "planned"):
                info.finished_at = None
        if "tags" in data:
            info.tags = normalize_tags(data["tags"])
        if "presenter" in data:
            info.presenter = str(data["presenter"] or "")[:80]
        action = data.get("action")
        if action == "start":
            info.started_at, info.status, info.finished_at = _now(), "running", None
            if info.kind == "note":
                info.kind = "experiment"
        elif action == "finish":
            info.finished_at = _now()
            info.status = data.get("outcome") if data.get("outcome") in ("done", "failed") else "done"
            if info.started_at is None:
                info.started_at = info.finished_at
        page.updated_at = _now()
        s.commit()
        return jsonify({"ok": True, "page": page_payload(s, page, role_for(s, page))})


@bp.get("/api/pages/<int:page_id>/export.md")
def page_export(page_id: int):
    with SessionLocal() as s:
        page, _role = load_page(s, page_id)
        info = info_for(s, page.id)
        front = ["---", f"title: {json.dumps(page.title or 'Untitled page', ensure_ascii=False)}"]
        if page.entry_date:
            front.append(f"date: {page.entry_date.isoformat()}")
        if info and info.kind != "note":
            front.append(f"kind: {info.kind}")
        if info and info.status:
            front.append(f"status: {info.status}")
        if info and tag_list(info.tags):
            front.append("tags: [" + ", ".join(json.dumps(t, ensure_ascii=False) for t in tag_list(info.tags)) + "]")
        front.append(f"author: {owner_of(page)}")
        front.append("---")
        text = "\n".join(front) + "\n\n" + (page.body or "")
        name = re.sub(r"[^\w.-]+", "-", page.title or "page").strip("-")[:60] or "page"
        return Response(text, mimetype="text/markdown; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}.md"'})


FRONT_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.S)


@bp.post("/api/import")
def page_import():
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        return _fail(gettext("Pick a Markdown file."))
    raw = upload.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        return _fail(gettext("That file is over 2 MB."), 413)
    text = raw.decode("utf-8", errors="replace").replace("\r\n", "\n")
    title, tags, kind = "", [], "note"
    match = FRONT_RE.match(text)
    if match:
        for line in match.group(1).splitlines():
            key, _, value = line.partition(":")
            value = value.strip().strip('"').strip("'")
            if key.strip() == "title":
                title = value
            elif key.strip() == "tags":
                tags = [t.strip().strip('"\'') for t in value.strip("[]").split(",")]
            elif key.strip() == "kind" and value in KINDS:
                kind = value
        text = text[match.end():]
    if not title:
        heading = re.search(r"^#\s+(.+)$", text, re.M)
        title = heading.group(1).strip() if heading else re.sub(r"\.(md|markdown|txt)$", "", upload.filename, flags=re.I)
    with SessionLocal() as s:
        # A protocol may be filed in a folder of the library as it comes in.
        folder = _folder(s, request.form.get("folder_id"), "protocol")
        if folder is not None and kind != "protocol":
            return _fail(gettext("That page is not a protocol."))
        tab_id = request.form.get("tab_id", type=int)
        tab = s.get(NotebookTab, tab_id) if tab_id else None
        if tab is None or tab.owner_username != _me():
            tab = first_tab(s, _me())
        page = new_page(s, tab, title, text.lstrip("\n"), kind=kind)
        info_for(s, page.id).tags = normalize_tags(tags)
        if folder is not None:
            info_for(s, page.id).folder_id = folder.id
        record_edit(s, page)
        s.commit()
        return jsonify({"ok": True, "page_id": page.id, "tab_id": tab.id, "url": page_url(page.id)})


# ---------------------------------------------------------------- templates

_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{3,}")
# Sections whose writing is that run's own: kept as headings only.
_RESULT_HEADING = re.compile(r"^#{1,6}\s+(results?|observations?|conclusions?|outcomes?|findings|discussion|"
                             r"interpretation|summary)\b", re.I)
_UPLOAD_LINE = re.compile(r"^\s*!?\[[^\]]*\]\(/static/uploads/[^)]*\)\s*$")


def _empty_block(kind: str, raw: str) -> str:
    """A block with its setup kept and its results gone: a data sheet keeps
    its columns and each row's first cell; a plate reader its layout of
    standards and blanks; a qPCR block its reference gene and control; a
    formulation its chemicals and equivalents; a Samples block where its
    samples go and each row's name and type, not the records it stored."""
    try:
        data = json.loads(raw)
    except ValueError:
        return raw
    if not isinstance(data, dict):
        return raw
    if kind == "sheet" and isinstance(data.get("rows"), list):
        data["rows"] = [[row[0]] + [""] * (len(row) - 1) if isinstance(row, list) and row else row
                        for row in data["rows"]]
    elif kind == "plate":
        data["values"] = {}
    elif kind == "qpcr":
        data["rows"] = []
    elif kind == "experiment":
        data["id"] = None
    elif kind == "formulation" and isinstance(data.get("components"), list):
        # The chemicals, the basis and the equivalents stay; this run's
        # ticks and the bottle it was weighed from go.
        for c in data["components"]:
            if isinstance(c, dict):
                c.pop("done", None)
                c.pop("lot", None)
    elif kind == "samples" and isinstance(data.get("rows"), list):
        data["rows"] = [{k: r[k] for k in ("name", "type") if k in r} for r in data["rows"] if isinstance(r, dict)]
    else:
        return raw
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


_FENCE_OPEN = re.compile(r"(`{3,})([a-z]+)[ \t]*")
_FENCE_CLOSE = re.compile(r"(`{3,})[ \t]*")


def _swap_fences(body: str, keep) -> str:
    """Each ```kind … ``` block handed to `keep` (a match-like object with
    the fence, the kind and the text inside), in one pass over the lines:
    a page of unclosed fences costs no more than its length (a regex that
    looked ahead from each one grew with its square)."""
    import bisect

    class Found:
        def __init__(self, *groups):
            self._groups = groups

        def group(self, n):
            return self._groups[n - 1]

    lines = body.split("\n")
    closes: dict[str, list[int]] = {}
    for i, line in enumerate(lines):
        m = _FENCE_CLOSE.fullmatch(line)
        if m:
            closes.setdefault(m.group(1), []).append(i)
    out, i = [], 0
    while i < len(lines):
        m = _FENCE_OPEN.fullmatch(lines[i])
        if m:
            ends = closes.get(m.group(1), [])
            k = bisect.bisect_right(ends, i)
            if k < len(ends):
                j = ends[k]
                out.append(keep(Found(m.group(1), m.group(2), "\n".join(lines[i + 1:j]))))
                i = j + 1
                continue
        out.append(lines[i])
        i += 1
    return "\n".join(out)


def structure_only(body: str) -> str:
    """A page as a template for the next run: its headings, text, steps and
    table headers stay; ticks are cleared, each table row keeps only its
    first cell, results in data blocks go, the writing under Results,
    Observations, Conclusion and the like goes, and uploaded pictures and
    files are left out."""
    blocks: list[str] = []

    def keep(match):
        blocks.append(f"{match.group(1)}{match.group(2)}\n{_empty_block(match.group(2), match.group(3))}\n{match.group(1)}")
        return f"\x00{len(blocks) - 1}\x00"

    text = _swap_fences(body or "", keep)
    out, in_table, results_level = [], 0, 0
    for line in text.split("\n"):
        stripped = line.strip()
        if _UPLOAD_LINE.match(line):
            continue
        heading = re.match(r"^(#{1,6})\s", stripped)
        if heading:
            level = len(heading.group(1))
            if results_level and level <= results_level:
                results_level = 0
            if _RESULT_HEADING.match(stripped):
                results_level = level
        elif results_level and stripped and not stripped.startswith(("|", "\x00")):
            continue                       # what was seen and concluded that time
        line = re.sub(r"^(\s*[-*+] )\[[xX]\]", r"\1[ ]", line)
        if stripped.startswith("|"):
            in_table += 1
            if in_table > 2 and not _TABLE_SEP.match(line):        # a body row: its first cell only
                cells = stripped.strip("|").split("|")
                line = "| " + cells[0].strip() + " |" + "  |" * (len(cells) - 1)
        else:
            in_table = 0
        out.append(line)
    text = "\n".join(out)
    return re.sub(r"\x00(\d+)\x00", lambda m: blocks[int(m.group(1))], text)


# ---------------------------------------------------------------- new pages

def _today_label(day: date) -> str:
    return i18n.strftime(day, "%a %d %b %Y")


def _fill(body: str, **values) -> str:
    for key, value in values.items():
        body = body.replace("{" + key + "}", value)
    return body


@bp.get("/api/starters")
def starters_list():
    return jsonify({"ok": True, "starters": [
        {"key": key, "title": s["title"], "kind": s["kind"], "icon": s["icon"], "hint": s["hint"]}
        for key, s in STARTERS.items()]})


@bp.post("/api/pages/new")
def page_new():
    """A new page: blank, from a built-in starter, or from a saved template."""
    data = _json_body() or request.form.to_dict()
    with SessionLocal() as s:
        me = _me()
        tab = None
        if data.get("tab_id"):
            tab = s.get(NotebookTab, _int(data["tab_id"]) or 0)
            # Yours, or one shared with you to edit: the page is then its owner's, as the topic is.
            if tab is None or not can_edit_role(topic_role(s, tab)) or is_inbox(tab) and tab.owner_username != me:
                return _fail(gettext("That topic is not yours."), 404)
        title, body, kind = (data.get("title") or "").strip(), "", "note"
        starter = STARTERS.get(data.get("starter") or "")
        if starter:
            kind = starter["kind"]
            body = _fill(starter["body"], date=date.today().isoformat(), presenter="", now=_clock())
            title = title or starter["title"]
        elif data.get("template_id"):
            template = s.get(NotebookTemplate, _int(data["template_id"]) or 0)
            if template is None or not (template.owner_username == me or template.lab):
                return _fail(gettext("Template not found."), 404)
            title, body = title or template.title, template.body or ""
            kind = template.kind if template.kind in KINDS and template.kind != "daily" else "note"
        elif data.get("kind") in KINDS and data.get("kind") != "daily":
            kind = data["kind"]         # an empty page of that kind
        # A sub-page (/page in a page): made inside a page this person can open.
        parent = None
        if data.get("parent_page_id"):
            parent = s.get(NotebookPage, _int(data["parent_page_id"]) or 0)
            if parent is None or role_for(s, parent) is None:
                return _fail(gettext("Page not found."), 404)
        if kind == "protocol" and parent is None:
            # A protocol is kept in Protocols, whatever topic was open: the
            # lab's protocols are one list (Inbox leaves it to the library).
            tab = tab_named(s, me, INBOX)
        if tab is None:
            # Topics are folders, and a page's kind never picks one: it goes
            # where it was made (the page it was made in, if that's in your
            # notebook; else the topic open), and in Inbox when nothing is.
            open_tab = s.get(NotebookTab, _int(data.get("open_tab_id")) or 0) if data.get("open_tab_id") else None
            tab = folder_for(s, me, parent, open_tab)
        extra = {"status": "planned"} if kind == "experiment" else {}
        if parent is not None:
            extra["parent_page_id"] = parent.id
        page = new_page(s, tab, title[:200] or "Untitled page", body, kind=kind, **extra)
        # A reading note's details, filled in from a DOI or Zotero in New page.
        properties = clean_properties(data.get("properties"))
        if properties:
            page.properties = json.dumps(properties)
        if body:
            record_edit(s, page)
        s.commit()
        return jsonify({"ok": True, "page_id": page.id, "tab_id": tab.id, "url": page_url(page.id)})


@bp.get("/today")
def today():
    """Today's daily log page, made the first time it is opened."""
    with SessionLocal() as s:
        page = _daily_page(s, _me(), date.today())
        page_id = page.id
        s.commit()
        return redirect(url_for("notebook", page=page_id))


# ---------------------------------------------------------------- sharing

@bp.get("/api/pages/<int:page_id>/shares")
def shares_list(page_id: int):
    with SessionLocal() as s:
        page, role = load_page(s, page_id)
        rows = s.scalars(select(NotebookShare).where(NotebookShare.page_id_fk == page_id)
                         .order_by(NotebookShare.created_at)).all()
        names = display_names(s, [r.username for r in rows])
        owner = owner_of(page)
        def name_of(username):
            if username == EVERYONE:
                return gettext("Everyone in the lab")
            group_id = groups.page_share_group(username)
            if group_id is not None:
                return gettext("%(group)s (project group)", group=groups.name_of(group_id) or gettext("A deleted group"))
            return names.get(username, username)
        return jsonify({"ok": True, "role": role, "owner": owner,
                        "owner_name": display_names(s, [owner]).get(owner, owner),
                        "shares": [{"username": r.username, "role": r.role, "name": name_of(r.username),
                                    "group": groups.page_share_group(r.username) is not None} for r in rows],
                        "people": [p for p in people(s) if p["username"] != owner],
                        # The project groups the owner may share with (app/groups.py).
                        "groups": [{"username": f"{groups.PAGE_SHARE_PREFIX}{gid}", "name": name}
                                   for gid, name in groups.choices()]})


@bp.post("/api/pages/<int:page_id>/shares")
def shares_set(page_id: int):
    data = _json_body()
    username, share_role = str(data.get("username") or "").strip(), data.get("role") or "view"
    if share_role not in ROLES:
        return _fail(gettext("Role is view or edit."))
    with SessionLocal() as s:
        page, _role = load_page(s, page_id, need="owner")
        group_id = groups.page_share_group(username)
        if group_id is not None:
            if not groups.may_share_with(group_id):
                return _fail(groups.refusal(group_id), 403)
        elif username != EVERYONE:
            user = s.scalar(select(UserAccount).where(UserAccount.username == username))
            if user is None or user.disabled:
                return _fail(gettext("No one in the lab by that name."), 404)
            if username == owner_of(page):
                return _fail(gettext("It is already theirs."))
        row = s.scalar(select(NotebookShare).where(NotebookShare.page_id_fk == page_id,
                                                   NotebookShare.username == username))
        is_new = row is None
        if is_new:
            row = NotebookShare(page_id_fk=page_id, username=username, shared_by=_me())
            s.add(row)
        row.role = share_role
        if is_new and username != EVERYONE:
            told = sorted(groups.members_of(group_id) - {_me(), owner_of(page)}) if group_id is not None \
                else [username]
            title = ("%(who)s shared “%(title)s” with you (%(group)s)" if group_id is not None
                     else "%(who)s shared “%(title)s” with you")
            message = ("You can edit it in your notebook, under Shared with me." if share_role == "edit"
                       else "You can read it in your notebook, under Shared with me.")
            values = {"who": g.user.display_name or _me(), "title": page.title,
                      "group": groups.name_of(group_id) if group_id is not None else ""}
            for person in told:
                notify.send(s, person, title, message, category="notebook", link=page_url(page_id), actor=_me(),
                            values=values, message_values={})
        s.commit()
        return jsonify({"ok": True})


@bp.post("/api/pages/<int:page_id>/shares/remove")
def shares_remove(page_id: int):
    username = str(_json_body().get("username") or "")
    with SessionLocal() as s:
        load_page(s, page_id, need="owner")
        s.execute(delete(NotebookShare).where(NotebookShare.page_id_fk == page_id,
                                              NotebookShare.username == username))
        s.commit()
        return jsonify({"ok": True})


def _share_name_of(s, username: str, names: dict) -> str:
    if username == EVERYONE:
        return gettext("Everyone in the lab")
    group_id = groups.page_share_group(username)
    if group_id is not None:
        return gettext("%(group)s (project group)", group=groups.name_of(group_id) or gettext("A deleted group"))
    return names.get(username, username)


def _forget_topic_shares() -> None:
    if has_request_context():
        g.pop("_nb_topic_shares", None)


@bp.get("/api/topics/<int:tab_id>/shares")
def topic_shares_list(tab_id: int):
    """Who a topic of yours is shared with: its pages, and the topics inside it."""
    with SessionLocal() as s:
        tab = _my_topic(s, tab_id)
        rows = s.scalars(select(NotebookTopicShare).where(NotebookTopicShare.tab_id_fk == tab.id)
                         .order_by(NotebookTopicShare.created_at)).all()
        names = display_names(s, [r.username for r in rows])
        return jsonify({"ok": True, "title": tab.title,
                        "shares": [{"username": r.username, "role": r.role, "name": _share_name_of(s, r.username, names),
                                    "group": groups.page_share_group(r.username) is not None} for r in rows],
                        "people": [p for p in people(s) if p["username"] != tab.owner_username],
                        "groups": [{"username": f"{groups.PAGE_SHARE_PREFIX}{gid}", "name": name}
                                   for gid, name in groups.choices()]})


@bp.post("/api/topics/<int:tab_id>/shares")
def topic_shares_set(tab_id: int):
    data = _json_body()
    username, share_role = str(data.get("username") or "").strip(), data.get("role") or "view"
    if share_role not in ROLES:
        return _fail(gettext("Role is view or edit."))
    with SessionLocal() as s:
        tab = _my_topic(s, tab_id)
        if is_inbox(tab):
            return _fail(gettext("Inbox is yours alone; share a topic, or the page itself."))
        group_id = groups.page_share_group(username)
        if group_id is not None:
            if not groups.may_share_with(group_id):
                return _fail(groups.refusal(group_id), 403)
        elif username != EVERYONE:
            user = s.scalar(select(UserAccount).where(UserAccount.username == username))
            if user is None or user.disabled:
                return _fail(gettext("No one in the lab by that name."), 404)
            if username == tab.owner_username:
                return _fail(gettext("It is already theirs."))
        row = s.scalar(select(NotebookTopicShare).where(NotebookTopicShare.tab_id_fk == tab.id,
                                                        NotebookTopicShare.username == username))
        is_new = row is None
        if is_new:
            row = NotebookTopicShare(tab_id_fk=tab.id, username=username, shared_by=_me())
            s.add(row)
        row.role = share_role
        if is_new and username != EVERYONE:
            told = sorted(groups.members_of(group_id) - {_me(), tab.owner_username}) if group_id is not None \
                else [username]
            title = ("%(who)s shared the topic “%(title)s” with you (%(group)s)" if group_id is not None
                     else "%(who)s shared the topic “%(title)s” with you")
            message = ("You can edit its pages in your notebook, under Shared with me." if share_role == "edit"
                       else "You can read its pages in your notebook, under Shared with me.")
            values = {"who": g.user.display_name or _me(), "title": tab.title,
                      "group": groups.name_of(group_id) if group_id is not None else ""}
            for person in told:
                notify.send(s, person, title, message, category="notebook", link=url_for("notebook", tab=tab.id),
                            actor=_me(), values=values, message_values={})
        s.commit()
        _forget_topic_shares()
        return jsonify({"ok": True})


@bp.post("/api/topics/<int:tab_id>/shares/remove")
def topic_shares_remove(tab_id: int):
    username = str(_json_body().get("username") or "")
    with SessionLocal() as s:
        tab = _my_topic(s, tab_id)
        s.execute(delete(NotebookTopicShare).where(NotebookTopicShare.tab_id_fk == tab.id,
                                                   NotebookTopicShare.username == username))
        s.commit()
        _forget_topic_shares()
        return jsonify({"ok": True})


def shared_topic_rows(session, user=None) -> list[NotebookTab]:
    """Other people's topics this person may open (shared, or inside a shared one)."""
    ids = list(topic_shares(session, user))
    if not ids:
        return []
    me = access.username(user or access.current_user())
    return session.scalars(select(NotebookTab).where(NotebookTab.id.in_(ids), NotebookTab.owner_username != me)
                           .order_by(NotebookTab.position, NotebookTab.id)).all()


# ---------------------------------------------------------------- versions

@bp.get("/api/pages/<int:page_id>/versions")
def versions_list(page_id: int):
    with SessionLocal() as s:
        load_page(s, page_id)
        rows = s.scalars(select(NotebookVersion).where(NotebookVersion.page_id_fk == page_id)
                         .order_by(NotebookVersion.saved_at.desc(), NotebookVersion.id.desc()).limit(300)).all()
        names = display_names(s, [r.saved_by for r in rows])
        return jsonify({"ok": True, "versions": [{
            "id": r.id, "kind": r.kind, "number": r.number, "saved_by": r.saved_by,
            "saved_by_name": names.get(r.saved_by, r.saved_by), "saved_at": _iso(r.saved_at),
            "label": r.label, "title": r.title,
            "chars": len(r.body or ""),
        } for r in rows]})


@bp.get("/api/versions/<int:version_id>")
def version_get(version_id: int):
    with SessionLocal() as s:
        version = s.get(NotebookVersion, version_id)
        if version is None:
            abort(404)
        load_page(s, version.page_id_fk)
        return jsonify({"ok": True, "version": {"id": version.id, "title": version.title, "body": version.body,
                                                "saved_at": _iso(version.saved_at), "number": version.number}})


@bp.post("/api/pages/<int:page_id>/versions")
def version_save(page_id: int):
    """Save the page as it is now as a named version; for a protocol,
    `release` numbers it (v1, v2, ...) for experiments to follow."""
    data = _json_body()
    with SessionLocal() as s:
        page, _role = load_page(s, page_id, need="edit")
        release = bool(data.get("release"))
        number = None
        if release:
            number = (s.scalar(select(func.max(NotebookVersion.number)).where(
                NotebookVersion.page_id_fk == page_id, NotebookVersion.kind == "release")) or 0) + 1
        label = str(data.get("label") or "").strip()[:160] or (f"v{number}" if release else "Saved version")
        version = NotebookVersion(page_id_fk=page_id, title=page.title, body=page.body or "",
                                  kind="release" if release else "manual", label=label, number=number,
                                  saved_by=_me(), saved_at=_now())
        s.add(version)
        s.commit()
        return jsonify({"ok": True, "id": version.id, "number": number})


@bp.post("/api/versions/<int:version_id>/restore")
def version_restore(version_id: int):
    with SessionLocal() as s:
        version = s.get(NotebookVersion, version_id)
        if version is None:
            abort(404)
        page, _role = load_page(s, version.page_id_fk, need="edit")
        record_edit(s, page)  # what is there now stays in the history
        page.body, page.title, page.updated_at = version.body or "", version.title or page.title, _now()
        s.add(NotebookVersion(page_id_fk=page.id, title=page.title, body=page.body, kind="restore",
                              label=f"Restored the version of {version.saved_at:%d %b %Y %H:%M}",
                              saved_by=_me(), saved_at=_now()))
        gen = reset_collab(s, page.id)
        s.commit()
        return jsonify({"ok": True, "gen": gen})


# ---------------------------------------------------------------- comments

def _comment_json(c: NotebookComment, names: dict, me: str, page_owner: str) -> dict:
    return {"id": c.id, "parent_id": c.parent_id, "author": c.author, "author_name": names.get(c.author, c.author),
            "body": c.body, "quote": c.quote, "resolved": c.resolved, "created_at": _iso(c.created_at),
            "updated_at": _iso(c.updated_at), "mine": c.author == me,
            "can_delete": c.author == me or page_owner == me}


def mentioned_users(session, text: str) -> list[str]:
    handles = {m.group(1).rstrip(".") for m in MENTION_RE.finditer(text or "")}
    if not handles:
        return []
    return list(session.scalars(select(UserAccount.username).where(UserAccount.username.in_(handles),
                                                                   UserAccount.disabled.is_(False))).all())


@bp.get("/api/pages/<int:page_id>/comments")
def comments_list(page_id: int):
    with SessionLocal() as s:
        page, _role = load_page(s, page_id)
        rows = s.scalars(select(NotebookComment).where(NotebookComment.page_id_fk == page_id)
                         .order_by(NotebookComment.created_at, NotebookComment.id)).all()
        names = display_names(s, [c.author for c in rows])
        me, owner = _me(), owner_of(page)
        threads = []
        by_id = {}
        for c in rows:
            item = _comment_json(c, names, me, owner)
            if c.parent_id is None:
                item["replies"] = []
                threads.append(item)
                by_id[c.id] = item
            elif c.parent_id in by_id:
                by_id[c.parent_id]["replies"].append(item)
        return jsonify({"ok": True, "threads": threads,
                        "people": [{"username": p["username"], "name": p["name"]} for p in people(s)]})


@bp.post("/api/pages/<int:page_id>/comments")
def comment_add(page_id: int):
    data = _json_body()
    body = str(data.get("body") or "").strip()
    if not body:
        return _fail(gettext("Write something first."))
    with SessionLocal() as s:
        page, _role = load_page(s, page_id)
        me = _me()
        parent = None
        if data.get("parent_id"):
            parent = s.get(NotebookComment, _int(data["parent_id"]) or 0)
            if parent is None or parent.page_id_fk != page_id:
                return _fail(gettext("That thread is gone."), 404)
            if parent.parent_id is not None:
                parent = s.get(NotebookComment, parent.parent_id)
        comment = NotebookComment(page_id_fk=page_id, parent_id=parent.id if parent else None, author=me,
                                  body=body[:5000], quote=str(data.get("quote") or "")[:500] if not parent else "",
                                  created_at=_now())
        s.add(comment)
        if parent is not None and parent.resolved:
            parent.resolved = False
        s.flush()
        who = g.user.display_name or me
        link = page_url(page_id) + f"#comment-{(parent or comment).id}"
        mentioned = mentioned_users(s, body)
        told, no_access = set(), []
        for username in mentioned:
            target = s.scalar(select(UserAccount).where(UserAccount.username == username))
            if role_for(s, page, target) is None:
                no_access.append(username)
                continue
            if notify.send(s, username, "%(who)s mentioned you on “%(title)s”", body[:300],
                           category="notebook", link=link, actor=me, values={"who": who, "title": page.title}):
                told.add(username)
        followers = {owner_of(page)}
        if parent is not None:
            followers.add(parent.author)
            followers.update(s.scalars(select(NotebookComment.author).where(NotebookComment.parent_id == parent.id)))
        for username in followers - told - {me}:
            target = s.scalar(select(UserAccount).where(UserAccount.username == username))
            if target is not None and role_for(s, page, target) is not None:
                notify.send(s, username, "%(who)s commented on “%(title)s”", body[:300],
                            category="notebook", link=link, actor=me, values={"who": who, "title": page.title})
        s.commit()
        return jsonify({"ok": True, "id": comment.id, "no_access": no_access,
                        "no_access_names": list(display_names(s, no_access).values())})


def _own_comment(s, comment_id: int, need_delete: bool = False):
    comment = s.get(NotebookComment, comment_id)
    if comment is None:
        abort(404)
    page, role = load_page(s, comment.page_id_fk)
    if need_delete and comment.author != _me() and role != "owner":
        abort(403)
    return comment, page, role


@bp.post("/api/comments/<int:comment_id>/resolve")
def comment_resolve(comment_id: int):
    with SessionLocal() as s:
        comment, _page, _role = _own_comment(s, comment_id)
        comment.resolved = bool(_json_body().get("resolved", True))
        comment.resolved_by = _me() if comment.resolved else ""
        s.commit()
        return jsonify({"ok": True})


@bp.post("/api/comments/<int:comment_id>/edit")
def comment_edit(comment_id: int):
    body = str(_json_body().get("body") or "").strip()
    with SessionLocal() as s:
        comment, _page, _role = _own_comment(s, comment_id)
        if comment.author != _me():
            abort(403)
        if not body:
            return _fail(gettext("Write something first."))
        comment.body, comment.updated_at = body[:5000], _now()
        s.commit()
        return jsonify({"ok": True})


@bp.post("/api/comments/<int:comment_id>/delete")
def comment_delete(comment_id: int):
    with SessionLocal() as s:
        comment, _page, _role = _own_comment(s, comment_id, need_delete=True)
        if comment.parent_id is None:
            s.execute(delete(NotebookComment).where(NotebookComment.parent_id == comment.id))
        s.delete(comment)
        s.commit()
        return jsonify({"ok": True})


# ---------------------------------------------------------------- search and tags

# ---------------------------------------------------------------- a page's details

COVER = "cover"
PDF, PDF_NAME = "pdf", "pdf_name"
PROPERTY_MAX = 40
IMAGE_MD = re.compile(r"!\[([^\]]*)\]\(\s*<?([^)\s>]+)")


def clean_properties(raw) -> list[dict]:
    """A page's properties as sent, kept to what a page holds: up to 40
    entries, each {"key", "value"} (a kind's field, or "cover") or, as pages
    from before kept them, {"name", "type", "value", "options"}; text only,
    trimmed. A field left empty is dropped."""
    out = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or len(out) >= PROPERTY_MAX:
            continue
        value = item.get("value")
        value = "" if value is None or isinstance(value, (dict, list)) else str(value).strip()[:2000]
        kept = {k: str(item[k]).strip()[:80] for k in ("key", "name", "type") if isinstance(item.get(k), str)}
        if not (kept.get("key") or kept.get("name")):
            continue
        if kept.get("key") and not value:
            continue
        kept["value"] = value
        if isinstance(item.get("options"), list):
            kept["options"] = [str(o)[:80] for o in item["options"][:40]]
        out.append(kept)
    return out


def property_map(stored) -> dict[str, str]:
    """The keyed properties of a page (its kind's fields and cover)."""
    try:
        items = json.loads(stored) if stored else []
    except ValueError:
        return {}
    return {str(i["key"]): str(i.get("value") or "") for i in items if isinstance(i, dict) and i.get("key")} \
        if isinstance(items, list) else {}


def page_images(body: str, limit: int = 12) -> list[dict]:
    """The pictures in a page's text, as Reading shows them."""
    out = []
    for alt, src in IMAGE_MD.findall(body or ""):
        if src.startswith(("/", "https://", "http://")) and len(out) < limit:
            out.append({"src": src, "alt": alt.strip()})
    return out


@bp.post("/api/cite")
def cite():
    """What a reading note needs from a pasted DOI, link or Zotero item
    (app/citations.py), to fill its details in; and, as HTML, the papers
    already in this person's Reading with its DOI (#167), but `page`, the
    one being filled in."""
    body = _json_body()
    text = str(body.get("text") or "")
    try:
        fields = citations.read(text)
    except citations.CitationError:
        return _fail(gettext("Could not look that DOI up at Crossref. Check it, or paste the item from Zotero as BibTeX or RIS."), 502)
    if not fields:
        return _fail(gettext("Nothing to fill in there. Paste a DOI, a link, or an item copied from Zotero."))
    from . import already
    with SessionLocal() as s:
        found = same_doi(s, fields.get("doi") or text, skip={_int(body.get("page"))})
        notes = [str(n) for n in already.paper_notes(s, found, html=True)]
    return jsonify({"ok": True, "fields": fields, "already": notes})


def same_doi(s, text, skip=()) -> list:
    """The papers in this person's Reading (reading pages they may open)
    with the DOI in `text`, its case aside; those in `skip` (by id) left
    out. [] when `text` holds no DOI."""
    key = citations.doi_key(text)
    if not key:
        return []
    stmt = accessible_filter(
        select(NotebookPage).join(NotebookTab, NotebookPage.tab_id_fk == NotebookTab.id)
        .join(NotebookPageInfo, NotebookPageInfo.page_id_fk == NotebookPage.id)
        .where(NotebookPageInfo.kind == "reading", NotebookPage.properties.ilike(like_pattern(key), escape="\\")))
    return [p for p in s.scalars(stmt.order_by(NotebookPage.id))
            if p.id not in skip and citations.doi_key(property_map(p.properties).get("doi", "")) == key]


@bp.get("/api/reading")
def reading():
    """Reading: every paper and talk (reading and seminar pages) this person
    may open, with their details, cover and pictures. All of them: a Zotero
    library brings a thousand at once, and the page searches what it is sent."""
    with SessionLocal() as s:
        me = _me()
        stmt = accessible_filter(
            select(NotebookPage, NotebookTab.owner_username, NotebookPageInfo.kind, NotebookPageInfo.tags)
            .join(NotebookTab, NotebookPage.tab_id_fk == NotebookTab.id)
            .join(NotebookPageInfo, NotebookPageInfo.page_id_fk == NotebookPage.id)
            .where(NotebookPageInfo.kind.in_(READING_KINDS)))
        rows = s.execute(stmt.order_by(NotebookPage.updated_at.desc())).all()
        names = display_names(s, [r.owner_username for r in rows])
        items = []
        for r in rows:
            page, props = r.NotebookPage, property_map(r.NotebookPage.properties)
            items.append({
                "id": page.id, "title": page.title or "Untitled page", "kind": r.kind, "url": page_url(page.id),
                "fields": {key: props.get(key, "") for key in KIND_FIELDS[r.kind]},
                "cover": props.get(COVER, ""), "images": page_images(page.body),
                "pdf": props.get(PDF, "") if r.kind == "reading" else "",
                "tags": tag_list(r.tags or ""),
                "mine": r.owner_username == me, "owner_name": names.get(r.owner_username, r.owner_username),
                "entry_date": _iso(page.entry_date), "updated_at": _iso(page.updated_at),
            })
        # PDFs added before their words were kept (app/paper_files.py): read now.
        from . import paper_files
        paper_files.read_unread(s, [paper_files.upload_of(x["pdf"], s) for x in items if x["pdf"]])
        return jsonify({"ok": True, "items": items})


@bp.get("/api/reading/text")
def reading_text():
    """Reading's search inside the papers: the paper notes this person may
    open whose PDF has every word asked for on one page, with that page and
    its sentence (app/paper_files.py)."""
    from . import paper_files
    q = " ".join(str(request.args.get("q") or "").split())[:200]
    terms = [t.lower() for t in q.split()][:8]
    if len(q) < 3:
        return jsonify({"ok": True, "found": []})
    with SessionLocal() as s:
        found = paper_files.find(s, terms, paper_files.reading_pdfs(s))
        return jsonify({"ok": True, "found": [{"id": page_id, **hit} for page_id, hit in found.items()]})


# ---------------------------------------------------------------- Zotero (app/zotero.py)

def _zotero_tab(s, raw) -> int | None:
    tab = s.get(NotebookTab, _int(raw) or 0) if raw else None
    return tab.id if tab is not None and tab.owner_username == _me() else None


@bp.get("/api/zotero")
def zotero_get():
    from . import zotero
    with SessionLocal() as s:
        return jsonify({"ok": True, "zotero": zotero.state(zotero.link_for(s, _me()))})


@bp.post("/api/zotero/libraries")
def zotero_libraries():
    """The libraries and collections a key may read (the key typed, or the
    one already kept)."""
    from . import zotero
    key = str(_json_body().get("api_key") or "").strip()
    with SessionLocal() as s:
        link = zotero.link_for(s, _me())
        key = key or (link.api_key if link else "")
    if not key:
        return _fail(gettext("Paste your Zotero API key first."))
    try:
        return jsonify({"ok": True, **zotero.libraries(key)})
    except zotero.ZoteroError as e:
        return _fail(str(e), 502)


@bp.post("/api/zotero")
def zotero_save():
    """Connect (or change) the person's Zotero library, then check it."""
    from . import zotero
    data = _json_body()
    library = str(data.get("library") or "")
    if not re.fullmatch(r"(users|groups)/\d{1,12}", library):
        return _fail(gettext("Pick a library."))
    collection = str(data.get("collection") or "")
    if collection and not re.fullmatch(r"[A-Z0-9]{8}", collection):
        return _fail(gettext("Pick a collection, or the whole library."))
    with SessionLocal() as s:
        me = _me()
        link = zotero.link_for(s, me)
        key = str(data.get("api_key") or "").strip() or (link.api_key if link else "")
        if not key:
            return _fail(gettext("Paste your Zotero API key first."))
        if link is None:
            link = ZoteroLink(owner=me)
            s.add(link)
        # A new key for the same library and collection carries on from where it was.
        changed = (link.library, link.collection) != (library, collection)
        link.api_key, link.library, link.collection = key, library, collection
        link.library_name = str(data.get("library_name") or "")[:200]
        link.collection_name = str(data.get("collection_name") or "")[:200] if collection else ""
        link.tab_id_fk = _zotero_tab(s, data.get("tab_id"))
        link.bring_pdfs = data.get("bring_pdfs") is not False
        made, error, brought = [], "", {}
        try:
            if changed:
                # From now on, unless the papers already there are wanted too.
                link.version = 0 if data.get("include_existing") else zotero.latest_version(link)
                link.files_version = link.version
            made = zotero.check(s, link, brought)
        except zotero.ZoteroError as e:
            error = str(e)
            if link.id is None:
                s.rollback()
                return _fail(error, 502)
        s.commit()
        return jsonify({"ok": True, "made": made, "brought": brought, "error": error, "zotero": zotero.state(link)})


@bp.post("/api/zotero/check")
def zotero_check():
    """New papers in the person's Zotero library as paper notes, and their
    PDFs and highlights: at most every few minutes, unless asked now (`now`)."""
    from . import zotero
    with SessionLocal() as s:
        link = zotero.link_for(s, _me())
        if link is None:
            return jsonify({"ok": True, "made": [], "zotero": zotero.state(None)})
        if not zotero.claim(s, link, now=bool(_json_body().get("now"))):
            return jsonify({"ok": True, "made": [], "zotero": zotero.state(link)})
        brought: dict = {}
        try:
            made = zotero.check(s, link, brought)
            error = ""
        except zotero.ZoteroError as e:
            made, error = [], str(e)
        s.commit()
        return jsonify({"ok": True, "made": made, "brought": brought, "error": error, "zotero": zotero.state(link)})


@bp.post("/api/zotero/delete")
def zotero_delete():
    """Stop: the key is forgotten; the notes made stay."""
    from . import zotero
    with SessionLocal() as s:
        link = zotero.link_for(s, _me())
        if link is not None:
            s.delete(link)
            s.commit()
        return jsonify({"ok": True})


def _snippet(body: str, terms: list[str], width: int = 160) -> str:
    text = re.sub(r"```[a-z]*\n.*?```", " ", body or "", flags=re.S)
    text = re.sub(r"[#>*_`|\[\]]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    lower = text.lower()
    at = min((lower.find(t) for t in terms if lower.find(t) >= 0), default=-1)
    if at < 0:
        return text[:width] + ("…" if len(text) > width else "")
    start = max(0, at - width // 3)
    piece = text[start:start + width]
    return ("…" if start else "") + piece + ("…" if start + width < len(text) else "")


@bp.get("/api/search")
def search():
    q = (request.args.get("q") or "").strip()
    terms = [t.lower() for t in q.split() if t][:8]
    tag = (request.args.get("tag") or "").strip().lower()
    kind = request.args.get("kind") or ""
    status = request.args.get("status") or ""
    whose = request.args.get("whose") or "all"  # all | mine | shared
    date_from, date_to = _date(request.args.get("from")), _date(request.args.get("to"))
    with SessionLocal() as s:
        me = _me()
        stmt = (select(NotebookPage, NotebookTab.title.label("tab_title"), NotebookTab.owner_username,
                       NotebookPageInfo.kind, NotebookPageInfo.status, NotebookPageInfo.tags)
                .join(NotebookTab, NotebookPage.tab_id_fk == NotebookTab.id)
                .outerjoin(NotebookPageInfo, NotebookPageInfo.page_id_fk == NotebookPage.id))
        stmt = accessible_filter(stmt)
        if whose == "mine":
            stmt = stmt.where(NotebookTab.owner_username == me)
        elif whose == "shared":
            stmt = stmt.where(NotebookTab.owner_username != me)
        # Every word in its title, text or details; or, for a paper note,
        # all of them on one page of its PDF (app/paper_files.py).
        in_pdf: dict = {}
        if terms and kind in ("", "reading"):
            from . import paper_files
            in_pdf = paper_files.find(s, terms, paper_files.reading_pdfs(s))
        if terms:
            on_page = and_(*[or_(NotebookPage.title.ilike(like, escape="\\"), NotebookPage.body.ilike(like, escape="\\"),
                                 NotebookPage.properties.ilike(like, escape="\\"))
                             for like in map(like_pattern, terms)])
            stmt = stmt.where(or_(on_page, NotebookPage.id.in_(list(in_pdf))) if in_pdf else on_page)
        if tag:
            stmt = stmt.where(NotebookPageInfo.tags.like(f"%,{tag},%"))
        if kind in KINDS:
            stmt = stmt.where(NotebookPageInfo.kind == kind) if kind != "note" else stmt.where(
                or_(NotebookPageInfo.kind.is_(None), NotebookPageInfo.kind == "note"))
        if status in STATUSES and status:
            stmt = stmt.where(NotebookPageInfo.status == status)
        if date_from:
            stmt = stmt.where(or_(NotebookPage.entry_date >= date_from,
                                  NotebookPage.updated_at >= datetime.combine(date_from, datetime.min.time())))
        if date_to:
            stmt = stmt.where(NotebookPage.entry_date <= date_to)
        rows = s.execute(stmt.order_by(NotebookPage.updated_at.desc()).limit(100)).all()
        names = display_names(s, [r.owner_username for r in rows])
        return jsonify({"ok": True, "results": [{
            "id": r.NotebookPage.id, "title": r.NotebookPage.title or "Untitled page", "tab": r.tab_title,
            "owner": r.owner_username, "owner_name": names.get(r.owner_username, r.owner_username),
            "mine": r.owner_username == me, "kind": r.kind or "note", "status": r.status or "",
            "tags": tag_list(r.tags or ""), "entry_date": _iso(r.NotebookPage.entry_date),
            "updated_at": _iso(r.NotebookPage.updated_at), "snippet": _snippet(r.NotebookPage.body, terms),
            "pdf_page": in_pdf[r.NotebookPage.id]["page"] if r.NotebookPage.id in in_pdf else None,
            "pdf_snippet": in_pdf[r.NotebookPage.id]["snippet"] if r.NotebookPage.id in in_pdf else "",
            "url": page_url(r.NotebookPage.id), "cover": property_map(r.NotebookPage.properties).get(COVER, ""),
        } for r in rows]})


@bp.get("/api/tags")
def tags():
    with SessionLocal() as s:
        return jsonify({"ok": True, "tags": tag_counts(s)})


@bp.get("/api/pages/<int:page_id>/linked-from")
def page_linked_from(page_id: int):
    """The pages that link this one ("Linked from" under its title)."""
    with SessionLocal() as s:
        load_page(s, page_id)
        return jsonify({"ok": True, "pages": linked_from(s, page_id)})


@bp.get("/api/pages/titles")
def page_titles():
    """The current title and kind of each page asked for (?ids=1,2,3) that
    this person can open: a link to a page shows its title as it is now."""
    ids = [int(x) for x in (request.args.get("ids") or "").split(",") if x.strip().isdigit()][:200]
    with SessionLocal() as s:
        out = {}
        for page in s.scalars(select(NotebookPage).where(NotebookPage.id.in_(ids))) if ids else []:
            if role_for(s, page) is None:
                continue
            info = info_for(s, page.id)
            out[str(page.id)] = {"title": page.title or "Untitled page", "kind": info.kind if info else "note"}
            if info and info.kind == "reading":
                # A paper cited in a page: (Smith et al., 2024), and its line in References.
                out[str(page.id)].update(citing(page))
        return jsonify({"ok": True, "pages": out})


def citing(page: NotebookPage) -> dict:
    """How a paper note is cited: its short form and its reference."""
    props = property_map(page.properties)
    return {"cite": citations.short_cite(props.get("authors", ""), props.get("year", ""), page.title or ""),
            "ref": citations.reference(props, page.title or "")}


@bp.get("/api/cite-search")
def cite_search():
    """For Cite a paper: the paper notes this person may open whose title,
    authors, year, journal or DOI has what is typed, newest first."""
    q = " ".join(str(request.args.get("q") or "").split()).lower()[:120]
    with SessionLocal() as s:
        stmt = accessible_filter(
            select(NotebookPage)
            .join(NotebookTab, NotebookPage.tab_id_fk == NotebookTab.id)
            .join(NotebookPageInfo, NotebookPageInfo.page_id_fk == NotebookPage.id)
            .where(NotebookPageInfo.kind == "reading"))
        if q:
            pattern = f"%{q}%"
            stmt = stmt.where(or_(func.lower(NotebookPage.title).like(pattern),
                                  func.lower(NotebookPage.properties).like(pattern)))
        pages = s.scalars(stmt.order_by(NotebookPage.updated_at.desc()).limit(12)).all()
        return jsonify({"ok": True, "papers": [{"id": p.id, "title": p.title or "Untitled page", **citing(p)}
                                               for p in pages]})


@bp.get("/api/people")
def people_list():
    with SessionLocal() as s:
        return jsonify({"ok": True, "people": people(s), "me": _me()})


@bp.get("/api/people/<username>")
def person_card(username: str):
    """What an @name in a page shows on hover: who they are in the lab.
    A guest sees the name and part only, not the email or the groups."""
    with SessionLocal() as s:
        user = s.scalar(select(UserAccount).where(UserAccount.username == username))
        if user is None or user.disabled or user.role == "pending":
            return jsonify({"ok": False, "error": gettext("Nobody in the lab has that name.")}), 404
        viewer_is_guest = _is_guest(g.user)
        card = {"username": user.username, "name": user.display_name or user.username,
                "title": user.role_title or "",
                "role": "guest" if user.expires_at is not None else ("admin" if user.role == "admin" else "member"),
                "until": user.expires_at.date().isoformat() if user.expires_at else "",
                "since": user.created_at.date().isoformat() if user.created_at else "",
                "me": user.username == _me()}
        if not viewer_is_guest:
            from . import groups as project_groups
            card["email"] = user.email or ""
            card["groups"] = sorted(({"name": name, "lead": project_groups.is_lead(gid, user)}
                                     for gid, name in project_groups.names().items()
                                     if user.username in project_groups.members_of(gid)),
                                    key=lambda grp: grp["name"].lower())
        return jsonify({"ok": True, "person": card})


# ---------------------------------------------------------------- protocols and experiments

def _gist(body: str, width: int = 140) -> str:
    """The first words of a page that say what it is: its first line of
    text that is not a heading, a rule, a table or a fence."""
    for line in (body or "").split("\n"):
        text = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?", "", line).strip()
        if not text or text.startswith(("#", ">", "|", "```", "---")):
            continue
        text = re.sub(r"[*_`]+", "", text)
        return text if len(text) <= width else text[:width - 1].rstrip() + "…"
    return ""


PROTOCOL_TAGS = ("protocol", "protocols", "规程", "实验方案")


def tagged_protocol(tags: str) -> bool:
    """A page of another kind tagged as a protocol (#protocol)."""
    return any(t.strip().lstrip("#").lower() in PROTOCOL_TAGS for t in tag_list(tags or ""))


@bp.get("/api/protocols")
def protocols():
    """Every protocol one may open: the protocol pages, wherever they are
    kept, and pages tagged protocol. Each says whether it is kept in
    Protocols or in a topic (which one), so the library can offer to bring
    it in."""
    with SessionLocal() as s:
        me = _me()
        stmt = accessible_filter(select(NotebookPage, NotebookTab.owner_username, NotebookPageInfo.tags,
                                        NotebookPageInfo.folder_id, NotebookPageInfo.kind, NotebookTab)
                                 .join(NotebookTab, NotebookPage.tab_id_fk == NotebookTab.id)
                                 .join(NotebookPageInfo, NotebookPageInfo.page_id_fk == NotebookPage.id)
                                 .where(or_(NotebookPageInfo.kind == "protocol",
                                            *[func.lower(NotebookPageInfo.tags).like(f"%{tag}%") for tag in PROTOCOL_TAGS])))
        rows = [r for r in s.execute(stmt.order_by(NotebookPage.title)).all()
                if r.kind == "protocol" or tagged_protocol(r.tags)]
        releases = dict(s.execute(select(NotebookVersion.page_id_fk, func.max(NotebookVersion.number))
                                  .where(NotebookVersion.kind == "release")
                                  .group_by(NotebookVersion.page_id_fk)).all())
        names = display_names(s, [r.owner_username for r in rows])
        return jsonify({"ok": True, "protocols": [{
            "id": r.NotebookPage.id, "title": r.NotebookPage.title, "owner": r.owner_username,
            "owner_name": names.get(r.owner_username, r.owner_username),
            "version": releases.get(r.NotebookPage.id), "folder_id": r.folder_id,
            "gist": _gist(r.NotebookPage.body),
            # May file it in a folder: whoever may edit the page.
            "can_edit": r.owner_username == me or can_edit_role(role_for(s, r.NotebookPage)),
            "tags": tag_list(r.tags or ""), "updated_at": _iso(r.NotebookPage.updated_at),
            "kind": r.kind, "shape": page_shape(r.NotebookPage.body),
            # Kept in Protocols, or in a topic: then which, and whether one may bring it in.
            "topic": None if is_inbox(r.NotebookTab) else r.NotebookTab.title,
            "can_keep": not is_inbox(r.NotebookTab) and r.owner_username == me} for r in rows],
            "folders": folder_list(s, "protocol"), "folder_icons": FOLDER_ICONS,
            "presets": notebook_protocols.preset_list()})


@bp.post("/api/protocols/<int:page_id>/keep")
def protocol_keep(page_id: int):
    """Bring a protocol kept in a topic (or a page tagged protocol) into
    Protocols: it leaves its topic and is a protocol page."""
    with SessionLocal() as s:
        me = _me()
        page = s.get(NotebookPage, page_id)
        if page is None or role_for(s, page) is None:
            return _fail(gettext("Page not found."), 404)
        if page.tab is None or page.tab.owner_username != me:
            return _fail(gettext("Only whoever keeps it can move it."), 403)
        inbox = tab_named(s, me, INBOX)
        if page.tab_id_fk != inbox.id:
            page.tab_id_fk = inbox.id
            page.position = _next_position(s, inbox.id)
        info_for(s, page.id, create=True).kind = "protocol"
        s.commit()
        return jsonify({"ok": True})


def _latest_release(session, page_id: int):
    return session.scalar(select(NotebookVersion).where(NotebookVersion.page_id_fk == page_id,
                                                        NotebookVersion.kind == "release")
                          .order_by(NotebookVersion.number.desc()).limit(1))


@bp.get("/api/protocols/text")
def protocol_text():
    """A protocol ready to insert into a page: a line saying which protocol
    (and version) it is, then its text with the steps as a checklist. A lab
    protocol gives its latest numbered version, or its current text. A
    built-in one with ?as=written comes as it is written, to read."""
    with SessionLocal() as s:
        if request.args.get("preset"):
            preset = notebook_protocols.PRESET_PROTOCOLS.get(request.args["preset"])
            if preset is None:
                return _fail(gettext("That protocol is not built in."), 404)
            title, body = preset["title"], preset["body"]
            if request.args.get("as") == "written":       # to read in the library, as it is
                return jsonify({"ok": True, "title": title, "markdown": body})
            header = f"> **Protocol:** {title} (built in)"
        elif _int(request.args.get("page")):
            page, _role = load_page(s, _int(request.args["page"]))
            release = _latest_release(s, page.id)
            title = page.title or "Protocol"
            body = release.body if release is not None else (page.body or "")
            version = f" · v{release.number}" if release is not None else ""
            header = f"> **Protocol:** [{title}]({page_url(page.id)}){version}"
        else:
            return _fail(gettext("Choose a protocol to insert."))
        return jsonify({"ok": True, "title": title,
                        "markdown": f"\n{header}\n\n{steps_as_checklist(body, title)}\n"})


BLANK_PROTOCOL = """## Purpose

## Materials
- 

## Steps
1. 

## Notes
"""


@bp.post("/api/protocols/new")
def protocol_new():
    """A new protocol page of one's own: blank, or a copy of a built-in one
    to change. It is kept in Protocols (Inbox leaves it to the library), in
    the library's folder it was made in, if any."""
    data = _json_body()
    preset = notebook_protocols.PRESET_PROTOCOLS.get(str(data.get("preset") or ""))
    if data.get("preset") and preset is None:
        return _fail(gettext("That protocol is not built in."), 404)
    title = str(data.get("title") or "").strip()[:200] or (preset["title"] if preset else "New protocol")
    with SessionLocal() as s:
        folder = _folder(s, data.get("folder_id"), "protocol")
        tab = tab_named(s, _me(), INBOX)
        page = new_page(s, tab, title, preset["body"] if preset else BLANK_PROTOCOL, kind="protocol",
                        folder_id=folder.id if folder else None)
        record_edit(s, page)
        s.commit()
        return jsonify({"ok": True, "page_id": page.id, "url": page_url(page.id)})


ORDERED_RE = re.compile(r"^(\s*)\d+[.)]\s+(.*)$")
BULLET_RE = re.compile(r"^(\s*)[-*+]\s+(?!\[[ xX]\])(.*)$")
HEADING_RE = re.compile(r"^(#{1,5})\s+(.*)$")
STEPS_HEADING_RE = re.compile(r"step|procedure|protocol|method", re.I)


def steps_as_checklist(body: str, title: str = "") -> str:
    """A protocol's text for an experiment: numbered steps become a
    checklist (or the bullets under a Steps/Procedure heading, when it has
    no numbered ones), headings move one level down, fenced blocks are kept
    as they are."""
    lines = (body or "").split("\n")
    has_numbered = any(ORDERED_RE.match(line) for line in lines)
    out, in_fence, in_steps = [], False, False
    for line in lines:
        if line.strip().startswith("```"):
            in_fence = not in_fence
            out.append(line)
            continue
        if in_fence:
            out.append(line)
            continue
        heading = HEADING_RE.match(line)
        if heading:
            if len(heading.group(1)) == 1 and heading.group(2).strip() == (title or "").strip():
                continue
            in_steps = bool(STEPS_HEADING_RE.search(heading.group(2)))
            out.append("#" + heading.group(1) + " " + heading.group(2))
            continue
        numbered = ORDERED_RE.match(line)
        if numbered:
            out.append(f"{numbered.group(1)}- [ ] {numbered.group(2)}")
            continue
        bullet = BULLET_RE.match(line)
        if bullet and not has_numbered and in_steps:
            out.append(f"{bullet.group(1)}- [ ] {bullet.group(2)}")
            continue
        out.append(line)
    return "\n".join(out).strip("\n")


# An experiment page's sections, as Start experiment lays them out (the
# protocol's steps go under Protocol).
EXPERIMENT_SECTIONS = (
    ("Aim", ""),
    ("Samples & materials", "| Reagent / sample | Lot | Amount | Note |\n| --- | --- | --- | --- |\n|  |  |  |  |"),
    ("Protocol", ""),
    ("Deviations", ""),
    ("Results", ""),
    ("Conclusion", ""),
)
_H2_RE = re.compile(r"^##\s+(.+?)\s*#*\s*$")


def split_sections(text: str) -> tuple[str, list[tuple[str, str]]]:
    """Markdown as what comes before its first `## ` heading, and each
    `## ` section after it (heading, text); headings inside fenced blocks
    are text."""
    lead, sections, in_fence = [], [], False
    for line in (text or "").split("\n"):
        if line.strip().startswith("```"):
            in_fence = not in_fence
        heading = None if in_fence else _H2_RE.match(line)
        if heading:
            sections.append((heading.group(1).strip(), []))
        elif sections:
            sections[-1][1].append(line)
        else:
            lead.append(line)
    return "\n".join(lead).strip("\n"), [(h, "\n".join(lines).strip("\n")) for h, lines in sections]


def experiment_body(header: str, sections: list[tuple[str, str]], fill: str = "") -> str:
    """An experiment page's text: `fill` (an assistant's Markdown) written
    into it. What comes before its first `## ` heading goes at the top; a
    section named as one of the page's (Aim, Samples & materials,
    Deviations, Results, Conclusion; any case) takes that section's place;
    any other section goes at the end. The Protocol section stays the
    protocol's own steps."""
    lead, given = split_sections(fill)
    out = [(name, text) for name, text in sections]
    places = {name.lower(): i for i, (name, _text) in enumerate(out) if name != "Protocol"}
    extra = []
    for heading, text in given:
        i = places.get(heading.lower())
        if i is None:
            extra.append((heading, text))
        else:
            out[i] = (out[i][0], text)
    parts = [lead] if lead else []
    parts.append(header)
    parts += [f"## {name}\n\n{text}".rstrip() + "\n" for name, text in out + extra]
    return "\n\n".join(parts).rstrip("\n") + "\n"


@bp.post("/api/pages/<int:page_id>/start-experiment")
def start_experiment(page_id: int):
    """A new experiment page that follows this protocol, at its latest
    numbered version (numbering the current text v1 if it has none). An
    assistant's text (`body`, app/actions.py notebook_page_new) is written
    into its sections (experiment_body), and `tags` join the protocol's."""
    data = _json_body()
    with SessionLocal() as s:
        protocol, role = load_page(s, page_id)
        release = s.scalar(select(NotebookVersion).where(NotebookVersion.page_id_fk == page_id,
                                                         NotebookVersion.kind == "release")
                           .order_by(NotebookVersion.number.desc()).limit(1))
        if release is None and can_edit_role(role):
            release = NotebookVersion(page_id_fk=page_id, title=protocol.title, body=protocol.body or "",
                                      kind="release", label="v1", number=1, saved_by=_me(), saved_at=_now())
            s.add(release)
            s.flush()
        source_body = release.body if release is not None else (protocol.body or "")
        number = release.number if release is not None else None
        me = _me()
        started = datetime.now()
        who = g.user.display_name or me
        version = f" · v{number}" if number else ""
        header = (f"> **Protocol:** [{protocol.title}]({page_url(protocol.id)}){version} · "
                  f"**Started:** {_clock(started)} by {who}")
        sections = [(name, text) for name, text in EXPERIMENT_SECTIONS]
        sections[2] = ("Protocol", steps_as_checklist(source_body, protocol.title))
        fill = str(data.get("body") or "").replace("\r\n", "\n")
        if len(fill) > 2 * 1024 * 1024:
            return _fail(gettext("That file is over 2 MB."), 413)
        body = experiment_body(header, sections, fill)
        title = str(data.get("title") or "").strip() or f"{protocol.title} — {started:%d %b %Y}"
        tab = folder_for(s, me, protocol)
        page = new_page(s, tab, title, body, kind="experiment", status="running", started_at=_now(),
                        protocol_page_id=protocol.id, protocol_version=number)
        info = info_for(s, protocol.id)
        tags = tag_list(info.tags) if info is not None else []
        if isinstance(data.get("tags"), list):
            tags += [str(t) for t in data["tags"]]
        if tags:
            info_for(s, page.id).tags = normalize_tags(tags)
        record_edit(s, page)
        s.commit()
        return jsonify({"ok": True, "page_id": page.id, "url": page_url(page.id)})


@bp.get("/api/pages/<int:page_id>/experiments")
def protocol_experiments(page_id: int):
    """Experiments that followed this protocol, that this person may see."""
    with SessionLocal() as s:
        load_page(s, page_id)
        stmt = accessible_filter(select(NotebookPage.id, NotebookPage.title, NotebookPageInfo.status,
                                        NotebookPageInfo.protocol_version, NotebookPageInfo.started_at,
                                        NotebookTab.owner_username)
                                 .join(NotebookTab, NotebookPage.tab_id_fk == NotebookTab.id)
                                 .join(NotebookPageInfo, NotebookPageInfo.page_id_fk == NotebookPage.id)
                                 .where(NotebookPageInfo.protocol_page_id == page_id))
        rows = s.execute(stmt.order_by(NotebookPageInfo.started_at.desc()).limit(50)).all()
        names = display_names(s, [r.owner_username for r in rows])
        return jsonify({"ok": True, "experiments": [{
            "id": r.id, "title": r.title, "status": r.status, "version": r.protocol_version,
            "started_at": _iso(r.started_at), "owner_name": names.get(r.owner_username, r.owner_username)}
            for r in rows]})


# ---------------------------------------------------------------- meetings

def _members(series: NotebookMeetingSeries) -> list[str]:
    try:
        members = json.loads(series.members or "[]")
    except ValueError:
        members = []
    return [str(m) for m in members if m] if isinstance(members, list) else []


def upcoming_dates(series: NotebookMeetingSeries, count: int, start: date | None = None) -> list[date]:
    start = start or date.today()
    if series.weekday is None:
        return []
    first = start + timedelta(days=(series.weekday - start.weekday()) % 7)
    return [first + timedelta(weeks=i) for i in range(count)]


def _series_json(s, series: NotebookMeetingSeries) -> dict:
    members = _members(series)
    names = display_names(s, members + [series.owner])
    n = len(members)
    nxt = series.next_index % n if n else 0
    dates = upcoming_dates(series, max(n, 1))
    upcoming = []
    for i in range(n):
        who = members[(nxt + i) % n]
        upcoming.append({"presenter": who, "name": names.get(who, who),
                         "date": dates[i].isoformat() if i < len(dates) else ""})
    notes = s.execute(accessible_filter(
        select(NotebookPage.id, NotebookPage.title, NotebookPage.entry_date, NotebookPageInfo.presenter)
        .join(NotebookTab, NotebookPage.tab_id_fk == NotebookTab.id)
        .join(NotebookPageInfo, NotebookPageInfo.page_id_fk == NotebookPage.id)
        .where(NotebookPageInfo.series_id == series.id))
        .order_by(NotebookPage.entry_date.desc(), NotebookPage.id.desc()).limit(12)).all()
    me = _me()
    return {
        "id": series.id, "name": series.name, "owner": series.owner, "owner_name": names.get(series.owner, ""),
        "members": [{"username": m, "name": names.get(m, m)} for m in members], "next_index": nxt,
        "next": upcoming[0] if upcoming else None, "upcoming": upcoming,
        "weekday": series.weekday, "weekday_name": WEEKDAYS[series.weekday] if series.weekday is not None else "",
        "time": series.time, "location": series.location,
        "can_edit": access.is_admin() or series.owner == me or me in members,
        "notes": [{"id": r.id, "title": r.title, "date": _iso(r.entry_date), "presenter": r.presenter,
                   "url": page_url(r.id)} for r in notes],
    }


def _series_or_404(s, series_id: int, need_edit: bool = True) -> NotebookMeetingSeries:
    series = s.get(NotebookMeetingSeries, series_id)
    if series is None:
        abort(404)
    if need_edit and not (access.is_admin() or series.owner == _me() or _me() in _members(series)):
        abort(403)
    return series


def _apply_series(s, series: NotebookMeetingSeries, data: dict) -> str | None:
    if "name" in data:
        name = str(data.get("name") or "").strip()[:160]
        if not name:
            return gettext("Give the meeting a name.")
        series.name = name
    if "members" in data:
        wanted = [str(m) for m in (data.get("members") or []) if m]
        known = set(s.scalars(select(UserAccount.username).where(UserAccount.username.in_(wanted))).all())
        members = []
        for m in wanted:
            if m in known and m not in members:
                members.append(m)
        series.members = json.dumps(members)
        if members:
            series.next_index = series.next_index % len(members)
    if "weekday" in data:
        wd = data.get("weekday")
        series.weekday = int(wd) if wd not in (None, "") and str(wd).isdigit() and 0 <= int(wd) <= 6 else None
    if "time" in data:
        t = str(data.get("time") or "").strip()
        series.time = t if re.fullmatch(r"\d{2}:\d{2}", t) else ""
    if "location" in data:
        series.location = str(data.get("location") or "").strip()[:160]
    if "next_index" in data and str(data["next_index"]).lstrip("-").isdigit():
        n = len(_members(series)) or 1
        series.next_index = int(data["next_index"]) % n
    return None


@bp.get("/api/meetings")
def meetings():
    with SessionLocal() as s:
        rows = s.scalars(select(NotebookMeetingSeries).order_by(NotebookMeetingSeries.name)).all()
        return jsonify({"ok": True, "series": [_series_json(s, r) for r in rows], "people": people(s),
                        "weekdays": WEEKDAYS})


@bp.post("/api/meetings")
def meeting_create():
    data = _json_body()
    with SessionLocal() as s:
        series = NotebookMeetingSeries(name="", owner=_me(), members="[]", next_index=0)
        data.setdefault("name", "")
        error = _apply_series(s, series, data)
        if error:
            return _fail(error)
        s.add(series)
        s.commit()
        return jsonify({"ok": True, "series": _series_json(s, series)})


@bp.post("/api/meetings/<int:series_id>")
def meeting_update(series_id: int):
    with SessionLocal() as s:
        series = _series_or_404(s, series_id)
        error = _apply_series(s, series, _json_body())
        if error:
            return _fail(error)
        s.commit()
        return jsonify({"ok": True, "series": _series_json(s, series)})


@bp.post("/api/meetings/<int:series_id>/advance")
def meeting_advance(series_id: int):
    step = _json_body().get("step", 1)
    with SessionLocal() as s:
        series = _series_or_404(s, series_id)
        n = len(_members(series)) or 1
        series.next_index = (series.next_index + (1 if step not in (-1, "-1") else -1)) % n
        s.commit()
        return jsonify({"ok": True, "series": _series_json(s, series)})


@bp.post("/api/meetings/<int:series_id>/delete")
def meeting_delete(series_id: int):
    with SessionLocal() as s:
        series = _series_or_404(s, series_id)
        if not (access.is_admin() or series.owner == _me()):
            abort(403)
        s.delete(series)
        s.commit()
        return jsonify({"ok": True})


def create_meeting_note(s, series: NotebookMeetingSeries, when: date | None = None,
                        advance: bool = True) -> NotebookPage:
    """Notes for a meeting of the series: a page shared with everyone in the
    rotation (they can all write in it), naming who presents; the rotation
    moves on to the next person."""
    me = _me()
    members = _members(series)
    when = when or (upcoming_dates(series, 1) or [date.today()])[0]
    # A date further down the rotation (opened from its calendar event) is
    # that turn's presenter, and leaves the rotation where it is.
    ahead = upcoming_dates(series, len(members) or 1)
    turn = ahead.index(when) if when in ahead else 0
    presenter = members[(series.next_index + turn) % len(members)] if members else ""
    advance = advance and turn == 0
    names = display_names(s, members)
    attendees = ", ".join(names.get(m, m) for m in members)
    body = _fill(STARTERS["meeting"]["body"], date=when.isoformat(),
                 presenter=f"@{presenter}" if presenter else "", now=_clock())
    body = body.replace("**Attendees:** ", f"**Attendees:** {attendees}", 1)
    title = f"{series.name} — {when:%d %b %Y}" + (f" — {names.get(presenter, presenter)}" if presenter else "")
    page = new_page(s, folder_for(s, me), title, body, kind="meeting",
                    series_id=series.id, presenter=presenter)
    page.entry_date = when
    for member in members:
        if member != me:
            s.add(NotebookShare(page_id_fk=page.id, username=member, role="edit", shared_by=me))
            with i18n.using(i18n.language_for(s, member)):
                day = i18n.strftime(when, "%d %b")
            notify.send(s, member, "Notes for %(meeting)s on %(day)s are open",
                        "Everyone in the meeting can write in them.", category="notebook",
                        link=page_url(page.id), actor=me, values={"meeting": series.name, "day": day},
                        message_values={})
    if members and advance:
        series.next_index = (series.next_index + 1) % len(members)
    record_edit(s, page)
    return page


@bp.post("/api/meetings/<int:series_id>/note")
def meeting_note(series_id: int):
    data = _json_body()
    with SessionLocal() as s:
        series = _series_or_404(s, series_id, need_edit=False)
        page = create_meeting_note(s, series, _date(data.get("date")), advance=data.get("advance", True) is not False)
        s.commit()
        return jsonify({"ok": True, "page_id": page.id, "url": page_url(page.id)})


@bp.post("/api/meetings/<int:series_id>/calendar")
def meeting_calendar(series_id: int):
    """Put the coming meetings on the calendar, each naming who presents."""
    count = min(max(_int(_json_body().get("count")) or 0, 1), 26)
    with SessionLocal() as s:
        series = _series_or_404(s, series_id)
        members = _members(series)
        if series.weekday is None:
            return _fail(gettext("Pick the day of the week the meeting is on first."))
        names = display_names(s, members)
        made = 0
        for i, day in enumerate(upcoming_dates(series, count)):
            presenter = members[(series.next_index + i) % len(members)] if members else ""
            title = series.name + (f" — {names.get(presenter, presenter)} presents" if presenter else "")
            exists = s.scalar(select(CalendarEvent.id).where(CalendarEvent.event_date == day,
                                                            CalendarEvent.title.like(series.name + "%"),
                                                            CalendarEvent.event_type == "meeting").limit(1))
            if exists:
                continue
            start = end = None
            if series.time:
                hh, mm = (int(x) for x in series.time.split(":"))
                start = datetime.combine(day, datetime.min.time()).replace(hour=hh, minute=mm)
                end = start + timedelta(hours=1)
            s.add(CalendarEvent(title=title[:200], event_date=day, start_at=start, end_at=end,
                                is_all_day=start is None, owner=_me(), event_type="meeting",
                                description=(series.location or "") + ("\n" if series.location else "")
                                + "Notes: " + url_for("nb.meeting_open", series_id=series.id, date=day.isoformat())))
            made += 1
        s.commit()
        return jsonify({"ok": True, "made": made})


@bp.get("/meetings/<int:series_id>/open")
def meeting_open(series_id: int):
    """From a calendar event: that day's notes, or new ones for it."""
    day = _date(request.args.get("date")) or date.today()
    with SessionLocal() as s:
        series = _series_or_404(s, series_id, need_edit=False)
        page_id = s.scalar(accessible_filter(
            select(NotebookPage.id).join(NotebookTab, NotebookPage.tab_id_fk == NotebookTab.id)
            .join(NotebookPageInfo, NotebookPageInfo.page_id_fk == NotebookPage.id)
            .where(NotebookPageInfo.series_id == series.id, NotebookPage.entry_date == day)).limit(1))
        if page_id is None:
            page_id = create_meeting_note(s, series, day).id
            s.commit()
        return redirect(url_for("notebook", page=page_id))


def action_items(body: str, known: set[str]) -> list[dict]:
    items = []
    in_fence = False
    for line in (body or "").split("\n"):
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = TASK_RE.match(line)
        if not match:
            continue
        text = match.group(1)
        who = [m.group(1).rstrip(".") for m in MENTION_RE.finditer(text) if m.group(1).rstrip(".") in known]
        if not who:
            continue
        due = DUE_RE.search(text)
        items.append({"text": re.sub(r"\s+", " ", text).strip()[:200], "people": who,
                      "due": due.group(1) if due and _date(due.group(1)) else ""})
    return items


@bp.post("/api/pages/<int:page_id>/action-items")
def send_action_items(page_id: int):
    """Each open task naming @someone becomes their to-do on the calendar
    (once: sending again skips the ones already sent)."""
    with SessionLocal() as s:
        page, _role = load_page(s, page_id, need="edit")
        known = set(s.scalars(select(UserAccount.username).where(UserAccount.disabled.is_(False))).all())
        link = page_url(page.id)
        marker = f"From notebook page {page.id}"
        made, skipped = [], 0
        names = display_names(s, known)
        for item in action_items(page.body or "", known):
            for username in item["people"]:
                exists = s.scalar(select(TaskItem.id).where(TaskItem.owner == username,
                                                            TaskItem.title == item["text"],
                                                            TaskItem.notes.like(f"{marker}%")).limit(1))
                if exists:
                    skipped += 1
                    continue
                s.add(TaskItem(title=item["text"], due_date=_date(item["due"]), status="todo", priority="medium",
                               owner=username, notes=f"{marker}: “{page.title}” {link}"))
                notify.send(s, username, "Action item from “%(title)s”", item["text"],
                            category="notebook", link=link, actor=_me(), values={"title": page.title})
                made.append({"username": username, "name": names.get(username, username), "text": item["text"],
                             "due": item["due"]})
        s.commit()
        return jsonify({"ok": True, "made": made, "skipped": skipped})


# ---------------------------------------------------------------- recipes

def _recipe_json(r: NotebookRecipe, names: dict) -> dict:
    try:
        data = json.loads(r.data or "{}")
    except ValueError:
        data = {}
    return {"id": r.id, "name": r.name, "owner": r.owner, "owner_name": names.get(r.owner, r.owner),
            "data": data, "updated_at": _iso(r.updated_at), "folder_id": r.folder_id,
            "can_edit": access.is_admin() or r.owner == _me()}


@bp.get("/api/recipes")
def recipes():
    with SessionLocal() as s:
        rows = s.scalars(select(NotebookRecipe).order_by(NotebookRecipe.name)).all()
        names = display_names(s, [r.owner for r in rows])
        return jsonify({"ok": True, "recipes": [_recipe_json(r, names) for r in rows],
                        "folders": folder_list(s, "recipe"), "folder_icons": FOLDER_ICONS,
                        "presets": [{"id": f"preset:{key}", "name": p["name"], "data": p} for key, p in PRESET_RECIPES.items()]})


# What the library keeps of each kind: a buffer recipe's block, made by
# volume, or a formulation's (kind "formulation", GitHub #170), made by
# mass, with a basis row and by-products as negative masses.
RECIPE_FIELDS = {
    "": ("name", "volume", "volumeUnit", "components", "notes", "ph"),
    "formulation": ("kind", "name", "basis", "components", "notes"),
}


def _clean_recipe(data) -> dict | None:
    if not isinstance(data, dict):
        return None
    components = data.get("components")
    if not isinstance(components, list):
        return None
    kind = data.get("kind") if data.get("kind") in RECIPE_FIELDS else ""
    return {k: data[k] for k in RECIPE_FIELDS[kind] if k in data}


@bp.post("/api/recipes")
def recipe_save():
    body = _json_body()
    name = str(body.get("name") or "").strip()[:160]
    data = _clean_recipe(body.get("data"))
    if not name or data is None:
        return _fail(gettext("A recipe needs a name and components."))
    data["name"] = name
    with SessionLocal() as s:
        recipe = None
        if body.get("id"):
            recipe = s.get(NotebookRecipe, _int(body["id"]) or 0)
            if recipe is None:
                abort(404)
            if not (access.is_admin() or recipe.owner == _me()):
                abort(403)
        if recipe is None:
            recipe = NotebookRecipe(name=name, owner=_me())
            s.add(recipe)
        recipe.name, recipe.data, recipe.updated_at = name, json.dumps(data), _now()
        if "folder_id" in body:
            folder = _folder(s, body.get("folder_id"), "recipe")
            recipe.folder_id = folder.id if folder else None
        s.commit()
        return jsonify({"ok": True, "id": recipe.id})


@bp.post("/api/recipes/<int:recipe_id>/delete")
def recipe_delete(recipe_id: int):
    with SessionLocal() as s:
        recipe = s.get(NotebookRecipe, recipe_id)
        if recipe is None:
            abort(404)
        if not (access.is_admin() or recipe.owner == _me()):
            abort(403)
        s.delete(recipe)
        s.commit()
        return jsonify({"ok": True})


# ---------------------------------------------------------------- samples from a page

# A Samples block (GitHub #170) stores what an experiment made as records
# in a samples inventory, each linked back to the page. The sample's name
# (its own words, not its Sample ID) goes in a text column the block picks
# once, or in Notes.
SAMPLE_NAME_WORDS = ("name", "sample name", "description", "名称", "样品名称", "描述")


def _sample_name_fields(mv) -> list[dict]:
    return ([{"key": f"attr_{f['key']}", "label": i18n.translate_value(f["label"])}
             for f in mv.fields if f["type"] == "text"]
            + [{"key": "notes", "label": gettext("Notes")}])


@bp.get("/api/sample-inventories")
def sample_inventories():
    """The inventories a page's samples can be stored in: Samples, or any
    with a Source column, as an experiment's samples; each with its types
    (and the prefix a sample left without an ID is named after) and the
    columns its name can go in, the likeliest first."""
    from . import inventory_service as inventories
    from . import lab
    with SessionLocal() as s:
        out = []
        for module in inventories.list_modules(s):
            if not lab.can_see(module):
                continue
            mv = inventories.view(module)
            if module.kind != "samples" and not any(f["type"] == "source" for f in mv.fields):
                continue
            fields = _sample_name_fields(mv)
            fields.sort(key=lambda f: f["key"] != "notes" and f["label"].casefold() not in SAMPLE_NAME_WORDS)
            out.append({"key": module.key, "label": i18n.translate_value(mv.label),
                        "id_label": i18n.translate_value(mv.name_label),
                        "types": [{"name": c, "label": i18n.translate_value(c, "inventory"), "prefix": mv.prefix_for(c)}
                                  for c in mv.categories],
                        "fields": fields})
        return jsonify({"ok": True, "inventories": out})


@bp.post("/api/pages/<int:page_id>/samples")
def page_samples(page_id: int):
    """Store a Samples block's rows ({id, name, type}) in the inventory
    chosen, each a new record through the inventory's own save code, as an
    experiment's samples are (experiment_steps.make_samples), so required
    columns and permissions hold. A Sample ID left empty is named after its
    type's prefix (T3). The page is each one's source; the block keeps the
    "@<key> <number>" it answers, so the sample lists the page under Used
    in notebook pages. A row refused is said, and the others are stored."""
    from . import inventory_service as inventories
    from . import lab
    from .inventory_items import Refused, item_from_form
    from .models import InventoryItem
    body = _json_body()
    rows = body.get("rows") if isinstance(body.get("rows"), list) else []
    with SessionLocal() as s:
        page, _role = load_page(s, page_id, need="edit")
        module = inventories.get_module(s, str(body.get("inventory") or ""))
        if module is None or not lab.can_see(module):
            return _fail(gettext("There is no such inventory for the samples."))
        mv = inventories.view(module)
        name_field = str(body.get("name_field") or "")
        if name_field not in {f["key"] for f in _sample_name_fields(mv)}:
            name_field = "notes"
        source = next((f for f in mv.fields if f["type"] == "source"), None)
        dated = next((f for f in mv.fields if f["type"] == "date" and f["key"] in ("collected_on", "collected", "date")), None)
        title = page.title or gettext("Untitled page")
        made, problems = [], []
        for i, row in enumerate(rows[:200]):
            if not isinstance(row, dict):
                continue
            sample_id, name = str(row.get("id") or "").strip()[:200], str(row.get("name") or "").strip()
            kind = str(row.get("type") or "").strip()[:80]
            if not (sample_id or name or kind):
                continue
            item = InventoryItem(module_id_fk=module.id, number=inventories.next_number(s, module.id), owner=_me(),
                                 status=mv.statuses[0] if mv.statuses else "")
            s.add(item)
            s.flush()
            note = gettext("From the notebook page “%(title)s”.", title=title)
            form = {"name": sample_id, "category": kind, "owner": _me(), "notes": note}
            if name:
                if name_field == "notes":
                    form["notes"] = f"{name}\n{note}"
                else:
                    form[name_field] = name[:200]
            if source:
                form[f"attr_{source['key']}_kind"], form[f"attr_{source['key']}_ref"] = "other", title[:200]
            if dated:
                form[f"attr_{dated['key']}"] = date.today().isoformat()
            savepoint = s.begin_nested()
            try:
                item_from_form(s, mv, item, form, creating=True)
                savepoint.commit()
                made.append({"row": i, "number": item.number, "name": item.name, "ref": f"@{module.key} {item.number}",
                             "url": url_for("inventory.module", key=module.key, open=item.id)})
            except Refused as error:
                savepoint.rollback()
                s.delete(item)
                problems.append({"row": i, "error": str(error)})
        s.commit()
        return jsonify({"ok": True, "made": made, "problems": problems, "inventory": i18n.translate_value(mv.label)})


# ---------------------------------------------------------------- library folders

FOLDER_KINDS = ("protocol", "recipe")
# The icons a folder may have, first the plain folder it starts as: the
# sprite's biology (scripts/build-icons.py), in the picker's order.
FOLDER_ICONS = (
    "folder", "protocol",
    # the bench
    "flask", "flask-vial", "vial", "vials", "microtube", "culture-vial", "petri", "well-plate", "gel",
    "centrifuge", "droplet", "dropper", "microscope", "mortar-pestle", "atom",
    # molecules and cells
    "dna", "plasmid", "antibody", "cell",
    # microbes and disease
    "bacterium", "bacteria", "virus", "vial-virus", "disease", "lungs-virus",
    # organs and the body
    "blood", "brain", "heart", "lungs", "liver", "kidney", "stomach", "intestine", "bone", "joint", "tooth",
    "skull", "eye", "ear", "hand", "person", "pregnancy",
    # organisms and their housing
    "mouse", "fish", "fly", "worm", "frog", "bird", "cow", "paw", "egg", "seedling", "leaf", "wheat",
    "cage", "tank",
    # procedures and animal health
    "syringe", "blood-draw", "scissors", "bandage", "mask", "aseptic", "recovery", "recording", "x-ray",
    "clinician", "stethoscope", "heart-pulse", "notes-medical", "pills", "alarm", "ruler", "weight",
    # safety and storage
    "biohazard", "radiation", "toxic", "snowflake", "temperature", "scale",
)


def folder_list(session, kind: str) -> list[dict]:
    rows = session.scalars(select(NotebookFolder).where(NotebookFolder.kind == kind)).all()
    rows = sorted(rows, key=lambda f: f.name.casefold())
    return [{"id": f.id, "name": f.name, "icon": f.icon if f.icon in FOLDER_ICONS else "folder",
             "can_edit": access.is_admin() or f.created_by == _me()} for f in rows]


def _folder_icon(raw) -> str | None:
    """A folder icon from the form: one of FOLDER_ICONS ("folder" is kept
    as none), or None when it is not one."""
    icon = str(raw or "folder")
    if icon not in FOLDER_ICONS:
        return None
    return "" if icon == "folder" else icon


def _folder(session, raw, kind: str) -> NotebookFolder | None:
    """The folder named by `raw` (an id; empty for none), which must be one
    of this kind, or aborts with 404."""
    if raw in (None, "", 0, "0"):
        return None
    folder = session.get(NotebookFolder, _int(raw) or 0)
    if folder is None or folder.kind != kind:
        abort(404)
    return folder


def _own_folder(session, folder_id: int) -> NotebookFolder:
    folder = session.get(NotebookFolder, folder_id)
    if folder is None:
        abort(404)
    if not (access.is_admin() or folder.created_by == _me()):
        abort(403)
    return folder


def _folder_name(raw) -> str:
    return " ".join(str(raw or "").split())[:120]


@bp.post("/api/folders")
def folder_create():
    """A new folder in the protocol or recipe library, shared with the lab."""
    data = _json_body()
    kind, name = str(data.get("kind") or ""), _folder_name(data.get("name"))
    if kind not in FOLDER_KINDS:
        return _fail(gettext("Choose the protocols or the recipes."))
    if not name:
        return _fail(gettext("A folder needs a name."))
    icon = _folder_icon(data.get("icon"))
    if icon is None:
        return _fail(gettext("Choose one of the icons shown."))
    if _is_guest(g.user):
        abort(403)
    with SessionLocal() as s:
        taken = s.scalar(select(NotebookFolder.id).where(NotebookFolder.kind == kind,
                                                         func.lower(NotebookFolder.name) == name.lower()))
        if taken:
            return _fail(gettext("There is a folder of that name already."))
        folder = NotebookFolder(kind=kind, name=name, icon=icon, created_by=_me(), created_at=_now())
        s.add(folder)
        s.commit()
        return jsonify({"ok": True, "id": folder.id, "name": folder.name, "icon": folder.icon or "folder"})


@bp.post("/api/folders/<int:folder_id>")
def folder_rename(folder_id: int):
    """Rename a folder, change its icon, or both."""
    data = _json_body()
    name = _folder_name(data.get("name"))
    if not name:
        return _fail(gettext("A folder needs a name."))
    icon = _folder_icon(data.get("icon")) if "icon" in data else None
    if "icon" in data and icon is None:
        return _fail(gettext("Choose one of the icons shown."))
    with SessionLocal() as s:
        folder = _own_folder(s, folder_id)
        if icon is not None:
            folder.icon = icon
        taken = s.scalar(select(NotebookFolder.id).where(NotebookFolder.kind == folder.kind,
                                                         NotebookFolder.id != folder.id,
                                                         func.lower(NotebookFolder.name) == name.lower()))
        if taken:
            return _fail(gettext("There is a folder of that name already."))
        folder.name = name
        s.commit()
        return jsonify({"ok": True, "id": folder.id, "name": folder.name, "icon": folder.icon or "folder"})


@bp.post("/api/folders/<int:folder_id>/delete")
def folder_delete(folder_id: int):
    """Delete a folder; what was filed in it stays, in no folder."""
    with SessionLocal() as s:
        folder = _own_folder(s, folder_id)
        if folder.kind == "protocol":
            s.execute(update(NotebookPageInfo).where(NotebookPageInfo.folder_id == folder.id).values(folder_id=None))
        else:
            s.execute(update(NotebookRecipe).where(NotebookRecipe.folder_id == folder.id).values(folder_id=None))
        s.delete(folder)
        s.commit()
        return jsonify({"ok": True})


@bp.post("/api/folders/file")
def folder_file():
    """File a protocol (by its page) or a recipe in a folder, or take it out
    of one (no folder_id). Whoever may edit it may file it."""
    data = _json_body()
    kind, item_id = str(data.get("kind") or ""), _int(data.get("item_id"))
    if kind not in FOLDER_KINDS or item_id is None:
        return _fail(gettext("Choose what to file."))
    with SessionLocal() as s:
        folder = _folder(s, data.get("folder_id"), kind)
        if kind == "protocol":
            page, role = load_page(s, item_id)
            if not can_edit_role(role):
                abort(403)
            info = info_for(s, page.id)
            if info is None or info.kind != "protocol":
                return _fail(gettext("That page is not a protocol."))
            info.folder_id = folder.id if folder else None
        else:
            recipe = s.get(NotebookRecipe, item_id)
            if recipe is None:
                abort(404)
            if not (access.is_admin() or recipe.owner == _me()):
                abort(403)
            recipe.folder_id = folder.id if folder else None
        s.commit()
        return jsonify({"ok": True, "folder_id": folder.id if folder else None})


# ---------------------------------------------------------------- chemicals for formulations

# The columns a Formulation reads from a chemical, and a chemical's @ popover
# shows (the Chemicals preset's keys; any inventory with an "mw" column is
# offered too).
CHEMICAL_KEYS = ("abbreviation", "cas", "formula", "mw", "purity", "density")


def _positive(value) -> float | None:
    try:
        n = float(str(value).replace(",", ".").strip())
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def chemical_modules(s) -> list:
    """The databases this person sees that a Formulation picks from: every
    Chemicals one, and any other with a molecular-weight column."""
    from . import inventory_service as inventories
    return [m for m in inventories.list_modules(s)
            if m.kind == "chemicals" or any(f["key"] == "mw" for f in inventories.view(m).fields)]


def chemicals_search(s, query: str, limit: int = 12) -> list[dict]:
    """The lab's chemicals matching what was typed, by name, abbreviation,
    CAS number, formula, lot or catalogue number: an exact match first, then
    a start, then the rest; ones in stock before ones used up. Then the
    built-in molecular weights (`chemical_references`), which carry no
    record to link."""
    from . import inventory_service as inventories
    from .models import ChemicalReference, InventoryItem
    q = query.strip().lower()
    modules = {m.id: m for m in chemical_modules(s)}
    found = []
    if modules:
        stmt = select(InventoryItem).where(InventoryItem.module_id_fk.in_(list(modules)))
        if q:
            like = like_pattern(query.strip())
            in_attrs = like_pattern(json.dumps(query.strip())[1:-1])
            stmt = stmt.where(InventoryItem.name.ilike(like, escape="\\") | InventoryItem.attrs.ilike(in_attrs, escape="\\")
                              | InventoryItem.lot.ilike(like, escape="\\")
                              | InventoryItem.catalog_number.ilike(like, escape="\\"))
        views = {}
        for item in s.scalars(stmt.order_by(InventoryItem.name).limit(max(400, limit))):
            module = modules[item.module_id_fk]
            mv = views.setdefault(module.id, inventories.view(module))
            attrs = item.attrs_dict
            words = [item.name or "", str(attrs.get("abbreviation") or ""), str(attrs.get("cas") or ""),
                     str(attrs.get("formula") or ""), item.lot or "", item.catalog_number or ""]
            lowered = [w.strip().lower() for w in words]
            if q and not any(q in w for w in lowered):
                continue                          # the text was in some other column
            rank = 0 if q in lowered else 1 if any(w.startswith(q) for w in lowered) else 2
            available = inventories.is_available(mv, item.status) is not False
            found.append(((0 if available else 1, rank if q else 0, (item.name or "").lower()), {
                "ref": f"@{module.key} {item.number}", "database": module.label,
                "name": item.name or "", "abbr": str(attrs.get("abbreviation") or ""),
                "cas": str(attrs.get("cas") or ""), "formula": str(attrs.get("formula") or ""),
                "mw": _positive(attrs.get("mw")), "purity": _positive(attrs.get("purity")),
                "density": _positive(attrs.get("density")), "lot": item.lot or "",
                "status": item.status or "", "available": available}))
    found.sort(key=lambda pair: pair[0])
    out = [entry for _key, entry in found[:limit]]
    if len(out) < limit and q:
        have = {e["name"].lower() for e in out} | {e["abbr"].lower() for e in out if e["abbr"]}
        for ref in s.scalars(select(ChemicalReference).where(
                ChemicalReference.name.ilike(like_pattern(query.strip()), escape="\\")).order_by(ChemicalReference.name)):
            if ref.name.lower() in have or not _positive(ref.molecular_weight):
                continue
            out.append({"ref": "", "database": "", "name": ref.name, "abbr": "", "cas": "", "formula": "",
                        "mw": ref.molecular_weight, "purity": None, "density": None, "lot": "",
                        "status": "", "available": True, "builtin": True})
            if len(out) >= limit:
                break
    return out


@bp.get("/api/chemicals")
def chemicals():
    """What a Formulation's component box offers as you type."""
    query = str(request.args.get("q") or "")[:120]
    with SessionLocal() as s:
        has_database = bool(chemical_modules(s))
        return jsonify({"ok": True, "items": chemicals_search(s, query), "has_database": has_database})


# ---------------------------------------------------------------- built-in starters and recipes

def _c(name, conc, unit, mw=None, stock=None, stock_unit=None, note=""):
    item = {"name": name, "conc": conc, "unit": unit}
    if mw:
        item["mw"] = mw
    if stock:
        item["stock"], item["stockUnit"] = stock, stock_unit or unit
    if note:
        item["note"] = note
    return item


PRESET_RECIPES = {
    "pbs10x": {"name": "PBS, 10×", "volume": 1, "volumeUnit": "L", "ph": "7.4", "components": [
        _c("NaCl", 1.37, "M", 58.44), _c("KCl", 27, "mM", 74.55),
        _c("Na₂HPO₄ (anhydrous)", 100, "mM", 141.96), _c("KH₂PO₄", 18, "mM", 136.09)],
        "notes": "Dilute 1:10 for 1× PBS. Autoclave or filter."},
    "tae50x": {"name": "TAE, 50×", "volume": 1, "volumeUnit": "L", "ph": "≈8.5", "components": [
        _c("Tris base", 2, "M", 121.14), _c("Glacial acetic acid", 5.71, "% v/v"),
        _c("EDTA pH 8.0", 50, "mM", stock=0.5, stock_unit="M")],
        "notes": "Do not adjust pH. Dilute 1:50 for 1× (40 mM Tris, 20 mM acetate, 1 mM EDTA)."},
    "tbe10x": {"name": "TBE, 10×", "volume": 1, "volumeUnit": "L", "ph": "≈8.3", "components": [
        _c("Tris base", 890, "mM", 121.14), _c("Boric acid", 890, "mM", 61.83),
        _c("EDTA pH 8.0", 20, "mM", stock=0.5, stock_unit="M")],
        "notes": "Precipitates on long storage; keep at room temperature."},
    "te": {"name": "TE, pH 8.0", "volume": 100, "volumeUnit": "mL", "ph": "8.0", "components": [
        _c("Tris-HCl pH 8.0", 10, "mM", stock=1, stock_unit="M"),
        _c("EDTA pH 8.0", 1, "mM", stock=0.5, stock_unit="M")], "notes": ""},
    "tbs10x": {"name": "TBS, 10×", "volume": 1, "volumeUnit": "L", "ph": "7.6", "components": [
        _c("Tris base", 200, "mM", 121.14), _c("NaCl", 1.5, "M", 58.44)],
        "notes": "Adjust to pH 7.6 with HCl."},
    "tbst": {"name": "TBST (1× TBS, 0.1% Tween-20)", "volume": 1, "volumeUnit": "L", "components": [
        _c("TBS", 1, "X", stock=10, stock_unit="X"), _c("Tween-20", 0.1, "% v/v")], "notes": ""},
    "lb": {"name": "LB broth (Miller)", "volume": 1, "volumeUnit": "L", "ph": "7.0", "components": [
        _c("Tryptone", 10, "g/L"), _c("Yeast extract", 5, "g/L"), _c("NaCl", 10, "g/L")],
        "notes": "Add 15 g/L agar for plates. Autoclave 20 min at 121 °C."},
    "sds_running10x": {"name": "SDS-PAGE running buffer, 10×", "volume": 1, "volumeUnit": "L", "components": [
        _c("Tris base", 250, "mM", 121.14), _c("Glycine", 1.92, "M", 75.07), _c("SDS", 1, "% w/v")],
        "notes": "pH ≈8.3; do not adjust."},
    "transfer1x": {"name": "Transfer buffer (Towbin), 1×", "volume": 1, "volumeUnit": "L", "components": [
        _c("Tris base", 25, "mM", 121.14), _c("Glycine", 192, "mM", 75.07), _c("Methanol", 20, "% v/v")],
        "notes": "Chill before use."},
    "laemmli4x": {"name": "Laemmli sample buffer, 4×", "volume": 10, "volumeUnit": "mL", "components": [
        _c("Tris-HCl pH 6.8", 250, "mM", stock=1, stock_unit="M"), _c("SDS", 8, "% w/v"),
        _c("Glycerol", 40, "% v/v"), _c("Bromophenol blue", 0.02, "% w/v"),
        _c("β-mercaptoethanol", 10, "% v/v", note="add fresh")], "notes": ""},
    "ripa": {"name": "RIPA lysis buffer", "volume": 50, "volumeUnit": "mL", "components": [
        _c("Tris-HCl pH 8.0", 50, "mM", stock=1, stock_unit="M"),
        _c("NaCl", 150, "mM", stock=5, stock_unit="M"), _c("NP-40", 1, "% v/v"),
        _c("Sodium deoxycholate", 0.5, "% w/v"), _c("SDS", 0.1, "% w/v"),
        _c("EDTA pH 8.0", 1, "mM", stock=0.5, stock_unit="M")],
        "notes": "Add protease and phosphatase inhibitors just before use. Keep on ice."},
    "tris1m": {"name": "Tris-HCl, 1 M", "volume": 500, "volumeUnit": "mL", "components": [
        _c("Tris base", 1, "M", 121.14)], "notes": "Adjust pH with concentrated HCl at room temperature."},
    "edta05m": {"name": "EDTA, 0.5 M, pH 8.0", "volume": 500, "volumeUnit": "mL", "ph": "8.0", "components": [
        _c("EDTA disodium dihydrate", 0.5, "M", 372.24)],
        "notes": "Dissolves only near pH 8: add NaOH pellets (about 10 g per 500 mL) while stirring."},
    "nacl5m": {"name": "NaCl, 5 M", "volume": 500, "volumeUnit": "mL", "components": [
        _c("NaCl", 5, "M", 58.44)], "notes": ""},
}


STARTERS = {
    "blank": {"title": "Untitled page", "kind": "note", "icon": "file", "hint": "An empty page", "body": ""},
    "experiment": {
        "title": "New experiment", "kind": "experiment", "icon": "flask",
        "hint": "Aim, setup, materials with lots, steps, results",
        "body": """## Aim

## Hypothesis

## Setup

- **Samples / animals:**
- **Conditions:**
- **Controls:**

## Samples & materials

| Reagent / sample | Vendor | Cat # | Lot | Amount |
| --- | --- | --- | --- | --- |
|  |  |  |  |  |

## Procedure

- [ ] First step

## Observations

## Results

## Summary & next steps
"""},
    "protocol": {
        "title": "New protocol", "kind": "protocol", "icon": "list-check",
        "hint": "Reusable steps; start an experiment from it",
        "body": """## Purpose

## Materials

- Reagent (vendor, cat #)

## Solutions

## Steps

1. First step
2. Incubate 30 min at 37 °C
3. Next step

## Notes & troubleshooting

## References
"""},
    "reading": {
        "title": "Paper notes", "kind": "reading", "icon": "book-open",
        "hint": "The question, approach, key figures, what it means for us",
        "body": """## In one sentence

## Question

## Approach

## Key findings

- Fig. 1:

## What it means for our work

## Doubts and open questions
"""},
    "meeting": {
        "title": "Lab meeting", "kind": "meeting", "icon": "users",
        "hint": "Agenda, notes, decisions and action items",
        "body": """**Date:** {date} · **Presenter:** {presenter}

**Attendees:**

## Agenda

1. Updates

## Notes

## Decisions

## Action items

- [ ] @name what to do, due YYYY-MM-DD
"""},
    "seminar": {
        "title": "Seminar notes", "kind": "seminar", "icon": "person-chalkboard",
        "hint": "Key points, methods worth trying, ideas for our work",
        "body": """## Key points

- Main finding

## Methods worth trying

## Questions asked

## Ideas for our work

```mindmap
- Talk
  - Question
  - Approach
  - Findings
  - Open questions
```
"""},
    "daily": {
        "title": "Daily log", "kind": "daily", "icon": "calendar",
        "hint": "Today's plan and a timestamped log",
        "body": """## Plan

- [ ] What to get done today

## Log

"""},
    "cloning": {
        "title": "Cloning", "kind": "experiment", "icon": "dna",
        "hint": "Digest, ligation calculator, transformation",
        "body": """## Construct

- **Vector:** @plasmid
- **Insert:**
- **Enzymes:**

## Digest

| Component | Volume (µL) |
| --- | --- |
| DNA |  |
| Buffer (10×) | 5 |
| Enzyme 1 | 1 |
| Enzyme 2 | 1 |
| Water | to 50 |

- [ ] Digest 1 h at 37 °C
- [ ] Gel purify

## Ligation

```calc
{"type":"ligation","vectorNg":50,"vectorBp":5000,"insertBp":1000,"ratio":3}
```

- [ ] Ligate 10 min at room temperature

## Transformation

- [ ] Thaw competent cells 10 min on ice
- [ ] Heat shock 45 s at 42 °C
- [ ] Recover 1 h at 37 °C, plate

## Colonies & screening
"""},
    "western": {
        "title": "Western blot", "kind": "experiment", "icon": "flask",
        "hint": "Lysis, gel, transfer, antibodies, image",
        "body": """## Samples

| Lane | Sample | µg protein |
| --- | --- | --- |
| 1 | Ladder |  |
| 2 |  |  |

## Buffers

```recipe
{"name":"RIPA lysis buffer","volume":50,"volumeUnit":"mL","components":[{"name":"Tris-HCl pH 8.0","conc":50,"unit":"mM","stock":1,"stockUnit":"M"},{"name":"NaCl","conc":150,"unit":"mM","stock":5,"stockUnit":"M"},{"name":"NP-40","conc":1,"unit":"% v/v"},{"name":"Sodium deoxycholate","conc":0.5,"unit":"% w/v"},{"name":"SDS","conc":0.1,"unit":"% w/v"}],"notes":"Add inhibitors fresh."}
```

## Steps

- [ ] Lyse 30 min on ice, spin 15 min at 4 °C
- [ ] Run gel 90 min at 120 V
- [ ] Transfer 60 min at 100 V
- [ ] Block 1 h in 5% milk/TBST
- [ ] Primary antibody overnight at 4 °C
- [ ] Wash 3 × 10 min TBST
- [ ] Secondary antibody 1 h at room temperature

## Antibodies

| Antibody | Host | Dilution | Lot |
| --- | --- | --- | --- |
|  |  |  |  |

## Image
"""},
    "qpcr": {
        "title": "qPCR", "kind": "experiment", "icon": "chart",
        "hint": "Master mix, plate layout, ΔΔCt analysis",
        "body": """## Samples & targets

## Master mix

```calc
{"type":"mastermix","reactions":24,"overage":10,"components":[{"name":"2× SYBR mix","perRxn":5},{"name":"Primer mix (10 µM)","perRxn":0.5},{"name":"Water","perRxn":2.5}],"template":2}
```

## Run

- [ ] Plate, seal, spin 1 min
- [ ] Run: 95 °C 2 min; 40 × (95 °C 15 s, 60 °C 60 s); melt curve

## Analysis

```qpcr
{"rows":[],"reference":"","control":""}
```
"""},
}
