"""The AI panel on a person's own CLI (app/ai_cli.py): offered only in the
desktop app's own window, started with no tools of its own and only
BioManager's over MCP, its events read into the same feed, kept messages
and proposal cards as any other turn."""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from unittest import mock

from tests.base import AppTestCase, days_ago, execute, one, uniq

from app import api
from app import ai_agent as agent, ai_providers as providers, ai_settings, devices
from biofamily_ai import cli as ai_cli


def claude_stream(*events):
    """Claude Code's stream-json lines, as the CLI prints them."""
    return [json.loads(json.dumps(e)) for e in events]


def text_delta(text):
    return {"type": "stream_event", "event": {"type": "content_block_delta", "index": 0,
                                              "delta": {"type": "text_delta", "text": text}}}


def assistant(*blocks):
    return {"type": "assistant", "message": {"role": "assistant", "content": list(blocks)}}


def tool_use(tid, name, **args):
    return {"type": "tool_use", "id": tid, "name": f"mcp__biomanager__{name}", "input": args}


def tool_result(tid, payload, error=False):
    return {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": tid, "is_error": error,
         "content": [{"type": "text", "text": json.dumps(payload) if not isinstance(payload, str) else payload}]}]}}


def result(is_error=False, text="", subtype="success"):
    return {"type": "result", "subtype": subtype, "is_error": is_error, "result": text,
            "usage": {"input_tokens": 3, "cache_read_input_tokens": 10, "cache_creation_input_tokens": 5,
                      "output_tokens": 7}}


class FakeCli(ai_cli.CliProvider):
    """A CLI that plays recorded events and records what it was sent."""

    def __init__(self, events):
        super().__init__("claude_code")
        self.events = events
        self.sent = None

    def stream(self, messages, _tools=None):
        self.sent = messages
        yield from ai_cli.claude_events(iter(self.events))


class Base(AppTestCase):
    def setUp(self):
        super().setUp()
        api.rate.reset()
        execute("delete from app_settings where key in ('ai_panel', 'ai_models')")
        execute("insert into app_settings (key, value) values ('ai_panel', 'on'), ('ai_models', 'any')")
        self.addCleanup(execute, "delete from app_settings where key in ('ai_panel', 'ai_models')")
        runs = mock.patch.object(agent, "start", side_effect=lambda *a: agent.run_turn(*a))
        runs.start()
        self.addCleanup(runs.stop)

    def here(self, yes=True):
        patch = mock.patch.object(devices, "on_this_computer", return_value=yes)
        patch.start()
        self.addCleanup(patch.stop)

    def choose(self, client, provider="claude_code", model=""):
        with mock.patch.object(ai_cli, "status", return_value={"installed": True, "version": "2.1.339 (Claude Code)"}):
            return client.post("/ai/settings", json={"provider": provider, "model": model})

    def play(self, events):
        fake = FakeCli(events)
        patch = mock.patch.object(providers, "override", fake)
        patch.start()
        self.addCleanup(patch.stop)
        return fake

    def turn(self, text):
        cid = self.m.post("/ai/conversations").get_json()["conversation"]["id"]
        r = self.m.post(f"/ai/conversations/{cid}/messages", json={"text": text, "context": {"path": "/colony",
                                                                                            "title": "Mouse colony"}})
        return cid, r


