"""The model, as one stream of events whatever answers it.

    stream(messages, tools) yields, in order:
        {"type": "text", "delta": "..."}            the reply as it is written
        {"type": "tool_call", "id", "name", "arguments": {...}}   once each call is complete
        {"type": "usage", "input": n, "output": n}  when the server says
    and raises ProviderError with words for the person when it can't.
    models() lists the models the server offers (to check it answers).

Messages and tools come in OpenAI's Chat Completions shape (ai_agent.py);
each adapter turns them into its own.

OpenAIProvider: OpenAI's Chat Completions, which most providers speak
(OpenAI, Gemini, xAI, OpenRouter, DeepSeek, Qwen, Kimi, GLM, Doubao,
MiniMax, and any OpenAI-compatible server).
LocalProvider: the same, on this computer or the lab network
(Ollama, LM Studio, vLLM, SGLang, llama.cpp), checked on every call.
AnthropicProvider: Anthropic's Messages API.
ScriptedProvider: replies given in advance, for tests and the demo.

Standard library only. Redirects are refused, so a key is never carried to
an address it wasn't meant for (ai_settings.check_destination).
"""
from __future__ import annotations

import ipaddress
import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request

from . import ai_settings as settings

READ_TIMEOUT = 180
THINK = re.compile(r"<think>.*?</think>\s*", re.S)
ANTHROPIC_VERSION = "2023-06-01"
MAX_TOKENS = 8192


class ProviderError(Exception):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None     # urllib then raises the 3xx as an HTTPError


_opener = urllib.request.build_opener(_NoRedirect)


def _open(req, timeout):
    """Every call to a model goes through here (tests replace it)."""
    _refuse_the_server_itself(req.full_url)
    return _opener.open(req, timeout=timeout)


def _refuse_the_server_itself(url: str) -> None:
    """A lab server calls a model in the lab for whoever chose it, so it
    doesn't call its own loopback, or the link-local addresses where a
    cloud's metadata service answers: those reach what only the server
    should. (The address checks in ai_settings are the lab's policy, and
    also judge a model the person's own computer calls, where 127.0.0.1 is
    their Ollama; the desktop app's own calls are let through here too.)"""
    from flask import current_app, has_app_context
    if has_app_context() and current_app.config.get("LOCAL_SETUP"):
        return
    host = urllib.parse.urlsplit(url).hostname or ""
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError):
        return              # not reached either; the call says so
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if ip.version == 6 and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast:
            raise urllib.error.URLError("that is this server itself: on a lab server, run the model on another computer in the lab")  # noqa: E501


def _detail(e: urllib.error.HTTPError) -> str:
    try:
        body = json.loads(e.read().decode() or "{}")
    except (ValueError, OSError):
        return ""
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, dict):
        return str(err.get("message") or err.get("type") or "")
    return str(err or (body.get("message") if isinstance(body, dict) else "") or "")


def _http_error(e: urllib.error.HTTPError, who: str, model: str) -> ProviderError:
    detail = _detail(e)
    said = f": {detail}" if detail else "."
    if e.code in (401, 403):
        why = f"{e.code}: {detail}" if detail else str(e.code)
        return ProviderError(f"{who} refused the key ({why}). Check it in Settings → AI panel.")
    if e.code == 404 and ("model" in detail.lower() or not detail):
        return ProviderError(f"{who} has no model “{model}”{said}")
    if e.code == 429:
        return ProviderError(f"{who} says too many requests, or the account is out of credit (429){said}")
    if 300 <= e.code < 400:
        return ProviderError(f"{who} sent the call elsewhere ({e.code}); BioManager doesn't follow, so the key "
                             "stays where it was meant to go. Check the address.")
    return ProviderError(f"{who} answered {e.code}{said}")


def _sse(response):
    """The data of each server-sent event, as JSON."""
    for raw in response:
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            return
        try:
            yield json.loads(data)
        except ValueError:
            continue


