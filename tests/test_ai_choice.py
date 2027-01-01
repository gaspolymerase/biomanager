"""The model and how hard it thinks (effort), chosen in the AI panel: saved
with the person's model, sent the way each provider takes it, and the
setup in Settings → AI panel that leads to it."""
from __future__ import annotations

from unittest import mock

from tests.test_ai_keys import KEY, KeysBase, models_answer, sse

from app import ai_providers as providers, ai_settings
from app.db import SessionLocal
from biofamily_ai import cli as ai_cli

CHAT = [{"choices": [{"delta": {"content": "Hi"}}]}]
ANTHROPIC_HI = [{"type": "message_start", "message": {"usage": {"input_tokens": 1}}},
                {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
                {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Hi"}},
                {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 1}},
                {"type": "message_stop"}]


class TheEffort(KeysBase):
    def saved(self, *args, **kw):
        with SessionLocal() as s:
            out = ai_settings.save_model_settings(s, self.member, *args, **kw)
            s.commit()
            return out

    def test_kept_only_where_the_provider_takes_one(self):
        self.allow_any()
        self.assertEqual(self.saved("", "claude-sonnet-5-5", "anthropic", "high")["effort"], "high")
        # Saved again without saying: kept, for the same provider.
        self.assertEqual(self.saved("", "claude-opus-5-5", "anthropic")["effort"], "high")
        self.assertEqual(self.saved("", "deepseek-chat", "deepseek", "high")["effort"], "")
        self.assertEqual(self.saved("", "claude-sonnet-5-5", "anthropic", "extreme")["effort"], "")
        self.assertEqual(self.saved("http://127.0.0.1:11434/v1", "qwen3:8b", "local", "low")["effort"], "")

    def stream_with(self, provider, effort, answer, named=False):
        with SessionLocal() as s:
            model = ai_settings.save_model_settings(s, self.member, "", "m-1", provider, effort)
            s.commit()
        calls = self.calls(sse(answer, named=named))
        list(providers.for_settings(model, KEY).stream([{"role": "user", "content": "hi"}], []))
        return calls.body(0)

    def test_each_provider_is_asked_its_own_way(self):
        self.allow_any()
        self.assertEqual(self.stream_with("anthropic", "low", ANTHROPIC_HI, named=True)["output_config"], {"effort": "low"})
        self.assertEqual(self.stream_with("openai", "high", CHAT)["reasoning_effort"], "high")
        self.assertEqual(self.stream_with("gemini", "medium", CHAT)["reasoning_effort"], "medium")
        self.assertEqual(self.stream_with("openrouter", "high", CHAT)["reasoning"], {"effort": "high"})
        plain = self.stream_with("deepseek", "high", CHAT)
        self.assertNotIn("reasoning_effort", plain)
        self.assertNotIn("reasoning", plain)
        self.assertNotIn("output_config", self.stream_with("anthropic", "", ANTHROPIC_HI, named=True))

    def test_a_cli_is_told_on_its_command_line(self):
        self.assertEqual(ai_cli.with_effort("claude_code", ["claude", "-p"], "high"), ["claude", "-p", "--effort", "high"])
        self.assertEqual(ai_cli.with_effort("codex", ["codex", "exec", "-m", "gpt-5", "-"], "low"),
                         ["codex", "exec", "-m", "gpt-5", "-c", 'model_reasoning_effort="low"', "-"])
        self.assertEqual(ai_cli.with_effort("gemini_cli", ["gemini"], "high"), ["gemini"])
        self.assertEqual(ai_cli.with_effort("claude_code", ["claude"], ""), ["claude"])
        with mock.patch.object(ai_cli, "find", return_value="/bin/claude"), mock.patch.object(ai_cli, "_Run") as run:
            run.return_value.lines.return_value = iter([{"type": "result", "subtype": "success", "usage": {}}])
            run.return_value.failed = False
            list(ai_cli.CliProvider("claude_code", effort="medium").stream([{"role": "user", "content": "hi"}]))
        args = run.call_args[0][0]
        self.assertEqual(args[args.index("--effort") + 1], "medium")


class InThePanel(KeysBase):
    def test_the_model_and_effort_change_and_the_provider_stays(self):
        self.allow_any()
        self.calls(models_answer("claude-sonnet-5-5", "claude-opus-5-5"))
        self.assertEqual(self.save(self.m).status_code, 200)
        r = self.m.post("/ai/choice", json={"model": "claude-opus-5-5", "effort": "high"}).get_json()["model"]
        self.assertEqual((r["provider"], r["model"], r["effort"], r["key_last4"]),
                         ("anthropic", "claude-opus-5-5", "high", KEY[-4:]))
        self.assertEqual(r["efforts"], ["low", "medium", "high"])
        # Effort alone: the model stays.
        r = self.m.post("/ai/choice", json={"effort": ""}).get_json()["model"]
        self.assertEqual((r["model"], r["effort"]), ("claude-opus-5-5", ""))

    def test_the_models_it_offers_come_from_the_provider(self):
        self.allow_any()
        self.calls(models_answer("claude-sonnet-5-5"))
        self.save(self.m)
        self.calls(models_answer("claude-sonnet-5-5", "claude-opus-5-5"))
        out = self.m.get("/ai/models").get_json()
        self.assertEqual(out["models"], ["claude-opus-5-5", "claude-sonnet-5-5"])
        self.assertNotIn(KEY, str(out))

    def test_no_key_no_list(self):
        self.allow_any()
        self.save(self.m, provider="openai", model="gpt-6.2-sol", key="")
        out = self.m.get("/ai/models").get_json()
        self.assertEqual(out["models"], [])
        self.assertIn("API key", out["message"])


class TheSetup(KeysBase):
    def test_three_ways_then_the_providers_of_the_chosen_one(self):
        page = self.get_ok(self.m, "/settings")
        for route in ("sub", "key", "lab"):
            self.assertIn(f'name="route" value="{route}"', page)
        self.assertIn('data-route="key"', page)
        self.assertIn("Connect and check", page)
        # The lab allows only local models: the key way can be looked at, its
        # providers are off and say why, and the person can ask an admin.
        self.assertNotIn("disabled", page.split('name="route" value="key"')[1][:60])
        self.assertIn("disabled", page.split('value="anthropic"')[1][:40])
        self.assertIn("needs an admin", page.split('value="anthropic"')[1][:900])
        self.assertIn("data-ai-ask-send", page)
        self.allow_any()
        page = self.get_ok(self.m, "/settings")
        self.assertNotIn("disabled", page.split('value="anthropic"')[1][:40])
        self.assertNotIn("data-ai-ask", page)