class OnlyOnThisComputer(Base):
    def test_offered_and_answering_only_in_the_desktop_apps_own_window(self):
        self.here(False)
        r = self.choose(self.m)
        self.assertEqual(r.status_code, 400)
        self.assertIn("desktop app", r.get_json()["error"])
        # Saved earlier on the computer itself, then asked from elsewhere: refused.
        execute("delete from app_settings where key=?", f"ai_model:{self.member}")
        execute("insert into app_settings (key, value) values (?, ?)", f"ai_model:{self.member}",
                json.dumps({"provider": "claude_code", "base_url": "", "model": ""}))
        _cid, r = self.turn("hello")
        self.assertEqual(r.status_code, 400)
        self.assertIn("desktop app", r.get_json()["error"])

    def test_a_page_cant_say_it_is_this_computer(self):
        self.here(True)
        self.choose(self.m)
        cid = self.m.post("/ai/conversations").get_json()["conversation"]["id"]
        with mock.patch.object(agent, "start") as start:
            self.m.post(f"/ai/conversations/{cid}/messages",
                        json={"text": "hi", "context": {"title": "x", "this_computer": True, "revise": 5}})
        context = start.call_args[0][4]
        self.assertEqual(context, {"title": "x", "this_computer": True})
        execute("update ai_conversations set status='idle' where id=?", cid)
        with mock.patch.object(devices, "on_this_computer", return_value=False), \
                mock.patch.object(agent, "start") as start:
            r = self.m.post(f"/ai/conversations/{cid}/messages", json={"text": "hi", "context": {"this_computer": True}})
        self.assertEqual(r.status_code, 400)
        start.assert_not_called()

    def test_the_lab_must_allow_providers_outside_it(self):
        self.here(True)
        execute("update app_settings set value='local' where key='ai_models'")
        r = self.choose(self.m)
        self.assertEqual(r.status_code, 400)
        self.assertIn("allows only models", r.get_json()["error"])

    def test_saved_says_whether_it_is_installed(self):
        self.here(True)
        out = self.choose(self.m).get_json()
        self.assertTrue(out["reachable"])
        self.assertIn("2.1.339", out["message"])
        self.assertTrue(out["model"]["ready"])
        self.assertEqual(out["model"]["destination"]["text"], "Goes to Anthropic (US), through Claude Code on this computer")
        with mock.patch.object(ai_cli, "status", return_value={"installed": False, "version": ""}):
            out = self.m.post("/ai/settings", json={"provider": "codex"}).get_json()
        self.assertFalse(out["reachable"])
        self.assertIn("npm install -g @openai/codex", out["message"])


