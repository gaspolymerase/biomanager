"""The person's AI models, kept on their own computer: the desktop app holds
them, and every call to a model goes out from it (app/ai_relay.py runs the
turns, here and for a lab server the window shows through the relay).

  accounts   a provider and what it needs: an API key (encrypted with this
             computer's secret, shown by its last four), an address, or for
             a CLI a folder of its own (CLAUDE_CONFIG_DIR, CODEX_HOME) signed
             in once in Terminal, so one computer can hold several accounts
             of one provider. A monthly limit (tokens) of the person's own.
  order      the fallback list: entries of an account and a model (and how
             hard it thinks). The first available one answers; when its
             account hits its own limit, or the provider says it is out of
             quota or credit or too many requests, the next takes over and
             the panel says so.
  usage      tokens per account per day, from each turn's `usage` steps.

Kept in ai-accounts.json in the desktop's data folder (paths.data_dir), never
in a lab's database, so never on a lab server nor in any copy of a lab. A
lab's server stores the conversations and checks what its lab allows
(ai_relay.regions_allowed); this computer's window only ever sees an
account's last four characters.

`handle()` answers /ai/local/… for both windows: the desktop's own (a Flask
route, ai_routes) and a lab server's through the relay, which answers these
itself instead of forwarding them.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from biofamily_ai import cli as ai_cli

from . import ai_settings, security
from .ai_providers import ProviderError

FILE = "ai-accounts.json"
CLI_HOMES = ai_cli.HOME_VARS     # the CLIs that take a folder per account
REST = timedelta(hours=1)        # an account out of quota is tried again after this
BALANCE_EVERY = 300              # seconds a balance is kept
_lock = threading.RLock()
_balances: dict[str, tuple[float, dict]] = {}

# What a provider or a CLI says when the account can't answer now: out of
# quota, out of credit, too many requests. Not a wrong key or model.
EXHAUSTED = re.compile(r"\b429\b|usage limit|rate.?limit|too many requests|out of credit|quota|insufficient"
                       r"|credit balance|limit reached|resource.?exhausted|billing|balance", re.I)


# ---------------------------------------------------------------- the file

def _path() -> Path:
    from .paths import data_dir
    return Path(data_dir()) / FILE


def load() -> dict:
    with _lock:
        try:
            data = json.loads(_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("accounts", [])
    data.setdefault("order", [])
    data.setdefault("usage", {})
    return data


def save(data: dict) -> None:
    with _lock:
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(path)


def _new_id(prefix: str) -> str:
    return prefix + secrets.token_hex(5)


def account(data: dict, account_id: str) -> dict | None:
    return next((a for a in data["accounts"] if a.get("id") == account_id), None)


def key_of(acct: dict) -> str:
    return security.decrypt_text(acct.get("key") or "") or ""


# ---------------------------------------------------------------- accounts

def add_account(provider: str, key: str = "", base_url: str = "", label: str = "", own_folder: bool = False,
                monthly_limit: int = 0) -> dict:
    """A new account (its key encrypted); returns it. own_folder: a CLI
    account in a folder of its own, beside the CLI's usual sign-in."""
    if provider not in ai_settings.PROVIDERS:
        raise ValueError("Choose a provider.")
    info = ai_settings.PROVIDERS[provider]
    key = "".join((key or "").split())
    if ai_settings.needs_key(provider) and not key:
        raise ValueError("Paste the API key for this account.")
    if key and (len(key) < 8 or len(key) > 400):
        raise ValueError("That doesn't look like an API key: copy it again from the provider's page.")
    base_url = (base_url or "").strip().rstrip("/")[:300]
    if info["base_urls"] and base_url not in info["base_urls"]:
        base_url = info["base_urls"][0]
    if provider == "local" and not base_url:
        base_url = ai_settings.DEFAULT["base_url"]
    acct = {"id": _new_id("acc_"), "provider": provider, "label": (label or "").strip()[:60],
            "key": security.encrypt_text(key) if key else "", "last4": key[-4:] if key else "",
            "base_url": base_url, "config_dir": "", "monthly_limit": max(0, int(monthly_limit or 0)),
            "created": datetime.now().isoformat(timespec="seconds")}
    if ai_settings.is_cli(provider) and own_folder:
        if provider not in CLI_HOMES:
            raise ValueError(f"{info['label'].split(' (')[0]} keeps one account per computer.")
        from .paths import data_dir
        folder = Path(data_dir()) / "ai-cli" / acct["id"]
        folder.mkdir(parents=True, exist_ok=True)
        os.chmod(folder, 0o700)
        acct["config_dir"] = str(folder)
    with _lock:
        data = load()
        data["accounts"].append(acct)
        save(data)
    return acct


