"""Proposals in the AI panel (app/ai_routes.py, app/proposal_preview.py): a
card shows each change and what it will change on the page; it is approved
or discarded right there, by its person alone; a reply sends it back and the
AI proposes again in its place; and the calendar shows, dashed, what pending
proposals would put on it."""
from __future__ import annotations

import json
from datetime import date, timedelta
from types import SimpleNamespace
from unittest import mock

from tests.base import AppTestCase, days_ago, days_ahead, execute, one, uniq

from app import api
from app import ai_agent as agent, ai_providers as providers, proposal_preview, proposals
from app.app import app
from app.db import SessionLocal


def call(cid, name, **arguments):
    return {"type": "tool_call", "id": cid, "name": name, "arguments": arguments}


def say(text):
    return [{"type": "text", "delta": text}]


def litter(cage, **extra):
    return {"action": "litter_born", "target": {"kind": "cage", "id": cage}, "fields": {"date": days_ago(1)}, **extra}


class Base(AppTestCase):
    def setUp(self):
        super().setUp()
        api.rate.reset()
        execute("delete from app_settings where key in ('ai_panel', 'ai_models')")
        execute("insert into app_settings (key, value) values ('ai_panel', 'on')")
        self.addCleanup(execute, "delete from app_settings where key in ('ai_panel', 'ai_models')")
        runs = mock.patch.object(agent, "start", side_effect=lambda *a: agent.run_turn(*a))
        runs.start()
        self.addCleanup(runs.stop)
        with mock.patch.object(providers.LocalProvider, "models", return_value=["qwen3"]):
            self.m.post("/ai/settings", json={"base_url": "http://127.0.0.1:11434/v1", "model": "qwen3"})

    def script(self, *replies):
        p = providers.ScriptedProvider(list(replies))
        patch = mock.patch.object(providers, "override", p)
        patch.start()
        self.addCleanup(patch.stop)
        return p

    def turn(self, text, cid=None, **body):
        if cid is None:
            cid = self.m.post("/ai/conversations").get_json()["conversation"]["id"]
        r = self.m.post(f"/ai/conversations/{cid}/messages", json={"text": text, **body})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return cid, self.m.get(f"/ai/conversations/{cid}/events?since=0").get_json()["events"]

    def proposed(self, cage):
        self.script([call("c1", "propose_changes", summary="Litter yesterday", changes=[litter(cage)])],
                    say("Proposed."))
        cid, events = self.turn("Litter in that cage yesterday")
        return cid, next(e for e in events if e["kind"] == "proposal")


class TheCard(Base):
    def test_shows_each_change_and_what_it_will_change(self):
        cage = self.make_cage(self.m, uniq("C"), purpose="Breeding")
        _cid, card = self.proposed(cage)
        self.assertEqual(card["status"], "pending")
        self.assertEqual(len(card["changes"]), 1)
        self.assertTrue(card["changes"][0]["ok"])
        self.assertTrue(card["changes"][0]["summary"])
        self.assertIn(cage, [r["id"] for r in card["will_change"] if r["kind"] == "cage"])
        # Drawn the same when the panel opens again.
        shown = next(m for m in self.m.get("/ai/state").get_json()["conversation"]["messages"]
                     if m["role"] == "proposal")
        self.assertEqual(shown["will_change"], card["will_change"])

    def test_approved_right_there_and_only_by_its_person(self):
        cage = self.make_cage(self.m, uniq("C"), purpose="Breeding")
        _cid, card = self.proposed(cage)
        self.assertIsNone(one("select date_give_birth from mouse_cages where id=?", cage))
        refused = self.o.post(f"/ai/proposals/{card['id']}/approve")
        self.assertEqual(refused.status_code, 409)
        self.assertIsNone(refused.get_json()["card"])
        r = self.m.post(f"/ai/proposals/{card['id']}/approve")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(r.get_json()["card"]["status"], "approved")
        self.assertEqual(r.get_json()["card"]["will_change"], [])
        self.assertIsNotNone(one("select date_give_birth from mouse_cages where id=?", cage))
        again = self.m.post(f"/ai/proposals/{card['id']}/approve")
        self.assertEqual(again.status_code, 409)
        self.assertEqual(again.get_json()["card"]["status"], "approved")

    def test_discarded_right_there(self):
        cage = self.make_cage(self.m, uniq("C"), purpose="Breeding")
        _cid, card = self.proposed(cage)
        r = self.m.post(f"/ai/proposals/{card['id']}/discard")
        self.assertEqual(r.get_json()["card"]["status"], "discarded")
        self.assertIsNone(one("select date_give_birth from mouse_cages where id=?", cage))
        self.assertEqual(self.m.post(f"/ai/proposals/{card['id']}/approve").status_code, 409)

    def test_one_that_cant_be_applied_cant_be_approved(self):
        self.script([call("c1", "propose_changes", summary="Nonsense", changes=[
            {"action": "litter_born", "target": {"kind": "cage", "id": 999999999}, "fields": {"date": days_ago(1)}}])],
            say("Proposed."))
        _cid, events = self.turn("Litter in cage nowhere")
        card = next(e for e in events if e["kind"] == "proposal")
        self.assertEqual(card["status"], "invalid")
        self.assertTrue(card["errors"])
        self.assertEqual(self.m.post(f"/ai/proposals/{card['id']}/approve").status_code, 409)


