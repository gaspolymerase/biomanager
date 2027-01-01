"""/ai/...: what the AI panel (static/ai-panel.js) and Settings → AI panel
(static/ai-settings.js) ask the server.

The AI panel is these modules (the plan: docs/plans/ai-inside.md):

    ai_settings.py   whether the lab has the panel on and which models it allows;
                     each person's model and their own API keys (encrypted)
    ai_providers.py  the model, streamed: Anthropic's API, OpenAI-compatible APIs
                     (OpenAI, Gemini, DeepSeek, Qwen, Kimi, GLM…), a local server
    ai_feed.py       what the AI is doing, as events the panel reads in order
    ai_agent.py      one turn: the model and the assistant tools
                     (app/assistant_tools.py), in a background thread
    ai_history.py    History: past conversations, kept or deleted after 90 days
    ai_routes.py     this: conversations, messages, the feed, the settings

    GET  /ai/state                          the panel on opening: the model, the latest conversation
    POST /ai/settings                       the person's model (provider, base_url, model, key); checks it answers
    POST /ai/keys/remove                    forget the person's key for a provider
    GET  /ai/models                         the models the person's provider offers, for the panel's chooser
    POST /ai/choice                         the model and effort, chosen in the panel (provider kept)
    POST /ai/cell                           the colours of the person's 元胞 (palette)
    GET  /ai/conversations                  History: the person's conversations, newest first
    POST /ai/conversations                  a new conversation
    GET  /ai/conversations/<id>             one of them, to open again
    POST /ai/conversations/<id>/keep        keep it (kept=true) or let it expire again (kept=false)
    POST /ai/conversations/<id>/delete      delete it now, with its messages
    POST /ai/conversations/<id>/messages    the person's words (text, context): starts a turn;
                                            with revise=<proposal id>, they send that proposal
                                            back as the reason, and the AI proposes again.
                                            A CLI in a desktop's relayed window: the turn is
                                            run there (app/ai_relay.py), the answer carries it
    GET  /ai/conversations/<id>/events      the feed after ?since=<seq>, and whether it still runs
    POST /ai/conversations/<id>/stop        stop after the current step
    POST /ai/proposals/<id>/approve         approve one of the person's proposals from its card
    POST /ai/proposals/<id>/discard         discard it
    POST /ai/cloud/request                  ask the lab's admins for cloud providers (regions, note)
    POST /ai/cloud/cancel                   take that request back
    POST /ai/lab                            admins: which models the lab allows (local, any)
    POST /ai/lab/cloud                      admins: one person's cloud providers (username, regions;
                                            none declines a request or takes an approval back)
    POST /ai/lab/remove-keys                admins: remove everyone's keys
    GET  /ai/memories                       what the person asked the AI to remember (app/ai_memory.py)
    POST /ai/memories                       keep one (text, conversation): Remember on its card
    POST /ai/memories/<id>                  change its words (text; empty forgets it)
    POST /ai/memories/<id>/delete           forget it
    POST /ai/memories/forget                forget them all

Everything but /ai/lab is the signed-in person's own, and only while the lab
has the panel on (Lab setup), but for /ai/memories: one's memories can be
read and forgotten whatever the lab chose. No route ever returns a key: only its last four.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from flask import Blueprint, current_app, g, jsonify, request
from sqlalchemy import select

from .db import SessionLocal
from .models import AiConversation, AiMessage, Proposal
from .i18n import gettext
from . import devices
from biofamily_ai import cli as ai_cli

from . import ai_agent as agent, ai_blocks, ai_feed as feed, ai_history, ai_providers as providers, ai_settings
from . import ai_memory
from . import ai_relay
from . import proposal_preview, proposals

bp = Blueprint("ai", __name__, url_prefix="/ai")

STALE = timedelta(minutes=5)      # a running turn that hasn't said anything for this long has died
MAX_TEXT = 8000
MAX_ATTACHMENTS = 10              # files with one message


def _error(status: int, message: str):
    return jsonify({"error": message}), status


@bp.before_request
def _gate():
    if g.get("user") is None:
        return _error(401, "Sign in first.")
    if request.path.startswith("/ai/lab"):
        return None if g.user.role == "admin" else _error(403, gettext("Only an admin changes this for the lab."))
    if request.path.startswith("/ai/memories"):
        return None
    with SessionLocal() as s:
        if not ai_settings.panel_allowed(s, g.user):
            return _error(403, "The AI panel is off for this lab (Settings → People & access).")
    return None


def _own(s, conversation_id: int) -> AiConversation:
    conv = s.get(AiConversation, conversation_id)
    if conv is None or conv.owner_username != g.user.username:
        from flask import abort
        abort(404)
    if conv.status == "running" and datetime.utcnow() - (conv.updated_at or conv.created_at) > STALE:
        conv.status, conv.stop_requested = "idle", False
        s.commit()
    return conv


def shown_messages(s, conversation_id: int) -> list[dict]:
    """The conversation as the panel draws it: the person's words, the AI's
    replies, and the steps it took between them."""
    out = []
    names: dict[str, str] = {}
    calls: dict[str, dict] = {}
    for m in s.scalars(select(AiMessage).where(AiMessage.conversation_id_fk == conversation_id)
                       .order_by(AiMessage.id)):
        if m.role == "user":
            out.append({"role": "user", "text": m.content, "files": shown_files(agent.attachments(m))})
        elif m.role == "assistant":
            # As it was written: its words, then the steps it took after them.
            if m.content:
                out.append({"role": "assistant", "text": m.content})
            for c in json.loads(m.tool_calls_json or "[]"):
                names[c.get("id", "")] = c.get("name", "")
                calls[c.get("id", "")] = c.get("arguments") if isinstance(c.get("arguments"), dict) else {}
                out.append({"role": "step", "text": agent.tool_label(c.get("name", "")), "name": c.get("name", "")})
        elif m.role == "tool" and names.get(m.tool_call_id) == "propose_changes":
            card = _proposal_card(s, m.content)
            if card:
                out.append(card)
        elif m.role == "tool" and m.tool_call_id in names:
            # What it answered, drawn again as it was (an answer kept cut short draws nothing).
            try:
                answer = json.loads(m.content or "{}")
            except ValueError:
                answer = None
            for block in ai_blocks.for_result(names[m.tool_call_id], calls.get(m.tool_call_id) or {}, answer):
                out.append({"role": "block", **block})
    return out


def shown_files(files: list[dict]) -> list[dict]:
    """Attached files as the panel draws them: a photo as a picture, others by name."""
    from flask import url_for
    return [{"id": f["id"], "name": str(f.get("name") or ""), "type": str(f.get("type") or ""),
             "image": str(f.get("type") or "").startswith("image/"),
             "url": url_for("captures.file", capture_id=f["id"])} for f in files]


def _proposal_card(s, content: str) -> dict | None:
    """A proposal the AI sent, as the panel draws it, with its status now."""
    try:
        sent = json.loads(content or "{}")
    except ValueError:
        return None
    if not isinstance(sent, dict) or not sent.get("id"):
        return None
    row = s.get(Proposal, sent["id"])
    if row is None or row.owner_username != g.user.username:
        return None
    return proposal_preview.panel_card(s, row, sent.get("review_url", ""))


def _conversation(s, conv: AiConversation | None) -> dict | None:
    if conv is None:
        return None
    return {"id": conv.id, "title": conv.title, "status": conv.status, "seq": feed.last_seq(s, conv.id),
            "kept": bool(conv.kept), "expires": ai_history.expires_on(conv), "messages": shown_messages(s, conv.id),
            "long": bool(conv.summary)}


def model_view(s, username: str, model: dict | None = None) -> dict:
    """The person's model as a browser may see it: no key, only its last four."""
    model = model or ai_settings.model_settings(s, username)
    info = ai_settings.PROVIDERS[model["provider"]]
    return {**model, "label": info["label"], "destination": ai_settings.destination(model),
            "efforts": list(ai_settings.EFFORTS) if ai_settings.takes_effort(model["provider"]) else [],
            # Auto: no model chosen; auto_model what it stands for ("" a CLI's own default).
            "has_auto": ai_settings.has_auto(model["provider"]), "auto_model": ai_settings.auto_model(model["provider"]),
            "ready": ai_settings.ready(s, username, model), "needs_key": ai_settings.needs_key(model["provider"]),
            "key_last4": ai_settings.key_hint(s, username, model["provider"])}