def update_account(account_id: str, **fields) -> dict:
    with _lock:
        data = load()
        acct = account(data, account_id)
        if acct is None:
            raise ValueError("There is no such account.")
        if "label" in fields:
            acct["label"] = str(fields["label"] or "").strip()[:60]
        if "monthly_limit" in fields:
            acct["monthly_limit"] = max(0, int(fields["monthly_limit"] or 0))
        if fields.get("key"):
            key = "".join(str(fields["key"]).split())
            acct["key"], acct["last4"] = security.encrypt_text(key), key[-4:]
            acct.pop("exhausted_until", None)
        if fields.get("rested"):
            acct.pop("exhausted_until", None)
            acct.pop("exhausted_reason", None)
        save(data)
        return acct


def remove_account(account_id: str) -> None:
    with _lock:
        data = load()
        acct = account(data, account_id)
        data["accounts"] = [a for a in data["accounts"] if a.get("id") != account_id]
        data["order"] = [e for e in data["order"] if e.get("account") != account_id]
        data["usage"].pop(account_id, None)
        save(data)
    if acct and acct.get("config_dir"):
        import shutil
        shutil.rmtree(acct["config_dir"], ignore_errors=True)


# ---------------------------------------------------------------- the order

def add_entry(account_id: str, model: str = "", effort: str = "", first: bool = False) -> dict:
    with _lock:
        data = load()
        acct = account(data, account_id)
        if acct is None:
            raise ValueError("There is no such account.")
        entry = {"id": _new_id("ent_"), "account": account_id, "model": (model or "").strip()[:120],
                 "effort": effort if effort in ai_settings.EFFORTS and ai_settings.takes_effort(acct["provider"]) else ""}
        data["order"].insert(0, entry) if first else data["order"].append(entry)
        save(data)
        return entry


def set_order(entry_ids: list[str]) -> None:
    """The entries in this order (those left out are removed)."""
    with _lock:
        data = load()
        by_id = {e["id"]: e for e in data["order"]}
        data["order"] = [by_id[i] for i in entry_ids if i in by_id]
        save(data)


def update_entry(entry_id: str, model: str | None = None, effort: str | None = None, first: bool = False) -> dict:
    with _lock:
        data = load()
        entry = next((e for e in data["order"] if e["id"] == entry_id), None)
        if entry is None:
            raise ValueError("There is no such model in your list.")
        acct = account(data, entry["account"]) or {}
        if model is not None:
            entry["model"] = model.strip()[:120]
        if effort is not None:
            entry["effort"] = effort if effort in ai_settings.EFFORTS and ai_settings.takes_effort(acct.get("provider", "")) else ""
        if first:
            data["order"] = [entry] + [e for e in data["order"] if e is not entry]
        save(data)
        return entry


def model_of(acct: dict, entry: dict) -> dict:
    """The entry as ai_providers.for_settings and ai_settings.destination take it."""
    return {"provider": acct["provider"], "base_url": acct.get("base_url", ""), "model": entry.get("model", ""),
            "effort": entry.get("effort", "")}


def region_of(acct: dict) -> str:
    return ai_settings.destination(model_of(acct, {}))["region"]


# ---------------------------------------------------------------- usage

def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def add_usage(account_id: str, input_tokens: int, output_tokens: int) -> None:
    with _lock:
        data = load()
        if account(data, account_id) is None:
            return
        day = data["usage"].setdefault(account_id, {}).setdefault(_today(), {"input": 0, "output": 0})
        day["input"] += max(0, int(input_tokens or 0))
        day["output"] += max(0, int(output_tokens or 0))
        # Days older than 13 months are let go.
        cutoff = (datetime.now() - timedelta(days=400)).strftime("%Y-%m-%d")
        data["usage"][account_id] = {d: v for d, v in data["usage"][account_id].items() if d >= cutoff}
        save(data)


