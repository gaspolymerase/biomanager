"""The model, as one stream of events whatever answers it: the adapters are
the shared package's (packages/biofamily-ai, biofamily_ai.providers, which
BioAnalyst uses too; docs/adr/0017). What stays here is BioManager's own:
which adapter a person's choice in Settings → AI panel makes (for_settings),
from the lab's catalogue of providers (ai_settings.PROVIDERS).
"""
from __future__ import annotations

from biofamily_ai.providers import (  # noqa: F401 (the names the app and its tests use, as before)
    ANTHROPIC_VERSION, MAX_TOKENS, READ_TIMEOUT, AnthropicProvider, LocalProvider, OpenAIProvider, ProviderError,
    ScriptedProvider, _http_error, _NoRedirect, _refuse_the_server_itself, anthropic_request, strip_thinking)

from . import ai_settings as settings

# For tests: a provider to use instead of the person's own (for_settings).
override = None


def for_settings(model: dict, key: str = ""):
    """The provider for a person's model (ai_settings.model_settings) and,
    where it needs one, their key. The address was checked by the caller
    (ai_settings.check_destination)."""
    if override is not None:
        return override
    provider = model.get("provider", "local")
    info = settings.PROVIDERS.get(provider, settings.PROVIDERS["local"])
    if provider == "local":
        return LocalProvider(model.get("base_url", ""), model.get("model", ""), key)
    label = info["label"].split(" (")[0] if provider != "other" else "The model's server"
    effort = model.get("effort", "") if settings.takes_effort(provider) else ""
    name = model.get("model", "") or settings.auto_model(provider)        # "": Auto
    if info["adapter"] == "anthropic":
        return AnthropicProvider(model.get("base_url", ""), name, key, label, effort)
    return OpenAIProvider(model.get("base_url", ""), name, key, label,
                          effort, settings.EFFORT_STYLE.get(provider, ""))
