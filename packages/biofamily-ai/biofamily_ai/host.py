"""What the app that uses this package tells it about itself, once, as it
starts (configure()). The two apps never share a process, so one setting each
is enough:

    name          the app's name, in what the person reads ("BioManager")
    server        the MCP server's name in each CLI's config ("biomanager"):
                  the prefix a CLI puts on the app's tool names
    token_env     the variable that carries the turn's MCP token to a CLI
                  that reads it from the environment (Codex)
    settings      where the person chooses their model, in the app's words
    gettext       the app's translation: gettext(<one literal>, **values)
    allow_loopback  whether a model on this computer's own loopback may be
                  called (a desktop app's Ollama: yes; a lab server: no)
    turn_timeout_s  seconds a CLI's whole turn may take
    tool_timeout_s  seconds a CLI waits for one of the app's tools, or None
                  for the CLI's own default
"""
from __future__ import annotations

name = "the app"
server = "app"
token_env = "APP_MCP_TOKEN"
settings = "Settings → AI panel"
turn_timeout_s = 15 * 60
tool_timeout_s = None


def _format(text: str, **values) -> str:
    return text % values if values else text


_gettext = _format


def _no_loopback() -> bool:
    return False


allow_loopback = _no_loopback


def configure(**values) -> None:
    """Set any of the names above. Unknown names are refused, so a typo
    can't leave a default in place unseen."""
    global _gettext
    for key, value in values.items():
        if key == "gettext":
            _gettext = value or _format
            continue
        if key not in ("name", "server", "token_env", "settings", "allow_loopback", "turn_timeout_s",
                       "tool_timeout_s"):
            raise TypeError(f"biofamily_ai.host.configure: no setting {key!r}")
        globals()[key] = value


def gettext(text: str, **values) -> str:
    """The app's translation of one literal (one per call, as BioManager's
    translation check reads it)."""
    return _gettext(text, **values)