def usage_of(data: dict, account_id: str) -> dict:
    days = data["usage"].get(account_id) or {}
    today, month = _today(), _today()[:7]
    total = lambda pick: sum(v.get("input", 0) + v.get("output", 0) for d, v in days.items() if pick(d))  # noqa: E731
    return {"today": total(lambda d: d == today), "month": total(lambda d: d.startswith(month)),
            "days": {d: v for d, v in sorted(days.items())[-31:]}}


def mark_exhausted(account_id: str, reason: str) -> None:
    with _lock:
        data = load()
        acct = account(data, account_id)
        if acct is not None:
            acct["exhausted_until"] = (datetime.now() + REST).isoformat(timespec="seconds")
            acct["exhausted_reason"] = reason[:300]
            save(data)


def exhausted(error: Exception | str) -> bool:
    """Whether a model's error means its account can't answer now (another may)."""
    return bool(EXHAUSTED.search(str(error)))


# ---------------------------------------------------------------- what can answer

def why_not(data: dict, acct: dict, regions: set[str] | None, clis: dict | None = None) -> str:
    """Why this account can't answer now, in a few words; "" when it can."""
    from .i18n import gettext
    needed = ai_settings.needed_regions(acct["provider"], acct.get("base_url", ""))
    if regions is not None and not needed <= regions:
        return gettext("needs an admin's approval")
    if ai_settings.needs_key(acct["provider"]) and not acct.get("key"):
        return gettext("no key")
    if ai_settings.is_cli(acct["provider"]):
        found = (clis or {}).get(acct["id"]) or {}
        if found and not found.get("installed"):
            return gettext("not installed")
        if found and found.get("signed_in") is False:
            return gettext("not signed in")
    limit = int(acct.get("monthly_limit") or 0)
    if limit and usage_of(data, acct["id"])["month"] >= limit:
        return gettext("its monthly limit is used up")
    until = acct.get("exhausted_until")
    if until and until > datetime.now().isoformat(timespec="seconds"):
        return gettext("out of quota until %(time)s", time=until[11:16])
    return ""


def label_of(acct: dict, entry: dict | None = None) -> str:
    name = ai_settings.PROVIDERS.get(acct["provider"], {}).get("label", acct["provider"]).split(" (")[0]
    if acct.get("label"):
        name = f"{name} · {acct['label']}"
    model = (entry or {}).get("model") or ""
    return f"{name} ({model})" if model else name


def cli_status(acct: dict) -> dict:
    return ai_cli.status(acct["provider"], acct.get("config_dir", ""))


def candidates(regions: set[str] | None) -> list[tuple[dict, dict, str]]:
    """(entry, account, why it can't answer: "" if it can), in the person's order."""
    data = load()
    clis = {a["id"]: cli_status(a) for a in data["accounts"] if ai_settings.is_cli(a["provider"])}
    out = []
    for entry in data["order"]:
        acct = account(data, entry.get("account", ""))
        if acct is not None:
            out.append((entry, acct, why_not(data, acct, regions, clis)))
    return out


def choice(regions: set[str] | None) -> dict:
    """The first that can answer, as the server is told before a turn
    (provider, region, model; no key): {} when none can."""
    for entry, acct, why in candidates(regions):
        if not why:
            return {"provider": acct["provider"], "region": region_of(acct), "model": entry.get("model", ""),
                    "label": label_of(acct, entry)}
    return {}


# ---------------------------------------------------------------- balances

def balance(acct: dict) -> dict | None:
    """What is left on the account, where the provider says (DeepSeek, Kimi,
    OpenRouter): {"amount", "currency"}; None elsewhere or when it can't tell."""
    provider = acct["provider"]
    if provider not in ("deepseek", "kimi", "openrouter") or not acct.get("key"):
        return None
    hit = _balances.get(acct["id"])
    if hit and time.monotonic() - hit[0] < BALANCE_EVERY:
        return hit[1]
    import urllib.request
    from . import ai_providers
    base = acct.get("base_url") or ai_settings.PROVIDERS[provider]["base_urls"][0]
    url = {"deepseek": "https://api.deepseek.com/user/balance", "kimi": base.rstrip("/") + "/users/me/balance",
           "openrouter": "https://openrouter.ai/api/v1/credits"}[provider]
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key_of(acct)}", "Accept": "application/json"})
    out = None
    try:
        with ai_providers._open(req, 10) as r:
            body = json.loads(r.read().decode() or "{}")
        if provider == "deepseek":
            info = (body.get("balance_infos") or [{}])[0]
            out = {"amount": float(info.get("total_balance") or 0), "currency": info.get("currency") or "CNY"}
        elif provider == "kimi":
            out = {"amount": float((body.get("data") or {}).get("available_balance") or 0),
                   "currency": "CNY" if ".cn" in base else "USD"}
        else:
            d = body.get("data") or {}
            out = {"amount": round(float(d.get("total_credits") or 0) - float(d.get("total_usage") or 0), 2),
                   "currency": "USD"}
    except (OSError, ValueError, TypeError, AttributeError, IndexError):
        out = None
    _balances[acct["id"]] = (time.monotonic(), out)
    return out