def option_states(s, username: str, here: bool, clis: dict) -> dict:
    """Each provider in Settings → AI panel: whether it can be chosen, and if
    not, why, in a few words (tag), in full (why) and beneath the tile
    (detail, when the reason is the tile's own); ask: an admin's
    approval would open it and none has been asked for."""
    out = {}
    asked = ai_settings.cloud_request(s, username)
    allowed = ai_settings.cloud_allowed(s, username)
    for key, info in ai_settings.PROVIDERS.items():
        tag = why = ""
        if info["adapter"] == "cli":
            cli = ai_cli.CLIS.get(key, {})
            if not here:
                tag = gettext("Desktop app only")
                why = gettext("%(cli)s runs on your own computer: open BioManager's desktop app there.",
                              cli=cli.get("label", key))
            elif not (clis.get(key) or {}).get("installed"):
                tag = gettext("not installed")
                why = gettext("Install it on this computer: %(how)s", how=cli.get("install", ""))
        if not why and key not in ("local", "other"):
            why = ai_settings.refusal(s, username, key)
            if why:
                tag = gettext("waiting for approval") if asked else (
                    gettext("not approved for you") if allowed else gettext("needs an admin's approval"))
        # The lab's reason is the same for every provider, said once beneath them (the ask card);
        # a tile spells out only a reason of its own.
        out[key] = {"off": bool(why), "tag": tag, "why": why, "detail": why if info["adapter"] == "cli" else "",
                    "ask": bool(why) and not asked and info["region"] in ai_settings.REGIONS
                    and info["region"] not in allowed}
    return out


