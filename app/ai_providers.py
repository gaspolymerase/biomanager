"""The model, as one stream of events whatever answers it.

    stream(messages, tools) yields, in order:
        {"type": "text", "delta": "..."}            the reply as it is written
        {"type": "tool_call", "id", "name", "arguments": {...}}   once each call is complete
        {"type": "usage", "input": n, "output": n}  when the server says
    and raises ProviderError with words for the person when it can't.

LocalProvider: an OpenAI-compatible server (Ollama, LM Studio, vLLM,
SGLang, llama.cpp) on this computer or the lab network, checked again on
every call (settings.check_local). Standard library only.
ScriptedProvider: replies given in advance, for tests and the demo.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

from . import ai_settings as settings

READ_TIMEOUT = 180
THINK = re.compile(r"<think>.*?</think>\s*", re.S)


class ProviderError(Exception):
    pass


class LocalProvider:
    name = "local"

    def __init__(self, base_url: str, model: str):
        self.base_url = (base_url or "").rstrip("/")
        self.model = model

    def _post(self, path: str, body: dict):
        settings.check_local(self.base_url)
        req = urllib.request.Request(f"{self.base_url}/{path}", data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "Accept": "text/event-stream",
                                              "Authorization": "Bearer local"})
        try:
            return urllib.request.urlopen(req, timeout=READ_TIMEOUT)
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                err = json.loads(e.read().decode() or "{}").get("error")
                detail = err.get("message") if isinstance(err, dict) else str(err or "")
            except (ValueError, AttributeError):
                pass
            if e.code == 404 and "model" in detail.lower():
                raise ProviderError(f"The model “{self.model}” isn't on {self.base_url}: {detail}") from None
            raise ProviderError(f"The model's server answered {e.code}" + (f": {detail}" if detail else ".")) from None
        except (urllib.error.URLError, OSError) as e:
            reason = getattr(e, "reason", e)
            raise ProviderError(f"Can't reach the model at {self.base_url} ({reason}). Is Ollama, LM Studio or "
                                "your model server running?") from None

    def models(self) -> list[str]:
        """The models the server offers (GET /models), to check it answers."""
        settings.check_local(self.base_url)
        try:
            with urllib.request.urlopen(f"{self.base_url}/models", timeout=10) as r:
                data = json.loads(r.read().decode() or "{}")
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise ProviderError(f"Can't reach the model at {self.base_url} ({getattr(e, 'reason', e)}).") from None
        return [m.get("id", "") for m in data.get("data") or [] if isinstance(m, dict) and m.get("id")]

    def stream(self, messages: list[dict], tools: list[dict]):
        if not self.model:
            raise ProviderError("Choose a model in the panel's settings first (the gear above the conversation).")
        body = {"model": self.model, "messages": messages, "stream": True,
                "stream_options": {"include_usage": True}}
        if tools:
            body["tools"] = tools
        calls: dict[int, dict] = {}
        with self._post("chat/completions", body) as r:
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except ValueError:
                    continue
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
            if not c["name"]:
                continue
            try:
                args = json.loads(c["arguments"] or "{}")
            except ValueError:
                args = {"_unreadable": c["arguments"][:500]}
            yield {"type": "tool_call", "id": c["id"] or f"call_{i}", "name": c["name"],
                   "arguments": args if isinstance(args, dict) else {}}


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


# For tests: a provider to use instead of the person's own (agent.provider_for).
override = None


def for_settings(model: dict):
    if override is not None:
        return override
    return LocalProvider(model.get("base_url", ""), model.get("model", ""))


def strip_thinking(text: str) -> str:
    return THINK.sub("", text or "")
