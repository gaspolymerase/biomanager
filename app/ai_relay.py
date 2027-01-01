"""The AI panel on a person's own CLI when their desktop app's window shows
the lab's server through its relay (app/relay.py).

The page comes from the lab's server, but the CLI (Claude Code, Codex,
Gemini CLI, Qwen Code: app/ai_cli.py) is installed and signed in on the
person's own computer, under their own subscription. So the server decides
and keeps, and the desktop runs:

  1. The relay tells the server, on each request it forwards, what this
     computer's CLIs are: installed, their version, signed in or not
     (REPORT header, report()). Nothing else about them, and never a token.
     The server reads it only on a request signed in by a device's token
     (reported()): Settings → AI panel then offers the CLIs, with this
     computer's state beside each, and says why where one can't be used
     (unavailable()).
  2. The person writes in the panel. The server checks the lab's model
     policy as for any turn (ai_settings.check_destination), makes the
     turn's token (Propose-only, this person, this turn alone), writes the
     panel's instructions and the conversation so far, and answers the page
     with them as `local_turn`, marked by the TURN header
     (ai_agent.relayed_job). It runs nothing itself.
  3. The relay takes `local_turn` out of that answer (the page never sees
     the token) and runs the CLI here (LocalTurn), with only BioManager's
     tools, over MCP at the lab server's /api/v1/mcp with that token.
     The CLI's events are folded by the same loop as on the desktop's own
     window (ai_agent._cli_loop), but its steps go to the server (Remote):
     POST /api/devices/ai-turns/<conversation> with the device's token,
     a few at a time and every two seconds at least. The answer says
     whether the person pressed Stop.
  4. The server keeps each step as it keeps its own turns' (apply): the
     panel's feed, the kept messages, a proposal's card (only one of the
     person's own). The last step ends the turn and deletes its token.

What reaches the server is what the panel shows and keeps anyway: the
reply's words, the tools called and what they answered, the tokens used.
The CLI's own sign-in stays on the computer.
"""
from __future__ import annotations

import json
import re
import threading
import time

from flask import Blueprint, g, jsonify, request

from biofamily_ai import cli as ai_cli

from . import assistant_tools as tools
from .ai_providers import ProviderError

REPORT = "X-BioManager-Local-AI"      # the relay → the server: this computer's CLIs
TURN = "X-BioManager-Local-Turn"      # the server → the relay: this answer carries a turn to run here
REPORT_VERSION = 1
HEARTBEAT = 2.0                       # seconds between a turn's steps to the server, at most
REPORT_EVERY = 60.0                   # seconds a report of the CLIs is kept before it is checked again
OPS_MAX = 200                         # steps in one POST
TEXT_MAX = 40000                      # characters of one step's text

bp = Blueprint("ai_relay", __name__)


# ---------------------------------------------------------------- the server's side

def _clean(text, limit: int = 80) -> str:
    return re.sub(r"[\x00-\x1f\x7f]", "", str(text or ""))[:limit]


def reported() -> dict | None:
    """This request's computer's CLIs, as its relay reports them:
    {name: {"installed", "version", "signed_in"}} for each CLI BioManager
    knows; None when the request didn't come through a desktop's relay that
    runs them (a browser, a phone, a desktop app from before)."""
    device = g.get("device")
    if device is None or getattr(device, "kind", "app") != "app":
        return None
    raw = request.headers.get(REPORT, "")
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("v"), int) or data["v"] < 1:
        return None
    clis = data.get("clis") if isinstance(data.get("clis"), dict) else {}
    out = {}
    for name in ai_cli.CLIS:
        said = clis.get(name) if isinstance(clis.get(name), dict) else {}
        signed = said.get("signed_in")
        out[name] = {"installed": said.get("installed") is True, "version": _clean(said.get("version")),
                     "signed_in": signed if isinstance(signed, bool) else None}
    return out


def relayed() -> bool:
    """The page is in a desktop app's window, through its relay, and the
    desktop runs the person's CLI itself."""
    return reported() is not None


def old_desktop() -> dict | None:
    """A desktop app from before, showing this server through its relay:
    {"have": its version, "server": this server's}; None otherwise. It
    updates itself (its menu's Check for Updates…), so it is told that,
    not where to download the app it is."""
    from . import devices
    if devices.on_this_computer() or relayed():
        return None
    device = g.get("device")
    if device is None or getattr(device, "platform", "") not in ("mac", "windows", "linux"):
        return None
    have = _clean(request.headers.get("X-BioManager-Version") or getattr(device, "app_version", ""), 40)
    return {"have": have or "?", "server": devices.version(), "menu": _update_menu()}


