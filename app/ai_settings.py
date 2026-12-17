"""Whether the lab has the AI panel on (Settings → People & access; on by default),
which models the lab allows (Settings → AI panel, for the whole lab), each
person's model (app_settings "ai_model:<username>") and their own API keys
(ai_keys, encrypted).

A model is one of PROVIDERS: a server on this computer or the lab network
("local"), a provider's own API with the person's own key (Anthropic,
OpenAI, DeepSeek, Qwen…), or any OpenAI-compatible server ("other").

Keys are write-only: saved encrypted (models.EncryptedText, blanked in every
lab copy), read back only to make a call in their owner's own conversation,
sent only to the address their provider is preset with (or, for "other",
the one its owner typed), and never returned to a browser, which sees the
last four characters. A lab admin can't read them, only remove everyone's at
once (remove_all_keys).
"""
from __future__ import annotations

import ipaddress
import json
import socket
from datetime import datetime
from urllib.parse import urlparse

from sqlalchemy import delete, select

from . import lab
from .i18n import gettext

KEY = "ai_model:{username}"
CELL_KEY = "ai_cell:{username}"     # app_settings: the colours of the person's 元胞 (static/ai-cell.js)
CELL_PALETTES = ("fl", "ink", "lab", "gr", "co")    # the first is the default
LAB_MODELS = "ai_models"            # app_settings: "local" (the default) or "any"
# One person's cloud models, while the lab allows only local ones: an admin's
# approval ({"regions": ["US", "China"], "by", "at"}) and the person's request
# waiting for one ({"regions", "note", "at"}). The lab's "any" approves everyone.
CLOUD_GRANT = "ai_cloud:{username}"
CLOUD_REQUEST = "ai_cloud_request:{username}"
REGIONS = ("US", "China")
DEFAULT = {"provider": "local", "base_url": "http://127.0.0.1:11434/v1", "model": "", "effort": ""}
# How hard the model thinks before it answers: the person's choice in the
# panel, or "" for the provider's own default. Only where the provider takes
# one (EFFORT_STYLE: how it's sent, app/ai_providers.py and ai_cli.py).
EFFORTS = ("low", "medium", "high")
EFFORT_STYLE = {"anthropic": "anthropic", "openai": "reasoning_effort", "gemini": "reasoning_effort",
                "xai": "reasoning_effort", "openrouter": "reasoning", "claude_code": "cli", "codex": "cli"}
# A CLI's own names for its models, offered in the panel (others: typed in Settings).
CLI_MODELS = {"claude_code": ["opus", "sonnet", "haiku"]}


def takes_effort(provider: str) -> bool:
    return provider in EFFORT_STYLE


class RemoteRefused(ValueError):
    pass


def _p(label, region, adapter, base_urls, models="", key_url="", note=""):
    return {"label": label, "region": region, "adapter": adapter, "base_urls": base_urls,
            "placeholder": models, "key_url": key_url, "note": note}


