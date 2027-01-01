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

from biofamily_ai import cli as ai_cli

from . import assistant_tools as tools
from .db import SessionLocal
from .models import AiConversation, AiMessage, ApiToken
from . import ai_blocks, ai_context, ai_feed as feed, ai_memory, ai_providers as providers, ai_settings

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


SUMMARY_HEAD = ("This conversation is long: what was said before the messages below is summarised here (the "
                "person still sees all of it).\n")
SUMMARISE = """\
You keep the notes of a conversation between a person and the AI panel in BioManager, their lab's database. \
Write a summary of the conversation below for the AI to carry on from: what the person wants and why, what was \
decided, the records read or found with their references (mouse numbers, cage codes, experiment and notebook page \
ids) and what mattered in them, the proposals made and whether they were approved, and what is still open. Keep \
numbers, ids, doses and dates exactly. Short lines, at most 300 words, in the language the person writes in. \
Write only the summary."""


def history(session, conversation_id: int, after: int = 0) -> list[dict]:
    return [m for _id, m in _rows(session, conversation_id, after)]


def _rows(session, conversation_id: int, after: int = 0) -> list[tuple[int, dict]]:
    """The conversation's messages after message `after`, as the model is
    sent them, each with its id."""
    out = []
    for m in session.scalars(select(AiMessage).where(AiMessage.conversation_id_fk == conversation_id,
                                                     AiMessage.id > after)
                             .order_by(AiMessage.id)):
        if m.role == "assistant":
            msg = {"role": "assistant", "content": m.content or ""}
            calls = json.loads(m.tool_calls_json or "[]")
            if calls:
                msg["tool_calls"] = [{"id": c["id"], "type": "function",
                                      "function": {"name": c["name"],
                                                   "arguments": json.dumps(c.get("arguments") or {})}}
                                     for c in calls]
            out.append((m.id, msg))
        elif m.role == "tool":
            out.append((m.id, {"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content or ""}))
        else:
            out.append((m.id, {"role": "user", "content": with_attachments(m.content or "", attachments(m))}))
    return out


def prompt(session, conversation_id: int, context: dict | None, limit: int) -> tuple[list[dict], dict | None]:
    """What the model is sent for this turn (each call fits it to the
    budget, ai_context.fit), and the summary to write once the turn is over
    when the conversation has grown long: {upto, transcript}, or None. The
    panel is told when the conversation is long."""
    conv = session.get(AiConversation, conversation_id)
    system = system_prompt(context)
    rows = _rows(session, conversation_id, conv.summary_upto or 0)
    asking = next((m["content"] for _id, m in reversed(rows) if m["role"] == "user"), "")
    remembered = ai_memory.for_prompt(session, conv.owner_username,
                                      " ".join([str(asking), (context or {}).get("title") or ""]))
    if remembered:
        system += "\n\n" + remembered
    if conv.summary:
        system += "\n\n" + SUMMARY_HEAD + conv.summary
    messages = [{"role": "system", "content": system}, *(m for _id, m in rows)]
    due = None
    if ai_context.is_long(messages, limit):
        starts = [i for i, (_id, m) in enumerate(rows) if m["role"] == "user"]
        cut = starts[-ai_context.KEEP_TURNS] if len(starts) > ai_context.KEEP_TURNS else 0
        # Enough not yet summarised to be worth a call (not the last turns alone being long).
        if cut and ai_context.size([m for _id, m in rows[:cut]]) > ai_context.SUMMARISE_OVER * limit:
            due = {"upto": rows[cut - 1][0],
                   "transcript": ai_context.transcript([m for _id, m in rows[:cut]], conv.summary,
                                                       int(limit * 0.7))}
    if conv.summary or due:
        feed.emit(conversation_id, "context", long=True)
    return messages, due


def write_summary(provider, transcript: str, out=None) -> str:
    """The model's summary of `transcript` (ai_context.transcript)."""
    text = ""
    for ev in provider.stream([{"role": "system", "content": SUMMARISE}, {"role": "user", "content": transcript}],
                              []):
        if ev["type"] == "text":
            text += ev["delta"]
        elif ev["type"] == "usage" and out is not None:
            out.usage(ev.get("input", 0), ev.get("output", 0))
    return providers.strip_thinking(text).strip()[:8000]


def keep_summary(conversation_id: int, text: str, upto: int) -> bool:
    """A summary of the conversation up to message `upto`, kept unless it
    covers less than the one there is."""
    if not text or upto <= 0:
        return False
    with SessionLocal() as s:
        conv = s.get(AiConversation, conversation_id)
        known = s.scalar(select(AiMessage.id).where(AiMessage.id == upto,
                                                    AiMessage.conversation_id_fk == conversation_id))
        if conv is None or known is None or upto <= (conv.summary_upto or 0):
            return False
        conv.summary, conv.summary_upto = text, upto
        s.commit()
    return True


def attachments(m) -> list[dict]:
    """The files the person attached to a message: [{id, name, type}], each a capture of theirs."""
    try:
        files = json.loads(getattr(m, "attachments_json", "") or "[]")
    except ValueError:
        return []
    return [f for f in files if isinstance(f, dict) and isinstance(f.get("id"), int)] if isinstance(files, list) else []


def with_attachments(text: str, files: list[dict]) -> str:
    """The person's words as the model reads them: the files they attached
    named after them, to be read with get_capture (a photo comes as an image)."""
    if not files:
        return text
    named = "; ".join(f"capture {f['id']}, " + ("a photo" if str(f.get("type", "")).startswith("image/") else "a file")
                      + f" ({str(f.get('name') or '')[:120]})" for f in files)
    note = (f"[The person attached: {named}. Read each with get_capture before you answer. A change you propose "
            f"from one gives its words or what it shows as evidence, and names it in captures.]")
    return f"{text}\n\n{note}" if text else note


def system_prompt(context: dict | None) -> str:
    where = ""
    if context:
        title = str(context.get("title") or "")[:120]
        path = str(context.get("path") or "")[:200]
        where = f"\n\nThe person is looking at: {title} ({path})." if (title or path) else ""
        picked = context.get("selection") or []
        if picked:
            where += " They have selected: " + ", ".join(str(x)[:60] for x in picked[:30]) + "."
        paper = context.get("paper")
        if isinstance(paper, dict) and paper.get("id"):
            pid = int(paper["id"])
            where += (f" It is a paper in their Reading (paper {pid}" + (", with its PDF" if paper.get("pdf") else
                                                                         ", with no PDF") +
                      f"): when they ask about \"this paper\", read it with read_paper (paper {pid}); its note, "
                      f"with Zotero's highlights, is notebook/pages/{pid}.")
        protocol = context.get("protocol")
        if isinstance(protocol, dict) and protocol.get("id"):
            cites = [c for c in protocol.get("cites") or [] if isinstance(c, dict) and c.get("id")][:10]
            where += (f" It is a protocol, notebook/pages/{int(protocol['id'])}" +
                      ("; it cites " + ", ".join(f"paper {int(c['id'])} ({str(c.get('title') or '')[:80]})"
                                                 for c in cites) +
                       ": to compare it with \"the paper\", read that with read_paper." if cites else
                       ", citing no paper in their Reading.") )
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
    """The reply's text to the feed in pieces, without the model's <think>;
    to `out` instead (a CLI turn's steps, ai_relay.Remote) when given."""

    def __init__(self, conversation_id: int, out=None):
        self.cid = conversation_id
        self.out = out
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
            if self.out is not None:
                self.out.text(shown[len(self.sent):])
            else:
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
                if ai_settings.needs_key(model["provider"]) and not (context or {}).get("this_computer"):
                    # A lab's server calls only models in the lab: keys are kept on each person's computer.
                    raise providers.ProviderError("Your models with an API key answer in the BioManager desktop app, "
                                                  "on your own computer. Open the lab there, or choose a model in the "
                                                  "lab in Settings → AI panel.")
                if ai_settings.needs_key(model["provider"]) or model["provider"] in ("other", "local"):
                    key = ai_settings.key_for_call(s, conv.owner_username, model["provider"])
                    if not key and ai_settings.needs_key(model["provider"]):
                        raise providers.ProviderError("Add your API key in Settings → AI panel first.")
            token_id, raw = _make_token(s, user_id, model.get("model", ""))
            limit = ai_context.budget(model["provider"])
            messages, due = prompt(s, conversation_id, context, limit)
        if ai_cli.is_cli(model["provider"]) or isinstance(providers.override, ai_cli.CliProvider):
            # The person's own CLI: it calls BioManager's tools itself, over MCP.
            provider = providers.override or ai_cli.CliProvider(
                model["provider"], model.get("model", ""), base_url.rstrip("/") + "/api/v1/mcp", raw,
                stopping=lambda: _stopping(conversation_id),
                effort=model.get("effort", "") if ai_settings.takes_effort(model["provider"]) else "")
            reason = _cli_loop(provider, conversation_id, ai_context.fit(messages, limit)[0])
        else:
            provider = providers.for_settings(model, key)
            with app.app_context():
                api = ThreadApi(app, base_url, raw)
                specs = tool_specs(api)
                reason = _loop(api, provider, conversation_id, messages, specs, limit=limit, summarise=due)
    except providers.ProviderError as e:
        feed.emit(conversation_id, "error", message=str(e))
        reason = "error"
    except Exception as e:  # noqa: BLE001 - the person must hear that it stopped
        app.logger.exception("AI panel turn failed")
        feed.emit(conversation_id, "error", message=f"Something went wrong: {e}")
        reason = "error"
    finally:
        finish(conversation_id, reason, token_id=token_id)
    return reason


def finish(conversation_id: int, reason: str, token_id: int | None = None) -> None:
    """The turn is over: its token gone, the conversation idle, and the feed told."""
    with SessionLocal() as s:
        if token_id is not None:
            s.execute(delete(ApiToken).where(ApiToken.id == token_id))
        conv = s.get(AiConversation, conversation_id)
        if conv is not None:
            conv.status = "idle"
            conv.stop_requested = False
        s.commit()
    feed.emit(conversation_id, "end", reason=reason)


def relayed_job(conversation_id: int, user_id: int, context: dict | None = None) -> dict:
    """A turn the person's own desktop runs (app/ai_relay.py), with the
    models it keeps: what it needs. The token is Propose-only, for this
    person and this turn; `regions` is where the lab lets their words go
    (each model's is checked again before it is called)."""
    with SessionLocal() as s:
        conv = s.get(AiConversation, conversation_id)
        token_id, raw = _make_token(s, user_id, "desktop")
        # The desktop fits them to the window of the model it calls (ai_context).
        messages, due = prompt(s, conversation_id, context, min(ai_context.BUDGETS.values()))
        from .ai_relay import regions_allowed
        regions = sorted(regions_allowed(s, conv.owner_username))
    job = {"conversation": conversation_id, "token": raw, "token_id": token_id, "mcp_path": "/api/v1/mcp",
           "regions": regions, "messages": messages}
    if due:
        job["summarise"] = due
    return job


def _save(conversation_id: int, **fields) -> None:
    with SessionLocal() as s:
        s.add(AiMessage(conversation_id_fk=conversation_id, **fields))
        s.commit()


def _loop(api, provider, conversation_id: int, messages: list[dict], specs: list[dict], out=None,
          limit: int = ai_context.DEFAULT_BUDGET, summarise: dict | None = None) -> str:
    """A turn of a model called directly (a key, a model in the lab), its
    tools called here; each step to `out` (Here by default; on a desktop
    running the turn for a lab server, ai_relay.Remote). `messages` grows
    with the turn, so another model can take over where this one stopped;
    each call is sent what fits `limit` (ai_context.fit). `summarise`
    (prompt's) is written once the reply is done."""
    out = out or Here(conversation_id)
    for _step in range(MAX_STEPS):
        writer = _Writer(conversation_id, out)
        calls = []
        for ev in provider.stream(ai_context.fit(messages, limit)[0], specs):
            if ev["type"] == "text":
                writer.add(ev["delta"])
            elif ev["type"] == "tool_call":
                calls.append(ev)
            elif ev["type"] == "usage":
                out.usage(ev.get("input", 0), ev.get("output", 0))
        writer.flush()
        text = providers.strip_thinking(writer.full).strip()
        out.save(role="assistant", content=text,
                 tool_calls_json=json.dumps([{k: c[k] for k in ("id", "name", "arguments")} for c in calls])
                 if calls else "")
        msg = {"role": "assistant", "content": text}
        if calls:
            msg["tool_calls"] = [{"id": c["id"], "type": "function",
                                  "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}}
                                 for c in calls]
        messages.append(msg)
        if not calls:
            if summarise and not out.stopping():
                _summarise(provider, summarise, out)
            return "done"
        for c in calls:
            if out.stopping():
                _answer_skipped(conversation_id, messages, calls[calls.index(c):], out)
                return "stopped"
            result = _run_tool(api, conversation_id, c, out)
            content = json.dumps(result, ensure_ascii=False, default=str)
            if len(content) > TOOL_TEXT_MAX:
                content = content[:TOOL_TEXT_MAX] + " …(cut: ask for less, e.g. with filters or a limit)"
            out.save(role="tool", content=content, tool_call_id=c["id"])
            messages.append({"role": "tool", "tool_call_id": c["id"], "content": content})
        if out.stopping():
            return "stopped"
    out.error(f"Stopped after {MAX_STEPS} steps; ask again to go on.")
    return "limit"


def _summarise(provider, due: dict, out) -> None:
    """The conversation so far, summarised for its next turns; a model that
    can't is no reason to fail the turn, which is answered already."""
    try:
        out.note(summarising=True)
        out.summary(write_summary(provider, due.get("transcript") or "", out), int(due.get("upto") or 0))
    except Exception:  # noqa: BLE001 - the next turn sends what fits instead
        import logging
        logging.getLogger(__name__).warning("AI panel: the conversation's summary wasn't written", exc_info=True)


def _answer_skipped(conversation_id: int, messages: list[dict], calls: list[dict], out=None) -> None:
    """A tool call left unanswered breaks the next turn: answer it as stopped."""
    out = out or Here(conversation_id)
    for c in calls:
        out.save(role="tool", content='{"error": "Stopped by the person."}', tool_call_id=c["id"])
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
            conv = s.get(AiConversation, conversation_id)
            # Only the person's own: a relayed turn's steps come from their computer (app/ai_relay.py).
            if row is not None and conv is not None and row.owner_username == conv.owner_username:
                card = proposal_preview.panel_card(s, row, result.get("review_url", ""))
                card.pop("role", None)
                feed.emit(conversation_id, "proposal", **card)


def _run_tool(api, conversation_id: int, call: dict, out=None) -> dict:
    out = out or Here(conversation_id)
    name, args = call["name"], dict(call.get("arguments") or {})
    out.tool(call)
    if name not in tools.TOOLS:
        result = {"error": f"There is no tool called {name!r}."}
    else:
        if name == "propose_changes":
            args["_source"] = "AI panel"
        args.pop("_unreadable", None)
        result = tools.call_tool(api, name, args)
    if isinstance(result, dict) and result.pop("_content", None) and result.get("photo"):
        # A capture's photo: this model reads text only.
        result["photo"] = ("This model can't see photos: ask the person what it shows, or to choose Claude Code "
                           "or another model that reads images in Settings → AI panel.")
    out.tool_done(call, result)
    return result


class Here:
    """Where a CLI turn's steps go on the server running it: the feed and
    the kept messages. On a desktop whose window is a relay to the lab's
    server, they go there instead (ai_relay.Remote, the same methods)."""

    def __init__(self, conversation_id: int):
        self.cid = conversation_id

    def text(self, delta: str) -> None:
        feed.emit(self.cid, "text", delta=delta)

    def save(self, **fields) -> None:
        _save(self.cid, **fields)

    def tool(self, call: dict) -> None:
        _tool_started(self.cid, call)

    def tool_done(self, call: dict, result) -> None:
        _tool_done(self.cid, call, result)

    def usage(self, input: int, output: int) -> None:    # noqa: A002 - the feed's own word
        feed.emit(self.cid, "usage", input=input, output=output)

    def stopping(self) -> bool:
        return _stopping(self.cid)

    def error(self, message: str) -> None:
        feed.emit(self.cid, "error", message=message)

    def note(self, **data) -> None:
        """How long the conversation is (the panel's notice), or that it is
        being summarised."""
        feed.emit(self.cid, "context", **{k: bool(v) for k, v in data.items() if k in ("long", "summarising")})

    def summary(self, text: str, upto: int) -> None:
        keep_summary(self.cid, text, upto)

    def model(self, label: str, switched: bool, provider: str = "", base_url: str = "") -> bool:
        """Which model answers; said in the panel when another took over.
        The lab's policy was checked by whoever chose it (ai_relay)."""
        if switched:
            feed.emit(self.cid, "model", label=label)
        return True


def _cli_loop(provider, conversation_id: int, messages: list[dict], out=None) -> str:
    """A turn of the person's own CLI (ai_cli.py): it calls the tools itself,
    over MCP, and says what it did; each step goes to the feed and is kept
    as the direct loop keeps them, so the next turn and the panel read the
    same conversation. `out` is where the steps go (Here by default)."""
    out = out or Here(conversation_id)
    writer = _Writer(conversation_id, out)
    calls: dict[str, dict] = {}
    for ev in provider.stream(messages, None):
        kind = ev["type"]
        if kind == "text":
            writer.add(ev["delta"])
        elif kind == "tool_call":
            writer.flush()
            call = {"id": ev["id"] or f"call_{len(calls)}", "name": ev["name"], "arguments": ev.get("arguments") or {}}
            calls[call["id"]] = call
            out.save(role="assistant", content=providers.strip_thinking(writer.full).strip(),
                     tool_calls_json=json.dumps([call]))
            writer = _Writer(conversation_id, out)
            out.tool(call)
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
            out.save(role="tool", content=content, tool_call_id=call["id"])
            out.tool_done(call, result)
        elif kind == "usage":
            out.usage(ev.get("input", 0), ev.get("output", 0))
    writer.flush()
    text = providers.strip_thinking(writer.full).strip()
    if text:
        out.save(role="assistant", content=text)
    return "stopped" if out.stopping() else "done"
