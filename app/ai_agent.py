"""One turn of a conversation in the AI panel, in a background thread.

The model (ai_providers.py: the person's own key, or a model in the lab) is
given BioManager's assistant tools (app/assistant_tools.py), the same ones
assistant apps get over MCP, and each tool calls /api/v1 inside this process
with a token made for this turn alone: Propose-only, of kind "ai_panel",
deleted when the turn ends. So the panel's AI reads only what its person may
read and changes nothing: a change is a proposal its person approves.

Every step goes to the feed (feed.py) as it happens; the conversation's
messages are kept (ai_messages) so the next turn has what was said.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta

from sqlalchemy import delete, select

from . import assistant_tools as tools
from .db import SessionLocal
from .models import AiConversation, AiMessage, ApiToken
from . import ai_blocks, ai_cli, ai_feed as feed, ai_providers as providers, ai_settings

MAX_STEPS = 12               # model calls in one turn
TOOL_TEXT_MAX = 12000        # characters of a tool's answer the model is sent
FLUSH_EVERY = 0.2            # seconds between text events while it writes
TOKEN_HOURS = 2
OVERVIEWS = {"lab_overview", "list_actions"}   # tools whose answer outlines no record on the page

PANEL = """\
You are the AI panel inside BioManager, beside the page the person is looking at. Keep replies short and \
plain, in the language the person writes in. The person sees each record you read outlined on their page, so \
use resolve and get rather than guessing. When something should change, send one proposal (propose_changes): it \
appears in the panel as a card the person approves or discards there, so don't paste the review link; say in a \
line what you proposed. The person already sees each tool's answer in full, drawn under its step (a table, \
a record's card, a checklist of what's due, numbers, bars, a plate, a family). So never list its records or \
numbers again, in a table, a list or one by one: answer in two or three sentences, saying only what matters most \
(what stands out, what to do next). To show something you put together from several answers, call show rather \
than writing a table."""


class ThreadApi(tools.Api):
    """/api/v1 inside this process, from a background thread."""

    in_panel = True      # lab_overview's how_to_work: the panel's own (assistant_tools.instructions)

    def __init__(self, app, base_url: str, token: str):
        super().__init__(base_url, token)
        self.app = app
        self.client = app.test_client()

    def request(self, method, path, query=None, body=None):
        r = self.client.open(f"/api/v1/{path.lstrip('/')}", method=method, base_url=self.base,
                             query_string={k: v for k, v in (query or {}).items() if v not in (None, "")},
                             json=body, headers={"Authorization": f"Bearer {self.token}"})
        data = r.get_json(silent=True)
        if r.status_code >= 400:
            raise tools.ApiError((data or {}).get("error") or f"BioManager answered {r.status_code}.")
        return data


def tool_specs(api: tools.Api) -> list[dict]:
    return [{"type": "function", "function": {"name": name, "description": tools.description(api, name),
                                              "parameters": schema}}
            for name, (_d, schema, _fn) in tools.TOOLS.items()]


def tool_label(name: str) -> str:
    from .mcp_http import TITLES
    return TITLES.get(name) or name.replace("_", " ").capitalize()


def history(session, conversation_id: int) -> list[dict]:
    out = []
    for m in session.scalars(select(AiMessage).where(AiMessage.conversation_id_fk == conversation_id)
                             .order_by(AiMessage.id)):
        if m.role == "assistant":
            msg = {"role": "assistant", "content": m.content or ""}
            calls = json.loads(m.tool_calls_json or "[]")
            if calls:
                msg["tool_calls"] = [{"id": c["id"], "type": "function",
                                      "function": {"name": c["name"],
                                                   "arguments": json.dumps(c.get("arguments") or {})}}
                                     for c in calls]
            out.append(msg)
        elif m.role == "tool":
            out.append({"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content or ""})
        else:
            out.append({"role": "user", "content": m.content or ""})
    return out


def system_prompt(context: dict | None) -> str:
    where = ""
    if context:
        title = str(context.get("title") or "")[:120]
        path = str(context.get("path") or "")[:200]
        where = f"\n\nThe person is looking at: {title} ({path})." if (title or path) else ""
        picked = context.get("selection") or []
        if picked:
            where += " They have selected: " + ", ".join(str(x)[:60] for x in picked[:30]) + "."
        revise = context.get("revise")
        if isinstance(revise, dict) and revise.get("id"):
            where += (f"\n\nThe person sent proposal #{int(revise['id'])} back from its card: "
                      f"\"{str(revise.get('reason') or '')[:300]}\". Correct it as they say and send one new proposal "
                      f"with replaces set to {int(revise['id'])}; keep what they didn't ask to change.")
    return f"{PANEL}\n\n{tools.PANEL_INSTRUCTIONS}{where}"


def _make_token(session, user_id: int, model: str) -> tuple[int, str]:
    from .api import new_token, token_hash
    session.execute(delete(ApiToken).where(ApiToken.kind == "ai_panel", ApiToken.expires_at < datetime.utcnow()))
    raw = new_token()
    tok = ApiToken(user_id_fk=user_id, label=f"AI panel · {model or 'local model'}"[:80], token_hash=token_hash(raw),
                   hint=raw[:10], scope="propose", kind="ai_panel",
                   expires_at=datetime.utcnow() + timedelta(hours=TOKEN_HOURS))
    session.add(tok)
    session.commit()
    return tok.id, raw


def _stopping(conversation_id: int) -> bool:
    with SessionLocal() as s:
        return bool(s.scalar(select(AiConversation.stop_requested).where(AiConversation.id == conversation_id)))


class _Writer:
    """The reply's text to the feed in pieces, without the model's <think>."""

    def __init__(self, conversation_id: int):
        self.cid = conversation_id
        self.full = ""
        self.sent = ""
        self.last = 0.0

    def add(self, delta: str):
        self.full += delta
        if time.monotonic() - self.last >= FLUSH_EVERY:
            self.flush()

    def shown(self) -> str:
        text = providers.strip_thinking(self.full)
        open_at = text.find("<think>")
        return text[:open_at] if open_at >= 0 else text

    def flush(self):
        shown = self.shown()
        if shown.startswith(self.sent) and len(shown) > len(self.sent):
            feed.emit(self.cid, "text", delta=shown[len(self.sent):])
            self.sent = shown
        self.last = time.monotonic()


def start(app, conversation_id: int, user_id: int, base_url: str, context: dict | None = None) -> threading.Thread:
    t = threading.Thread(target=run_turn, args=(app, conversation_id, user_id, base_url, context),
                         name=f"ai-turn-{conversation_id}", daemon=True)
    t.start()
    return t


def run_turn(app, conversation_id: int, user_id: int, base_url: str, context: dict | None = None) -> str:
    """Answer the conversation's last message. Returns why it ended."""
    token_id = None
    reason = "done"
    try:
        with SessionLocal() as s:
            conv = s.get(AiConversation, conversation_id)
            model = ai_settings.model_settings(s, conv.owner_username)
            key = ""
            if providers.override is None:
                try:
                    ai_settings.check_destination(s, model["provider"], model["base_url"], conv.owner_username)
                except ai_settings.RemoteRefused as e:
                    raise providers.ProviderError(str(e)) from None
                if ai_cli.is_cli(model["provider"]) and not (context or {}).get("this_computer"):
                    raise providers.ProviderError("A CLI answers only in the desktop app on its own computer.")
                if ai_settings.needs_key(model["provider"]) or model["provider"] in ("other", "local"):
                    key = ai_settings.key_for_call(s, conv.owner_username, model["provider"])
                    if not key and ai_settings.needs_key(model["provider"]):
                        raise providers.ProviderError("Add your API key in Settings → AI panel first.")
            token_id, raw = _make_token(s, user_id, model.get("model", ""))
            messages = [{"role": "system", "content": system_prompt(context)}, *history(s, conversation_id)]
        if ai_cli.is_cli(model["provider"]) or isinstance(providers.override, ai_cli.CliProvider):
            # The person's own CLI: it calls BioManager's tools itself, over MCP.
            provider = providers.override or ai_cli.CliProvider(
                model["provider"], model.get("model", ""), base_url.rstrip("/") + "/api/v1/mcp", raw,
                stopping=lambda: _stopping(conversation_id),
                effort=model.get("effort", "") if ai_settings.takes_effort(model["provider"]) else "")
            reason = _cli_loop(provider, conversation_id, messages)
        else:
            provider = providers.for_settings(model, key)
            with app.app_context():
                api = ThreadApi(app, base_url, raw)
                specs = tool_specs(api)
                reason = _loop(api, provider, conversation_id, messages, specs)
    except providers.ProviderError as e:
        feed.emit(conversation_id, "error", message=str(e))
        reason = "error"
    except Exception as e:  # noqa: BLE001 - the person must hear that it stopped
        app.logger.exception("AI panel turn failed")
        feed.emit(conversation_id, "error", message=f"Something went wrong: {e}")
        reason = "error"
    finally:
        with SessionLocal() as s:
            if token_id is not None:
                s.execute(delete(ApiToken).where(ApiToken.id == token_id))
            conv = s.get(AiConversation, conversation_id)
            if conv is not None:
                conv.status = "idle"
                conv.stop_requested = False
            s.commit()
        feed.emit(conversation_id, "end", reason=reason)
    return reason