class ATurn(Base):
    def test_its_steps_go_to_the_feed_and_are_kept(self):
        self.here(True)
        self.choose(self.m)
        code = uniq("C")
        cage = self.make_cage(self.m, code, purpose="Breeding")
        fake = self.play(claude_stream(
            text_delta("Let me look."),
            assistant({"type": "text", "text": "Let me look."}, tool_use("toolu_1", "resolve", q=f"cage {code}")),
            tool_result("toolu_1", {"matches": [{"ref": {"kind": "cage", "id": cage}, "label": f"Cage {code}"}]}),
            text_delta("It is a breeding cage."),
            assistant({"type": "text", "text": "It is a breeding cage."}),
            result()))
        tokens = one("select count(*) from api_tokens where kind='ai_panel'")
        cid, r = self.turn(f"What is cage {code}?")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        events = self.m.get(f"/ai/conversations/{cid}/events?since=0").get_json()["events"]
        kinds = [e["kind"] for e in events]
        self.assertEqual(events[-1]["reason"], "done", events)
        self.assertIn("tool", kinds)
        tool = next(e for e in events if e["kind"] == "tool")
        self.assertEqual((tool["name"], tool["label"]), ("resolve", "Find records"))
        done = next(e for e in events if e["kind"] == "tool_done")
        self.assertIn(cage, [x["id"] for x in done["refs"]])
        self.assertEqual("".join(e["delta"] for e in events if e["kind"] == "text"),
                         "Let me look.It is a breeding cage.")
        self.assertIn({"kind": "usage", "input": 18, "output": 7}, [{k: e[k] for k in ("kind", "input", "output")}
                                                                    for e in events if e["kind"] == "usage"])
        shown = self.m.get("/ai/state").get_json()["conversation"]["messages"]
        self.assertEqual([m["role"] for m in shown], ["user", "assistant", "step", "assistant"])
        # It was given the panel's instructions and the page.
        self.assertIn("Mouse colony (/colony)", fake.sent[0]["content"])
        # Its token is gone after the turn, as for any other.
        self.assertEqual(one("select count(*) from api_tokens where kind='ai_panel'"), tokens)

    def test_a_proposal_through_mcp_is_a_card(self):
        self.here(True)
        self.choose(self.m)
        cage = self.make_cage(self.m, uniq("C"), purpose="Breeding")
        # What the MCP endpoint answers propose_changes, made for real.
        from app import proposals
        from app.app import app
        from app.db import SessionLocal
        with SessionLocal() as s:
            p = proposals.create(app, s, self.member, [{"action": "litter_born", "target": {"kind": "cage", "id": cage},
                                                        "fields": {"date": days_ago(1)}}], summary="Litter",
                                 source="AI panel")
            pid = p.id
        self.play(claude_stream(
            assistant(tool_use("toolu_9", "propose_changes", summary="Litter", changes=[])),
            tool_result("toolu_9", {"id": pid, "status": "pending", "review_url": f"/proposals#proposal-{pid}"}),
            assistant({"type": "text", "text": "Proposed."}), result()))
        cid, _r = self.turn("Litter yesterday")
        events = self.m.get(f"/ai/conversations/{cid}/events?since=0").get_json()["events"]
        card = next(e for e in events if e["kind"] == "proposal")
        self.assertEqual((card["id"], card["status"]), (pid, "pending"))
        self.assertIn(cage, [r["id"] for r in card["will_change"]])

    def test_a_cli_that_isnt_signed_in_says_so(self):
        self.here(True)
        self.choose(self.m)
        self.play(claude_stream(result(True, "Invalid API key · Please run /login", "error_during_execution")))
        cid, _r = self.turn("hi")
        events = self.m.get(f"/ai/conversations/{cid}/events?since=0").get_json()["events"]
        err = next(e for e in events if e["kind"] == "error")
        self.assertIn("isn't signed in", err["message"])
        self.assertEqual(events[-1]["reason"], "error")

    def test_a_failed_tool_is_a_failed_step(self):
        self.here(True)
        self.choose(self.m)
        self.play(claude_stream(assistant(tool_use("t1", "get", path="../x")),
                                tool_result("t1", "Read one of the paths resolve gives.", error=True),
                                assistant({"type": "text", "text": "Sorry."}), result()))
        cid, _r = self.turn("read it")
        events = self.m.get(f"/ai/conversations/{cid}/events?since=0").get_json()["events"]
        done = next(e for e in events if e["kind"] == "tool_done")
        self.assertFalse(done["ok"])
        self.assertIn("Read one of", done["error"])