@bp.route("/local/<path:sub>", methods=["GET", "POST"])
def local(sub: str):
    """The models kept on this computer (app/ai_accounts.py), in the desktop
    app's own window; for a lab server's window the relay answers these itself."""
    if not devices.on_this_computer():
        return _error(404, gettext("Your models are kept in the BioManager desktop app, on your own computer."))
    from . import ai_accounts
    with SessionLocal() as s:
        regions = ai_relay.regions_allowed(s, g.user.username)
    status, body = ai_accounts.handle(request.method, sub, request.get_json(silent=True), regions)
    return jsonify(body), status


def desktop_models() -> bool:
    """The person's models are kept by the desktop app showing this page."""
    return devices.on_this_computer() or ai_relay.relayed()


@bp.get("/state")
def state():
    with SessionLocal() as s:
        if ai_history.purge(s):
            s.commit()
        latest = s.scalar(select(AiConversation).where(AiConversation.owner_username == g.user.username)
                          .order_by(AiConversation.id.desc()).limit(1))
        if latest is not None:
            latest = _own(s, latest.id)
        return jsonify({"model": model_view(s, g.user.username), "conversation": _conversation(s, latest),
                        "cell": ai_settings.cell_palette(s, g.user.username),
                        "cloud": ai_settings.cloud_state(s, g.user.username),
                        "desktop": desktop_models(), "regions": sorted(ai_relay.regions_allowed(s, g.user.username))})


@bp.post("/settings")
def save_settings():
    """Save the person's model, and their key for its provider if they gave
    one; then ask the provider for its models, to say whether it answers."""
    body = request.get_json(silent=True) or {}
    provider = str(body.get("provider") or "local")
    if ai_settings.is_cli(provider) and ai_relay.unavailable():
        return _error(400, ai_relay.refused())
    if body.get("key") and not devices.on_this_computer():
        # Keys are kept on the person's own computer now (app/ai_accounts.py), never on a lab's server.
        return _error(400, gettext("API keys are kept in the BioManager desktop app, on your own computer, not on the lab’s server. Add it there under Settings → AI panel."))  # noqa: E501
    with SessionLocal() as s:
        try:
            saved = ai_settings.save_model_settings(s, g.user.username, body.get("base_url", ""),
                                                    body.get("model", ""), provider,
                                                    str(body["effort"]) if "effort" in body else None)
            if body.get("key"):
                ai_settings.save_key(s, g.user.username, saved["provider"], str(body["key"]))
        except ai_settings.RemoteRefused as e:
            return _error(400, str(e))
        s.commit()
        view = model_view(s, g.user.username, saved)
        if ai_settings.is_cli(saved["provider"]):
            found = ai_relay.status(saved["provider"])     # on the computer the person is using
            info = ai_cli.CLIS[saved["provider"]]
            if not found["installed"]:
                return jsonify({"model": view, "reachable": False, "models": [],
                                "message": gettext("%(cli)s isn't installed on this computer. Install it (%(how)s), sign in (%(sign_in)s), then check again.",  # noqa: E501
                                                   cli=info["label"], how=info["install"], sign_in=info["sign_in"])})
            if found.get("signed_in") is False:
                return jsonify({"model": view, "reachable": False, "models": [],
                                "message": gettext("%(cli)s isn't signed in on this computer. Sign in (%(sign_in)s), then check again.",  # noqa: E501
                                                   cli=info["label"], sign_in=info["sign_in"])})
            return jsonify({"model": view, "reachable": True, "models": [],
                            "message": gettext("Found %(version)s. It answers as you are signed in to it; if it isn't, the panel says so.",  # noqa: E501
                                               version=found["version"] or info["label"])})
        if view["needs_key"] and not view["key_last4"]:
            return jsonify({"model": view, "reachable": False, "models": [],
                            "message": gettext("Saved. Add your API key to use it.")})
        key = ai_settings.key_for_call(s, g.user.username, saved["provider"])
        s.commit()
    try:
        models = providers.for_settings(saved, key).models()
    except providers.ProviderError as e:
        return jsonify({"model": view, "reachable": False, "message": str(e), "models": []})
    finally:
        key = ""
    missing = bool(saved["model"]) and bool(models) and saved["model"] not in models
    return jsonify({"model": view, "reachable": True, "models": models[:200],
                    "message": (gettext("“%(model)s” isn't among this provider's models.", model=saved["model"])
                                if missing else "")})


