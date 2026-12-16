"""The AI panel's History: each person's past conversations, to open again,
keep, or delete.

A conversation not kept is deleted EXPIRES after its last message, with its
messages and its feed; a kept one stays until its person deletes it. The
proposals it made are the lab's (Proposed changes, Batch history) and stay
either way. Expired conversations go on someone's first page of the day
(lab_routes.remind_once_a_day) and whenever the panel opens, so they go even
for a person who never opens the panel again.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import delete, select

from .models import AiConversation, AiEvent, AiMessage

EXPIRES = timedelta(days=90)
LISTED = 200        # History shows this many, newest first


def expires_on(conv: AiConversation) -> str:
    """The day a conversation not kept will be deleted ("" if kept)."""
    if conv.kept:
        return ""
    return ((conv.updated_at or conv.created_at or datetime.utcnow()) + EXPIRES).date().isoformat()


def listing(session, username: str) -> list[dict]:
    """The person's conversations, newest first, as History lists them. An
    empty one (opened, never written in) isn't listed."""
    written = select(AiMessage.conversation_id_fk).distinct()
    rows = session.scalars(select(AiConversation)
                           .where(AiConversation.owner_username == username, AiConversation.id.in_(written))
                           .order_by(AiConversation.updated_at.desc(), AiConversation.id.desc()).limit(LISTED))
    return [{"id": c.id, "title": c.title or "", "updated": (c.updated_at or c.created_at).isoformat(timespec="minutes"),
             "kept": bool(c.kept), "expires": expires_on(c), "running": c.status == "running"} for c in rows]


def keep(session, conv: AiConversation, kept: bool) -> None:
    conv.kept = bool(kept)


def remove(session, ids: list[int]) -> int:
    """Delete conversations with their messages and feed (not relying on
    foreign keys being enforced, which a SQLite lab may not do)."""
    if not ids:
        return 0
    session.execute(delete(AiEvent).where(AiEvent.conversation_id_fk.in_(ids)))
    session.execute(delete(AiMessage).where(AiMessage.conversation_id_fk.in_(ids)))
    return session.execute(delete(AiConversation).where(AiConversation.id.in_(ids))).rowcount or 0


def purge(session, now: datetime | None = None) -> int:
    """Delete every conversation, of anyone, not kept and quiet for EXPIRES
    (no turn runs that long: one still marked running died with its server)."""
    cutoff = (now or datetime.utcnow()) - EXPIRES
    ids = list(session.scalars(select(AiConversation.id).where(
        AiConversation.kept.is_(False), AiConversation.updated_at < cutoff)))
    return remove(session, ids)
