"""/ai/...: what the AI panel (static/ai-panel.js) asks the server.

The AI panel, in preview, is these modules (the plan: docs/plans/ai-inside.md):

    ai_settings.py   whether the lab has the panel on; each person's model
    ai_providers.py  the model: an OpenAI-compatible server on this computer or
                     the lab network (Ollama, LM Studio, vLLM, SGLang), streamed
    ai_feed.py       what the AI is doing, as events the panel reads in order
    ai_agent.py      one turn: the model and the assistant tools
                     (app/assistant_tools.py), in a background thread
    ai_routes.py     this: conversations, messages, the feed, the settings

    GET  /ai/state                          the panel on opening: the model, the latest conversation
    POST /ai/settings                       the person's model (base_url, model); checks it answers
    POST /ai/conversations                  a new conversation
    POST /ai/conversations/<id>/messages    the person's words (text, context): starts a turn
    GET  /ai/conversations/<id>/events      the feed after ?since=<seq>, and whether it still runs
    POST /ai/conversations/<id>/stop        stop after the current step

Everything here is the signed-in person's own, and only while the lab has
the panel on (Lab setup).
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from flask import Blueprint, current_app, g, jsonify, request
from sqlalchemy import select

from .db import SessionLocal
from .models import AiConversation, AiMessage, Proposal
from . import ai_agent as agent, ai_feed as feed, ai_providers as providers, ai_settings

bp = Blueprint("ai", __name__, url_prefix="/ai")

STALE = timedelta(minutes=5)      # a running turn that hasn't said anything for this long has died
MAX_TEXT = 8000


def _error(status: int, message: str):
    return jsonify({"error": message}), status


@bp.before_request
def _gate():
    if g.get("user") is None:
        return _error(401, "Sign in first.")
    with SessionLocal() as s:
        if not ai_settings.panel_allowed(s, g.user):
            return _error(403, "The AI panel is off for this lab (Lab setup → What may members do?).")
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
    for m in s.scalars(select(AiMessage).where(AiMessage.conversation_id_fk == conversation_id)
                       .order_by(AiMessage.id)):
        if m.role == "user":
            out.append({"role": "user", "text": m.content})
        elif m.role == "assistant":
            for c in json.loads(m.tool_calls_json or "[]"):
                names[c.get("id", "")] = c.get("name", "")
                out.append({"role": "step", "text": agent.tool_label(c.get("name", "")), "name": c.get("name", "")})
            if m.content:
                out.append({"role": "assistant", "text": m.content})
        elif m.role == "tool" and names.get(m.tool_call_id) == "propose_changes":
            card = _proposal_card(s, m.content)
            if card:
                out.append(card)
    return out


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
    return {"role": "proposal", "id": row.id, "status": row.status, "summary": row.summary,
            "review_url": sent.get("review_url", ""), "warnings": sent.get("warnings") or [],
            "errors": sent.get("errors") or []}


def _conversation(s, conv: AiConversation | None) -> dict | None:
    if conv is None:
        return None
    return {"id": conv.id, "title": conv.title, "status": conv.status, "seq": feed.last_seq(s, conv.id),
            "messages": shown_messages(s, conv.id)}


@bp.get("/state")
def state():
    with SessionLocal() as s:
        latest = s.scalar(select(AiConversation).where(AiConversation.owner_username == g.user.username)
                          .order_by(AiConversation.id.desc()).limit(1))
        if latest is not None:
            latest = _own(s, latest.id)
        return jsonify({"model": ai_settings.model_settings(s, g.user.username),
                        "conversation": _conversation(s, latest)})


@bp.post("/settings")
def save_settings():
    body = request.get_json(silent=True) or {}
    with SessionLocal() as s:
        try:
            saved = ai_settings.save_model_settings(s, g.user.username, body.get("base_url", ""),
                                                    body.get("model", ""))
        except ai_settings.RemoteRefused as e:
            return _error(400, str(e))
        s.commit()
    try:
        models = providers.LocalProvider(saved["base_url"], saved["model"]).models()
    except providers.ProviderError as e:
        return jsonify({"model": saved, "reachable": False, "message": str(e), "models": []})
    missing = bool(saved["model"]) and saved["model"] not in models
    return jsonify({"model": saved, "reachable": True, "models": models,
                    "message": (f"“{saved['model']}” isn't among this server's models." if missing else "")})


@bp.post("/conversations")
def new_conversation():
    with SessionLocal() as s:
        model = ai_settings.model_settings(s, g.user.username)
        conv = AiConversation(owner_username=g.user.username, provider=model["provider"], model=model["model"])
        s.add(conv)
        s.commit()
        return jsonify({"conversation": _conversation(s, conv)})


@bp.post("/conversations/<int:conversation_id>/messages")
def send(conversation_id: int):
    body = request.get_json(silent=True) or {}
    text = (body.get("text") or "").strip()[:MAX_TEXT]
    if not text:
        return _error(400, "Write something first.")
    context = body.get("context") if isinstance(body.get("context"), dict) else None
    with SessionLocal() as s:
        conv = _own(s, conversation_id)
        if conv.status == "running":
            return _error(409, "It is still answering; wait, or press Stop.")
        seq = feed.last_seq(s, conv.id)
        feed.forget_before(s, conv.id, seq)
        s.add(AiMessage(conversation_id_fk=conv.id, role="user", content=text))
        model = ai_settings.model_settings(s, g.user.username)
        conv.status, conv.stop_requested = "running", False
        conv.provider, conv.model = model["provider"], model["model"]
        conv.updated_at = datetime.utcnow()
        if not conv.title:
            conv.title = " ".join(text.split())[:80]
        s.commit()
    feed.emit(conversation_id, "turn", text=text)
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


def panel_shown() -> bool:
    """For base.html: draw the AI button on this page."""
    user = g.get("user")
    if user is None or request.path.startswith(("/api/", "/print", "/labels")):
        return False
    if "ai_panel_shown" not in g:
        with SessionLocal() as s:
            g.ai_panel_shown = ai_settings.panel_allowed(s, user)
    return g.ai_panel_shown
