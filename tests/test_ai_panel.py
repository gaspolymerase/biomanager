"""The AI panel (app/ai_*.py): the lab's switch, each person's model,
a turn through the assistant tools with a scripted model, the feed the
panel reads, and the one-turn token it acts with."""
from __future__ import annotations

import io
import json
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from tests.base import AppTestCase, days_ago, execute, one, uniq

from app import api
from app import ai_agent as agent, ai_feed as feed, ai_providers as providers, ai_settings
from app.app import app
from app.db import SessionLocal


def call(cid, name, **arguments):
    return {"type": "tool_call", "id": cid, "name": name, "arguments": arguments}


def say(text):
    return [{"type": "text", "delta": part} for part in (text[:5], text[5:])]


class PanelBase(AppTestCase):
    def setUp(self):
        super().setUp()
        api.rate.reset()
        execute("delete from app_settings where key in ('ai_panel', 'members_api_tokens')")
        execute("insert into app_settings (key, value) values ('ai_panel', 'on')")
        self.addCleanup(execute, "delete from app_settings where key in ('ai_panel', 'members_api_tokens')")
        # The turn runs here, not in a thread, so the test can read what it did.
        runs = mock.patch.object(agent, "start", side_effect=lambda *a: agent.run_turn(*a))
        runs.start()
        self.addCleanup(runs.stop)

    def script(self, *replies):
        p = providers.ScriptedProvider(list(replies))
        patch = mock.patch.object(providers, "override", p)
        patch.start()
        self.addCleanup(patch.stop)
        return p

    def model(self, client, name="qwen3:8b"):
        with mock.patch.object(providers.LocalProvider, "models", return_value=[name]):
            r = client.post("/ai/settings", json={"base_url": "http://127.0.0.1:11434/v1", "model": name})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()

    def ask(self, client, text, context=None):
        conv = client.post("/ai/conversations").get_json()["conversation"]
        r = client.post(f"/ai/conversations/{conv['id']}/messages",
                        json={"text": text, "context": context or {"path": "/colony", "title": "Mouse colony"}})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        events = client.get(f"/ai/conversations/{conv['id']}/events?since=0").get_json()
        return conv["id"], events


class TheSwitch(PanelBase):
    def test_on_unless_the_lab_turns_it_off(self):
        execute("delete from app_settings where key='ai_panel'")     # a lab that never chose: on, from 3.0
        self.assertIn("ai-panel.js", self.get_ok(self.m, "/colony"))
        state = self.m.get("/ai/state").get_json()
        self.assertEqual(state["model"]["base_url"], ai_settings.DEFAULT["base_url"])
        self.assertIsNone(state["conversation"])
        execute("delete from app_settings where key='ai_models'")
        with SessionLocal() as s:
            self.assertEqual(ai_settings.lab_models(s), "local")     # and only models in the lab
        execute("insert into app_settings (key, value) values ('ai_panel', 'off')")
        self.assertEqual(self.m.get("/ai/state").status_code, 403)
        self.assertNotIn("ai-panel.js", self.get_ok(self.m, "/colony"))

    def test_lab_setup_offers_the_switch(self):
        # Lab setup on a first run, Settings → Lab once the lab is set up.
        page = self.a.get("/setup", follow_redirects=True).get_data(as_text=True)
        self.assertIn("Everyone may use the AI panel", page)
        self.assertNotIn("(preview)", page)
        self.assertIn("Everyone may use the AI panel", self.get_ok(self.a, "/settings"))

    def test_signed_out_gets_nothing(self):
        self.assertEqual(app.test_client().get("/ai/state").status_code, 401)


