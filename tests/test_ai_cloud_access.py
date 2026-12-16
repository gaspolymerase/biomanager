"""Cloud models person by person (app/ai_settings.py cloud_*): while the lab
allows only local models, a member asks its admins for providers in the US,
in China or both; an admin approves all, one region or none; the approval
opens those providers for that person alone, and each unavailable provider
in Settings says why."""
from __future__ import annotations

from tests.base import client_for, execute, make_user, one, uniq, user_id
from tests.test_ai_keys import KeysBase, models_answer

from app import ai_settings
from app.db import SessionLocal


class CloudBase(KeysBase):
    def setUp(self):
        super().setUp()
        execute("delete from app_settings where key like 'ai_cloud%'")
        self.addCleanup(execute, "delete from app_settings where key like 'ai_cloud%'")

    def ask(self, client, regions=("US", "China"), note=""):
        return client.post("/ai/cloud/request", json={"regions": list(regions), "note": note})

    def answer(self, username, regions):
        return self.a.post("/ai/lab/cloud", json={"username": username, "regions": list(regions)})

    def notes_for(self, username):
        return one("select count(*) from notifications where recipient_username=? and category='account'",
                   username)


class Asking(CloudBase):
    def test_a_member_asks_and_every_admin_is_told(self):
        before = self.notes_for(self.admin)
        out = self.ask(self.m, note="to try Claude on the colony").get_json()["cloud"]
        self.assertEqual(out["requested"], ["US", "China"])
        self.assertEqual(out["allowed"], [])
        self.assertEqual(self.notes_for(self.admin), before + 1)
        page = self.get_ok(self.a, "/settings")
        self.assertIn("to try Claude on the colony", page)
        self.assertIn('data-ai-grant="US"', page)
        # The person sees it waiting, and the providers say so.
        page = self.get_ok(self.m, "/settings")
        self.assertIn("data-ai-ask-cancel", page)
        self.assertIn("waiting for approval", page.split('value="anthropic"')[1][:900])

    def test_nothing_to_ask_for(self):
        r = self.ask(self.m, regions=())
        self.assertEqual(r.status_code, 400)
        self.allow_any()
        self.assertEqual(self.ask(self.m).status_code, 400)     # everything is allowed already

    def test_taken_back(self):
        self.ask(self.m)
        out = self.m.post("/ai/cloud/cancel").get_json()["cloud"]
        self.assertEqual(out["requested"], [])
        self.assertNotIn("data-ai-ask-cancel", self.get_ok(self.m, "/settings"))

    def test_only_an_admin_answers(self):
        self.ask(self.m)
        self.assertEqual(self.m.post("/ai/lab/cloud", json={"username": self.member, "regions": ["US"]})
                         .status_code, 403)


class Approving(CloudBase):
    def test_us_only_opens_the_us_providers_for_that_person_alone(self):
        self.ask(self.m)
        before = self.notes_for(self.member)
        out = self.answer(self.member, ["US"]).get_json()
        self.assertEqual(out["regions"], ["US"])
        self.assertEqual(out["requests"], [])
        self.assertEqual([g["username"] for g in out["granted"]], [self.member])
        self.assertEqual(self.notes_for(self.member), before + 1)
        self.calls(models_answer("claude-sonnet-5-5"))
        self.assertEqual(self.save(self.m).status_code, 200)
        # A Chinese provider is still closed to them, and says why.
        r = self.save(self.m, provider="deepseek", model="deepseek-chat")
        self.assertEqual(r.status_code, 400)
        self.assertIn("only some cloud providers", r.get_json()["error"])
        # Another member is not approved by it.
        other = client_for(make_user(uniq("other")))
        self.assertEqual(self.save(other).status_code, 400)

    def test_the_approval_holds_at_every_turn_and_ends_when_taken_back(self):
        self.answer(self.member, ["US", "China"])
        self.calls(models_answer("claude-sonnet-5-5"))
        self.assertEqual(self.save(self.m).status_code, 200)
        self.answer(self.member, [])
        conv = self.m.post("/ai/conversations").get_json()["conversation"]
        self.m.post(f"/ai/conversations/{conv['id']}/messages", json={"text": "hi"})
        events = self.m.get(f"/ai/conversations/{conv['id']}/events?since=0").get_json()["events"]
        self.assertIn("allows only models on this computer",
                      next(e for e in events if e["kind"] == "error")["message"])

    def test_declined(self):
        self.ask(self.m)
        before = self.notes_for(self.member)
        out = self.answer(self.member, []).get_json()
        self.assertEqual(out["requests"], [])
        self.assertEqual(out["granted"], [])
        self.assertEqual(self.notes_for(self.member), before + 1)
        self.assertIn("data-ai-ask-send", self.get_ok(self.m, "/settings"))

    def test_an_outside_server_needs_both_regions(self):
        with SessionLocal() as s:
            self.assertEqual(ai_settings.needed_regions("other", "https://api.example.com/v1"), {"US", "China"})
            self.assertEqual(ai_settings.needed_regions("other", "http://127.0.0.1:1234/v1"), set())
            self.assertEqual(ai_settings.needed_regions("qwen_code"), {"China"})
            self.assertEqual(ai_settings.needed_regions("local"), set())
            self.assertEqual(ai_settings.refusal(s, None, "local"), "")

    def test_the_lab_allowing_any_provider_approves_everyone(self):
        self.allow_any()
        with SessionLocal() as s:
            self.assertEqual(ai_settings.cloud_allowed(s, self.member), {"US", "China"})

    def test_forgotten_when_the_account_is_disabled(self):
        who = make_user(uniq("leaver"))
        self.answer(who, ["US"])
        self.assertEqual(one("select count(*) from app_settings where key=?", f"ai_cloud:{who}"), 1)
        self.a.post(f"/admin/users/{user_id(who)}/disable")
        self.assertEqual(one("select count(*) from app_settings where key=?", f"ai_cloud:{who}"), 0)


class Reasons(CloudBase):
    ON_THE_DESKTOP = False      # a lab server's page in a browser
    def test_a_cli_says_where_it_runs(self):
        page = self.get_ok(self.m, "/settings")
        self.assertIn("Desktop app only", page.split('value="claude_code"')[1][:900])
