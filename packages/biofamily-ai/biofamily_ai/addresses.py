"""Where a model is: on this computer or the lab's own network, or not.

A "local" model must stay local: its address is checked when it is chosen
and again before every call (providers.LocalProvider.check), since a name
can come to point elsewhere. Standard library only.
"""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

from .host import gettext


class RemoteRefused(ValueError):
    pass


def private(host: str) -> bool:
    """Every address the name has is this computer's or the lab network's."""
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError):
        return False
    addresses = {info[4][0] for info in infos}
    return bool(addresses) and all(private_address(a) for a in addresses)


def private_address(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address.split("%")[0])
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip.is_link_local


def check_local(base_url: str) -> None:
    """Refuse a model that isn't on this computer or the lab's own network."""
    u = urlparse(base_url or "")
    if u.scheme not in ("http", "https") or not u.hostname:
        raise RemoteRefused(gettext("Give the model's address, such as http://127.0.0.1:11434/v1 (Ollama)."))
    if not private(u.hostname):
        raise RemoteRefused(gettext("%(host)s is not on this computer or the lab's network. Choose its provider instead, or run the model here or on the lab network (Ollama, LM Studio, vLLM, SGLang).",  # noqa: E501
                                    host=u.hostname))
