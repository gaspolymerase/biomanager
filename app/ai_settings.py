"""Whether the lab has the AI panel on (Lab setup → What may members do?),
and each person's model (app_settings "ai_model:<username>").

A model is an OpenAI-compatible server on this computer or the lab network:
anything else is refused (check_local), so in this preview nothing the
person types or the AI reads leaves the lab.
"""
from __future__ import annotations

import ipaddress
import json
import socket
from urllib.parse import urlparse

from . import lab

KEY = "ai_model:{username}"
DEFAULT = {"provider": "local", "base_url": "http://127.0.0.1:11434/v1", "model": ""}


class RemoteRefused(ValueError):
    pass


def panel_on(session) -> bool:
    return lab.permission(session, "ai_panel")


def panel_allowed(session, user) -> bool:
    """The panel is on for the lab and this person may use it: a signed-in
    member or admin (not a guest, whose account ends, nor someone pending)."""
    if user is None or user.disabled or user.role == "pending" or user.expires_at is not None:
        return False
    return panel_on(session)


def model_settings(session, username: str) -> dict:
    from .inventory_service import get_setting
    try:
        saved = json.loads(get_setting(session, KEY.format(username=username), "") or "{}")
    except ValueError:
        saved = {}
    return {**DEFAULT, **{k: str(v) for k, v in saved.items() if k in DEFAULT}}


def save_model_settings(session, username: str, base_url: str, model: str) -> dict:
    from .inventory_service import set_setting
    base_url = (base_url or "").strip().rstrip("/")[:300]
    model = (model or "").strip()[:120]
    check_local(base_url)
    value = {"provider": "local", "base_url": base_url, "model": model}
    set_setting(session, KEY.format(username=username), json.dumps(value))
    return value


def _private(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError):
        return False
    addresses = {info[4][0] for info in infos}
    return bool(addresses) and all(_private_address(a) for a in addresses)


def _private_address(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address.split("%")[0])
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip.is_link_local


def check_local(base_url: str) -> None:
    """Refuse a model that isn't on this computer or the lab's own network."""
    u = urlparse(base_url or "")
    if u.scheme not in ("http", "https") or not u.hostname:
        raise RemoteRefused("Give the model's address, such as http://127.0.0.1:11434/v1 (Ollama).")
    if not _private(u.hostname):
        raise RemoteRefused(f"{u.hostname} is not on this computer or the lab's network. In this preview the model "
                            "must run here or on the lab network (Ollama, LM Studio, vLLM, SGLang).")