class TheModel(PanelBase):
    def test_only_a_model_in_the_lab(self):
        r = self.m.post("/ai/settings", json={"base_url": "https://api.openai.com/v1", "model": "gpt-5"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("not on this computer or the lab's network", r.get_json()["error"])
        for bad in ("", "ftp://127.0.0.1/v1", "not a url"):
            self.assertEqual(self.m.post("/ai/settings", json={"base_url": bad, "model": "x"}).status_code, 400)
        for good in ("http://127.0.0.1:11434/v1", "http://localhost:1234/v1", "http://10.1.2.3:8000/v1",
                     "http://192.168.1.20:30000/v1"):
            ai_settings.check_local(good)

    def test_saved_for_its_person_and_checked(self):
        out = self.model(self.m, "qwen3:8b")
        self.assertTrue(out["reachable"])
        self.assertEqual(out["message"], "")
        self.assertEqual(self.m.get("/ai/state").get_json()["model"]["model"], "qwen3:8b")
        self.assertEqual(self.o.get("/ai/state").get_json()["model"]["model"], "")
        with mock.patch.object(providers.LocalProvider, "models", return_value=["llama3"]):
            out = self.m.post("/ai/settings", json={"base_url": "http://127.0.0.1:11434/v1",
                                                    "model": "qwen3:8b"}).get_json()
        self.assertIn("isn't among", out["message"])
        with mock.patch.object(providers.LocalProvider, "models",
                               side_effect=providers.ProviderError("Can't reach the model")):
            out = self.m.post("/ai/settings", json={"base_url": "http://127.0.0.1:9/v1", "model": "x"}).get_json()
        self.assertFalse(out["reachable"])


class ATurn(PanelBase):
    def test_reads_through_the_tools_and_the_page_is_told_what(self):
        code = uniq("88")
        cage = self.make_cage(self.m, code, purpose="Breeding")
        model = self.script([call("c1", "resolve", q=f"cage {code}")], say("Cage 88 is a breeding cage."))
        self.model(self.m)
        cid, out = self.ask(self.m, f"What is in cage {code}?")
        kinds = [e["kind"] for e in out["events"]]
        self.assertEqual(kinds[0], "turn")
        self.assertEqual(kinds[-1], "end")
        self.assertEqual(out["events"][-1]["reason"], "done")
        self.assertEqual(out["status"], "idle")
        tool = next(e for e in out["events"] if e["kind"] == "tool")
        self.assertEqual((tool["name"], tool["label"]), ("resolve", "Find records"))
        done = next(e for e in out["events"] if e["kind"] == "tool_done")
        self.assertTrue(done["ok"])
        self.assertIn({"kind": "cage", "id": cage}, [{"kind": r["kind"], "id": r["id"]} for r in done["refs"]])
        self.assertEqual("".join(e["delta"] for e in out["events"] if e["kind"] == "text"),
                         "Cage 88 is a breeding cage.")
        # The model was told the page, the tools and then what resolve found.
        first, second = model.seen
        self.assertIn("Mouse colony (/colony)", first[0]["content"])
        self.assertEqual(second[-1]["role"], "tool")
        self.assertIn(str(cage), second[-1]["content"])
        # What was said is kept for the next turn, and drawn when the panel opens again.
        shown = self.m.get("/ai/state").get_json()["conversation"]
        self.assertEqual(shown["id"], cid)
        self.assertEqual([m["role"] for m in shown["messages"]], ["user", "step", "assistant"])
        # The turn's token is gone, and was never in Settings.
        self.assertEqual(one("select count(*) from api_tokens where kind='ai_panel'"), 0)

    def test_a_change_is_a_proposal_and_nothing_changes(self):
        cage = self.make_cage(self.m, uniq("102"), purpose="Breeding")
        self.script([call("c1", "propose_changes", summary="Litter yesterday", changes=[
            {"action": "litter_born", "target": {"kind": "cage", "id": cage}, "fields": {"date": days_ago(1)}}])],
            say("Proposed: litter born yesterday."))
        self.model(self.m)
        _cid, out = self.ask(self.m, "Litter in that cage yesterday")
        prop = next(e for e in out["events"] if e["kind"] == "proposal")
        self.assertEqual(prop["status"], "pending")
        self.assertIn("/proposals", prop["review_url"])
        self.assertIsNone(one("select date_give_birth from mouse_cages where id=?", cage))
        self.assertEqual(one("select source from proposals where id=?", prop["id"]), "AI panel")
        self.assertEqual(one("select owner_username from proposals where id=?", prop["id"]), self.member)
        # Opened again, the panel draws the card with its status now.
        shown = self.m.get("/ai/state").get_json()["conversation"]["messages"]
        card = next(m for m in shown if m["role"] == "proposal")
        self.assertEqual((card["id"], card["status"]), (prop["id"], "pending"))
        execute("update proposals set status='discarded' where id=?", prop["id"])
        shown = self.m.get("/ai/state").get_json()["conversation"]["messages"]
        self.assertEqual(next(m for m in shown if m["role"] == "proposal")["status"], "discarded")

    def test_a_tool_error_goes_back_to_the_model(self):
        model = self.script([call("c1", "get", path="../settings")], say("Sorry, I can't read that."))
        self.model(self.m)
        _cid, out = self.ask(self.m, "read the settings")
        done = next(e for e in out["events"] if e["kind"] == "tool_done")
        self.assertFalse(done["ok"])
        self.assertIn("Read one of", done["error"])
        self.assertIn("error", model.seen[1][-1]["content"])

    def test_no_model_chosen_says_so(self):
        execute("delete from app_settings where key=?", f"ai_model:{self.member}")
        _cid, out = self.ask(self.m, "hello")      # no override: the person's own (empty) model
        err = next(e for e in out["events"] if e["kind"] == "error")
        self.assertIn("Choose a model", err["message"])
        self.assertEqual(out["events"][-1]["reason"], "error")

    def test_stop_ends_it_after_the_current_step(self):
        self.script([call("c1", "lab_overview"), call("c2", "whats_due")], say("never"))
        self.model(self.m)
        real = agent._run_tool

        def then_stop(api_, cid, c, out=None):
            execute("update ai_conversations set stop_requested=? where id=?", True, cid)
            return real(api_, cid, c, out)

        with mock.patch.object(agent, "_run_tool", side_effect=then_stop):
            cid, out = self.ask(self.m, "what's due?")
        self.assertEqual(out["events"][-1]["reason"], "stopped")
        self.assertEqual(len([e for e in out["events"] if e["kind"] == "tool"]), 1)
        # Every call the model made is answered, so the next turn can go on.
        self.assertEqual(one("select count(*) from ai_messages where conversation_id_fk=? and role='tool'", cid), 2)

    def test_one_turn_at_a_time_and_only_ones_own(self):
        self.script(say("hi"))
        self.model(self.m)
        cid, _out = self.ask(self.m, "hello")
        self.assertEqual(self.o.get(f"/ai/conversations/{cid}/events").status_code, 404)
        self.assertEqual(self.o.post(f"/ai/conversations/{cid}/messages", json={"text": "x"}).status_code, 404)
        execute("update ai_conversations set status='running' where id=?", cid)
        r = self.m.post(f"/ai/conversations/{cid}/messages", json={"text": "again"})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.m.post(f"/ai/conversations/{cid}/messages", json={"text": " "}).status_code, 400)


class TheToken(PanelBase):
    def test_works_while_the_panel_is_on_and_only_proposes(self):
        execute("insert into app_settings (key, value) values ('members_api_tokens', 'off')")
        from app.db import SessionLocal
        user_id = one("select id from users where username=?", self.member)
        with SessionLocal() as s:
            _tid, raw = agent._make_token(s, user_id, "qwen3")
        bare = app.test_client()
        headers = {"Authorization": f"Bearer {raw}"}
        self.assertEqual(bare.get("/api/v1/me", headers=headers).status_code, 200)
        self.assertEqual(bare.post("/api/v1/mice", headers=headers, json={}).status_code, 403)
        self.assertNotIn("AI panel ·", self.get_ok(self.m, "/settings"))
        execute("update app_settings set value='off' where key='ai_panel'")
        self.assertEqual(bare.get("/api/v1/me", headers=headers).status_code, 401)


class Pieces(AppTestCase):
    def test_refs_are_found_in_answers(self):
        found = feed.refs_in({"matches": [{"ref": {"kind": "cage", "id": 4}, "label": "Cage 88"},
                                          {"kind": "mouse", "id": 9, "label": "#1043"},
                                          {"kind": "cage", "id": 4}, {"kind": "x", "id": True}]})
        self.assertEqual(found, [{"kind": "cage", "id": 4, "label": "Cage 88"},
                                 {"kind": "mouse", "id": 9, "label": "#1043"}])

    def test_a_local_stream_is_read_into_text_and_whole_tool_calls(self):
        chunks = [
            {"choices": [{"delta": {"content": "<think>hm</think>Look"}}]},
            {"choices": [{"delta": {"content": "ing"}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "a", "function": {"name": "resolve",
                                                                                        "arguments": '{"q": "ca'}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": 'ge 88"}'}}]}}]},
            {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 3}},
        ]
        body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
        stream = io.BytesIO(body.encode())
        with mock.patch.object(providers, "_open", return_value=stream):
            events = list(providers.LocalProvider("http://127.0.0.1:11434/v1", "qwen3").stream([], []))
        text = "".join(e["delta"] for e in events if e["type"] == "text")
        self.assertEqual(providers.strip_thinking(text), "Looking")
        self.assertIn({"type": "usage", "input": 10, "output": 3}, events)
        self.assertEqual(events[-1], {"type": "tool_call", "id": "a", "name": "resolve",
                                      "arguments": {"q": "cage 88"}})

    def test_a_remote_server_is_refused_on_every_call(self):
        with self.assertRaises(ai_settings.RemoteRefused):
            list(providers.LocalProvider("https://api.deepseek.com/v1", "deepseek-chat").stream([], []))

    def test_thinking_never_reaches_the_panel(self):
        w = agent._Writer(0)
        w.full = "<think>secret"
        self.assertEqual(w.shown(), "")
        w.full = "<think>secret</think>Hello <think>more"
        self.assertEqual(w.shown(), "Hello ")


@unittest.skipUnless(shutil.which("node"), "needs Node")
class AReplyOnThePage(unittest.TestCase):
    """A model's Markdown, as the panel shows it: paragraphs, lists, headings
    and tables (tests/js/ai-text.check.mjs runs ai-panel.js's own rich())."""

    def test_tables_headings_and_lists_are_drawn_and_everything_is_escaped(self):
        root = Path(__file__).resolve().parent.parent
        r = subprocess.run(["node", str(root / "tests" / "js" / "ai-text.check.mjs")], capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr or r.stdout)



class ItsInstructions(unittest.TestCase):
    def test_the_panel_says_the_card_is_where_to_approve_not_a_link(self):
        prompt = agent.system_prompt({})
        self.assertIn("don't give them the review link", prompt)
        self.assertNotIn("giving them the review link", prompt)
        self.assertTrue(agent.ThreadApi.in_panel)


    def test_every_step_the_panel_shows_has_its_chinese(self):
        # A step's label is written in a background thread, in English; the
        # panel says it in the page's language (static/ai-panel.js, t()).
        from app.mcp_http import TITLES
        zh = json.loads((Path(__file__).resolve().parent.parent / "app/translations/zh/js-ai.json").read_text())
        self.assertEqual([title for title in TITLES.values() if title not in zh], [])

    def test_the_lab_overview_outlines_no_record(self):
        result = {"due_today": [{"ref": {"kind": "cage", "id": 2}}, {"kind": "inventory_item", "id": 71}]}
        with mock.patch.object(feed, "emit") as emit:
            agent._tool_done(1, {"id": "c1", "name": "lab_overview"}, result)
            agent._tool_done(1, {"id": "c2", "name": "whats_due"}, result)
        self.assertEqual(emit.call_args_list[0].kwargs["refs"], [])
        self.assertEqual(len(emit.call_args_list[1].kwargs["refs"]), 2)


class FilesInTheBox(PanelBase):
    """A file added to the box is kept as a capture; the message names it and
    the model reads it with get_capture."""

    def add(self, client, name, body):
        return client.post("/ai/files", data={"file": (io.BytesIO(body), name)}, content_type="multipart/form-data")

    def test_kept_as_a_capture_and_read_with_get_capture(self):
        r = self.add(self.m, "weights.csv", b"mouse,g\n1043,21.5\n")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        f = r.get_json()
        self.assertEqual((f["name"], f["kind"]), ("weights.csv", "text"))
        model = self.script([call("c1", "get_capture", capture_id=f["id"])], say("Mouse 1043 weighs 21.5 g."))
        self.model(self.m)
        conv = self.m.post("/ai/conversations").get_json()["conversation"]
        r = self.m.post(f"/ai/conversations/{conv['id']}/messages",
                        json={"text": "What does it weigh?", "captures": [f["id"]]})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        asked = model.seen[0][-1]["content"]
        self.assertEqual(asked, f"What does it weigh?\n\n[Attached: capture #{f['id']}, weights.csv]")
        self.assertIn("1043,21.5", model.seen[1][-1]["content"])      # get_capture's answer: the file's text

    def test_a_file_alone_is_enough_and_only_ones_own(self):
        f = self.add(self.m, "gel.png", b"\x89PNG\r\n\x1a\n").get_json()
        self.assertEqual(f["kind"], "image")
        self.script(say("A gel."))
        self.model(self.m)
        conv = self.m.post("/ai/conversations").get_json()["conversation"]
        self.assertEqual(self.m.post(f"/ai/conversations/{conv['id']}/messages",
                                     json={"captures": [f["id"]]}).status_code, 200)
        other = self.o.post("/ai/conversations").get_json()["conversation"]
        r = self.o.post(f"/ai/conversations/{other['id']}/messages", json={"text": "hi", "captures": [f["id"]]})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.add(self.m, "notes.exe", b"MZ").status_code, 400)
        self.assertEqual(self.m.post("/ai/files").status_code, 400)


class Auto(unittest.TestCase):
    def test_auto_stands_for_the_suggested_model_or_a_clis_own(self):
        self.assertEqual(ai_settings.auto_model("anthropic"), ai_settings.PROVIDERS["anthropic"]["placeholder"])
        self.assertEqual(providers.for_settings({"provider": "anthropic", "model": ""}, "k").model,
                         ai_settings.auto_model("anthropic"))
        self.assertEqual(providers.for_settings({"provider": "openai", "model": "gpt-x"}, "k").model, "gpt-x")
        self.assertTrue(ai_settings.has_auto("claude_code"))
        self.assertEqual(ai_settings.auto_model("claude_code"), "")
        for provider in ("local", "other"):      # only the server knows what it has: chosen, never Auto
            self.assertFalse(ai_settings.has_auto(provider))

    def test_the_line_under_the_box_is_short(self):
        cli = ai_settings.destination({"provider": "claude_code"})
        self.assertEqual(cli["short"], "Goes to Anthropic (US)")
        self.assertIn("through Claude Code", cli["text"])
        self.assertEqual(ai_settings.destination({"provider": "local"})["short"], "Stays in the lab")