@bp.post("/cell")
def save_cell():
    """The colours of the person's 元胞 (Settings → AI panel)."""
    body = request.get_json(silent=True) or {}
    with SessionLocal() as s:
        value = ai_settings.save_cell_palette(s, g.user.username, str(body.get("palette") or ""))
        s.commit()
    return jsonify({"cell": value})


@bp.get("/models")
def list_models():
    """What the panel offers to switch to: the models the person's provider
    has (a CLI: the names it knows), the one chosen, and the efforts it takes."""
    with SessionLocal() as s:
        model = ai_settings.model_settings(s, g.user.username)
        view = model_view(s, g.user.username, model)
        if ai_settings.is_cli(model["provider"]):
            return jsonify({"model": view, "models": ai_settings.CLI_MODELS.get(model["provider"], []), "message": ""})
        if view["needs_key"] and not view["key_last4"]:
            return jsonify({"model": view, "models": [], "message": gettext("Saved. Add your API key to use it.")})
        try:
            ai_settings.check_destination(s, model["provider"], model["base_url"], g.user.username)
        except ai_settings.RemoteRefused as e:
            return jsonify({"model": view, "models": [], "message": str(e)})
        key = ai_settings.key_for_call(s, g.user.username, model["provider"])
        s.commit()
    try:
        models = providers.for_settings(model, key).models()
    except providers.ProviderError as e:
        return jsonify({"model": view, "models": [], "message": str(e)})
    finally:
        key = ""
    return jsonify({"model": view, "models": sorted(models)[:300], "message": ""})


@bp.post("/choice")
def save_choice():
    """The model and how hard it thinks, from the panel: the provider, its
    address and the key stay as Settings has them."""
    body = request.get_json(silent=True) or {}
    with SessionLocal() as s:
        now = ai_settings.model_settings(s, g.user.username)
        try:
            saved = ai_settings.save_model_settings(
                s, g.user.username, now["base_url"], str(body.get("model", now["model"])), now["provider"],
                str(body.get("effort", now["effort"])))
        except ai_settings.RemoteRefused as e:
            return _error(400, str(e))
        s.commit()
        return jsonify({"model": model_view(s, g.user.username, saved)})


@bp.post("/keys/remove")
def remove_key():
    body = request.get_json(silent=True) or {}
    with SessionLocal() as s:
        removed = ai_settings.remove_key(s, g.user.username, str(body.get("provider") or ""))
        s.commit()
        return jsonify({"removed": removed, "model": model_view(s, g.user.username)})


@bp.post("/cloud/request")
def cloud_request():
    """The person asks the lab's admins for cloud providers (in the US, in China)."""
    body = request.get_json(silent=True) or {}
    regions = body.get("regions") if isinstance(body.get("regions"), list) else []
    with SessionLocal() as s:
        try:
            ai_settings.request_cloud(s, g.user, [str(r) for r in regions], str(body.get("note") or ""))
        except ai_settings.RemoteRefused as e:
            return _error(400, str(e))
        s.commit()
        return jsonify({"cloud": ai_settings.cloud_state(s, g.user.username)})


@bp.post("/cloud/cancel")
def cloud_cancel():
    with SessionLocal() as s:
        ai_settings.cancel_cloud_request(s, g.user.username)
        s.commit()
        return jsonify({"cloud": ai_settings.cloud_state(s, g.user.username)})


