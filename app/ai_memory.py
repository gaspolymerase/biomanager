"""What a person asked the AI panel to remember (ai_memories, ADR 0016).

The model suggests one with the remember tool (assistant_tools, panel
only): a preference or a fact about how the person works that they told it
or corrected. The panel draws it as a card, Remember this?, and only
Remember keeps it (POST /ai/memories). Each later conversation of theirs
has them in its system prompt (ai_agent.prompt): all of them while they are
few, else those sharing words with what the person is asking, then the
newest, up to SEND_CHARS. Settings → AI lists them to edit or forget.

A person's own: History's rules apply (ai_history), no lab copy or server
backup holds them (lab_copy.NEVER_COPIED, deploy/backup/backup.sh).
"""
from __future__ import annotations

import re
from datetime import datetime

from sqlalchemy import delete, func, select

from .models import AiMemory

TEXT_CHARS = 400       # one memory: a line or two
MOST = 200             # memories a person keeps
SEND_CHARS = 3000      # what a conversation is sent of them (about 1,000 tokens)

HEAD = ("What the person asked you to remember, in earlier conversations (they see and change these in "
        "Settings → AI). Follow them unless the person says otherwise now; if one turns out wrong, suggest "
        "a corrected one with remember:\n")

_WORD = re.compile(r"[\w\u4e00-\u9fff]+")


def clean(text) -> str:
    return " ".join(str(text or "").split())[:TEXT_CHARS]


def listing(session, username: str) -> list[dict]:
    rows = session.scalars(select(AiMemory).where(AiMemory.owner_username == username)
                           .order_by(AiMemory.updated_at.desc(), AiMemory.id.desc()))
    return [{"id": m.id, "text": m.text, "conversation": m.conversation_id,
             "updated": (m.updated_at or m.created_at).date().isoformat()} for m in rows]


def add(session, username: str, text, conversation_id: int | None = None) -> AiMemory | None:
    """Keep `text` for `username`; the same words again move it to the top.
    None when there is nothing to keep or they keep MOST already."""
    text = clean(text)
    if not text:
        return None
    same = session.scalar(select(AiMemory).where(AiMemory.owner_username == username,
                                                 func.lower(AiMemory.text) == text.lower()))
    if same:
        same.updated_at = datetime.utcnow()
        return same
    if (session.scalar(select(func.count(AiMemory.id)).where(AiMemory.owner_username == username)) or 0) >= MOST:
        return None
    mem = AiMemory(owner_username=username, text=text, conversation_id=conversation_id)
    session.add(mem)
    session.flush()
    return mem


def own(session, username: str, memory_id: int) -> AiMemory | None:
    mem = session.get(AiMemory, memory_id)
    return mem if mem is not None and mem.owner_username == username else None


def forget_all(session, username: str) -> int:
    return session.execute(delete(AiMemory).where(AiMemory.owner_username == username)).rowcount or 0


def _words(text: str) -> set[str]:
    out = set()
    for w in _WORD.findall((text or "").lower()):
        if re.search(r"[\u4e00-\u9fff]", w):
            out.update(w[i:i + 2] for i in range(max(1, len(w) - 1)))   # Chinese: by pairs of characters
        elif len(w) > 2:
            out.add(w)
    return out


def chosen(memories: list[str], asking: str = "", limit: int = SEND_CHARS) -> list[str]:
    """The memories a conversation is sent: all while they fit; else those
    sharing the most words with `asking`, then the newest (memories come
    newest first)."""
    if sum(len(m) + 3 for m in memories) <= limit:
        return memories
    want = _words(asking)
    ranked = sorted(range(len(memories)), key=lambda i: (-len(_words(memories[i]) & want), i))
    out, used = [], 0
    for i in ranked:
        if used + len(memories[i]) + 3 > limit:
            continue
        out.append(i)
        used += len(memories[i]) + 3
    return [memories[i] for i in sorted(out)]


def for_prompt(session, username: str, asking: str = "") -> str:
    """The system prompt's part about them, or "" when they keep none."""
    texts = [m["text"] for m in listing(session, username)]
    picked = chosen(texts, asking)
    return HEAD + "\n".join(f"- {t}" for t in picked) if picked else ""