def _update_menu() -> str:
    """Where the desktop app's Check for Updates… is, on this device's computer."""
    from .i18n import gettext
    device = g.get("device")
    if getattr(device, "platform", "") == "mac":
        return gettext("the BioManager menu")
    return gettext("the Help menu")


def unavailable() -> str:
    """Why a CLI can't answer in this window, in a few words; "" when it can."""
    from . import devices
    from .i18n import gettext
    if devices.on_this_computer() or relayed():
        return ""
    old = old_desktop()
    if old is not None:
        return gettext("This computer has BioManager %(have)s, older than the lab’s server (%(server)s). Update it: choose Check for Updates… in %(menu)s.", **old)  # noqa: E501
    return gettext("In the desktop app only.")


def refused() -> str:
    """The same, as the panel says it when asked to answer."""
    from .i18n import gettext
    if unavailable() == gettext("In the desktop app only."):
        return gettext("A CLI answers only in the desktop app, on the computer it is installed on. Choose another model in Settings → AI panel.")  # noqa: E501
    return gettext("This desktop app is older than the lab’s server and can’t run your CLI for it yet. Choose Check for Updates… in %(menu)s, or choose another model in Settings → AI panel.", menu=_update_menu())  # noqa: E501


def status(name: str) -> dict:
    """Whether the CLI is installed and signed in on the computer the person
    is using: this one (the desktop app's own window), or the one whose
    relay reported it."""
    from . import devices
    if devices.on_this_computer():
        return ai_cli.status(name)
    return (reported() or {}).get(name) or {"installed": False, "version": "", "signed_in": None}


def regions_allowed(session, username: str) -> set[str]:
    """Where the lab lets this person's words go besides the lab: "US",
    "China", both or neither (ai_settings.cloud_allowed)."""
    from . import ai_settings
    return set(ai_settings.cloud_allowed(session, username))


def _call(value) -> dict | None:
    if not isinstance(value, dict) or not isinstance(value.get("id"), str) or not isinstance(value.get("name"), str):
        return None
    args = value.get("arguments")
    return {"id": value["id"][:120], "name": value["name"][:80], "arguments": args if isinstance(args, dict) else {}}


def apply(conversation_id: int, ops: list) -> dict:
    """A relayed turn's steps, kept and shown as the server's own turns'
    are (ai_agent.Here); `model` is checked against what the lab allows
    (its answer says "refused"), `end` ends the turn."""
    from . import ai_agent, ai_feed as feed
    here = ai_agent.Here(conversation_id)
    for op in ops[:OPS_MAX]:
        if not isinstance(op, dict):
            continue
        kind = op.get("op")
        if kind == "model":
            from . import ai_settings
            from .db import SessionLocal
            from .models import AiConversation
            provider, base_url = str(op.get("provider") or ""), str(op.get("base_url") or "")[:300]
            with SessionLocal() as s:
                # The lab's policy, as for a turn the server runs: the regions this
                # provider (at this address) needs against what this person may use.
                why = ai_settings.refusal(s, g.user.username, provider, base_url) \
                    if provider in ai_settings.PROVIDERS else "There is no such provider."
                if why:
                    return {"refused": why}
                conv = s.get(AiConversation, conversation_id)
                conv.provider, conv.model = provider, str(op.get("label") or "")[:120]
                s.commit()
            here.model(str(op.get("label") or "")[:120], bool(op.get("switched")))
        elif kind == "error" and op.get("message"):
            here.error(str(op["message"])[:600])
        elif kind == "text" and isinstance(op.get("delta"), str):
            here.text(op["delta"][:TEXT_MAX])
        elif kind == "save" and op.get("role") in ("assistant", "tool"):
            fields = {"role": op["role"], "content": str(op.get("content") or "")[:TEXT_MAX]}
            if op["role"] == "tool":
                fields["tool_call_id"] = str(op.get("tool_call_id") or "")[:120]
            else:
                try:
                    calls = [c for c in (_call(c) for c in json.loads(op.get("tool_calls_json") or "[]")) if c]
                except (ValueError, TypeError):
                    calls = []
                if calls:
                    fields["tool_calls_json"] = json.dumps(calls)
            here.save(**fields)
        elif kind == "tool" and _call(op.get("call")):
            here.tool(_call(op["call"]))
        elif kind == "tool_done" and _call(op.get("call")):
            here.tool_done(_call(op["call"]), op.get("result"))
        elif kind == "usage":
            here.usage(_int(op.get("input")), _int(op.get("output")))
        elif kind == "context":
            here.note(long=op.get("long"), summarising=op.get("summarising"))
        elif kind == "summary" and isinstance(op.get("text"), str):
            here.summary(op["text"][:8000], _int(op.get("upto")))
        elif kind == "end":
            from sqlalchemy import delete
            from .api import token_hash
            from .db import SessionLocal
            from .models import ApiToken
            raw = str(op.get("token") or "")
            if raw:
                with SessionLocal() as s:
                    s.execute(delete(ApiToken).where(ApiToken.token_hash == token_hash(raw),
                                                     ApiToken.kind == "ai_panel", ApiToken.user_id_fk == g.user.id))
                    s.commit()
            if op.get("error"):
                feed.emit(conversation_id, "error", message=str(op["error"])[:600])
            reason = op.get("reason") if op.get("reason") in ("done", "stopped", "error", "limit") else "done"
            ai_agent.finish(conversation_id, reason)
            return {}
    return {}