class OpenAIProvider:
    name = "openai"

    def __init__(self, base_url: str, model: str, key: str = "", label: str = "The model's server",
                 effort: str = "", effort_style: str = ""):
        self.base_url = (base_url or "").rstrip("/")
        self.model = model
        self.key = key
        self.label = label
        self.effort, self.effort_style = effort, effort_style

    def check(self) -> None:
        """Before every call (LocalProvider: the address is still local)."""

    def _headers(self, stream: bool) -> dict:
        h = {"Content-Type": "application/json", "Authorization": f"Bearer {self.key or 'local'}"}
        if stream:
            h["Accept"] = "text/event-stream"
        return h

    def _unreachable(self, e) -> ProviderError:
        return ProviderError(f"Can't reach {self.base_url} ({getattr(e, 'reason', e)}).")

    def _post(self, path: str, body: dict):
        self.check()
        req = urllib.request.Request(f"{self.base_url}/{path}", data=json.dumps(body).encode(), method="POST",
                                     headers=self._headers(True))
        try:
            return _open(req, READ_TIMEOUT)
        except urllib.error.HTTPError as e:
            raise _http_error(e, self.label, self.model) from None
        except (urllib.error.URLError, OSError) as e:
            raise self._unreachable(e) from None

    def models(self) -> list[str]:
        self.check()
        req = urllib.request.Request(f"{self.base_url}/models", headers=self._headers(False))
        try:
            with _open(req, 15) as r:
                data = json.loads(r.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            raise _http_error(e, self.label, self.model) from None
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise self._unreachable(e) from None
        return [m.get("id", "") for m in data.get("data") or [] if isinstance(m, dict) and m.get("id")]

    def stream(self, messages: list[dict], tools: list[dict]):
        if not self.model:
            raise ProviderError("Choose a model in Settings → AI panel first.")
        body = {"model": self.model, "messages": messages, "stream": True,
                "stream_options": {"include_usage": True}}
        if self.effort and self.effort_style == "reasoning_effort":
            body["reasoning_effort"] = self.effort
        elif self.effort and self.effort_style == "reasoning":         # OpenRouter's own
            body["reasoning"] = {"effort": self.effort}
        if tools:
            body["tools"] = tools
        try:
            response = self._post("chat/completions", body)
        except ProviderError as e:
            if "stream_options" not in str(e):
                raise
            body.pop("stream_options")      # a server that doesn't know it: ask without
            response = self._post("chat/completions", body)
        calls: dict[int, dict] = {}
        with response as r:
            for chunk in _sse(r):
                if chunk.get("error"):
                    err = chunk["error"]
                    raise ProviderError(str(err.get("message") if isinstance(err, dict) else err))
                if chunk.get("usage"):
                    u = chunk["usage"]
                    yield {"type": "usage", "input": u.get("prompt_tokens") or 0,
                           "output": u.get("completion_tokens") or 0}
                for choice in chunk.get("choices") or []:
                    delta = choice.get("delta") or {}
                    if delta.get("content"):
                        yield {"type": "text", "delta": delta["content"]}
                    for tc in delta.get("tool_calls") or []:
                        slot = calls.setdefault(tc.get("index", len(calls)), {"id": "", "name": "", "arguments": ""})
                        slot["id"] = tc.get("id") or slot["id"]
                        fn = tc.get("function") or {}
                        slot["name"] = fn.get("name") or slot["name"]
                        slot["arguments"] += fn.get("arguments") or ""
        for i, c in sorted(calls.items()):
            if c["name"]:
                yield _tool_call(c["id"] or f"call_{i}", c["name"], c["arguments"])


class LocalProvider(OpenAIProvider):
    name = "local"

    def __init__(self, base_url: str, model: str, key: str = ""):
        super().__init__(base_url, model, key, "The model's server")

    def check(self) -> None:
        settings.check_local(self.base_url)

    def _unreachable(self, e) -> ProviderError:
        return ProviderError(f"Can't reach the model at {self.base_url} ({getattr(e, 'reason', e)}). Is Ollama, "
                             "LM Studio or your model server running?")


def _tool_call(call_id: str, name: str, arguments: str) -> dict:
    try:
        args = json.loads(arguments or "{}")
    except ValueError:
        args = {"_unreadable": arguments[:500]}
    return {"type": "tool_call", "id": call_id, "name": name, "arguments": args if isinstance(args, dict) else {}}


_ID_CHARS = re.compile(r"[^A-Za-z0-9_-]")


def anthropic_request(messages: list[dict], tools: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    """OpenAI-shaped messages and tools as the Messages API takes them:
    (system blocks, messages, tools). Turns alternate, so a tool's result
    and the person's next words share one user turn."""
    system: list[dict] = []
    out: list[dict] = []

    def add(role: str, block: dict):
        if out and out[-1]["role"] == role:
            out[-1]["content"].append(block)
        else:
            out.append({"role": role, "content": [block]})

    for m in messages:
        role = m.get("role")
        if role == "system":
            if m.get("content"):
                system.append({"type": "text", "text": m["content"]})
        elif role == "assistant":
            if m.get("content"):
                add("assistant", {"type": "text", "text": m["content"]})
            for c in m.get("tool_calls") or []:
                fn = c.get("function") or {}
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except ValueError:
                    args = {}
                add("assistant", {"type": "tool_use", "id": _ID_CHARS.sub("_", c.get("id") or "call"),
                                  "name": fn.get("name", ""), "input": args if isinstance(args, dict) else {}})
            if not m.get("content") and not m.get("tool_calls"):
                add("assistant", {"type": "text", "text": "(no reply)"})
        elif role == "tool":
            add("user", {"type": "tool_result", "tool_use_id": _ID_CHARS.sub("_", m.get("tool_call_id") or "call"),
                         "content": m.get("content") or ""})
        else:
            add("user", {"type": "text", "text": m.get("content") or ""})
    if system:
        system[-1]["cache_control"] = {"type": "ephemeral"}     # the instructions are the same each step
    specs = [{"name": t["function"]["name"], "description": t["function"].get("description", ""),
              "input_schema": t["function"].get("parameters") or {"type": "object", "properties": {}}}
             for t in tools if t.get("function")]
    if specs:
        specs[-1]["cache_control"] = {"type": "ephemeral"}
    return system, out, specs


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, base_url: str, model: str, key: str, label: str = "Anthropic", effort: str = ""):
        self.base_url = (base_url or "").rstrip("/")
        self.model = model
        self.key = key
        self.label = label
        self.effort = effort

    def _headers(self) -> dict:
        return {"Content-Type": "application/json", "x-api-key": self.key, "anthropic-version": ANTHROPIC_VERSION}

    def models(self) -> list[str]:
        req = urllib.request.Request(f"{self.base_url}/models?limit=100", headers=self._headers())
        try:
            with _open(req, 15) as r:
                data = json.loads(r.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            raise _http_error(e, self.label, self.model) from None
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise ProviderError(f"Can't reach {self.label} ({getattr(e, 'reason', e)}).") from None
        return [m.get("id", "") for m in data.get("data") or [] if isinstance(m, dict) and m.get("id")]

    def stream(self, messages: list[dict], tools: list[dict]):
        if not self.model:
            raise ProviderError("Choose a model in Settings → AI panel first.")
        system, msgs, specs = anthropic_request(messages, tools)
        body = {"model": self.model, "max_tokens": MAX_TOKENS, "messages": msgs, "stream": True}
        if self.effort:
            body["output_config"] = {"effort": self.effort}
        if system:
            body["system"] = system
        if specs:
            body["tools"] = specs
        req = urllib.request.Request(f"{self.base_url}/messages", data=json.dumps(body).encode(), method="POST",
                                     headers={**self._headers(), "Accept": "text/event-stream"})
        try:
            response = _open(req, READ_TIMEOUT)
        except urllib.error.HTTPError as e:
            raise _http_error(e, self.label, self.model) from None
        except (urllib.error.URLError, OSError) as e:
            raise ProviderError(f"Can't reach {self.label} ({getattr(e, 'reason', e)}).") from None
        blocks: dict[int, dict] = {}
        used_in = 0
        with response as r:
            for ev in _sse(r):
                kind = ev.get("type")
                if kind == "error":
                    err = ev.get("error") or {}
                    raise ProviderError(f"{self.label}: {err.get('message') or err.get('type') or 'error'}")
                if kind == "message_start":
                    u = (ev.get("message") or {}).get("usage") or {}
                    used_in = (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0) \
                        + (u.get("cache_creation_input_tokens") or 0)
                elif kind == "content_block_start":
                    block = ev.get("content_block") or {}
                    blocks[ev.get("index", 0)] = {"type": block.get("type"), "id": block.get("id", ""),
                                                  "name": block.get("name", ""), "json": ""}
                elif kind == "content_block_delta":
                    delta = ev.get("delta") or {}
                    slot = blocks.get(ev.get("index", 0))
                    if delta.get("type") == "text_delta" and delta.get("text"):
                        yield {"type": "text", "delta": delta["text"]}
                    elif delta.get("type") == "input_json_delta" and slot is not None:
                        slot["json"] += delta.get("partial_json") or ""
                elif kind == "content_block_stop":
                    slot = blocks.pop(ev.get("index", 0), None)
                    if slot and slot["type"] == "tool_use" and slot["name"]:
                        yield _tool_call(slot["id"] or "call", slot["name"], slot["json"])
                elif kind == "message_delta":
                    u = ev.get("usage") or {}
                    if u.get("output_tokens") is not None:
                        yield {"type": "usage", "input": used_in, "output": u.get("output_tokens") or 0}
                elif kind == "message_stop":
                    break


class ScriptedProvider:
    """Each call to stream() plays the next reply: a list of events as
    stream() yields them (text deltas and tool calls)."""
    name = "scripted"

    def __init__(self, replies: list[list[dict]]):
        self.replies = list(replies)
        self.seen: list[list[dict]] = []      # the messages each call was sent

    def stream(self, messages, tools):
        self.seen.append([dict(m) for m in messages])
        if not self.replies:
            yield {"type": "text", "delta": "(no more scripted replies)"}
            return
        yield from self.replies.pop(0)

    def models(self) -> list[str]:
        return ["scripted"]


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


def strip_thinking(text: str) -> str:
    return THINK.sub("", text or "")