@bp.post("/lab/cloud")
def lab_cloud():
    """An admin's answer for one person: the regions they may use."""
    body = request.get_json(silent=True) or {}
    regions = body.get("regions") if isinstance(body.get("regions"), list) else []
    with SessionLocal() as s:
        try:
            granted = ai_settings.grant_cloud(s, g.user.username, str(body.get("username") or ""),
                                              [str(r) for r in regions])
        except ai_settings.RemoteRefused as e:
            return _error(400, str(e))
        s.commit()
        current_app.logger.info("AI cloud models: %s set %s to %s", g.user.username, body.get("username"),
                                granted or "none")
        return jsonify({"regions": granted, **ai_settings.cloud_people(s)})


@bp.post("/lab")
def lab_settings():
    body = request.get_json(silent=True) or {}
    with SessionLocal() as s:
        value = ai_settings.set_lab_models(s, str(body.get("models") or ""))
        s.commit()
    return jsonify({"models": value})


@bp.post("/lab/remove-keys")
def lab_remove_keys():
    with SessionLocal() as s:
        n = ai_settings.remove_all_keys(s)
        s.commit()
    current_app.logger.info("AI keys: %s removed every key (%s)", g.user.username, n)
    return jsonify({"removed": n})


@bp.get("/conversations")
def history():
    with SessionLocal() as s:
        if ai_history.purge(s):
            s.commit()
        return jsonify({"conversations": ai_history.listing(s, g.user.username),
                        "days": ai_history.EXPIRES.days})


@bp.get("/conversations/<int:conversation_id>")
def open_conversation(conversation_id: int):
    with SessionLocal() as s:
        return jsonify({"conversation": _conversation(s, _own(s, conversation_id))})


@bp.post("/conversations/<int:conversation_id>/keep")
def keep(conversation_id: int):
    body = request.get_json(silent=True) or {}
    with SessionLocal() as s:
        conv = _own(s, conversation_id)
        ai_history.keep(s, conv, body.get("kept") is not False)
        s.commit()
        return jsonify({"kept": bool(conv.kept), "expires": ai_history.expires_on(conv)})


@bp.post("/conversations/<int:conversation_id>/delete")
def delete_conversation(conversation_id: int):
    with SessionLocal() as s:
        conv = _own(s, conversation_id)
        if conv.status == "running":
            return _error(409, gettext("It is still answering; wait, or press Stop."))
        ai_history.remove(s, [conv.id])
        s.commit()
    return jsonify({"deleted": True})


@bp.post("/conversations")
def new_conversation():
    with SessionLocal() as s:
        model = ai_settings.model_settings(s, g.user.username)
        conv = AiConversation(owner_username=g.user.username, provider=model["provider"], model=model["model"])
        s.add(conv)
        s.commit()
        return jsonify({"conversation": _conversation(s, conv)})


@bp.post("/attachments")
def attach():
    """A file for the person's next message (a photo of their notebook, a
    spreadsheet, a PDF): kept as a capture of theirs (app/captures.py), which
    the AI reads with get_capture and a proposal names as its evidence."""
    from . import captures
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        return _error(400, gettext("Choose a file first."))
    with SessionLocal() as s:
        try:
            c = captures.create(s, g.user.username, upload=upload)
        except captures.CaptureError as e:
            return _error(400, str(e))
        return jsonify({"file": shown_files([{"id": c.id, "name": c.file_name, "type": c.file_type}])[0]})


def _page_in_view(s, context: dict | None):
    """The notebook page the person is looking at (/notebook?page=31), if
    they may open it: (page, its kind), or (None, "")."""
    from urllib.parse import parse_qs, urlsplit
    from . import lab_notebook
    from .models import NotebookPage
    path = str((context or {}).get("path") or "")
    where = urlsplit(path)
    page_id = (parse_qs(where.query).get("page") or [""])[0]
    if where.path.rstrip("/") != "/notebook" or not page_id.isdigit():
        return None, ""
    page = s.get(NotebookPage, int(page_id))
    info = lab_notebook.info_for(s, page.id) if page is not None else None
    if info is None or lab_notebook.role_for(s, page) is None:
        return None, ""
    return page, info.kind


def paper_in_view(s, context: dict | None) -> dict | None:
    """The paper in the person's Reading that the page they are looking at
    is (/notebook?page=31, a reading note they may open), for the AI to read
    when they ask about "this paper"."""
    from .lab_notebook import PDF, property_map
    page, kind = _page_in_view(s, context)
    if page is None or kind != "reading":
        return None
    return {"id": page.id, "title": (page.title or "")[:200], "pdf": bool(property_map(page.properties).get(PDF))}


