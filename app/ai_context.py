"""What of an AI conversation the model is sent each time it is called
(app/ai_agent.py).

Every message is kept, and History shows them all; the model is sent what
fits a budget of tokens, its window less room to answer. Until it fits:

1. a tool's answer from before the person's last KEEP_TURNS messages is cut
   to one line saying what was read, which the model can read again;
2. the oldest turns are left out, the last always kept.

A conversation grown past LONG_AT of its budget is summarised once the turn
is over (ai_agent.summarise): the model writes what was asked, decided and
read up to the person's last KEEP_TURNS messages, kept on the conversation
(summary, summary_upto) and sent from then on in place of those messages.
The panel then says the conversation is long and offers a new one.

Tokens are estimated from characters (a CJK character a token, three other
characters a token, the cautious side of what models count): nothing here
calls a tokenizer, so any model and provider is measured alike.
"""
from __future__ import annotations

import json
import re

KEEP_TURNS = 2          # the person's last messages, and what followed them, sent whole
LONG_AT = 0.6           # share of the budget past which the conversation is summarised
SUMMARISE_OVER = 0.2    # ...if what the summary would cover is more than this share of it
DEFAULT_BUDGET = 96_000
# A model on the person's computer or the lab's network usually has a small
# window (an 8B or 32B model at 32k); a provider's own models 128k or more.
BUDGETS = {"local": 24_000, "other": 24_000}
CUT_OVER = 400          # characters: a tool answer shorter than this stays

_WIDE = re.compile(r"[\u2e80-\u9fff\uac00-\ud7af\uf900-\ufaff\uff00-\uffef]")


def tokens(text: str) -> int:
    text = text or ""
    wide = len(_WIDE.findall(text))
    return wide + (len(text) - wide) // 3 + 1


def size(messages: list[dict]) -> int:
    total = 0
    for m in messages:
        total += 4 + tokens(m.get("content") if isinstance(m.get("content"), str) else json.dumps(m.get("content")))
        if m.get("tool_calls"):
            total += tokens(json.dumps(m["tool_calls"], ensure_ascii=False))
    return total


def budget(provider: str) -> int:
    return BUDGETS.get(provider or "", DEFAULT_BUDGET)


def turn_starts(messages: list[dict]) -> list[int]:
    """Where each of the person's messages is: a turn starts there."""
    return [i for i, m in enumerate(messages) if m.get("role") == "user"]


def is_long(messages: list[dict], limit: int) -> bool:
    return size(messages) > LONG_AT * limit


def _tool_names(messages: list[dict]) -> dict[str, str]:
    names = {}
    for m in messages:
        for c in m.get("tool_calls") or []:
            names[c.get("id")] = (c.get("function") or {}).get("name") or "a tool"
    return names


def _left_out(name: str) -> str:
    return json.dumps({"left_out": f"{name}'s answer, read earlier in this conversation, is left out to save "
                                   "room. Call it again if you need it."})


def fit(messages: list[dict], limit: int) -> tuple[list[dict], dict]:
    """The messages to send, and what was done to them: {tokens (all of it),
    sent, cut (tool answers cut to a line), dropped (turns left out)}. The
    first message is the system prompt and is always sent; so is the last
    turn. A list that fits is returned as it is."""
    info = {"tokens": size(messages), "sent": 0, "cut": 0, "dropped": 0}
    if info["tokens"] <= limit:
        info["sent"] = info["tokens"]
        return messages, info
    out = [dict(m) for m in messages]
    names = _tool_names(out)
    starts = turn_starts(out)
    whole_from = starts[-KEEP_TURNS] if len(starts) >= KEEP_TURNS else (starts[0] if starts else len(out))
    current = size(out)

    def cut(i: int) -> None:
        nonlocal current
        m = out[i]
        if m.get("role") != "tool" or len(m.get("content") or "") <= CUT_OVER:
            return
        before = size([m])
        m["content"] = _left_out(names.get(m.get("tool_call_id"), "a tool"))
        current -= before - size([m])
        info["cut"] += 1

    for i in range(1, whole_from):
        if current <= limit:
            break
        cut(i)
    # Still too long: the oldest turns go, the last always kept.
    while current > limit:
        starts = turn_starts(out)
        if len(starts) < 2:
            break
        first, second = starts[0], starts[1]
        out[1:] = out[1:first] + out[second:] if first > 1 else out[second:]
        info["dropped"] += 1
        current = size(out)
    if info["dropped"]:
        out[0] = {**out[0], "content": out[0]["content"] + "\n\n(The earliest part of this conversation is left out "
                                                          "to fit; ask the person if you need what was said there.)"}
        current = size(out)
    # The last turn alone too long (a dozen tool answers): its older answers, not its newest.
    if current > limit:
        last_tool = max((i for i, m in enumerate(out) if m.get("role") == "tool"), default=-1)
        for i in range(1, len(out)):
            if current <= limit:
                break
            if i != last_tool:
                cut(i)
    info["sent"] = current
    return out, info


def transcript(messages: list[dict], earlier: str = "", limit: int = DEFAULT_BUDGET) -> str:
    """The messages as plain text for the model to summarise, with the
    summary there was before: tool answers shortened, the oldest lines left
    out if it is still longer than `limit` tokens."""
    names = _tool_names(messages)
    lines = []
    for m in messages:
        role, text = m.get("role"), str(m.get("content") or "")
        if role == "user":
            lines.append("Person: " + text[:4000])
        elif role == "assistant":
            if text:
                lines.append("AI: " + text[:4000])
            for c in m.get("tool_calls") or []:
                f = c.get("function") or {}
                lines.append(f"AI called {f.get('name')}({str(f.get('arguments') or '')[:300]})")
        elif role == "tool":
            lines.append(f"{names.get(m.get('tool_call_id'), 'Tool')} answered: " + text[:600])
    head = ("Summary of what came before:\n" + earlier + "\n\n") if earlier else ""
    while lines and tokens(head + "\n".join(lines)) > limit:
        lines.pop(0)
    return head + "\n".join(lines)