# Where a person's model can be. `region` says where what they write goes
# ("lab": nowhere outside the lab). `base_urls`: the only addresses a key for
# that provider is ever sent to (the first is the default; the others are the
# same provider's other regions). The model list comes from the provider
# itself once the key is saved; `placeholder` is only an example.
# Each provider's suggested model, as its own docs recommend it (checked 2026-12-13); the person can
# type any other. DeepSeek, GLM, Doubao and MiniMax were not re-checked then.
PROVIDERS = {
    "local": _p("A model on this computer or the lab network", "lab", "openai", [],
                "qwen3:8b", note="Ollama, LM Studio, vLLM, SGLang or llama.cpp: nothing leaves the lab."),
    "anthropic": _p("Anthropic (Claude)", "US", "anthropic", ["https://api.anthropic.com/v1"],
                    "claude-sonnet-5-5", "https://console.anthropic.com/settings/keys"),
    "openai": _p("OpenAI", "US", "openai", ["https://api.openai.com/v1"],
                 "gpt-6.2-sol", "https://platform.openai.com/api-keys"),
    "gemini": _p("Google Gemini", "US", "openai", ["https://generativelanguage.googleapis.com/v1beta/openai"],
                 "gemini-4-hydrogen", "https://aistudio.google.com/apikey"),
    "xai": _p("xAI (Grok)", "US", "openai", ["https://api.x.ai/v1"], "grok-4.7", "https://console.x.ai"),
    "openrouter": _p("OpenRouter", "US", "openai", ["https://openrouter.ai/api/v1"],
                     "anthropic/claude-sonnet-5.5", "https://openrouter.ai/keys",
                     note="One key for many providers' models; OpenRouter passes what you write on to the one you choose."),
    "deepseek": _p("DeepSeek", "China", "openai", ["https://api.deepseek.com/v1"],
                   "deepseek-chat", "https://platform.deepseek.com/api_keys"),
    "qwen": _p("Qwen (Alibaba Cloud Model Studio, 阿里云百炼)", "China", "openai",
               ["https://dashscope.aliyuncs.com/compatible-mode/v1",
                "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"],
               "qwen3.7-plus", "https://bailian.console.aliyun.com"),
    "kimi": _p("Kimi (Moonshot AI, 月之暗面)", "China", "openai",
               ["https://api.moonshot.cn/v1", "https://api.moonshot.ai/v1"],
               "kimi-k3", "https://platform.moonshot.cn"),
    "glm": _p("GLM (Zhipu AI, 智谱)", "China", "openai",
              ["https://open.bigmodel.cn/api/paas/v4", "https://api.z.ai/api/paas/v4"],
              "glm-4.6", "https://open.bigmodel.cn"),
    "doubao": _p("Doubao (Volcano Engine Ark, 火山方舟)", "China", "openai",
                 ["https://ark.cn-beijing.volces.com/api/v3", "https://ark.ap-southeast.bytepluses.com/api/v3"],
                 "doubao-seed-1-6-250615", "https://console.volcengine.com/ark",
                 note="Give the model's name or your endpoint's ID (ep-…) from the Ark console."),
    "minimax": _p("MiniMax", "China", "openai", ["https://api.minimaxi.com/v1", "https://api.minimax.io/v1"],
                  "MiniMax-M2", "https://platform.minimaxi.com"),
    "other": _p("Other, OpenAI-compatible", "any", "openai", [], "",
                note="Any server that speaks OpenAI's Chat Completions: its address, a key and a model."),
    # The person's own CLI on this computer, on their own subscription (app/ai_cli.py).
    "claude_code": _p("Claude Code (your Claude subscription)", "US", "cli", [], "sonnet",
                      note="Runs Claude Code on this computer, signed in as you, with only BioManager's tools."),
    "codex": _p("Codex (your ChatGPT subscription)", "US", "cli", [], "",
                note="Runs Codex on this computer, signed in as you, with only BioManager's tools."),
    "gemini_cli": _p("Gemini CLI (your Google account)", "US", "cli", [], "",
                     note="Runs Gemini CLI on this computer, signed in as you, with only BioManager's tools."),
    "qwen_code": _p("Qwen Code (your Qwen account)", "China", "cli", [], "",
                    note="Runs Qwen Code on this computer, signed in as you, with only BioManager's tools."),
}
CLI_COMPANY = {"claude_code": "Anthropic", "codex": "OpenAI", "gemini_cli": "Google", "qwen_code": "Qwen"}


def panel_on(session) -> bool:
    return lab.permission(session, "ai_panel")


def panel_allowed(session, user) -> bool:
    """The panel is on for the lab and this person may use it: a signed-in
    member or admin (not a guest, whose account ends, nor someone pending)."""
    if user is None or user.disabled or user.role == "pending" or user.expires_at is not None:
        return False
    return panel_on(session)


# ---------------------------------------------------------------- the whole lab
def lab_models(session) -> str:
    """"local": only models on this computer or the lab network; "any": the
    providers' own APIs too. Local unless an admin chose otherwise, since some
    institutions forbid sending records to some providers."""
    from .inventory_service import get_setting
    return "any" if get_setting(session, LAB_MODELS, "") == "any" else "local"