# ---------------------------------------------------------------- for the window

def view(regions: set[str] | None, with_balance: bool = True) -> dict:
    """Everything the window shows: accounts (no key: its last four), their
    usage, the order with why each can't answer, this computer's CLIs."""
    data = load()
    clis = {a["id"]: cli_status(a) for a in data["accounts"] if ai_settings.is_cli(a["provider"])}
    accounts = []
    for a in data["accounts"]:
        info = ai_settings.PROVIDERS.get(a["provider"], {})
        found = clis.get(a["id"]) or {}
        row = {k: a.get(k, "") for k in ("id", "provider", "label", "last4", "base_url", "config_dir",
                                         "monthly_limit", "exhausted_until", "exhausted_reason")}
        row.update(name=info.get("label", a["provider"]), region=region_of(a), usage=usage_of(data, a["id"]),
                   why=why_not(data, a, regions, clis), destination=ai_settings.destination(model_of(a, {}))["text"],
                   destination_short=ai_settings.destination(model_of(a, {}))["short"],
                   # The lab's approval is what it waits for: an admin is pointed to the lab's own choice.
                   needs_approval=regions is not None
                   and not ai_settings.needed_regions(a["provider"], a.get("base_url", "")) <= regions,
                   balance=balance(a) if with_balance else None)
        if ai_settings.is_cli(a["provider"]):
            row["cli"] = {k: found.get(k) for k in ("installed", "version", "signed_in")}
            row["sign_in"] = sign_in_command(a)
        accounts.append(row)
    by_id = {a["id"]: a for a in accounts}
    order = []
    for e in data["order"]:
        a = by_id.get(e.get("account", ""))
        if a is None:
            continue
        order.append({**e, "label": label_of(account(data, a["id"]), e), "provider": a["provider"], "why": a["why"],
                      "needs_approval": a["needs_approval"],
                      "efforts": list(ai_settings.EFFORTS) if ai_settings.takes_effort(a["provider"]) else [],
                      "destination": a["destination"], "destination_short": a["destination_short"],
                      "has_auto": ai_settings.has_auto(a["provider"]),
                      "auto_model": ai_settings.auto_model(a["provider"])})
    first = next((o for o in order if not o["why"]), None)
    return {"accounts": accounts, "order": order, "first": first, "ready": first is not None,
            "clis": {name: ai_cli.status(name) for name in ai_cli.CLIS}}


def sign_in_command(acct: dict) -> str:
    """What to run in Terminal to sign this CLI account in, once."""
    info = ai_cli.CLIS.get(acct["provider"]) or {}
    var = CLI_HOMES.get(acct["provider"])
    if var and acct.get("config_dir"):
        return f"{var}=\"{acct['config_dir']}\" {info.get('sign_in', '')}"
    return info.get("sign_in", "")


