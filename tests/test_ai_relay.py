"""The AI panel on a person's own CLI when their desktop app's window shows
the lab's server through its relay (app/ai_relay.py): the relay reports this
computer's CLIs, the server checks the lab's policy and hands the turn to
the relay, which runs it here and sends its steps back to be kept."""
from __future__ import annotations

import json
import time
from unittest import mock

from werkzeug.security import generate_password_hash

from tests.base import AppTestCase, app, days_ago, execute, make_user, one, rows, uniq, user_id  # isort: skip
from tests.test_ai_cli import FakeCli, assistant, claude_stream, result, text_delta, tool_result, tool_use
from tests.test_relay import PASSWORD, LabServer, ask

from app import ai_accounts, ai_agent as agent, ai_providers as providers, ai_relay, api
from biofamily_ai import cli as ai_cli

READY = {"v": 1, "clis": {"claude_code": {"installed": True, "version": "2.1.339 (Claude Code)", "signed_in": True},
                          "codex": {"installed": False, "version": "", "signed_in": None}}}


def forget_models():
    """This computer's list of models (app/ai_accounts.py), emptied."""
    ai_accounts._path().unlink(missing_ok=True)


def keep(provider="claude_code", model="", **account):
    """A model kept on this computer, last in the list; its account."""
    acct = ai_accounts.add_account(provider, **account)
    ai_accounts.add_entry(acct["id"], model)
    return acct


def lab_on(models="any"):
    execute("delete from app_settings where key in ('ai_panel', 'ai_models')")
    execute("insert into app_settings (key, value) values ('ai_panel', 'on'), ('ai_models', ?)", models)


class Base(AppTestCase):
    def setUp(self):
        super().setUp()
        api.rate.reset()
        lab_on()
        self.addCleanup(execute, "delete from app_settings where key in ('ai_panel', 'ai_models')")
        self.who = make_user(uniq("tech"))
        execute("update users set password_hash=? where username=?", generate_password_hash(PASSWORD), self.who)
        forget_models()
        self.addCleanup(forget_models)
        self.addCleanup(execute, "delete from api_tokens where kind='ai_panel'")

    def device(self, platform="mac"):
        r = app.test_client().post("/api/devices/join", json={"username": self.who, "password": PASSWORD,
                                                               "name": "Bench Mac", "platform": platform,
                                                               "app_version": "3.2.0"})
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()["token"]

    def headers(self, token, report=READY):
        out = {"Authorization": f"Bearer {token}", "Sec-Fetch-Site": "same-origin"}
        if report is not None:
            out[ai_relay.REPORT] = json.dumps(report)
        return out

    def choose_cli(self, provider="claude_code"):
        execute("delete from app_settings where key=?", f"ai_model:{self.who}")
        execute("insert into app_settings (key, value) values (?, ?)", f"ai_model:{self.who}",
                json.dumps({"provider": provider, "base_url": "", "model": ""}))