def set_lab_models(session, value: str) -> str:
    from .inventory_service import set_setting
    value = "any" if value == "any" else "local"
    set_setting(session, LAB_MODELS, value)
    return value


# ---------------------------------------------------------------- one person's cloud models
def _json_setting(session, key: str) -> dict:
    from .inventory_service import get_setting
    try:
        value = json.loads(get_setting(session, key, "") or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _regions(values) -> list[str]:
    return [r for r in REGIONS if r in set(values or ())]


def cloud_allowed(session, username: str) -> set[str]:
    """The regions whose providers this person may use: both where the lab
    allows any provider, otherwise those an admin approved for them."""
    if lab_models(session) == "any":
        return set(REGIONS)
    return set(_regions(_json_setting(session, CLOUD_GRANT.format(username=username)).get("regions")))


def cloud_request(session, username: str) -> dict | None:
    """The person's request waiting for an admin, or None."""
    value = _json_setting(session, CLOUD_REQUEST.format(username=username))
    return value if value.get("regions") else None


def cloud_state(session, username: str) -> dict:
    """For a browser: what the person may use and what they asked for."""
    asked = cloud_request(session, username)
    return {"allowed": [r for r in REGIONS if r in cloud_allowed(session, username)],
            "lab": lab_models(session), "requested": asked["regions"] if asked else [],
            "requested_at": asked.get("at", "") if asked else ""}


def _admins(session) -> list[str]:
    from .models import UserAccount
    return list(session.scalars(select(UserAccount.username).where(UserAccount.role == "admin",
                                                                   UserAccount.disabled.is_(False))))


def request_cloud(session, user, regions, note: str = "") -> dict:
    """Ask the lab's admins to let this person use cloud providers (of these
    regions); each admin is told. Asking again replaces the earlier request."""
    from . import notify
    from .inventory_service import set_setting
    wanted = [r for r in _regions(regions) if r not in cloud_allowed(session, user.username)]
    if not wanted:
        raise RemoteRefused(gettext("Choose the providers you want: in the US, in China, or both."))
    note = " ".join((note or "").split())[:300]
    value = {"regions": wanted, "note": note, "at": datetime.utcnow().isoformat(timespec="seconds")}
    set_setting(session, CLOUD_REQUEST.format(username=user.username), json.dumps(value))
    where = gettext("in the US and China") if len(wanted) == 2 else (
        gettext("in the US") if wanted == ["US"] else gettext("in China"))
    for admin in _admins(session):
        notify.send(session, admin, "%(who)s asks to use cloud AI models",
                    "%(who)s asks to use AI providers %(where)s in the AI panel. Approve or decline in Settings → AI panel.",  # noqa: E501
                    category="account", link="/settings#ai", actor=user.username,
                    values={"who": user.display_name or user.username},
                    message_values={"who": user.display_name or user.username, "where": where})
    return value


def cancel_cloud_request(session, username: str) -> None:
    from .models import AppSetting
    session.execute(delete(AppSetting).where(AppSetting.key == CLOUD_REQUEST.format(username=username)))


def grant_cloud(session, admin: str, username: str, regions) -> list[str]:
    """An admin's answer for one person: the regions they may use (none
    takes back an approval, or declines a request). Clears their request
    and tells them."""
    from . import notify
    from .inventory_service import set_setting
    from .models import AppSetting, UserAccount
    person = session.scalar(select(UserAccount).where(UserAccount.username == username))
    if person is None:
        raise RemoteRefused(gettext("There is no such person in this lab."))
    regions = _regions(regions)
    asked = cloud_request(session, username)
    had = _regions(_json_setting(session, CLOUD_GRANT.format(username=username)).get("regions"))
    if regions:
        set_setting(session, CLOUD_GRANT.format(username=username), json.dumps(
            {"regions": regions, "by": admin, "at": datetime.utcnow().isoformat(timespec="seconds")}))
    else:
        session.execute(delete(AppSetting).where(AppSetting.key == CLOUD_GRANT.format(username=username)))
    cancel_cloud_request(session, username)
    newly = [r for r in regions if r not in had]
    if newly:
        where = gettext("in the US and China") if len(regions) == 2 else (
            gettext("in the US") if regions == ["US"] else gettext("in China"))
        notify.send(session, username, "You may use cloud AI models",
                    "An admin approved AI providers %(where)s for you. Choose one in Settings → AI panel.",
                    category="account", link="/settings#ai", actor=admin, message_values={"where": where})
    elif asked:
        notify.send(session, username, "Cloud AI models: not approved",
                    "An admin didn't approve the cloud AI providers you asked for. Models in the lab still work.",
                    category="account", link="/settings#ai", actor=admin, message_values={})
    elif [r for r in had if r not in regions]:
        notify.send(session, username, "Cloud AI models: approval taken back",
                    "An admin took back your approval for cloud AI providers. Models in the lab still work.",
                    category="account", link="/settings#ai", actor=admin, message_values={})
    return regions


def cloud_people(session) -> dict:
    """For admins: the requests waiting, and who may use which regions."""
    from .models import AppSetting, UserAccount
    names = {u.username: (u.display_name or u.username) for u in session.scalars(
        select(UserAccount).where(UserAccount.disabled.is_(False)))}
    rows = session.scalars(select(AppSetting).where(AppSetting.key.like("ai_cloud%:%"))).all()
    requests, granted = [], []
    for row in rows:
        kind, _, username = row.key.partition(":")
        if username not in names:
            continue
        try:
            value = json.loads(row.value or "{}")
        except ValueError:
            continue
        regions = _regions((value or {}).get("regions"))
        if not regions:
            continue
        entry = {"username": username, "name": names[username], "regions": regions, "at": value.get("at", "")}
        if kind == "ai_cloud_request":
            requests.append({**entry, "note": value.get("note", "")})
        elif kind == "ai_cloud":
            granted.append({**entry, "by": value.get("by", "")})
    requests.sort(key=lambda e: e["at"])
    granted.sort(key=lambda e: e["name"].lower())
    return {"requests": requests, "granted": granted}


def forget_cloud(session, username: str) -> None:
    """Their approval and request, when their account is disabled."""
    from .models import AppSetting
    session.execute(delete(AppSetting).where(AppSetting.key.in_(
        [CLOUD_GRANT.format(username=username), CLOUD_REQUEST.format(username=username)])))


def needed_regions(provider: str, base_url: str = "") -> set[str]:
    """The regions a person must be allowed to use this model: none for one
    in the lab, its own for a provider, both for an outside server ("other"),
    whose company and country BioManager can't tell."""
    info = PROVIDERS.get(provider)
    if info is None or provider == "local":
        return set()
    if provider == "other":
        host = urlparse(base_url or "").hostname or ""
        return set() if host and _private(host) else set(REGIONS)
    return {info["region"]} if info["region"] in REGIONS else set()


def refusal(session, username: str | None, provider: str, base_url: str = "") -> str:
    """Why the lab doesn't let this person use this provider ("" if it does)."""
    needed = needed_regions(provider, base_url)
    if not needed:
        return ""
    allowed = cloud_allowed(session, username) if username else (
        set(REGIONS) if lab_models(session) == "any" else set())
    if needed <= allowed:
        return ""
    if username and cloud_request(session, username):
        return gettext("Your request to use cloud models waits for an admin's approval.")
    if allowed:
        return gettext("An admin approved only some cloud providers for you. Ask for this one in Settings → AI panel.")  # noqa: E501
    return gettext("Your lab allows only models on this computer or the lab network. Ask an admin to approve cloud models for you in Settings → AI panel.")  # noqa: E501


def remove_all_keys(session) -> int:
    from .models import AiKey
    return session.execute(delete(AiKey)).rowcount or 0


# ---------------------------------------------------------------- a person's 元胞
def cell_palette(session, username: str) -> str:
    from .inventory_service import get_setting
    value = get_setting(session, CELL_KEY.format(username=username), "")
    return value if value in CELL_PALETTES else CELL_PALETTES[0]


def save_cell_palette(session, username: str, value: str) -> str:
    from .inventory_service import set_setting
    value = value if value in CELL_PALETTES else CELL_PALETTES[0]
    set_setting(session, CELL_KEY.format(username=username), value)
    return value


# ---------------------------------------------------------------- a person's model
def model_settings(session, username: str) -> dict:
    from .inventory_service import get_setting
    try:
        saved = json.loads(get_setting(session, KEY.format(username=username), "") or "{}")
    except ValueError:
        saved = {}
    value = {**DEFAULT, **{k: str(v) for k, v in saved.items() if k in DEFAULT}}
    if value["provider"] not in PROVIDERS:
        value = dict(DEFAULT)
    return value


def save_model_settings(session, username: str, base_url: str, model: str, provider: str = "local",
                        effort: str | None = None) -> dict:
    """effort None keeps the one saved (for the same provider)."""
    from .inventory_service import set_setting
    provider = provider if provider in PROVIDERS else "local"
    if effort is None:
        was = model_settings(session, username)
        effort = was["effort"] if was["provider"] == provider else ""
    effort = effort if effort in EFFORTS and takes_effort(provider) else ""
    base_url = (base_url or "").strip().rstrip("/")[:300]
    model = (model or "").strip()[:120]
    if PROVIDERS[provider]["base_urls"] and not base_url:
        base_url = PROVIDERS[provider]["base_urls"][0]
    check_destination(session, provider, base_url, username)
    value = {"provider": provider, "base_url": base_url, "model": model, "effort": effort}
    set_setting(session, KEY.format(username=username), json.dumps(value))
    return value


def destination(model: dict) -> dict:
    """Where what the person writes goes with this model: region "lab"
    (nowhere outside the lab), "US", "China", or "any" (the host named)."""
    provider = model.get("provider", "local")
    info = PROVIDERS.get(provider, PROVIDERS["local"])
    host = urlparse(model.get("base_url") or "").hostname or ""
    if provider == "local" or (provider == "other" and host and _private(host)):
        return {"region": "lab", "name": "", "host": host, "text": gettext("Stays on this computer or the lab network"),
                "short": gettext("Stays in the lab")}
    if provider == "other":
        text = gettext("Goes to %(host)s", host=host or "?")
        return {"region": "any", "name": "", "host": host, "text": text, "short": text}
    name = CLI_COMPANY.get(provider) or short_name(provider)
    where = gettext("US") if info["region"] == "US" else gettext("China")
    # short: the one line under the panel's box; text: in full, where there is room.
    short = gettext("Goes to %(name)s (%(where)s)", name=name, where=where)
    if is_cli(provider):
        return {"region": info["region"], "name": name, "host": "", "short": short,
                "text": gettext("Goes to %(name)s (%(where)s), through %(cli)s on this computer", name=name,
                                where=where, cli=short_name(provider))}
    return {"region": info["region"], "name": name, "host": host, "text": short, "short": short}


def short_name(provider: str) -> str:
    """"Anthropic", "Qwen": the provider's name without what follows it."""
    return PROVIDERS.get(provider, PROVIDERS["local"])["label"].split(" (")[0]


def is_cli(provider: str) -> bool:
    return PROVIDERS.get(provider, {}).get("adapter") == "cli"


def needs_key(provider: str) -> bool:
    return provider not in ("local", "other") and not is_cli(provider)


def auto_model(provider: str) -> str:
    """The model "Auto" (no model chosen) stands for: the provider's suggested
    one (PROVIDERS' placeholder). None for a CLI (it uses its own default) or
    a server of the lab's or another (only it knows what it has)."""
    if provider in ("local", "other") or is_cli(provider):
        return ""
    return PROVIDERS.get(provider, {}).get("placeholder", "")


def has_auto(provider: str) -> bool:
    """Whether the panel offers Auto for this provider."""
    return is_cli(provider) or bool(auto_model(provider))


def ready(session, username: str, model: dict) -> bool:
    """A model is chosen, or Auto stands for one (a CLI has its own), and,
    where the provider needs one, there is a key."""
    if is_cli(model.get("provider", "")):
        return True
    if not model.get("model") and not auto_model(model.get("provider", "local")):
        return False
    if needs_key(model.get("provider", "local")):
        return bool(key_hint(session, username, model["provider"]))
    return True


# ---------------------------------------------------------------- where a call may go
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
        raise RemoteRefused(gettext("Give the model's address, such as http://127.0.0.1:11434/v1 (Ollama)."))
    if not _private(u.hostname):
        raise RemoteRefused(gettext("%(host)s is not on this computer or the lab's network. Choose its provider instead, or run the model here or on the lab network (Ollama, LM Studio, vLLM, SGLang).",  # noqa: E501
                                    host=u.hostname))


def check_destination(session, provider: str, base_url: str, username: str | None = None) -> None:
    """Refuse an address the person's words and key must not go to: checked
    when the model is saved and again before every call. With username, the
    cloud providers an admin approved for that person count too."""
    if provider not in PROVIDERS:
        raise RemoteRefused(gettext("Choose a provider."))
    if provider == "local":
        check_local(base_url)
        return
    u = urlparse(base_url or "")
    allowed = PROVIDERS[provider]["base_urls"]
    if is_cli(provider):
        pass        # the CLI's own provider, reached by the CLI (ai_cli.py)
    elif allowed:
        if base_url not in allowed:
            raise RemoteRefused(gettext("%(name)s is reached only at its own address.", name=short_name(provider)))
    else:   # other: any OpenAI-compatible server
        if u.scheme not in ("http", "https") or not u.hostname:
            raise RemoteRefused(gettext("Give the server's address, such as https://api.example.com/v1."))
        if _private(u.hostname):
            return
        if u.scheme != "https":
            raise RemoteRefused(gettext("A server outside the lab must be reached over https, so the key is never sent in the clear."))  # noqa: E501
    why = refusal(session, username, provider, base_url)
    if why:
        raise RemoteRefused(why)


# ---------------------------------------------------------------- keys (write-only)
def save_key(session, username: str, provider: str, raw: str) -> str:
    """Keep the person's key for this provider, encrypted. Returns its last four."""
    from .models import AiKey
    raw = "".join((raw or "").split())
    # "local" too: a model server on the lab network may ask for one (vLLM's
    # --api-key, LM Studio's authentication); it only ever goes to that private address.
    if provider not in PROVIDERS or is_cli(provider):
        raise RemoteRefused(gettext("Choose the provider this key is for."))
    if len(raw) < 8 or len(raw) > 400:
        raise RemoteRefused(gettext("That doesn't look like an API key: copy it again from the provider's page."))
    row = session.scalar(select(AiKey).where(AiKey.owner_username == username, AiKey.provider == provider))
    if row is None:
        row = AiKey(owner_username=username, provider=provider)
        session.add(row)
    row.key, row.last4, row.created_at, row.last_used_at = raw, raw[-4:], datetime.utcnow(), None
    return row.last4


def remove_key(session, username: str, provider: str) -> bool:
    from .models import AiKey
    return bool(session.execute(delete(AiKey).where(AiKey.owner_username == username,
                                                    AiKey.provider == provider)).rowcount)


def remove_keys_of(session, username: str) -> None:
    from .models import AiKey
    session.execute(delete(AiKey).where(AiKey.owner_username == username))


def key_hints(session, username: str) -> dict[str, str]:
    """{provider: last four characters} of the person's saved keys."""
    from .models import AiKey
    return {row.provider: row.last4 for row in
            session.scalars(select(AiKey).where(AiKey.owner_username == username))}


def key_hint(session, username: str, provider: str) -> str:
    return key_hints(session, username).get(provider, "")


def key_for_call(session, username: str, provider: str) -> str:
    """The key itself, for a call in its owner's own conversation: only
    ai_agent.run_turn and the check after saving ask for it."""
    from .models import AiKey
    row = session.scalar(select(AiKey).where(AiKey.owner_username == username, AiKey.provider == provider))
    if row is None:
        return ""
    row.last_used_at = datetime.utcnow()
    return row.key or ""
