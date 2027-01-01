"""The AI panel on a person's own API key (app/ai_settings.py, app/ai_providers.py):
the key is kept encrypted and never shown again, goes only to its provider's
own address, is its owner's alone, and an admin can only remove them all; the
lab chooses whether models outside it are allowed; each adapter reads its
provider's stream."""
from __future__ import annotations

import io
import json
import urllib.error
from unittest import mock

from tests.base import AppTestCase, client_for, execute, make_user, one, uniq, user_id

from app import api
from app import ai_agent as agent, ai_providers as providers, ai_settings, devices
from biofamily_ai import providers as shared_providers   # where every call to a model goes out
from app.models import AiKey, EncryptedText

KEY = "sk-ant-test-0123456789abcdefWXYZ"


def sse(events, named=False):
    """A recorded stream, as the provider sends it."""
    lines = []
    for e in events:
        if named:
            lines.append(f"event: {e.get('type', '')}")
        lines.append(f"data: {json.dumps(e)}\n")
    if not named:
        lines.append("data: [DONE]\n")
    return io.BytesIO(("\n".join(lines) + "\n").encode())


class Calls:
    """Stands in for every call to a provider: records each request and
    answers with the next prepared response."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []

    def __call__(self, req, timeout):
        self.requests.append(req)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def header(self, i, name):
        return dict((k.lower(), v) for k, v in self.requests[i].header_items()).get(name.lower())

    def body(self, i):
        return json.loads(self.requests[i].data.decode())


def models_answer(*names):
    return io.BytesIO(json.dumps({"data": [{"id": n} for n in names]}).encode())


def http_error(code, message):
    return urllib.error.HTTPError("https://x", code, "err", {}, io.BytesIO(json.dumps(
        {"error": {"message": message}}).encode()))


class KeysBase(AppTestCase):
    ON_THE_DESKTOP = True       # keys are kept on the person's own computer: the desktop app's window
    def setUp(self):
        super().setUp()
        api.rate.reset()
        execute("delete from app_settings where key in ('ai_panel', 'ai_models')")
        execute("insert into app_settings (key, value) values ('ai_panel', 'on')")
        execute("delete from ai_keys")
        self.addCleanup(execute, "delete from app_settings where key in ('ai_panel', 'ai_models')")
        self.addCleanup(execute, "delete from ai_keys")
        runs = mock.patch.object(agent, "start", side_effect=lambda *a: agent.run_turn(*a))
        runs.start()
        self.addCleanup(runs.stop)
        # Keys are kept on the person's own computer: the desktop app's own window
        # (a lab's server refuses them: tests/test_ai_relay.py).
        here = mock.patch.object(devices, "on_this_computer", return_value=self.ON_THE_DESKTOP)
        here.start()
        self.addCleanup(here.stop)

    def allow_any(self):
        execute("insert into app_settings (key, value) values ('ai_models', 'any')")

    def calls(self, *answers):
        fake = Calls(*answers)
        patch = mock.patch.object(shared_providers, "_open", side_effect=fake)
        patch.start()
        self.addCleanup(patch.stop)
        return fake

    def save(self, client, provider="anthropic", model="claude-sonnet-5-5", key=KEY, base_url="", **extra):
        body = {"provider": provider, "model": model, "base_url": base_url, **extra}
        if key:
            body["key"] = key
        return client.post("/ai/settings", json=body)


class TheKey(KeysBase):
    def test_kept_encrypted_and_never_shown_again(self):
        self.allow_any()
        fake = self.calls(models_answer("claude-sonnet-5-5", "claude-haiku-5-5"))
        r = self.save(self.m)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        out = r.get_json()
        self.assertTrue(out["reachable"])
        self.assertEqual(out["models"], ["claude-sonnet-5-5", "claude-haiku-5-5"])
        self.assertEqual(out["model"]["key_last4"], "WXYZ")
        self.assertNotIn(KEY, r.get_data(as_text=True))
        # The check went to Anthropic's own address with the key.
        self.assertEqual(fake.requests[0].full_url, "https://api.anthropic.com/v1/models?limit=100")
        self.assertEqual(fake.header(0, "x-api-key"), KEY)
        # In the database only as cipher text, and blanked in every lab copy.
        stored = one("select key from ai_keys where owner_username=?", self.member)
        self.assertNotIn(KEY, stored)
        self.assertNotIn("WXYZ", stored)
        self.assertIsInstance(AiKey.__table__.c.key.type, EncryptedText)
        # Nowhere a browser can read it.
        for page in (self.m.get("/ai/state").get_data(as_text=True), self.get_ok(self.m, "/settings")):
            self.assertNotIn(KEY, page)
        self.assertIn("WXYZ", self.get_ok(self.m, "/settings"))

    def test_its_owners_alone(self):
        self.allow_any()
        self.calls(models_answer("claude-sonnet-5-5"))
        self.save(self.m)
        # Someone else choosing Anthropic gets no key, and their turn says so.
        out = self.save(self.o, key="").get_json()
        self.assertFalse(out["reachable"])
        self.assertEqual(out["model"]["key_last4"], "")
        self.assertIn("Add your API key", out["message"])
        self.assertFalse(self.o.get("/ai/state").get_json()["model"]["ready"])
        conv = self.o.post("/ai/conversations").get_json()["conversation"]
        self.o.post(f"/ai/conversations/{conv['id']}/messages", json={"text": "hi"})
        events = self.o.get(f"/ai/conversations/{conv['id']}/events?since=0").get_json()["events"]
        self.assertIn("Add your API key", next(e for e in events if e["kind"] == "error")["message"])

    def test_replaced_and_removed(self):
        self.allow_any()
        self.calls(models_answer("x"), models_answer("x"))
        self.save(self.m)
        self.save(self.m, key="sk-ant-second-key-9999")
        self.assertEqual(one("select count(*) from ai_keys where owner_username=?", self.member), 1)
        self.assertEqual(one("select last4 from ai_keys where owner_username=?", self.member), "9999")
        out = self.m.post("/ai/keys/remove", json={"provider": "anthropic"}).get_json()
        self.assertTrue(out["removed"])
        self.assertFalse(out["model"]["ready"])
        self.assertEqual(one("select count(*) from ai_keys where owner_username=?", self.member), 0)

    def test_not_a_key(self):
        self.allow_any()
        r = self.save(self.m, key="abc")
        self.assertEqual(r.status_code, 400)
        self.assertIn("doesn't look like an API key", r.get_json()["error"])

    def test_an_admin_removes_them_all_and_can_read_none(self):
        self.allow_any()
        self.calls(models_answer("x"), models_answer("x"))
        self.save(self.m)
        self.save(self.o, provider="deepseek", model="deepseek-chat", key="sk-deepseek-abcdefgh1234")
        page = self.get_ok(self.a, "/settings")
        self.assertIn("2 keys are kept", page)
        self.assertNotIn(KEY, page)
        self.assertEqual(self.m.post("/ai/lab/remove-keys").status_code, 403)
        self.assertEqual(self.m.post("/ai/lab", json={"models": "local"}).status_code, 403)
        self.assertEqual(self.a.post("/ai/lab/remove-keys").get_json(), {"removed": 2})
        self.assertEqual(one("select count(*) from ai_keys"), 0)

    def test_gone_when_the_account_is_disabled(self):
        self.allow_any()
        self.calls(models_answer("x"))
        who = make_user(uniq("leaver"))
        self.save(client_for(who))
        self.assertEqual(one("select count(*) from ai_keys where owner_username=?", who), 1)
        self.a.post(f"/admin/users/{user_id(who)}/disable")
        self.assertEqual(one("select count(*) from ai_keys where owner_username=?", who), 0)

    def test_left_out_of_a_members_copy(self):
        from app import lab_copy
        self.assertIn("ai_keys", lab_copy.ADMIN_ONLY)


class WhereItGoes(KeysBase):
    def test_the_lab_allows_only_local_models_until_an_admin_says_otherwise(self):
        r = self.save(self.m)
        self.assertEqual(r.status_code, 400)
        self.assertIn("allows only models on this computer", r.get_json()["error"])
        self.assertIn("disabled", self.get_ok(self.m, "/settings").split('value="anthropic"')[1][:40])
        self.assertEqual(self.a.post("/ai/lab", json={"models": "any"}).get_json(), {"models": "any"})
        self.calls(models_answer("claude-sonnet-5-5"))
        self.assertEqual(self.save(self.m).status_code, 200)
        # Back to local only: a saved key is no longer used.
        self.a.post("/ai/lab", json={"models": "local"})
        conv = self.m.post("/ai/conversations").get_json()["conversation"]
        self.m.post(f"/ai/conversations/{conv['id']}/messages", json={"text": "hi"})
        events = self.m.get(f"/ai/conversations/{conv['id']}/events?since=0").get_json()["events"]
        self.assertIn("allows only models on this computer", next(e for e in events if e["kind"] == "error")["message"])

    def test_a_key_goes_only_to_its_providers_own_address(self):
        self.allow_any()
        r = self.save(self.m, base_url="https://evil.example.com/v1")
        self.assertEqual(r.status_code, 400)
        self.assertIn("only at its own address", r.get_json()["error"])
        # A provider's other region is its own too.
        self.calls(models_answer("qwen-plus"))
        r = self.save(self.m, provider="qwen", model="qwen-plus", key="sk-qwen-12345678",
                      base_url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))

    def test_another_server_over_https_unless_it_is_in_the_lab(self):
        from app.db import SessionLocal
        with SessionLocal() as s, mock.patch.object(ai_settings, "_private", return_value=False):
            with self.assertRaises(ai_settings.RemoteRefused):     # outside the lab, and the lab says local only
                ai_settings.check_destination(s, "other", "https://api.example.com/v1")
            self.allow_any()
            with self.assertRaisesRegex(ai_settings.RemoteRefused, "https"):
                ai_settings.check_destination(s, "other", "http://api.example.com/v1")
            ai_settings.check_destination(s, "other", "https://api.example.com/v1")
        execute("delete from app_settings where key='ai_models'")
        with SessionLocal() as s:       # a server in the lab is allowed even when the lab says local only
            ai_settings.check_destination(s, "other", "http://192.168.1.20:8000/v1")

    def test_redirects_are_not_followed(self):
        handler = providers._NoRedirect()
        self.assertIsNone(handler.redirect_request(None, None, 307, "", {}, "http://10.0.0.1/"))
        err = providers._http_error(http_error(302, ""), "DeepSeek", "x")
        self.assertIn("doesn't follow", str(err))

    def test_the_panel_says_where_it_goes(self):
        self.allow_any()
        self.calls(models_answer("deepseek-chat"))
        self.save(self.m, provider="deepseek", model="deepseek-chat", key="sk-deepseek-abcdefgh1234")
        model = self.m.get("/ai/state").get_json()["model"]
        self.assertTrue(model["ready"])
        self.assertEqual(model["destination"]["region"], "China")
        self.assertEqual(model["destination"]["text"], "Goes to DeepSeek (China)")
        self.assertEqual(ai_settings.destination(ai_settings.DEFAULT)["region"], "lab")


class Adapters(KeysBase):
    def test_openai_compatible_with_the_key_and_a_retry_without_usage(self):
        stream = sse([{"choices": [{"delta": {"content": "Hi"}}]},
                      {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "t1", "function": {
                          "name": "resolve", "arguments": '{"q": "88"}'}}]}}]}])
        fake = self.calls(http_error(400, "Unrecognized request argument: stream_options"), stream)
        p = providers.OpenAIProvider("https://api.deepseek.com/v1", "deepseek-chat", "sk-deep-1234", "DeepSeek")
        events = list(p.stream([{"role": "user", "content": "hi"}], []))
        self.assertEqual(fake.header(1, "Authorization"), "Bearer sk-deep-1234")
        self.assertIn("stream_options", fake.body(0))
        self.assertNotIn("stream_options", fake.body(1))
        self.assertEqual(events[0], {"type": "text", "delta": "Hi"})
        self.assertEqual(events[-1]["arguments"], {"q": "88"})

    def test_a_refused_key_is_said_plainly_and_never_repeated(self):
        self.calls(http_error(401, "Incorrect API key provided"))
        p = providers.OpenAIProvider("https://api.openai.com/v1", "gpt-5", "sk-secret-zzzz", "OpenAI")
        with self.assertRaises(providers.ProviderError) as e:
            list(p.stream([], []))
        self.assertIn("OpenAI refused the key", str(e.exception))
        self.assertIn("Settings → AI panel", str(e.exception))
        self.assertNotIn("sk-secret", str(e.exception))

    def test_anthropic_stream(self):
        events = [
            {"type": "message_start", "message": {"usage": {"input_tokens": 20, "cache_read_input_tokens": 5}}},
            {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Looking"}},
            {"type": "content_block_stop", "index": 0},
            {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "toolu_1",
                                                                          "name": "resolve", "input": {}}},
            {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": '{"q": "ca'}},
            {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": 'ge 88"}'}},
            {"type": "content_block_stop", "index": 1},
            {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 7}},
            {"type": "message_stop"},
        ]
        fake = self.calls(sse(events, named=True))
        p = providers.AnthropicProvider("https://api.anthropic.com/v1", "claude-sonnet-5-5", KEY)
        out = list(p.stream([{"role": "system", "content": "Be brief."}, {"role": "user", "content": "cage 88?"}],
                            [{"type": "function", "function": {"name": "resolve", "description": "Find",
                                                               "parameters": {"type": "object"}}}]))
        self.assertEqual(out, [{"type": "text", "delta": "Looking"},
                               {"type": "tool_call", "id": "toolu_1", "name": "resolve", "arguments": {"q": "cage 88"}},
                               {"type": "usage", "input": 25, "output": 7}])
        sent = fake.body(0)
        self.assertEqual(fake.requests[0].full_url, "https://api.anthropic.com/v1/messages")
        self.assertEqual(fake.header(0, "anthropic-version"), providers.ANTHROPIC_VERSION)
        self.assertEqual(sent["system"][0]["text"], "Be brief.")
        self.assertEqual(sent["tools"][0]["input_schema"], {"type": "object"})
        self.assertEqual(sent["messages"], [{"role": "user", "content": [{"type": "text", "text": "cage 88?"}]}])

    def test_anthropic_error_event(self):
        self.calls(sse([{"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}], named=True))
        p = providers.AnthropicProvider("https://api.anthropic.com/v1", "claude-sonnet-5-5", KEY)
        with self.assertRaises(providers.ProviderError) as e:
            list(p.stream([{"role": "user", "content": "x"}], []))
        self.assertIn("Overloaded", str(e.exception))

    def test_a_conversation_in_anthropics_shape(self):
        system, msgs, _specs = providers.anthropic_request([
            {"role": "system", "content": "Rules."},
            {"role": "user", "content": "What is in cage 88?"},
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": "call:1", "type": "function", "function": {"name": "resolve", "arguments": '{"q": "88"}'}},
                {"id": "call:2", "type": "function", "function": {"name": "get", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "call:1", "content": "cage 4"},
            {"role": "tool", "tool_call_id": "call:2", "content": "two mice"},
            {"role": "assistant", "content": "Two mice."},
            {"role": "user", "content": "Thanks"},
        ], [])
        self.assertEqual(system[0]["cache_control"], {"type": "ephemeral"})
        self.assertEqual([m["role"] for m in msgs], ["user", "assistant", "user", "assistant", "user"])
        self.assertEqual([b["id"] for b in msgs[1]["content"]], ["call_1", "call_2"])
        self.assertEqual([b["tool_use_id"] for b in msgs[2]["content"]], ["call_1", "call_2"])
        self.assertEqual(msgs[1]["content"][0]["input"], {"q": "88"})

    def test_each_provider_has_its_adapter(self):
        for name, info in ai_settings.PROVIDERS.items():
            p = providers.for_settings({"provider": name, "base_url": (info["base_urls"] or ["http://127.0.0.1/v1"])[0],
                                        "model": "m"}, "k")
            want = {"anthropic": providers.AnthropicProvider, "local": providers.LocalProvider}.get(
                name, providers.OpenAIProvider)
            self.assertIs(type(p), want, name)
            for url in info["base_urls"]:
                self.assertTrue(url.startswith("https://"), url)


class ATurnOnAKey(KeysBase):
    def test_the_key_answers_and_is_never_in_the_conversation(self):
        self.allow_any()
        self.calls(models_answer("claude-sonnet-5-5"))
        self.save(self.m)
        reply = [
            {"type": "message_start", "message": {"usage": {"input_tokens": 9}}},
            {"type": "content_block_start", "index": 0, "content_block": {"type": "text"}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Nothing is due."}},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "usage": {"output_tokens": 4}},
            {"type": "message_stop"},
        ]
        fake = self.calls(sse(reply, named=True))
        conv = self.m.post("/ai/conversations").get_json()["conversation"]
        self.m.post(f"/ai/conversations/{conv['id']}/messages", json={"text": "What's due?"})
        out = self.m.get(f"/ai/conversations/{conv['id']}/events?since=0").get_json()
        self.assertEqual(out["events"][-1]["reason"], "done", out["events"])
        self.assertEqual("".join(e["delta"] for e in out["events"] if e["kind"] == "text"), "Nothing is due.")
        self.assertEqual(fake.header(0, "x-api-key"), KEY)
        self.assertGreater(len(fake.body(0)["tools"]), 5)
        self.assertNotIn(KEY, json.dumps(out))
        self.assertNotIn(KEY, json.dumps(self.m.get("/ai/state").get_json()))
        self.assertEqual(one("select count(*) from ai_messages m join ai_conversations c on c.id = m.conversation_id_fk "
                             "where c.id=? and m.content like ?", conv["id"], f"%{KEY}%"), 0)
        self.assertIsNotNone(one("select last_used_at from ai_keys where owner_username=?", self.member))


class AKeyForAServerInTheLab(KeysBase):
    """A model server on the lab network may ask for a key (vLLM's --api-key,
    LM Studio's authentication): the in-the-lab choice takes one, optional,
    kept like any other, and sends it only to that server."""

    def test_optional_kept_and_sent_with_every_call(self):
        lab_key = "lab-vllm-key-0123456789"
        fake = self.calls(models_answer("qwen4-35b-a3b"))
        r = self.save(self.m, provider="local", model="qwen4-35b-a3b", key=lab_key,
                      base_url="http://10.1.29.1:8000/v1")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertTrue(r.get_json()["reachable"])
        self.assertEqual(r.get_json()["model"]["key_last4"], "6789")
        self.assertEqual(fake.header(0, "Authorization"), f"Bearer {lab_key}")
        reply = sse([{"choices": [{"delta": {"content": "Nothing is due."}}]}])
        fake = self.calls(reply)
        conv = self.m.post("/ai/conversations").get_json()["conversation"]
        self.m.post(f"/ai/conversations/{conv['id']}/messages", json={"text": "What's due?"})
        out = self.m.get(f"/ai/conversations/{conv['id']}/events?since=0").get_json()
        self.assertEqual(out["events"][-1]["reason"], "done", out["events"])
        self.assertEqual(fake.header(0, "Authorization"), f"Bearer {lab_key}")
        self.assertNotIn(lab_key, json.dumps(self.m.get("/ai/state").get_json()))

    def test_none_is_needed(self):
        fake = self.calls(models_answer("qwen3:8b"))
        r = self.save(self.m, provider="local", model="qwen3:8b", key="", base_url="http://127.0.0.1:11434/v1")
        self.assertTrue(r.get_json()["model"]["ready"])
        self.assertEqual(fake.header(0, "Authorization"), "Bearer local")     # the placeholder, as before

    def test_still_only_a_private_address(self):
        r = self.save(self.m, provider="local", model="m", key="lab-vllm-key-0123456789",
                      base_url="https://api.openai.com/v1")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(one("select count(*) from ai_keys where owner_username=?", self.member), 0)