def check(acct: dict, model: str = "") -> dict:
    """Whether the account answers: {"reachable", "models", "message"}."""
    from .i18n import gettext
    if ai_settings.is_cli(acct["provider"]):
        ai_cli._status_cache.clear()
        found = cli_status(acct)
        info = ai_cli.CLIS[acct["provider"]]
        if not found["installed"]:
            return {"reachable": False, "models": [], "message": gettext("%(cli)s isn't installed on this computer. Install it (%(how)s), sign in (%(sign_in)s), then check again.",  # noqa: E501
                                                                          cli=info["label"], how=info["install"], sign_in=sign_in_command(acct))}
        if found.get("signed_in") is False:
            return {"reachable": False, "models": [], "message": gettext("%(cli)s isn't signed in on this computer. Sign in (%(sign_in)s), then check again.",  # noqa: E501
                                                                          cli=info["label"], sign_in=sign_in_command(acct))}
        return {"reachable": True, "models": ai_settings.CLI_MODELS.get(acct["provider"], []),
                "message": gettext("Found %(version)s. It answers as you are signed in to it; if it isn't, the panel says so.",  # noqa: E501
                                   version=found["version"] or info["label"])}
    from . import ai_providers
    try:
        models = ai_providers.for_settings(model_of(acct, {"model": model}), key_of(acct)).models()
    except ProviderError as e:
        return {"reachable": False, "models": [], "message": str(e)}
    return {"reachable": True, "models": sorted(models)[:300], "message": ""}


# ---------------------------------------------------------------- /ai/local/…

def handle(method: str, path: str, body: dict | None, regions: set[str] | None) -> tuple[int, dict]:
    """/ai/local/<path>: (status, JSON) for the window. `regions`: what the
    lab allows (None: not known here)."""
    body = body or {}
    path = path.strip("/")
    try:
        if method == "GET" and path == "state":
            return 200, view(regions)
        if method == "POST" and path == "accounts":
            acct = add_account(str(body.get("provider") or ""), str(body.get("key") or ""),
                               str(body.get("base_url") or ""), str(body.get("label") or ""),
                               bool(body.get("own_folder")), int(body.get("monthly_limit") or 0))
            entry = add_entry(acct["id"], str(body.get("model") or ""), str(body.get("effort") or ""),
                              first=body.get("first", True) is not False)
            result = check(acct, entry["model"])
            if result["reachable"] and not entry["model"] and result["models"] and not ai_settings.is_cli(acct["provider"]):
                want = ai_settings.PROVIDERS[acct["provider"]]["placeholder"]
                picked = want if want in result["models"] else result["models"][0]
                update_entry(entry["id"], model=picked)
                result["picked"] = picked
            return 200, {**result, "account": acct["id"], "entry": entry["id"], "state": view(regions, False)}
        m = re.fullmatch(r"accounts/(acc_[0-9a-f]+)(/remove|/check)?", path)
        if m and method == "POST":
            if m.group(2) == "/remove":
                remove_account(m.group(1))
                return 200, {"state": view(regions, False)}
            if m.group(2) == "/check":
                acct = account(load(), m.group(1))
                if acct is None:
                    return 404, {"error": "There is no such account."}
                update_account(acct["id"], rested=True)
                return 200, {**check(acct), "state": view(regions, False)}
            update_account(m.group(1), **{k: body[k] for k in ("label", "monthly_limit", "key") if k in body})
            return 200, {"state": view(regions, False)}
        if method == "POST" and path == "order":
            ids = body.get("entries")
            if isinstance(ids, list):
                set_order([str(i) for i in ids])
            return 200, {"state": view(regions, False)}
        if method == "POST" and path == "entries":
            entry = add_entry(str(body.get("account") or ""), str(body.get("model") or ""), str(body.get("effort") or ""),
                              first=bool(body.get("first")))
            return 200, {"entry": entry["id"], "state": view(regions, False)}
        m = re.fullmatch(r"entries/(ent_[0-9a-f]+)", path)
        if m and method == "POST":
            update_entry(m.group(1), model=str(body["model"]) if "model" in body else None,
                         effort=str(body["effort"]) if "effort" in body else None, first=bool(body.get("first")))
            return 200, {"state": view(regions, False)}
        m = re.fullmatch(r"entries/(ent_[0-9a-f]+)/models", path)
        if m and method == "GET":
            data = load()
            entry = next((e for e in data["order"] if e["id"] == m.group(1)), None)
            acct = account(data, entry["account"]) if entry else None
            if acct is None:
                return 404, {"error": "There is no such model in your list."}
            if ai_settings.is_cli(acct["provider"]):
                return 200, {"models": ai_settings.CLI_MODELS.get(acct["provider"], []), "message": ""}
            result = check(acct, entry.get("model", ""))
            return 200, {"models": result["models"], "message": result["message"]}
    except (ValueError, TypeError) as e:
        return 400, {"error": str(e)}
    return 404, {"error": "Not found."}