def _int(value) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


@bp.post("/api/devices/ai-turns/<int:conversation_id>")
def steps(conversation_id: int):
    """A relayed turn's steps, from the person's own desktop app (its
    device's token); answers whether to stop."""
    from datetime import datetime
    from . import ai_settings
    from .db import SessionLocal
    from .models import AiConversation
    if g.get("device") is None or g.get("user") is None:
        return jsonify({"ok": False, "error": "Sign in first."}), 401
    with SessionLocal() as s:
        conv = s.get(AiConversation, conversation_id)
        if conv is None or conv.owner_username != g.user.username:
            return jsonify({"ok": False, "error": "Not found."}), 404
        if not ai_settings.panel_allowed(s, g.user):
            return jsonify({"ok": False, "running": False, "stop": True,
                            "error": "The AI panel is off for this lab."}), 403
        if conv.status != "running":
            return jsonify({"ok": False, "running": False, "stop": True}), 409
        conv.updated_at = datetime.utcnow()     # it is alive (ai_routes.STALE)
        s.commit()
    body = request.get_json(silent=True) or {}
    ops = body.get("ops") if isinstance(body.get("ops"), list) else []
    said = apply(conversation_id, ops)
    with SessionLocal() as s:
        conv = s.get(AiConversation, conversation_id)
        return jsonify({"ok": True, "running": conv.status == "running", "stop": bool(conv.stop_requested), **said})


# ---------------------------------------------------------------- the desktop's side

_report = {"at": 0.0, "value": "", "checking": False}
_report_lock = threading.Lock()


def _quick() -> dict:
    """Which CLIs are on this computer, at once (their versions and sign-in come later)."""
    return {name: {"installed": bool(ai_cli.find(name)), "version": "", "signed_in": None} for name in ai_cli.CLIS}


def _check() -> None:
    try:
        clis = {name: {k: ai_cli.status(name).get(k) for k in ("installed", "version", "signed_in")}
                for name in ai_cli.CLIS}
        value = json.dumps({"v": REPORT_VERSION, "clis": clis}, ensure_ascii=True)
        with _report_lock:
            _report.update(at=time.monotonic(), value=value)
    finally:
        _report["checking"] = False


def report(fresh: bool = False) -> str:
    """The REPORT header's value: this computer's CLIs, checked again in
    the background every minute or so (asking a CLI takes a second or two);
    `fresh`: checked now (Connect and check, after installing or signing in)."""
    if fresh:
        ai_cli._status_cache.clear()
        _check()
    with _report_lock:
        stale = not _report["value"] or time.monotonic() - _report["at"] > REPORT_EVERY
        start = stale and not _report["checking"]
        if start:
            _report["checking"] = True
        if not _report["value"]:
            _report["value"] = json.dumps({"v": REPORT_VERSION, "clis": _quick()}, ensure_ascii=True)
            _report["at"] = 0.0
        value = _report["value"]
    if start:
        threading.Thread(target=_check, daemon=True, name="biomanager-cli-check").start()
    return value