class AskingForChanges(Base):
    def test_a_reply_sends_it_back_and_the_ai_proposes_again_in_its_place(self):
        cage = self.make_cage(self.m, uniq("C"), purpose="Breeding")
        cid, card = self.proposed(cage)
        model = self.script([call("c2", "propose_changes", summary="Litter two days ago", replaces=card["id"],
                                  changes=[{**litter(cage), "fields": {"date": days_ago(2)}}])], say("Corrected."))
        _cid, events = self.turn("It was two days ago, not yesterday", cid=cid, revise=card["id"])
        self.assertEqual(one("select reason from proposals where id=?", card["id"]), "It was two days ago, not yesterday")
        # The model was told which proposal came back, why, and how to replace it.
        system = model.seen[0][0]["content"]
        self.assertIn(f"sent proposal #{card['id']} back", system)
        self.assertIn(f"replaces set to {card['id']}", system)
        new = [e for e in events if e["kind"] == "proposal"][-1]
        self.assertEqual(new["replaces"], card["id"])
        self.assertEqual(one("select status from proposals where id=?", card["id"]), "superseded")
        shown = {m["id"]: m["status"] for m in self.m.get("/ai/state").get_json()["conversation"]["messages"]
                 if m["role"] == "proposal"}
        self.assertEqual(shown, {card["id"]: "superseded", new["id"]: "pending"})

    def test_only_a_proposal_still_waiting_goes_back(self):
        cage = self.make_cage(self.m, uniq("C"), purpose="Breeding")
        cid, card = self.proposed(cage)
        self.m.post(f"/ai/proposals/{card['id']}/discard")
        r = self.m.post(f"/ai/conversations/{cid}/messages", json={"text": "change it", "revise": card["id"]})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.o.post(f"/ai/conversations/{cid}/messages",
                                     json={"text": "x", "revise": card["id"]}).status_code, 404)


class OnTheCalendar(Base):
    def make(self, changes, owner=None):
        with SessionLocal() as s:
            p = proposals.create(app, s, owner or self.member, changes, summary="Plan", source="AI panel")
            return p.id, p.status

    def feed(self, client):
        start, end = days_ago(3), days_ahead(40)
        return [i for i in client.get(f"/calendar/events.json?start={start}&end={end}").get_json()["items"]
                if i["kind"] == "proposed"]

    def test_what_a_pending_proposal_would_put_there_dashed_and_its_owners_alone(self):
        pid, status = self.make([
            {"action": "task_new", "fields": {"title": "Order tamoxifen", "date": days_ahead(2)}},
            {"action": "calendar_event_new", "fields": {"title": "Lab meeting", "date": days_ahead(3), "time": "14:00",
                                                        "end_time": "15:30"}}])
        self.assertEqual(status, "pending")
        items = self.feed(self.m)
        mine = {i["title"]: i for i in items if i["raw"]["proposal"] == pid}
        self.assertEqual(set(mine), {"Order tamoxifen", "Lab meeting"})
        self.assertTrue(mine["Order tamoxifen"]["isAllday"])
        self.assertEqual(mine["Lab meeting"]["start"][11:16], "14:00")
        self.assertEqual(mine["Lab meeting"]["end"][11:16], "15:30")
        self.assertTrue(all(i["isReadOnly"] and i["calendarId"] == "proposed" for i in items))
        self.assertIn(f"#proposal-{pid}", mine["Lab meeting"]["raw"]["href"])
        self.assertFalse([i for i in self.feed(self.o) if i["raw"]["proposal"] == pid])
        self.assertIn("Proposed changes", self.get_ok(self.m, "/calendar"))
        # Once decided, it is no longer a preview.
        self.m.post(f"/ai/proposals/{pid}/discard")
        self.assertFalse([i for i in self.feed(self.m) if i["raw"]["proposal"] == pid])

    def test_an_experiments_regimen_by_day(self):
        start = date.today() + timedelta(days=5)
        change = SimpleNamespace(action="experiment_new", summary="", request_json=json.dumps({"fields": {
            "name": "TAM cohort", "start_date": start.isoformat(), "readout_day": 14,
            "steps": [{"days": "1-5", "kind": "injection", "agent": "Tamoxifen", "group": "TAM"},
                      {"days": "bad", "kind": "x"}]}}))
        with app.test_request_context():
            dated = proposal_preview._dated(change)
        self.assertEqual(len(dated), 6)
        self.assertEqual(dated[0][0], "TAM cohort: Tamoxifen injection (TAM), day 1")
        self.assertEqual(dated[0][1].date(), start)
        self.assertEqual(dated[4][1].date(), start + timedelta(days=4))
        self.assertEqual(dated[-1][0], "TAM cohort: readout, day 14")
        self.assertEqual(dated[-1][1].date(), start + timedelta(days=13))

    def test_a_change_without_a_date_puts_nothing_there(self):
        for request in ({"fields": {"title": "Someday"}}, {"fields": {"date": "soon"}}, "not json", {"fields": []}):
            change = SimpleNamespace(action="task_new", summary="",
                                     request_json=request if isinstance(request, str) else json.dumps(request))
            self.assertEqual(proposal_preview._dated(change), [])