def protocol_in_view(s, context: dict | None) -> dict | None:
    """The protocol the person is looking at, and the papers in their
    Reading it cites ([@…]), for Compare with a paper to read."""
    from . import lab_notebook
    from .models import NotebookPage
    from .paper_files import CITED
    page, kind = _page_in_view(s, context)
    if page is None or kind != "protocol":
        return None
    cites = []
    for pid in list(dict.fromkeys(int(x) for x in CITED.findall(page.body or "")))[:10]:
        paper = s.get(NotebookPage, pid)
        info = lab_notebook.info_for(s, pid) if paper is not None else None
        if info is not None and info.kind == "reading" and lab_notebook.role_for(s, paper) is not None:
            cites.append({"id": pid, "title": (paper.title or "")[:200]})
    return {"id": page.id, "title": (page.title or "")[:200], "cites": cites}


@bp.post("/conversations/<int:conversation_id>/messages")
def send(conversation_id: int):
    from . import captures
    body = request.get_json(silent=True) or {}
    text = (body.get("text") or "").strip()[:MAX_TEXT]
    raw_files = body.get("attachments") if isinstance(body.get("attachments"), list) else []
    if not text and not raw_files:
        return _error(400, gettext("Write something first."))
    if len(raw_files) > MAX_ATTACHMENTS:
        return _error(400, gettext("Attach at most %(n)s files to one message.", n=MAX_ATTACHMENTS))
    context = body.get("context") if isinstance(body.get("context"), dict) else None
    if context is not None:     # what the page says it is; nothing else of the browser's
        context = {k: context[k] for k in ("path", "title", "selection") if k in context}
    with SessionLocal() as s:
        conv = _own(s, conversation_id)
        if conv.status == "running":
            return _error(409, gettext("It is still answering; wait, or press Stop."))
        if body.get("revise"):
            # A reply to a proposal: it goes back with these words as the
            # reason, and the AI proposes again in its place.
            try:
                sent_back = proposals.send_back(s, int(body["revise"]), g.user.username, text)
            except (ValueError, TypeError, proposals.ProposalError) as e:
                return _error(400, str(e))
            context = {**(context or {}), "revise": {"id": sent_back.id, "reason": sent_back.reason}}
        paper = paper_in_view(s, context)
        if paper:
            context = {**context, "paper": paper}
        protocol = protocol_in_view(s, context)
        if protocol:
            context = {**context, "protocol": protocol}
        try:
            ids = captures.check_ids(s, g.user.username, raw_files) if raw_files else []
        except captures.CaptureError as e:
            return _error(400, str(e))
        files = [{"id": c.id, "name": (c.file_name or "")[:255], "type": c.file_type or ""}
                 for c in (captures.mine(s, i, g.user.username) for i in ids) if c is not None and c.file_path]
        if not text and not files:
            return _error(400, gettext("Write something first."))
        seq = feed.last_seq(s, conv.id)
        feed.forget_before(s, conv.id, seq)
        s.add(AiMessage(conversation_id_fk=conv.id, role="user", content=text,
                        attachments_json=json.dumps(files) if files else ""))
        model = ai_settings.model_settings(s, g.user.username)
        # The person's own desktop runs the turn, with the models it keeps
        # (app/ai_accounts.py): the window of a lab server through its relay,
        # or its own window once it has a list. The lab's server checks the
        # region of each model before it is called (ai_relay.apply).
        relayed = ai_relay.relayed()
        own = devices.on_this_computer() and ai_relay.has_list()
        if devices.on_this_computer():
            context = {**(context or {}), "this_computer": True}
        elif not relayed and ai_settings.is_cli(model["provider"]):
            return _error(400, ai_relay.refused())
        conv.status, conv.stop_requested = "running", False
        conv.provider, conv.model = model["provider"], model["model"] or ai_settings.auto_model(model["provider"])
        conv.updated_at = datetime.utcnow()
        if not conv.title:
            conv.title = " ".join((text or ", ".join(f["name"] for f in files)).split())[:80]
        s.commit()
    feed.emit(conversation_id, "turn", text=text, files=shown_files(files))
    if own:
        ai_relay.start_own(current_app._get_current_object(), conversation_id, g.user.id, request.url_root, context)
        return jsonify({"ok": True, "since": seq})
    if relayed:
        try:
            job = agent.relayed_job(conversation_id, g.user.id, context)
            job.pop("token_id", None)
        except Exception as e:  # noqa: BLE001 - the person must hear that it stopped
            current_app.logger.exception("AI panel: a relayed turn couldn't start")
            feed.emit(conversation_id, "error", message=f"Something went wrong: {e}")
            agent.finish(conversation_id, "error")
            return jsonify({"ok": True, "since": seq})
        out = jsonify({"ok": True, "since": seq, "local_turn": job})
        out.headers[ai_relay.TURN] = "1"
        # no-transform: the lab's Caddy (deploy/Caddyfile, encode) leaves it
        # uncompressed, as the relay reads it (a desktop app from before
        # can't open a compressed one, and their turn never started).
        out.headers["Cache-Control"] = "no-store, no-transform"
        return out
    agent.start(current_app._get_current_object(), conversation_id, g.user.id, request.url_root, context)
    return jsonify({"ok": True, "since": seq})