class Remote:
    """A relayed turn's steps, to the lab's server (ai_agent.Here's methods):
    each sent as it comes, the text in the pieces the writer makes, and a
    beat every HEARTBEAT seconds while the CLI works quietly, whose answer
    says whether the person pressed Stop."""

    def __init__(self, send, conversation_id: int):
        self.send = send                # (path, body) -> the server's answer (dict), or raises OSError
        self.cid = conversation_id
        self.stop = False
        self.lost = False               # the server can't be reached, or the turn is over there
        self.last = time.monotonic()
        self._lock = threading.Lock()

    def _post(self, ops: list) -> None:
        if self.lost:
            return
        with self._lock:
            for attempt in (1, 2):
                try:
                    answer = self.send(f"/api/devices/ai-turns/{self.cid}", {"ops": ops})
                    break
                except OSError:
                    if attempt == 2:
                        self.lost = True
                        return
                    time.sleep(0.5)
            self.last = time.monotonic()
        if not answer.get("ok") or not answer.get("running", True):
            self.lost = True
        self.stop = self.stop or bool(answer.get("stop"))

    def beat(self) -> None:
        if time.monotonic() - self.last >= HEARTBEAT:
            self._post([])

    def text(self, delta: str) -> None:
        self._post([{"op": "text", "delta": delta}])

    def save(self, **fields) -> None:
        self._post([{"op": "save", **fields}])

    def tool(self, call: dict) -> None:
        self._post([{"op": "tool", "call": call}])

    def tool_done(self, call: dict, result) -> None:
        self._post([{"op": "tool_done", "call": call, "result": result}])

    def usage(self, input: int, output: int) -> None:    # noqa: A002
        self._post([{"op": "usage", "input": input, "output": output}])

    def stopping(self) -> bool:
        return self.stop or self.lost

    def error(self, message: str) -> None:
        self._post([{"op": "error", "message": message}])

    def note(self, **data) -> None:
        self._post([{"op": "context", **data}])

    def summary(self, text: str, upto: int) -> None:
        self._post([{"op": "summary", "text": text, "upto": upto}])

    def model(self, label: str, switched: bool, provider: str = "", base_url: str = "") -> bool:
        """Which model answers, told to the server before it is called: the
        server says whether the lab allows it (its provider and, for one of
        the lab's own or another server, its address; never a key)."""
        if self.lost:
            return False
        with self._lock:
            try:
                answer = self.send(f"/api/devices/ai-turns/{self.cid}", {"ops": [
                    {"op": "model", "label": label, "switched": switched, "provider": provider, "base_url": base_url}]})
            except OSError:
                self.lost = True
                return False
            self.last = time.monotonic()
        self.stop = self.stop or bool(answer.get("stop"))
        return bool(answer.get("ok")) and not answer.get("refused")

    def end(self, reason: str, token: str, error: str = "") -> None:
        self.lost = False       # always try to say it ended
        self._post([{"op": "end", "reason": reason, "token": token, "error": error}])


class Counting:
    """Steps on to `out`, each `usage` also counted for the account that
    answered (ai_accounts.add_usage, on this computer)."""

    def __init__(self, out, account_id: str):
        self.out, self.account_id = out, account_id

    def usage(self, input: int, output: int) -> None:    # noqa: A002
        from . import ai_accounts
        ai_accounts.add_usage(self.account_id, input, output)
        self.out.usage(input, output)

    def __getattr__(self, name):
        return getattr(self.out, name)


class PanelApi(tools.Api):
    """The lab server's /api/v1 for the panel's tools, from this computer,
    with the turn's Propose-only token."""

    in_panel = True      # lab_overview's how_to_work: the panel's own


def cli_provider(acct: dict, entry: dict, mcp_url: str, token: str, stopping) -> ai_cli.CliProvider:
    from . import ai_providers as providers
    if isinstance(providers.override, ai_cli.CliProvider):     # tests: a recorded CLI, told when to stop
        providers.override.stopping = stopping
        return providers.override
    return ai_cli.CliProvider(acct["provider"], entry.get("model", ""), mcp_url, token, stopping=stopping,
                              effort=entry.get("effort", ""), home=acct.get("config_dir", ""))