class OverMcp(Base):
    def test_a_proposal_from_the_panels_cli_is_signed_ai_panel(self):
        """A CLI proposes through /api/v1/mcp with the turn's token (its
        request's copy of the token carries its kind)."""
        from app.db import SessionLocal
        from tests.base import user_id
        cage = self.make_cage(self.m, uniq("C"), purpose="Breeding")
        with SessionLocal() as s:
            tid, raw = agent._make_token(s, user_id(self.member), "")
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "propose_changes", "arguments": {
            "summary": "Litter", "changes": [{"action": "litter_born", "target": {"kind": "cage", "id": cage},
                                              "fields": {"date": days_ago(1)}}]}}}
        from app.app import app
        r = app.test_client().post("/api/v1/mcp", json=body, headers={"Authorization": f"Bearer {raw}",
                                                                      "Accept": "application/json, text/event-stream"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        answer = json.loads(r.get_json()["result"]["content"][0]["text"])
        self.assertEqual(one("select source from proposals where id=?", answer["id"]), "AI panel")
        execute("delete from api_tokens where id=?", tid)


class TheCommandLine(Base):
    def test_claude_code_gets_only_biomanagers_tools_and_the_token_stays_in_a_private_file(self):
        folder = Path(self.enterContext(__import__("tempfile").TemporaryDirectory()))
        args = ai_cli._claude_command("/bin/claude", folder, "http://127.0.0.1:5000/api/v1/mcp", "tok-secret",
                                      "Be the panel.", "")
        joined = " ".join(args)
        self.assertNotIn("tok-secret", joined)
        self.assertEqual(args[args.index("--tools") + 1], "")
        self.assertIn("--strict-mcp-config", args)
        self.assertEqual(args[args.index("--allowedTools") + 1], "mcp__biomanager")
        self.assertEqual(args[args.index("--permission-mode") + 1], "dontAsk")
        self.assertEqual(args[args.index("--setting-sources") + 1], "project")
        self.assertIn("--no-session-persistence", args)
        config = Path(args[args.index("--mcp-config") + 1])
        self.assertEqual(stat.S_IMODE(os.stat(config).st_mode), 0o600)
        server = json.loads(config.read_text())["mcpServers"]["biomanager"]
        self.assertEqual(server, {"type": "http", "url": "http://127.0.0.1:5000/api/v1/mcp",
                                  "headers": {"Authorization": "Bearer tok-secret"}})
        self.assertEqual(ai_cli._claude_command("/bin/claude", folder, "u", "t", "s", "opus")[-2:], ["--model", "opus"])

    def test_the_conversation_so_far_goes_with_the_words(self):
        prompt = ai_cli.prompt_for([
            {"role": "system", "content": "rules"},
            {"role": "user", "content": "What is in cage 88?"},
            {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "resolve"}}]},
            {"role": "tool", "content": "{...}"},
            {"role": "assistant", "content": "Two mice."},
            {"role": "user", "content": "And cage 89?"}])
        self.assertIn("Person: What is in cage 88?", prompt)
        self.assertIn("(You used: resolve)", prompt)
        self.assertIn("You: Two mice.", prompt)
        self.assertTrue(prompt.endswith("And cage 89?"))
        self.assertNotIn("rules", prompt)
        self.assertEqual(ai_cli.prompt_for([{"role": "user", "content": "hi"}]), "hi")

    def test_a_missing_cli_says_how_to_install_it(self):
        with mock.patch.object(ai_cli, "find", return_value=""):
            with self.assertRaises(providers.ProviderError) as e:
                list(ai_cli.CliProvider("gemini_cli").stream([{"role": "user", "content": "x"}]))
        self.assertIn("npm install -g @google/gemini-cli", str(e.exception))

    def test_a_real_process_is_read_and_stopped(self):
        folder = Path(self.enterContext(__import__("tempfile").TemporaryDirectory()))
        script = folder / "fake-cli"
        script.write_text("#!/bin/sh\nread words\necho '{\"type\": \"assistant\", \"message\": {\"content\": "
                          "[{\"type\": \"text\", \"text\": \"heard you\"}]}}'\nsleep 30\n")
        script.chmod(0o755)
        stop = {"now": False}
        run = ai_cli._Run([str(script)], "hello\n", str(folder), dict(os.environ), stopping=lambda: stop["now"])
        lines = run.lines()
        first = next(lines)
        self.assertEqual(first["type"], "assistant")
        stop["now"] = True
        self.assertEqual(list(lines), [])
        self.assertTrue(run.stopped)
        self.assertFalse(run.failed)

    def test_a_cli_that_fails_at_once_says_why(self):
        # Found in a real run: Gemini CLI printed its reason and exited 1 at
        # once, and the panel said only "Gemini CLI stopped (exit 1):".
        folder = Path(self.enterContext(__import__("tempfile").TemporaryDirectory()))
        script = folder / "fake-gemini"
        # Its last words come just after it exits (here from a child still
        # holding its stderr), so the panel has to wait for them.
        script.write_text("#!/bin/sh\necho 'Warning: 256-color support not detected.' >&2\n"
                          "( sleep 0.5; echo 'An unexpected critical error occurred: quota gone' >&2;"
                          " echo 'If you are using a Google Cloud account, set GOOGLE_CLOUD_PROJECT.' >&2 ) >/dev/null &\n"
                          "exit 1\n")
        script.chmod(0o755)
        with mock.patch.object(ai_cli, "find", return_value=str(script)):
            with self.assertRaises(providers.ProviderError) as e:
                list(ai_cli.CliProvider("gemini_cli").stream([{"role": "user", "content": "x"}]))
        self.assertEqual(str(e.exception), "Gemini CLI stopped (exit 1): "
                         "An unexpected critical error occurred: quota gone")

    def test_gemini_on_a_personal_google_sign_in_says_what_to_do(self):
        said = ("Warning: 256-color support not detected.\nAn unexpected critical error occurred: This client is no "
                "longer supported for Gemini Code Assist for individuals. To continue using Gemini, please migrate.")
        why = ai_cli._stopped("gemini_cli", "Gemini CLI", 1, said)
        self.assertIn("personal Google sign-in", why)
        self.assertIn("API key", why)
        self.assertEqual(ai_cli._stopped("codex", "Codex", 2, ""), "Codex stopped (exit 2).")
        self.assertEqual(ai_cli._stopped("codex", "Codex", 2, "one\nlast line\n"), "Codex stopped (exit 2): last line")

    def test_tool_names_are_biomanagers_own(self):
        for raw in ("mcp__biomanager__resolve", "biomanager__resolve", "biomanager.resolve", "resolve"):
            self.assertEqual(ai_cli._tool_name(raw), "resolve")

    def test_each_cli_is_a_provider_in_settings(self):
        for name in ai_cli.CLIS:
            self.assertTrue(ai_settings.is_cli(name), name)
            self.assertFalse(ai_settings.needs_key(name), name)