@bp.get("/conversations/<int:conversation_id>/events")
def events(conversation_id: int):
    try:
        since = max(0, int(request.args.get("since") or 0))
    except ValueError:
        since = 0
    with SessionLocal() as s:
        conv = _own(s, conversation_id)
        return jsonify({"events": feed.since(s, conv.id, since), "status": conv.status})


@bp.post("/conversations/<int:conversation_id>/stop")
def stop(conversation_id: int):
    with SessionLocal() as s:
        conv = _own(s, conversation_id)
        if conv.status == "running":
            conv.stop_requested = True
            s.commit()
        return jsonify({"status": conv.status})


def _decide(proposal_id: int, how):
    """Approve or discard one of the person's proposals from its card."""
    with SessionLocal() as s:
        try:
            p = how(s, proposal_id)
        except proposals.ProposalError as e:
            row = s.get(Proposal, proposal_id)
            card = proposal_preview.panel_card(s, row) if row is not None and row.owner_username == g.user.username \
                else None
            return jsonify({"error": str(e), "card": card}), 409
        return jsonify({"card": proposal_preview.panel_card(s, s.get(Proposal, p.id))})


@bp.post("/proposals/<int:proposal_id>/approve")
def approve(proposal_id: int):
    app = current_app._get_current_object()
    return _decide(proposal_id, lambda s, pid: proposals.approve(app, s, pid, g.user.username))


@bp.post("/proposals/<int:proposal_id>/discard")
def discard(proposal_id: int):
    return _decide(proposal_id, lambda s, pid: proposals.discard(s, pid, g.user.username))


# Where someone in a web browser gets the desktop app, which keeps their models and runs their CLIs.
DESKTOP_DOWNLOAD = "https://biomanager.org/download.html"


def settings_pane(s, user) -> dict | None:
    """Settings → AI panel, or None where it isn't shown: for whoever may use
    the panel, and for admins always (the lab's choices are theirs)."""
    allowed = ai_settings.panel_allowed(s, user)
    admin = user.role == "admin"
    if not allowed and not admin:
        return None
    from .models import AiKey
    from sqlalchemy import func
    # The computer the person is using: this one (the desktop app's own window),
    # or the one whose relay shows this server and reports its CLIs (app/ai_relay.py).
    unavailable = ai_relay.unavailable()
    here = not unavailable
    desktop = desktop_models()
    old = ai_relay.old_desktop()
    clis = {name: {**ai_relay.status(name), **info} for name, info in ai_cli.CLIS.items()} if here else {}
    options = option_states(s, user.username, here, clis)
    for key, info in ai_settings.PROVIDERS.items():
        opt = options[key]
        if info["adapter"] == "cli" and unavailable and unavailable != gettext("In the desktop app only."):
            # A desktop app from before: it shows this server but can't run the CLI.
            opt.update(off=True, tag=gettext("desktop app too old"), why=ai_relay.refused(), detail=unavailable, ask=False)
        elif ai_settings.needs_key(key) and old is not None and not opt["off"]:
            # A desktop app from before keeps no keys of its own: it is told to update, not to get the app.
            opt.update(off=True, tag=gettext("desktop app too old"), why=unavailable, detail="", ask=False)
        elif ai_settings.needs_key(key) and not desktop and not opt["off"]:
            # Keys are kept on each person's own computer, never on a lab's server.
            opt.update(off=True, tag=gettext("Desktop app only"), ask=False, detail="",
                       why=gettext("API keys are kept in the BioManager desktop app, on your own computer, not on the lab’s server. Add it there under Settings → AI panel."))  # noqa: E501
    # The lab's approval is said once, beneath the tiles (the ask card), not on each. An admin is the
    # one who approves: their own tiles point to the lab's choice below.
    waiting = {gettext("needs an admin's approval"), gettext("not approved for you"), gettext("waiting for approval")}
    for opt in options.values():
        if opt["off"] and (opt["tag"] in waiting or opt["tag"] == gettext("Desktop app only")):
            opt["detail"] = ""   # said once on the way's own tile, with where to get the app
            if admin:
                opt.update(tag=gettext("allow it below"), ask=False,
                           why=gettext("Your lab allows local models only. Allow cloud providers under “Models the lab allows”, below."))  # noqa: E501
    return {"allowed": allowed, "admin": admin, "panel_on": ai_settings.panel_on(s), "this_computer": here,
            "download_url": DESKTOP_DOWNLOAD,
            "cli_unavailable": unavailable, "desktop": desktop, "old_desktop": old is not None,
            "regions": sorted(ai_relay.regions_allowed(s, user.username)),
            "clis": clis, "options": options,
            "cloud": ai_settings.cloud_state(s, user.username),
            "cloud_people": ai_settings.cloud_people(s) if admin else {"requests": [], "granted": []},
            "model": model_view(s, user.username), "key_hints": ai_settings.key_hints(s, user.username),
            "providers": ai_settings.PROVIDERS, "lab_models": ai_settings.lab_models(s),
            "cell": ai_settings.cell_palette(s, user.username), "cell_palettes": ai_settings.CELL_PALETTES,
            "keys_in_lab": s.scalar(select(func.count(AiKey.id))) if admin else 0}