def run_here(job: dict, out, api, mcp_url: str) -> str:
    """A turn, on this computer: the first model in the person's list that
    can answer (ai_accounts), and the next when its account is out of quota,
    out of credit or asked too often; each said to `out` first (`out.model`:
    the lab's server may refuse its region). Returns why it ended."""
    from . import ai_accounts, ai_agent, ai_context, ai_settings
    from . import ai_providers as providers
    regions = set(job["regions"]) if isinstance(job.get("regions"), list) else None
    messages = list(job.get("messages") or [])
    cid = int(job["conversation"])
    tried, skipped, switched = [], [], False
    for entry, acct, why in ai_accounts.candidates(regions):
        label = ai_accounts.label_of(acct, entry)
        if why:
            skipped.append(f"{label}: {why}")
            continue
        if out.stopping():
            return "stopped"
        if not out.model(label, switched, provider=acct["provider"], base_url=acct.get("base_url", "")):
            skipped.append(f"{label}: needs an admin's approval")
            continue
        counting = Counting(out, acct["id"])
        try:
            if ai_settings.is_cli(acct["provider"]):
                provider = cli_provider(acct, entry, mcp_url, job["token"], out.stopping)
                return ai_agent._cli_loop(provider, cid, ai_context.fit(messages, ai_context.budget(acct["provider"]))[0],
                                          counting)
            provider = providers.for_settings(ai_accounts.model_of(acct, entry), ai_accounts.key_of(acct))
            return ai_agent._loop(api, provider, cid, messages, ai_agent.tool_specs(api), counting,
                                  limit=ai_context.budget(acct["provider"]), summarise=job.get("summarise"))
        except ProviderError as e:
            if not ai_accounts.exhausted(e) or out.stopping():
                raise
            ai_accounts.mark_exhausted(acct["id"], str(e))
            tried.append(f"{label}: {e}")
            switched = True
    if tried:
        raise ProviderError("Every model in your list is out of quota or credit just now. " + " · ".join(tried + skipped))
    if skipped:
        raise ProviderError("No model in your list can answer now: " + " · ".join(skipped)
                            + ". Change it in Settings → AI panel.")
    raise ProviderError("Choose a model in Settings → AI panel first.")


def has_list() -> bool:
    """This computer keeps a list of the person's models (ai_accounts)."""
    from . import ai_accounts
    return bool(ai_accounts.load()["order"])


def start_own(app, conversation_id: int, user_id: int, base_url: str, context: dict | None) -> threading.Thread:
    """A turn in the desktop app's own window, on the models it keeps."""
    t = threading.Thread(target=run_own, args=(app, conversation_id, user_id, base_url, context),
                         name=f"ai-turn-{conversation_id}", daemon=True)
    t.start()
    return t


def run_own(app, conversation_id: int, user_id: int, base_url: str, context: dict | None) -> str:
    from . import ai_agent, ai_feed as feed
    token_id, reason = None, "done"
    try:
        job = ai_agent.relayed_job(conversation_id, user_id, context)
        token_id = job["token_id"]
        with app.app_context():
            api = ai_agent.ThreadApi(app, base_url, job["token"])
            reason = run_here(job, ai_agent.Here(conversation_id), api, base_url.rstrip("/") + "/api/v1/mcp")
    except ProviderError as e:
        feed.emit(conversation_id, "error", message=str(e))
        reason = "error"
    except Exception as e:  # noqa: BLE001 - the person must hear that it stopped
        app.logger.exception("AI panel turn failed")
        feed.emit(conversation_id, "error", message=f"Something went wrong: {e}")
        reason = "error"
    finally:
        ai_agent.finish(conversation_id, reason, token_id=token_id)
    return reason


class LocalTurn:
    """One relayed turn, run on this computer in a thread of its own."""

    def __init__(self, job: dict, server: str, send):
        self.job, self.server = job, server.rstrip("/")
        self.remote = Remote(send, int(job["conversation"]))
        self.done = threading.Event()

    def start(self) -> threading.Thread:
        t = threading.Thread(target=self.run, daemon=True, name=f"biomanager-ai-turn-{self.remote.cid}")
        t.start()
        threading.Thread(target=self._beat, daemon=True).start()
        return t

    def _beat(self) -> None:
        while not self.done.wait(HEARTBEAT / 2):
            self.remote.beat()

    def run(self) -> str:
        reason, error = "done", ""
        try:
            api = PanelApi(self.server, self.job["token"])
            reason = run_here(self.job, self.remote, api, self.server + self.job.get("mcp_path", "/api/v1/mcp"))
        except ProviderError as e:
            reason, error = "error", str(e)
        except Exception as e:  # noqa: BLE001 - the person must hear that it stopped
            reason, error = "error", f"Something went wrong on this computer: {e}"
        finally:
            self.done.set()
            self.remote.end(reason, self.job.get("token", ""), error)
        return reason


def take(answer: bytes, server: str, send) -> tuple[bytes, LocalTurn | None]:
    """The server's answer to the panel's words, with a turn to run here:
    the answer without it (for the page), and the turn, started."""
    try:
        data = json.loads(answer.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        return answer, None
    job = data.pop("local_turn", None) if isinstance(data, dict) else None
    if not isinstance(job, dict) or not job.get("token") or not job.get("conversation"):
        return answer, None
    turn = LocalTurn(job, server, send)
    turn.start()
    return json.dumps(data).encode("utf-8"), turn
