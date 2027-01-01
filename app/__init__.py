"""BioManager's web app.

The AI panel's models, CLIs and the drawing of its answers are the shared
package biofamily-ai (packages/biofamily-ai; BioAnalyst pins this repository
to use the same, docs/adr/0017). It is found beside the app, from a checkout,
the Docker image (Dockerfile) and the desktop build (Biomanager.spec), and is
told here what BioManager calls things.
"""
import sys
from pathlib import Path

_SHARED = Path(__file__).resolve().parent.parent / "packages" / "biofamily-ai"
if _SHARED.is_dir() and str(_SHARED) not in sys.path:
    sys.path.insert(0, str(_SHARED))


def _gettext(text: str, **values) -> str:
    from .i18n import gettext
    return gettext(text, **values)


def _on_the_desktop() -> bool:
    """The desktop app calls a model on its own computer's loopback (the
    person's Ollama); a lab server never calls its own."""
    from flask import current_app, has_app_context
    return has_app_context() and bool(current_app.config.get("LOCAL_SETUP"))


from biofamily_ai import host as _ai_host  # noqa: E402

_ai_host.configure(name="BioManager", server="biomanager", token_env="BIOMANAGER_MCP_TOKEN",
                   settings="Settings → AI panel", gettext=_gettext, allow_loopback=_on_the_desktop)