class TheOtherClis(Base):
    """Codex, Gemini CLI and Qwen Code, on events in the shapes their sources
    give (not yet seen from a real install)."""

    def test_codex_whole_items(self):
        events = [
            {"type": "thread.started", "thread_id": "t"}, {"type": "turn.started"},
            {"type": "item.started", "item": {"id": "item_0", "type": "mcp_tool_call", "server": "biomanager",
                                              "tool": "resolve", "arguments": {"q": "cage 88"}, "result": None,
                                              "error": None, "status": "in_progress"}},
            {"type": "item.completed", "item": {"id": "item_0", "type": "mcp_tool_call", "server": "biomanager",
                                                "tool": "resolve", "arguments": {"q": "cage 88"},
                                                "result": {"content": [{"type": "text", "text": "{\"matches\": []}"}]},
                                                "error": None, "status": "completed"}},
            {"type": "item.completed", "item": {"id": "item_1", "type": "mcp_tool_call", "tool": "get",
                                                "arguments": {}, "result": None, "error": {"message": "tool exploded"},
                                                "status": "failed"}},
            {"type": "item.completed", "item": {"id": "item_2", "type": "agent_message", "text": "None found."}},
            {"type": "turn.completed", "usage": {"input_tokens": 100, "cached_input_tokens": 80, "output_tokens": 9}},
            {"type": "item.completed", "item": {"id": "late", "type": "agent_message", "text": "never read"}}]
        out = list(ai_cli.codex_events(iter(events)))
        self.assertEqual(out[0], {"type": "tool_call", "id": "item_0", "name": "resolve", "arguments": {"q": "cage 88"}})
        self.assertEqual(out[1], {"type": "tool_result", "id": "item_0", "ok": True, "content": '{"matches": []}'})
        self.assertEqual([o["type"] for o in out[2:4]], ["tool_call", "tool_result"])
        self.assertEqual((out[3]["ok"], out[3]["content"]), (False, "tool exploded"))
        self.assertEqual(out[4]["delta"].strip(), "None found.")
        self.assertEqual(out[5], {"type": "usage", "input": 100, "output": 9})
        self.assertEqual(len(out), 6)
        with self.assertRaises(providers.ProviderError) as e:
            list(ai_cli.codex_events(iter([{"type": "turn.failed", "error": {"message": "401 Unauthorized"}}])))
        self.assertIn("isn't signed in", str(e.exception))

    def test_gemini_cli_events(self):
        events = [
            {"type": "init", "session_id": "s", "model": "gemini-2.5-pro"},
            {"type": "message", "role": "user", "content": "the prompt"},
            {"type": "tool_use", "tool_name": "mcp_biomanager_resolve", "tool_id": "c1", "parameters": {"q": "x"}},
            {"type": "tool_result", "tool_id": "c1", "status": "success", "output": "{}"},
            {"type": "tool_result", "tool_id": "c2", "status": "error", "error": {"type": "x", "message": "no"}},
            {"type": "message", "role": "assistant", "content": "Found ", "delta": True},
            {"type": "message", "role": "assistant", "content": "it.", "delta": True},
            {"type": "result", "status": "success", "stats": {"input_tokens": 50, "output_tokens": 5}}]
        out = list(ai_cli.gemini_events(iter(events)))
        self.assertEqual(out[0], {"type": "tool_call", "id": "c1", "name": "resolve", "arguments": {"q": "x"}})
        self.assertEqual(out[1], {"type": "tool_result", "id": "c1", "ok": True, "content": "{}"})
        self.assertEqual((out[2]["ok"], out[2]["content"]), (False, "no"))
        self.assertEqual("".join(o["delta"] for o in out if o["type"] == "text"), "Found it.")
        self.assertEqual(out[-1], {"type": "usage", "input": 50, "output": 5})
        with self.assertRaises(providers.ProviderError) as e:
            list(ai_cli.gemini_events(iter([{"type": "result", "status": "error",
                                             "error": {"message": "Please set an Auth method"}}])))
        self.assertIn("isn't signed in", str(e.exception))

    def test_qwen_code_speaks_claude_codes_format_and_ends_at_its_result(self):
        events = [{"type": "system", "subtype": "init", "tools": ["mcp__biomanager__resolve"]},
                  assistant(tool_use("call_1", "resolve", q="x")), tool_result("call_1", {"matches": []}),
                  assistant({"type": "text", "text": "Nothing."}), result(),
                  assistant({"type": "text", "text": "after the result"})]
        out = list(ai_cli.qwen_events(iter(events)))
        self.assertEqual([o["type"] for o in out], ["tool_call", "tool_result", "text", "usage"])
        with self.assertRaises(providers.ProviderError) as e:
            list(ai_cli.qwen_events(iter([result(True, "No auth type is selected", "error_during_execution")])))
        self.assertIn("Qwen Code isn't signed in", str(e.exception))

    def test_qwen_codes_wrapped_tools_are_biomanagers_own(self):
        # Qwen Code 0.30 reaches MCP tools through two of its own: tool_search
        # loads them, tool_call calls one by name; and it gives each answer
        # twice, once compact and once spaced. The panel sees the tool itself
        # (a proposal's card needs its name) and the answer once.
        proposal = {"id": 7, "review_url": "/proposals/7"}
        doubled = json.dumps(proposal, separators=(",", ":")) + "\n" + json.dumps(proposal)
        events = [assistant({"type": "tool_use", "id": "s1", "name": "tool_search",
                             "input": {"query": "select:mcp__biomanager__propose_changes"}}),
                  {"type": "user", "message": {"content": [
                      {"type": "tool_result", "tool_use_id": "s1", "content": "Reviewed 1 tool(s)"}]}},
                  assistant({"type": "tool_use", "id": "c1", "name": "tool_call",
                             "input": {"name": "mcp__biomanager__propose_changes", "arguments": {"summary": "w"}}}),
                  {"type": "user", "message": {"content": [
                      {"type": "tool_result", "tool_use_id": "c1", "content": doubled}]}},
                  result()]
        out = list(ai_cli.qwen_events(iter(events)))
        self.assertEqual(out[0], {"type": "tool_call", "id": "c1", "name": "propose_changes",
                                  "arguments": {"summary": "w"}})
        self.assertEqual(out[1]["type"], "tool_result")
        self.assertEqual(json.loads(out[1]["content"]), proposal)
        self.assertEqual([o["type"] for o in out], ["tool_call", "tool_result", "usage"])

    def test_their_command_lines_give_only_biomanager_and_no_token_in_them(self):
        folder = Path(self.enterContext(__import__("tempfile").TemporaryDirectory()))
        url = "http://127.0.0.1:5000/api/v1/mcp"
        codex = ai_cli._codex_command("/bin/codex", folder, url, "tok-secret", "s", "gpt-5")
        self.assertNotIn("tok-secret", " ".join(codex))
        for want in ('approval_policy="never"', "features.shell_tool=false", 'web_search="disabled"',
                     f'mcp_servers.biomanager.url="{url}"',
                     'mcp_servers.biomanager.bearer_token_env_var="BIOMANAGER_MCP_TOKEN"',
                     'mcp_servers.biomanager.default_tools_approval_mode="approve"'):
            self.assertIn(want, codex)
        self.assertEqual(codex[codex.index("-s") + 1], "read-only")
        self.assertIn("--ignore-user-config", codex)
        self.assertEqual(codex[-3:], ["-m", "gpt-5", "-"])
        gemini = ai_cli._gemini_command("/bin/gemini", folder, url, "tok-secret", "s", "")
        self.assertNotIn("tok-secret", " ".join(gemini))
        self.assertIn("--skip-trust", gemini)
        self.assertEqual(gemini[gemini.index("-e") + 1], "none")
        # In the turn's own folder (Gemini CLI skips a system settings file
        # outside a folder root owns): read as the workspace's, trusted by
        # GEMINI_CLI_TRUST_WORKSPACE. Its core tools are an allowlist that
        # denies every other tool, MCP ones included (found in a real run: an
        # empty list left Gemini with no tools at all), so BioManager's are
        # its only ones.
        settings = json.loads((folder / ".gemini" / "settings.json").read_text())
        self.assertEqual(settings["tools"], {"core": ["mcp_biomanager_*"]})
        self.assertEqual(settings["mcpServers"]["biomanager"]["headers"], {"Authorization": "Bearer tok-secret"})
        self.assertEqual(stat.S_IMODE(os.stat(folder / ".gemini" / "settings.json").st_mode), 0o600)
        qwen = ai_cli._qwen_command("/bin/qwen", folder, url, "tok-secret", "s", "")
        self.assertNotIn("tok-secret", " ".join(qwen))
        self.assertEqual(qwen[qwen.index("--approval-mode") + 1], "default")
        self.assertEqual(qwen[qwen.index("--core-tools") + 1], "mcp__biomanager")
        self.assertEqual(json.loads((folder / "mcp.json").read_text())["mcpServers"]["biomanager"]["httpUrl"], url)

    def test_codex_keeps_the_model_chosen_in_codex_itself(self):
        # Found in a real run: with --ignore-user-config Codex fell back to its
        # own default, which a ChatGPT account can't use ("not supported when
        # using Codex with a ChatGPT account").
        folder = Path(self.enterContext(__import__("tempfile").TemporaryDirectory()))
        home = folder / "codex-home"
        home.mkdir()
        (home / "config.toml").write_text('model = "gpt-chosen"\n[mcp_servers.other]\nurl = "x"\n')
        with mock.patch.dict(os.environ, {"CODEX_HOME": str(home)}):
            codex = ai_cli._codex_command("/bin/codex", folder, "http://127.0.0.1/mcp", "t", "s", "")
            self.assertEqual(codex[-3:], ["-m", "gpt-chosen", "-"])
            self.assertIn("--ignore-user-config", codex)              # their other servers stay out
            codex = ai_cli._codex_command("/bin/codex", folder, "http://127.0.0.1/mcp", "t", "s", "gpt-set-here")
            self.assertEqual(codex[-3:], ["-m", "gpt-set-here", "-"])  # the one set in BioManager wins
            (home / "config.toml").write_text("not [toml")
            self.assertNotIn("-m", ai_cli._codex_command("/bin/codex", folder, "u", "t", "s", ""))
        with mock.patch.dict(os.environ, {"CODEX_HOME": str(folder / "none")}):
            self.assertNotIn("-m", ai_cli._codex_command("/bin/codex", folder, "u", "t", "s", ""))

    def test_signed_in_is_asked_without_spending_quota_and_keeps_only_yes_or_no(self):
        with mock.patch.object(ai_cli, "_quiet", return_value=(0, '{"loggedIn": true, "email": "x@example.org"}')):
            self.assertIs(ai_cli.signed_in("claude_code", "/bin/claude"), True)
        with mock.patch.object(ai_cli, "_quiet", return_value=(1, '{"loggedIn": false}')):
            self.assertIs(ai_cli.signed_in("claude_code", "/bin/claude"), False)
        with mock.patch.object(ai_cli, "_quiet", return_value=(1, "Not logged in")):
            self.assertIs(ai_cli.signed_in("codex", "/bin/codex"), False)
        with mock.patch.object(ai_cli, "_auth_type", return_value=""), mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GEMINI_API_KEY", None)
            self.assertIsNone(ai_cli.signed_in("gemini_cli", "/bin/gemini"))
        with mock.patch.object(ai_cli, "_auth_type", return_value="qwen-oauth"):
            self.assertIs(ai_cli.signed_in("qwen_code", "/bin/qwen"), True)

    def test_not_signed_in_is_said_on_saving(self):
        self.here(True)
        with mock.patch.object(ai_cli, "status", return_value={"installed": True, "version": "codex 0.177",
                                                               "signed_in": False}):
            out = self.m.post("/ai/settings", json={"provider": "codex"}).get_json()
        self.assertFalse(out["reachable"])
        self.assertIn("codex login", out["message"])

    def test_those_without_a_system_prompt_get_the_instructions_first(self):
        with mock.patch.object(ai_cli, "find", return_value="/bin/codex"), \
                mock.patch.object(ai_cli, "_Run") as run:
            run.return_value.lines.return_value = iter([{"type": "turn.completed", "usage": {}}])
            run.return_value.failed = False
            list(ai_cli.CliProvider("codex", mcp_url="u", token="t").stream(
                [{"role": "system", "content": "Be the panel."}, {"role": "user", "content": "hi"}]))
        words = run.call_args[0][1]
        self.assertTrue(words.startswith("Be the panel."))
        self.assertTrue(words.endswith("hi"))
        self.assertEqual(run.call_args[0][3]["BIOMANAGER_MCP_TOKEN"], "t")

    def test_gemini_cli_reads_the_turns_own_settings(self):
        # Found in a real run: Gemini CLI 0.73 loads its settings before it
        # reads --skip-trust, so the turn folder's settings (BioManager's
        # server, no built-in tools) were ignored and Gemini was offered its
        # own tools instead. Trusting the folder in the environment works.
        with mock.patch.object(ai_cli, "find", return_value="/bin/gemini"), \
                mock.patch.object(ai_cli, "_Run") as run, \
                mock.patch.dict(os.environ, {"GEMINI_CLI_TRUST_WORKSPACE": "false"}):
            run.return_value.lines.return_value = iter([{"type": "result", "status": "success", "stats": {}}])
            run.return_value.failed = False
            list(ai_cli.CliProvider("gemini_cli", mcp_url="u", token="t").stream([{"role": "user", "content": "hi"}]))
        self.assertEqual(run.call_args[0][3]["GEMINI_CLI_TRUST_WORKSPACE"], "true")