def _save(conversation_id: int, **fields) -> None:
    with SessionLocal() as s:
        s.add(AiMessage(conversation_id_fk=conversation_id, **fields))
        s.commit()


def _loop(api, provider, conversation_id: int, messages: list[dict], specs: list[dict]) -> str:
    for _step in range(MAX_STEPS):
        writer = _Writer(conversation_id)
        calls = []
        for ev in provider.stream(messages, specs):
            if ev["type"] == "text":
                writer.add(ev["delta"])
            elif ev["type"] == "tool_call":
                calls.append(ev)
            elif ev["type"] == "usage":
                feed.emit(conversation_id, "usage", input=ev.get("input", 0), output=ev.get("output", 0))
        writer.flush()
        text = providers.strip_thinking(writer.full).strip()
        _save(conversation_id, role="assistant", content=text,
              tool_calls_json=json.dumps([{k: c[k] for k in ("id", "name", "arguments")} for c in calls])
              if calls else "")
        msg = {"role": "assistant", "content": text}
        if calls:
            msg["tool_calls"] = [{"id": c["id"], "type": "function",
                                  "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}}
                                 for c in calls]
        messages.append(msg)
        if not calls:
            return "done"
        for c in calls:
            if _stopping(conversation_id):
                _answer_skipped(conversation_id, messages, calls[calls.index(c):])
                return "stopped"
            result = _run_tool(api, conversation_id, c)
            content = json.dumps(result, ensure_ascii=False, default=str)
            if len(content) > TOOL_TEXT_MAX:
                content = content[:TOOL_TEXT_MAX] + " …(cut: ask for less, e.g. with filters or a limit)"
            _save(conversation_id, role="tool", content=content, tool_call_id=c["id"])
            messages.append({"role": "tool", "tool_call_id": c["id"], "content": content})
        if _stopping(conversation_id):
            return "stopped"
    feed.emit(conversation_id, "error", message=f"Stopped after {MAX_STEPS} steps; ask again to go on.")
    return "limit"


def _answer_skipped(conversation_id: int, messages: list[dict], calls: list[dict]) -> None:
    """A tool call left unanswered breaks the next turn: answer it as stopped."""
    for c in calls:
        _save(conversation_id, role="tool", content='{"error": "Stopped by the person."}', tool_call_id=c["id"])
        messages.append({"role": "tool", "tool_call_id": c["id"], "content": '{"error": "Stopped by the person."}'})


def _tool_started(conversation_id: int, call: dict) -> None:
    feed.emit(conversation_id, "tool", call=call["id"], name=call["name"], label=tool_label(call["name"]),
              refs=feed.refs_in(call.get("arguments") or {}))


def _tool_done(conversation_id: int, call: dict, result) -> None:
    """What a tool answered, to the feed: the records in it, and a
    proposal's card."""
    name = call["name"]
    ok = not (isinstance(result, dict) and "error" in result)
    # The lab's overview names records only in passing (what is due today), unlabelled: the step names none.
    feed.emit(conversation_id, "tool_done", call=call["id"], name=name, ok=ok,
              refs=feed.refs_in(result) if ok and name not in OVERVIEWS else [],
              error=str(result.get("error"))[:300] if not ok else "")
    # What it answered, drawn: a table, a card, a checklist… (ai_blocks).
    for block in ai_blocks.for_result(name, call.get("arguments") or {}, result):
        feed.emit(conversation_id, "block", call=call["id"], **block)
    if name == "propose_changes" and isinstance(result, dict) and result.get("id"):
        from . import proposal_preview
        from .models import Proposal
        with SessionLocal() as s:
            row = s.get(Proposal, result["id"])
            if row is not None:
                card = proposal_preview.panel_card(s, row, result.get("review_url", ""))
                card.pop("role", None)
                feed.emit(conversation_id, "proposal", **card)


def _run_tool(api, conversation_id: int, call: dict) -> dict:
    name, args = call["name"], dict(call.get("arguments") or {})
    _tool_started(conversation_id, call)
    if name not in tools.TOOLS:
        result = {"error": f"There is no tool called {name!r}."}
    else:
        if name == "propose_changes":
            args["_source"] = "AI panel"
        args.pop("_unreadable", None)
        result = tools.call_tool(api, name, args)
    if isinstance(result, dict):
        result.pop("_content", None)        # a capture's photo: not for a text-only model
    _tool_done(conversation_id, call, result)
    return result


def _cli_loop(provider, conversation_id: int, messages: list[dict]) -> str:
    """A turn of the person's own CLI (ai_cli.py): it calls the tools itself,
    over MCP, and says what it did; each step goes to the feed and is kept
    as the direct loop keeps them, so the next turn and the panel read the
    same conversation."""
    writer = _Writer(conversation_id)
    calls: dict[str, dict] = {}
    for ev in provider.stream(messages, None):
        kind = ev["type"]
        if kind == "text":
            writer.add(ev["delta"])
        elif kind == "tool_call":
            writer.flush()
            call = {"id": ev["id"] or f"call_{len(calls)}", "name": ev["name"], "arguments": ev.get("arguments") or {}}
            calls[call["id"]] = call
            _save(conversation_id, role="assistant", content=providers.strip_thinking(writer.full).strip(),
                  tool_calls_json=json.dumps([call]))
            writer = _Writer(conversation_id)
            _tool_started(conversation_id, call)
        elif kind == "tool_result":
            call = calls.get(ev["id"]) or {"id": ev["id"], "name": "", "arguments": {}}
            content = ev.get("content") or ""
            try:
                result = json.loads(content)
            except ValueError:
                result = {"text": content} if ev.get("ok", True) else {"error": content[:300]}
            if not ev.get("ok", True) and not (isinstance(result, dict) and "error" in result):
                result = {"error": content[:300]}
            if len(content) > TOOL_TEXT_MAX:
                content = content[:TOOL_TEXT_MAX] + " …(cut)"
            _save(conversation_id, role="tool", content=content, tool_call_id=call["id"])
            _tool_done(conversation_id, call, result)
        elif kind == "usage":
            feed.emit(conversation_id, "usage", input=ev.get("input", 0), output=ev.get("output", 0))
    writer.flush()
    text = providers.strip_thinking(writer.full).strip()
    if text:
        _save(conversation_id, role="assistant", content=text)
    return "stopped" if _stopping(conversation_id) else "done"