class TheServer(Base):
    """What the server does with a window that comes through a relay."""

    def test_settings_offers_the_cli_with_this_computers_state(self):
        c = app.test_client()
        page = c.get("/settings", headers=self.headers(self.device())).get_data(as_text=True)
        tile = page[page.index('value="claude_code"') - 200:page.index('value="claude_code"') + 400]
        self.assertNotIn("disabled", tile.split(">")[0])
        self.assertIn("ready", tile)
        codex = page[page.index('value="codex"'):page.index('value="codex"') + 400]
        self.assertTrue(codex.split(">")[0].endswith("disabled"))
        self.assertIn("not installed", codex)
        self.assertNotIn("In the desktop app only.", page)

    def test_a_desktop_from_before_is_told_to_update_and_a_browser_to_use_the_desktop(self):
        c = app.test_client()
        old = {**self.headers(self.device(), report=None), "X-BioManager-Version": "2.14.0"}
        with mock.patch("app.devices.version", return_value="3.2.0"):
            page = c.get("/settings", headers=old).get_data(as_text=True)
        # Its version and the server's, and where it updates itself: not a link to get the app it is.
        self.assertIn("This computer has BioManager 2.14.0, older than the lab’s server (3.2.0).", page)
        self.assertIn("Check for Updates… in the BioManager menu.", page)
        routes = page[page.index('data-route="sub"'):page.index('data-route="lab"')]
        self.assertNotIn("Get the desktop app", routes)
        self.assertNotIn("In the desktop app only.", routes)
        key_tile = page[page.index('value="anthropic"'):page.index('value="anthropic"') + 600]
        self.assertIn("desktop app too old", key_tile)
        r = c.post("/ai/settings", json={"provider": "claude_code"}, headers=old)
        self.assertEqual(r.status_code, 400)
        self.assertIn("Check for Updates…", r.get_json()["error"])
        page = c.get("/settings", headers={**self.headers(self.device("windows"), report=None)}).get_data(as_text=True)
        self.assertIn("Check for Updates… in the Help menu.", page)
        # A phone's device, or a browser: the desktop app only.
        page = c.get("/settings", headers=self.headers(self.device("ios"), report=None)).get_data(as_text=True)
        self.assertIn("In the desktop app only.", page)

    def test_a_browser_cant_claim_to_be_a_relay(self):
        from tests.base import client_for
        c = client_for(self.who)
        r = c.post("/ai/settings", json={"provider": "claude_code"},
                   headers={ai_relay.REPORT: json.dumps(READY), "Sec-Fetch-Site": "same-origin"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("desktop app", r.get_json()["error"])

    def test_saved_says_what_this_computer_has(self):
        token = self.device()
        out = app.test_client().post("/ai/settings", json={"provider": "claude_code"},
                                     headers=self.headers(token)).get_json()
        self.assertTrue(out["reachable"], out)
        self.assertIn("2.1.339", out["message"])
        out = app.test_client().post("/ai/settings", json={"provider": "codex"}, headers=self.headers(token)).get_json()
        self.assertFalse(out["reachable"])
        self.assertIn("isn't installed on this computer", out["message"])

    def test_the_lab_must_allow_providers_outside_it(self):
        token = self.device()
        lab_on("local")
        page = app.test_client().get("/settings", headers=self.headers(token)).get_data(as_text=True)
        self.assertIn("Needs an admin’s approval in your lab.", page)
        # The desktop says which model it calls before it does: the server refuses its region.
        c = app.test_client()
        cid = c.post("/ai/conversations", headers=self.headers(token)).get_json()["conversation"]["id"]
        job = c.post(f"/ai/conversations/{cid}/messages", json={"text": "hi"},
                     headers=self.headers(token)).get_json()["local_turn"]
        self.assertEqual(job["regions"], [])
        r = c.post(f"/api/devices/ai-turns/{cid}", headers=self.headers(token), json={"ops": [
            {"op": "model", "provider": "anthropic", "label": "Anthropic"}]})
        self.assertIn("Ask an admin", r.get_json()["refused"])
        # Another server outside the lab needs every region; one on the lab's network none.
        r = c.post(f"/api/devices/ai-turns/{cid}", headers=self.headers(token), json={"ops": [
            {"op": "model", "provider": "other", "base_url": "https://api.example.com/v1", "label": "Other"}]})
        self.assertIn("refused", r.get_json())
        for provider, url in (("local", "http://127.0.0.1:11434/v1"), ("other", "http://10.0.0.5:8000/v1")):
            r = c.post(f"/api/devices/ai-turns/{cid}", headers=self.headers(token), json={"ops": [
                {"op": "model", "provider": provider, "base_url": url, "label": "In the lab"}]})
            self.assertNotIn("refused", r.get_json())
        # Approved for the US by an admin: Anthropic now, not DeepSeek.
        execute("delete from app_settings where key=?", f"ai_cloud:{self.who}")
        from app import ai_settings
        from app.db import SessionLocal
        with SessionLocal() as s:
            admin = make_user(uniq("pi"), role="admin")
            ai_settings.grant_cloud(s, admin, self.who, ["US"])
            s.commit()
        r = c.post(f"/api/devices/ai-turns/{cid}", headers=self.headers(token), json={"ops": [
            {"op": "model", "provider": "anthropic", "label": "Anthropic"}]})
        self.assertNotIn("refused", r.get_json())
        r = c.post(f"/api/devices/ai-turns/{cid}", headers=self.headers(token), json={"ops": [
            {"op": "model", "provider": "deepseek", "label": "DeepSeek"}]})
        self.assertIn("refused", r.get_json())

    def test_the_turn_is_handed_to_the_relay_with_a_propose_only_token(self):
        token = self.device()
        self.choose_cli()
        c = app.test_client()
        cid = c.post("/ai/conversations", headers=self.headers(token)).get_json()["conversation"]["id"]
        with mock.patch.object(agent, "start") as start:
            r = c.post(f"/ai/conversations/{cid}/messages", json={"text": "What is due?",
                                                                 "context": {"title": "Home", "path": "/home"}},
                       headers=self.headers(token))
        start.assert_not_called()                         # the server runs nothing itself
        self.assertEqual(r.headers.get(ai_relay.TURN), "1")
        self.assertIn("no-transform", r.headers.get("Cache-Control"))   # the lab's Caddy leaves it uncompressed
        job = r.get_json()["local_turn"]
        self.assertEqual((job["conversation"], job["mcp_path"], job["regions"]), (cid, "/api/v1/mcp", ["China", "US"]))
        self.assertNotIn("token_id", job)
        self.assertEqual(one("select scope from api_tokens where token_hash=?", api.token_hash(job["token"])), "propose")
        self.assertEqual(one("select kind from api_tokens where token_hash=?", api.token_hash(job["token"])), "ai_panel")
        self.assertIn("Home (/home)", job["messages"][0]["content"])
        self.assertEqual(job["messages"][-1], {"role": "user", "content": "What is due?"})
        self.assertEqual(one("select status from ai_conversations where id=?", cid), "running")

    def test_keys_are_not_kept_or_used_on_the_server(self):
        from tests.base import client_for
        c = client_for(self.who)
        r = c.post("/ai/settings", json={"provider": "deepseek", "key": "sk-abcdefgh12345678"},
                   headers={"Sec-Fetch-Site": "same-origin"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("desktop app", r.get_json()["error"])
        self.assertEqual(one("select count(*) from ai_keys where owner_username=?", self.who), 0)
        # A key kept there before: a browser's turn doesn't use it.
        execute("delete from app_settings where key=?", f"ai_model:{self.who}")
        execute("insert into app_settings (key, value) values (?, ?)", f"ai_model:{self.who}",
                json.dumps({"provider": "deepseek", "base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat"}))
        with mock.patch.object(agent, "start", side_effect=lambda *a: agent.run_turn(*a)):
            cid = c.post("/ai/conversations").get_json()["conversation"]["id"]
            c.post(f"/ai/conversations/{cid}/messages", json={"text": "hi"}, headers={"Sec-Fetch-Site": "same-origin"})
        events = c.get(f"/ai/conversations/{cid}/events?since=0").get_json()["events"]
        self.assertIn("desktop app", next(e for e in events if e["kind"] == "error")["message"])

    def test_its_steps_are_kept_and_only_the_persons_own_proposal_is_a_card(self):
        token = self.device()
        self.choose_cli()
        c = app.test_client()
        cid = c.post("/ai/conversations", headers=self.headers(token)).get_json()["conversation"]["id"]
        job = c.post(f"/ai/conversations/{cid}/messages", json={"text": "hi"},
                     headers=self.headers(token)).get_json()["local_turn"]
        someone = make_user(uniq("other"))
        from app import proposals
        from app.db import SessionLocal
        cage = self.make_cage(self.m, uniq("C"), purpose="Breeding")
        with SessionLocal() as s:
            theirs = proposals.create(app, s, someone, [{"action": "litter_born", "target": {"kind": "cage", "id": cage},
                                                         "fields": {"date": days_ago(1)}}], summary="Not yours",
                                      source="AI panel").id
        call = {"id": "t1", "name": "propose_changes", "arguments": {}}
        steps = f"/api/devices/ai-turns/{cid}"
        r = c.post(steps, headers=self.headers(token), json={"ops": [
            {"op": "text", "delta": "Looking."},
            {"op": "save", "role": "assistant", "content": "Looking.", "tool_calls_json": json.dumps([call])},
            {"op": "tool", "call": call},
            {"op": "save", "role": "tool", "content": json.dumps({"id": theirs}), "tool_call_id": "t1"},
            {"op": "tool_done", "call": call, "result": {"id": theirs, "review_url": "/x"}},
            {"op": "usage", "input": 5, "output": 2}]})
        self.assertEqual(r.get_json(), {"ok": True, "running": True, "stop": False})
        # Another person's device can't write into this conversation.
        self.who, mine = make_user(uniq("tech")), self.who
        execute("update users set password_hash=? where username=?", generate_password_hash(PASSWORD), self.who)
        other = self.device()
        self.assertEqual(c.post(steps, headers=self.headers(other), json={"ops": []}).status_code, 404)
        self.who = mine
        # Stop, from the panel: the next beat says so.
        c.post(f"/ai/conversations/{cid}/stop", headers=self.headers(token))
        self.assertTrue(c.post(steps, headers=self.headers(token), json={"ops": []}).get_json()["stop"])
        r = c.post(steps, headers=self.headers(token), json={"ops": [
            {"op": "save", "role": "assistant", "content": "Stopped there."},
            {"op": "end", "reason": "stopped", "token": job["token"]}]})
        self.assertFalse(r.get_json()["running"])
        events = c.get(f"/ai/conversations/{cid}/events?since=0", headers=self.headers(token)).get_json()
        kinds = [e["kind"] for e in events["events"]]
        self.assertEqual(events["status"], "idle")
        self.assertIn("tool_done", kinds)
        self.assertNotIn("proposal", kinds)                 # someone else's proposal is never drawn here
        self.assertEqual(events["events"][-1]["reason"], "stopped")
        self.assertIsNone(one("select id from api_tokens where token_hash=?", api.token_hash(job["token"])))
        self.assertEqual([m["role"] for m in c.get("/ai/state", headers=self.headers(token)).get_json()
                          ["conversation"]["messages"]], ["user", "assistant", "step", "assistant"])
        # Once ended, more steps are refused.
        self.assertEqual(c.post(steps, headers=self.headers(token), json={"ops": []}).status_code, 409)


class TheSettingsPane(Base):
    """Settings → AI panel as each person sees it: what stops a model says what
    to do about it, and each thing is said once."""

    def page(self, token=None, report=READY):
        return app.test_client().get("/settings", headers=self.headers(token or self.device(), report=report)).get_data(as_text=True)

    @staticmethod
    def tile(page, provider):
        """What a provider's tile shows (its full reason is its tooltip)."""
        at = page.index(f'value="{provider}"')
        return page[page.index(">", page.rindex("<label", 0, at)) + 1:page.index("</label>", at)]

    def test_an_admin_is_pointed_to_the_labs_choice_not_told_to_ask_an_admin(self):
        execute("update users set role='admin' where username=?", self.who)
        lab_on("local")
        page = self.page()
        self.assertNotIn("Needs an admin’s approval in your lab.", page)
        self.assertNotIn("data-ai-ask-send", page)
        self.assertIn('Allow it below, under <a href="#ai" data-ai-to-lab>Models the lab allows</a>.', page)
        self.assertIn("allow it below", self.tile(page, "claude_code"))
        self.assertIn('id="ai-lab"', page)
        # Its colours come after the lab's choices, not between the person's models and them.
        self.assertLess(page.index("data-ai-lab"), page.index("data-ai-cell"))
        # A member still asks.
        execute("update users set role='member' where username=?", self.who)
        page = self.page()
        self.assertIn("Needs an admin’s approval in your lab.", page)
        self.assertIn("data-ai-ask-send", page)
        self.assertNotIn("Your lab allows only", self.tile(page, "claude_code"))   # said once, beneath the tiles

    def test_everyones_keys_are_shown_to_an_admin_only_while_some_are_left_on_the_server(self):
        execute("update users set role='admin' where username=?", self.who)
        token = self.device()
        self.assertNotIn("Everyone’s API keys", self.page(token))
        from app import ai_settings
        from app.db import SessionLocal
        with SessionLocal() as s:
            ai_settings.save_key(s, make_user(uniq("old")), "anthropic", "sk-ant-from-before-0000wxyz")
            s.commit()
        self.addCleanup(execute, "delete from ai_keys")
        self.assertIn("Everyone’s API keys", self.page(token))

    def test_the_desktop_keeps_keys_and_its_form_opens_from_a_button(self):
        page = self.page()
        self.assertIn("Kept encrypted on this computer, never on the lab’s server", page)
        self.assertNotIn("Kept encrypted on this server", page)
        # ai-settings.js opens the form by itself only while the list is empty.
        self.assertIn('<div class="ai-add" data-ai-add hidden>', page)
        self.assertIn("data-ai-add-open", page)

    def test_a_browser_is_shown_where_to_get_the_desktop_app(self):
        from app import ai_routes
        page = self.page(self.device("ios"), report=None)
        self.assertIn(f'href="{ai_routes.DESKTOP_DOWNLOAD}"', page)
        self.assertIn("Get the desktop app", page)
        # Said on the way's tile, not again under each CLI's.
        self.assertIn("Desktop app only", self.tile(page, "claude_code"))
        self.assertNotIn("runs on your own computer", self.tile(page, "claude_code"))
        self.assertNotIn("data-ai-add hidden", page)        # no list here: the form is all there is

    def test_a_cli_tile_has_a_short_name_and_copies_its_install_command(self):
        codex = self.tile(self.page(), "codex")
        self.assertIn('<span class="ai-tile-name">Codex</span>', codex)
        self.assertIn('<span class="ai-tile-sub">your ChatGPT subscription</span>', codex)
        self.assertIn('data-ai-copy="npm install -g @openai/codex"', codex)
        self.assertNotIn("Install it on this computer", codex)

    def test_the_list_says_which_wait_for_the_labs_approval(self):
        keep("anthropic", key="sk-ant-demo-0000000000wxyz", label="Lab card")
        keep("local", base_url="http://127.0.0.1:11434/v1")
        order = ai_accounts.view(set(), with_balance=False)["order"]
        self.assertEqual([(o["label"], o["needs_approval"]) for o in order],
                         [("Anthropic · Lab card", True), ("A model on this computer or the lab network", False)])
        self.assertEqual(order[0]["why"], "needs an admin's approval")
        order = ai_accounts.view({"US"}, with_balance=False)["order"]
        self.assertEqual([o["needs_approval"] for o in order], [False, False])


class ThroughTheRelay(Base):
    """The desktop app joined to a lab server: Claude Code chosen and answering in the panel."""

    def setUp(self):
        super().setUp()
        from app import desktop_join
        self.addCleanup(desktop_join.forget)
        for patch in (mock.patch.object(ai_relay, "report", return_value=json.dumps(READY)),
                      mock.patch.object(ai_cli, "status", return_value=READY["clis"]["claude_code"])):
            patch.start()
            self.addCleanup(patch.stop)

    def own(self, base):
        return {"Content-Type": "application/json", "Accept": "application/json", "Origin": base}

    def wait_idle(self, base, cid):
        for _ in range(100):
            _s, _h, body = ask(base, "GET", f"/ai/conversations/{cid}/events?since=0", {"Accept": "application/json"})
            got = json.loads(body)
            if got["status"] == "idle" and got["events"] and got["events"][-1]["kind"] == "end":
                return got["events"]
            time.sleep(0.1)
        self.fail("the turn didn't end")

    def test_claude_code_is_chosen_and_answers_in_the_panel(self):
        from app import desktop_join
        code = uniq("C")
        cage = self.make_cage(self.m, code, purpose="Breeding")
        fake = FakeCli(claude_stream(
            text_delta("Let me look."),
            assistant({"type": "text", "text": "Let me look."}, tool_use("toolu_1", "resolve", q=f"cage {code}")),
            tool_result("toolu_1", {"matches": [{"ref": {"kind": "cage", "id": cage}, "label": f"Cage {code}"}]}),
            text_delta("It is a breeding cage."),
            assistant({"type": "text", "text": "It is a breeding cage."}),
            result()))
        tokens = one("select count(*) from api_tokens where kind='ai_panel'")
        with LabServer() as lab, mock.patch.object(providers, "override", fake), \
                mock.patch.object(ai_relay, "cli_provider", wraps=ai_relay.cli_provider) as made:
            self.assertTrue(desktop_join.join(lab.url, self.who, PASSWORD)["ok"])
            base = desktop_join.start_relay()
            # Chosen in Settings: kept on this computer, answered by the relay itself.
            status, _, body = ask(base, "POST", "/ai/local/accounts", self.own(base),
                                  json.dumps({"provider": "claude_code", "model": "sonnet"}).encode())
            self.assertEqual(status, 200, body)
            self.assertTrue(json.loads(body)["reachable"])
            self.assertEqual(json.loads(body)["state"]["first"]["label"], "Claude Code (sonnet)")
            _s, _h, body = ask(base, "POST", "/ai/conversations", self.own(base), b"{}")
            cid = json.loads(body)["conversation"]["id"]
            status, headers, body = ask(base, "POST", f"/ai/conversations/{cid}/messages", self.own(base),
                                        json.dumps({"text": f"What is cage {code}?"}).encode())
            self.assertEqual(status, 200, body)
            self.assertNotIn("local_turn", body)              # the page never sees the turn's token
            self.assertNotIn(ai_relay.TURN, headers)
            events = self.wait_idle(base, cid)
            acct, entry, mcp_url = made.call_args.args[:3]
            self.assertEqual(mcp_url, lab.url + "/api/v1/mcp")
            self.assertEqual((acct["provider"], entry["model"]), ("claude_code", "sonnet"))
        kinds = [e["kind"] for e in events]
        self.assertEqual(events[-1]["reason"], "done", events)
        self.assertIn("tool", kinds)
        done = next(e for e in events if e["kind"] == "tool_done")
        self.assertIn(cage, [x["id"] for x in done["refs"]])
        self.assertEqual("".join(e["delta"] for e in events if e["kind"] == "text"), "Let me look.It is a breeding cage.")
        self.assertIn("The person sees each record you read", fake.sent[0]["content"])
        self.assertEqual([r[0] for r in rows("select role from ai_messages where conversation_id_fk=? order by id", cid)],
                         ["user", "assistant", "tool", "assistant"])
        self.assertEqual(one("select count(*) from api_tokens where kind='ai_panel'"), tokens)

    def test_stop_in_the_panel_stops_the_cli_on_this_computer(self):
        from app import desktop_join

        class Slow(ai_cli.CliProvider):
            def __init__(self):
                super().__init__("claude_code")

            def stream(self, messages, _tools=None):
                yield {"type": "text", "delta": "Thinking"}
                for _ in range(200):
                    if self.stopping and self.stopping():
                        return
                    time.sleep(0.05)

        with LabServer() as lab, mock.patch.object(providers, "override", Slow()), \
                mock.patch.object(ai_relay, "HEARTBEAT", 0.2):
            desktop_join.join(lab.url, self.who, PASSWORD)
            base = desktop_join.start_relay()
            keep("claude_code")
            cid = json.loads(ask(base, "POST", "/ai/conversations", self.own(base), b"{}")[2])["conversation"]["id"]
            ask(base, "POST", f"/ai/conversations/{cid}/messages", self.own(base), json.dumps({"text": "hi"}).encode())
            time.sleep(0.3)
            ask(base, "POST", f"/ai/conversations/{cid}/stop", self.own(base), b"{}")
            events = self.wait_idle(base, cid)
        self.assertEqual(events[-1]["reason"], "stopped")

    def test_a_cli_missing_on_this_computer_says_so_in_the_panel(self):
        from app import desktop_join
        with LabServer() as lab, mock.patch.object(ai_cli, "find", return_value=""), \
                mock.patch.object(ai_cli, "status", return_value={"installed": True, "version": "", "signed_in": None}):
            desktop_join.join(lab.url, self.who, PASSWORD)
            base = desktop_join.start_relay()
            keep("claude_code")
            cid = json.loads(ask(base, "POST", "/ai/conversations", self.own(base), b"{}")[2])["conversation"]["id"]
            ask(base, "POST", f"/ai/conversations/{cid}/messages", self.own(base), json.dumps({"text": "hi"}).encode())
            events = self.wait_idle(base, cid)
        error = next(e for e in events if e["kind"] == "error")
        self.assertIn("isn't installed on this computer", error["message"])
        self.assertEqual(one("select count(*) from api_tokens where kind='ai_panel' and user_id_fk=?",
                             user_id(self.who)), 0)


    def turn(self, base, text="hi"):
        cid = json.loads(ask(base, "POST", "/ai/conversations", self.own(base), b"{}")[2])["conversation"]["id"]
        status, _, body = ask(base, "POST", f"/ai/conversations/{cid}/messages", self.own(base),
                              json.dumps({"text": text}).encode())
        self.assertEqual(status, 200, body)
        return cid, self.wait_idle(base, cid)

    def test_a_key_answers_from_this_computer_and_never_reaches_the_server(self):
        from app import desktop_join
        from tests.test_ai_panel import call, say
        code = uniq("C")
        cage = self.make_cage(self.m, code, purpose="Breeding")
        scripted = providers.ScriptedProvider([[call("c1", "resolve", q=f"cage {code}")], say("A breeding cage.")])
        key = "sk-desk" + uniq("k") + "WXYZ"
        with LabServer() as lab, mock.patch.object(providers, "override", scripted):
            desktop_join.join(lab.url, self.who, PASSWORD)
            base = desktop_join.start_relay()
            status, _, body = ask(base, "POST", "/ai/local/accounts", self.own(base), json.dumps(
                {"provider": "deepseek", "key": key, "model": "deepseek-chat", "label": "Lab card"}).encode())
            self.assertEqual(status, 200, body)
            self.assertNotIn(key, body)
            cid, events = self.turn(base, f"What is cage {code}?")
            _s, _h, state = ask(base, "GET", "/ai/local/state?regions=US", {"Accept": "application/json"})
        self.assertEqual(events[-1]["reason"], "done", events)
        # Its tools went to the lab server over HTTP, with the turn's token.
        done = next(e for e in events if e["kind"] == "tool_done")
        self.assertIn(cage, [x["id"] for x in done["refs"]])
        for table, column in (("ai_messages", "content"), ("ai_events", "data_json"), ("app_settings", "value")):
            self.assertEqual(one(f"select count(*) from {table} where {column} like ?", f"%{key}%"), 0)
        self.assertEqual(one("select count(*) from ai_keys where owner_username=?", self.who), 0)
        self.assertNotIn(key, ai_accounts._path().read_text(encoding="utf-8"))     # encrypted on this computer
        state = json.loads(state)
        self.assertEqual(state["accounts"][0]["last4"], "WXYZ")
        self.assertNotIn(key, json.dumps(state))
        self.assertEqual(state["accounts"][0]["why"], "needs an admin's approval")      # China, when only the US is

    def test_the_next_takes_over_when_one_is_out_of_quota_and_says_so(self):
        from app import desktop_join
        from tests.test_ai_panel import say
        tired = keep("deepseek", "deepseek-chat", key="sk-tired-12345678")
        fresh = keep("kimi", "kimi-k3", key="sk-fresh-12345678", label="Spare")

        def made(model, key=""):
            if key == "sk-tired-12345678":
                class Out:
                    def stream(self, messages, tools):
                        raise providers.ProviderError("DeepSeek says too many requests, or the account is out of credit (429).")
                        yield
                return Out()
            return providers.ScriptedProvider([[*say("From Kimi."), {"type": "usage", "input": 40, "output": 2}]])

        with LabServer() as lab, mock.patch.object(providers, "for_settings", side_effect=made):
            desktop_join.join(lab.url, self.who, PASSWORD)
            base = desktop_join.start_relay()
            cid, events = self.turn(base)
            # Out of quota: skipped next time, and the window says why.
            _s, _h, state = ask(base, "GET", "/ai/local/state?regions=US,China", {"Accept": "application/json"})
        self.assertEqual(events[-1]["reason"], "done", events)
        switched = next(e for e in events if e["kind"] == "model")
        self.assertEqual(switched["label"], "Kimi · Spare (kimi-k3)")
        self.assertEqual("".join(e["delta"] for e in events if e["kind"] == "text"), "From Kimi.")
        data = ai_accounts.load()
        self.assertEqual(ai_accounts.usage_of(data, fresh["id"])["today"], 42)
        self.assertEqual(ai_accounts.usage_of(data, tired["id"])["today"], 0)
        state = json.loads(state)
        self.assertTrue(state["order"][0]["why"].startswith("out of quota until"))
        self.assertEqual(state["first"]["label"], "Kimi · Spare (kimi-k3)")
        self.assertEqual(one("select provider from ai_conversations where id=?", cid), "kimi")

    def test_an_account_past_its_own_monthly_limit_is_skipped(self):
        from app import desktop_join
        capped = keep("deepseek", "deepseek-chat", key="sk-capped-12345678", monthly_limit=100)
        ai_accounts.add_usage(capped["id"], 90, 20)
        with LabServer() as lab:
            desktop_join.join(lab.url, self.who, PASSWORD)
            base = desktop_join.start_relay()
            _cid, events = self.turn(base)
        error = next(e for e in events if e["kind"] == "error")
        self.assertIn("its monthly limit is used up", error["message"])

    def test_the_order_and_the_first_one_are_the_persons_to_change(self):
        from app import desktop_join
        a = keep("deepseek", "deepseek-chat", key="sk-first-12345678")
        b = keep("kimi", "kimi-k3", key="sk-second-1234567")
        with LabServer() as lab:
            desktop_join.join(lab.url, self.who, PASSWORD)
            base = desktop_join.start_relay()
            state = json.loads(ask(base, "GET", "/ai/local/state", {})[2])
            ids = [e["id"] for e in state["order"]]
            ask(base, "POST", f"/ai/local/entries/{ids[1]}", self.own(base), json.dumps({"first": True}).encode())
            self.assertEqual([e["account"] for e in ai_accounts.load()["order"]], [b["id"], a["id"]])
            ask(base, "POST", f"/ai/local/accounts/{b['id']}/remove", self.own(base), b"{}")
            self.assertEqual([e["account"] for e in ai_accounts.load()["order"]], [a["id"]])
            # Another website can't change them.
            status, _, _ = ask(base, "POST", f"/ai/local/accounts/{a['id']}/remove",
                               {**self.own(base), "Origin": "https://elsewhere.example"}, b"{}")
            self.assertEqual(status, 403)


class TheDesktopsOwnWindow(Base):
    def test_its_turns_answer_from_the_list_it_keeps(self):
        from tests.test_ai_panel import say
        from tests.base import client_for
        keep("deepseek", "deepseek-chat", key="sk-own-123456789")
        c = client_for(self.who)
        with mock.patch("app.devices.on_this_computer", return_value=True), \
                mock.patch.object(providers, "override", providers.ScriptedProvider([say("Hello there.")])), \
                mock.patch.object(ai_relay, "start_own", side_effect=lambda *a: ai_relay.run_own(*a)):
            state = c.get("/ai/local/state").get_json()
            self.assertEqual(state["first"]["label"], "DeepSeek (deepseek-chat)")
            cid = c.post("/ai/conversations").get_json()["conversation"]["id"]
            c.post(f"/ai/conversations/{cid}/messages", json={"text": "hi"}, headers={"Sec-Fetch-Site": "same-origin"})
        events = c.get(f"/ai/conversations/{cid}/events?since=0").get_json()["events"]
        self.assertEqual("".join(e["delta"] for e in events if e["kind"] == "text"), "Hello there.")
        self.assertEqual(events[-1]["reason"], "done")
        # Not in a browser: the models are this computer's.
        self.assertEqual(c.get("/ai/local/state").status_code, 404)


class TheReport(AppTestCase):
    def test_it_says_at_once_which_clis_are_here_and_checks_the_rest_in_the_background(self):
        ai_relay._report.update(at=0.0, value="", checking=False)
        self.addCleanup(ai_relay._report.update, at=0.0, value="", checking=False)
        with mock.patch.object(ai_cli, "find", side_effect=lambda n: "/usr/local/bin/claude" if n == "claude_code" else ""), \
                mock.patch.object(ai_cli, "status", side_effect=lambda n: {
                    "installed": n == "claude_code", "version": "2.1 (Claude Code)" if n == "claude_code" else "",
                    "signed_in": True if n == "claude_code" else None, "token": "never"}):
            first = json.loads(ai_relay.report())
            self.assertTrue(first["clis"]["claude_code"]["installed"])
            for _ in range(50):
                if not ai_relay._report["checking"]:
                    break
                time.sleep(0.05)
            later = json.loads(ai_relay.report())
        self.assertEqual(later["clis"]["claude_code"], {"installed": True, "version": "2.1 (Claude Code)", "signed_in": True})
        self.assertNotIn("token", json.dumps(later))