def cell_palette() -> str:
    """For base.html: the colours the person's 元胞 is drawn in."""
    user = g.get("user")
    if user is None:
        return ai_settings.CELL_PALETTES[0]
    if "ai_cell_palette" not in g:
        with SessionLocal() as s:
            g.ai_cell_palette = ai_settings.cell_palette(s, user.username)
    return g.ai_cell_palette


def panel_shown() -> bool:
    """For base.html: draw the AI button on this page."""
    user = g.get("user")
    if user is None or request.path.startswith(("/api/", "/print", "/labels")):
        return False
    if "ai_panel_shown" not in g:
        with SessionLocal() as s:
            g.ai_panel_shown = ai_settings.panel_allowed(s, user)
    return g.ai_panel_shown


# ---------------------------------------------------------------- memories (app/ai_memory.py)

@bp.get("/memories")
def memories():
    with SessionLocal() as s:
        return jsonify({"memories": ai_memory.listing(s, g.user.username)})


@bp.post("/memories")
def remember():
    body = request.get_json(silent=True) or {}
    with SessionLocal() as s:
        cid = body.get("conversation")
        conv = s.get(AiConversation, int(cid)) if str(cid or "").isdigit() else None
        mem = ai_memory.add(s, g.user.username, body.get("text"),
                            conv.id if conv is not None and conv.owner_username == g.user.username else None)
        if mem is None:
            if not ai_memory.clean(body.get("text")):
                return _error(400, gettext("Say what to remember."))
            return _error(409, gettext("You keep %(num)s memories already: forget some in Settings → AI first.",
                                       num=ai_memory.MOST))
        s.commit()
        return jsonify({"memory": {"id": mem.id, "text": mem.text}, "memories": ai_memory.listing(s, g.user.username)})


@bp.post("/memories/<int:memory_id>")
def change_memory(memory_id: int):
    body = request.get_json(silent=True) or {}
    with SessionLocal() as s:
        mem = ai_memory.own(s, g.user.username, memory_id)
        if mem is None:
            return _error(404, gettext("That memory is no longer kept."))
        text = ai_memory.clean(body.get("text"))
        if text:
            mem.text, mem.updated_at = text, datetime.utcnow()
        else:
            s.delete(mem)
        s.commit()
        return jsonify({"memories": ai_memory.listing(s, g.user.username)})


@bp.post("/memories/<int:memory_id>/delete")
def forget_memory(memory_id: int):
    with SessionLocal() as s:
        mem = ai_memory.own(s, g.user.username, memory_id)
        if mem is not None:
            s.delete(mem)
            s.commit()
        return jsonify({"memories": ai_memory.listing(s, g.user.username)})


@bp.post("/memories/forget")
def forget_memories():
    with SessionLocal() as s:
        n = ai_memory.forget_all(s, g.user.username)
        s.commit()
        return jsonify({"forgotten": n, "memories": []})
