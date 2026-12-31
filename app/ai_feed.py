"""What the AI is doing, as events in ai_events, read by the panel in order.

Kept in the database rather than in memory (as BioAnalyst's livefeed is)
because a lab server runs several processes: the panel's next request may
reach another one than the turn runs in.

    turn        a turn starts (the person's words reached the AI)
    text        delta: the reply as it is written
    tool        call, name, label: a tool starts (label in bench words)
    tool_done   call, name, ok, refs: the records it read or found, each
                {kind, id, label}, which the page outlines
    proposal    id, status, summary, review_url, warnings, errors
    error       message, for the person
    usage       input, output: tokens, when the model says
    context     long: the conversation is long (app/ai_context.py); summarising:
                its summary is being written
    end         reason: done | stopped | error | limit
"""
from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy import delete, select

from .db import SessionLocal
from .models import AiConversation, AiEvent


def emit(conversation_id: int, kind: str, **data) -> int:
    with SessionLocal() as s:
        ev = AiEvent(conversation_id_fk=conversation_id, kind=kind,
                     data_json=json.dumps(data, ensure_ascii=False, default=str))
        s.add(ev)
        conv = s.get(AiConversation, conversation_id)
        if conv is not None:
            conv.updated_at = datetime.utcnow()      # a turn that stops beating has died (routes.state)
        s.commit()
        return ev.id


def since(session, conversation_id: int, seq: int, limit: int = 400) -> list[dict]:
    rows = session.scalars(select(AiEvent).where(AiEvent.conversation_id_fk == conversation_id,
                                                 AiEvent.id > seq).order_by(AiEvent.id).limit(limit))
    out = []
    for ev in rows:
        try:
            data = json.loads(ev.data_json or "{}")
        except ValueError:
            data = {}
        out.append({"seq": ev.id, "kind": ev.kind, **data})
    return out


def last_seq(session, conversation_id: int) -> int:
    return session.scalar(select(AiEvent.id).where(AiEvent.conversation_id_fk == conversation_id)
                          .order_by(AiEvent.id.desc()).limit(1)) or 0


def forget_before(session, conversation_id: int, seq: int) -> None:
    """A finished turn's events: the messages keep what was said."""
    session.execute(delete(AiEvent).where(AiEvent.conversation_id_fk == conversation_id, AiEvent.id <= seq))


def refs_in(value, limit: int = 40) -> list[dict]:
    """The records a tool's arguments or answer name, as {kind, id, label}:
    resolve's matches ({"ref": {kind, id}, "label"}) and any {kind, id}."""
    out: list[dict] = []
    seen: set[tuple] = set()

    def add(kind, rid, label=""):
        if isinstance(kind, str) and isinstance(rid, int) and not isinstance(rid, bool) and (kind, rid) not in seen:
            seen.add((kind, rid))
            out.append({"kind": kind, "id": rid, "label": str(label or "")[:120]})

    def walk(v, depth=0):
        if len(out) >= limit or depth > 6:
            return
        if isinstance(v, dict):
            ref = v.get("ref")
            if isinstance(ref, dict):
                add(ref.get("kind"), ref.get("id"), v.get("label") or ref.get("label"))
            elif "kind" in v and "id" in v:
                add(v.get("kind"), v.get("id"), v.get("label"))
            for k, x in v.items():
                if k != "ref":
                    walk(x, depth + 1)
        elif isinstance(v, list):
            for x in v[:200]:
                walk(x, depth + 1)

    walk(value)
    return out
