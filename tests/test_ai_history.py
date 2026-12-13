"""The AI panel's History (app/ai_history.py): past conversations listed,
opened again, kept, deleted, and gone 90 days after their last message unless
kept, with their messages and feed; the proposals they made stay."""
from __future__ import annotations

from datetime import datetime, timedelta

from tests.base import days_ago, execute, one, uniq
from tests.test_ai_panel import PanelBase, call, say

from app import ai_history
from app.db import SessionLocal


def aged(cid, days):
    execute("update ai_conversations set updated_at=? where id=?", datetime.utcnow() - timedelta(days=days), cid)


def left(cid):
    return (one("select count(*) from ai_conversations where id=?", cid),
            one("select count(*) from ai_messages where conversation_id_fk=?", cid),
            one("select count(*) from ai_events where conversation_id_fk=?", cid))


class History(PanelBase):
    def setUp(self):
        super().setUp()
        self.model(self.m)

    def talk(self, text, client=None):
        self.script(say("Fine."))
        cid, _out = self.ask(client or self.m, text)
        return cid

    def test_listed_newest_first_and_only_ones_own(self):
        first = self.talk("first question")
        second = self.talk("second question")
        aged(first, 3)
        empty = self.m.post("/ai/conversations").get_json()["conversation"]["id"]   # opened, never written in
        self.model(self.o)
        theirs = self.talk("someone else's", client=self.o)
        listed = self.m.get("/ai/conversations").get_json()
        ids = [c["id"] for c in listed["conversations"]]
        self.assertEqual([i for i in ids if i in (first, second)], [second, first])
        self.assertNotIn(empty, ids)
        self.assertNotIn(theirs, ids)
        self.assertEqual(listed["days"], 90)
        row = next(c for c in listed["conversations"] if c["id"] == first)
        self.assertEqual(row["title"], "first question")
        self.assertFalse(row["kept"])
        self.assertEqual(row["expires"], (datetime.utcnow() - timedelta(days=3) + timedelta(days=90)).date().isoformat())

    def test_opened_again_with_its_messages(self):
        cid = self.talk("what's due?")
        self.talk("a later one")
        conv = self.m.get(f"/ai/conversations/{cid}").get_json()["conversation"]
        self.assertEqual(conv["id"], cid)
        self.assertEqual([m["text"] for m in conv["messages"]], ["what's due?", "Fine."])
        self.assertEqual(self.o.get(f"/ai/conversations/{cid}").status_code, 404)
        # Writing in it again makes it the latest, the one the panel opens with.
        self.script(say("Again."))
        self.m.post(f"/ai/conversations/{cid}/messages", json={"text": "and tomorrow?"})
        self.assertEqual(self.m.get("/ai/conversations").get_json()["conversations"][0]["id"], cid)

    def test_kept_and_let_go(self):
        cid = self.talk("keep this one")
        r = self.m.post(f"/ai/conversations/{cid}/keep", json={"kept": True}).get_json()
        self.assertEqual(r, {"kept": True, "expires": ""})
        self.assertTrue(self.m.get(f"/ai/conversations/{cid}").get_json()["conversation"]["kept"])
        self.assertEqual(self.o.post(f"/ai/conversations/{cid}/keep", json={"kept": False}).status_code, 404)
        r = self.m.post(f"/ai/conversations/{cid}/keep", json={"kept": False}).get_json()
        self.assertFalse(r["kept"])
        self.assertTrue(r["expires"])

    def test_deleted_with_its_messages_and_feed_but_not_its_proposal(self):
        cage = self.make_cage(self.m, uniq("102"), purpose="Breeding")
        self.script([call("c1", "propose_changes", summary="Litter yesterday", changes=[
            {"action": "litter_born", "target": {"kind": "cage", "id": cage}, "fields": {"date": days_ago(1)}}])],
            say("Proposed."))
        cid, out = self.ask(self.m, "Litter in that cage yesterday")
        prop = next(e for e in out["events"] if e["kind"] == "proposal")["id"]
        self.assertNotEqual(left(cid), (0, 0, 0))
        self.assertEqual(self.o.post(f"/ai/conversations/{cid}/delete").status_code, 404)
        execute("update ai_conversations set status='running', updated_at=? where id=?", datetime.utcnow(), cid)
        self.assertEqual(self.m.post(f"/ai/conversations/{cid}/delete").status_code, 409)
        execute("update ai_conversations set status='idle' where id=?", cid)
        self.assertEqual(self.m.post(f"/ai/conversations/{cid}/delete").get_json(), {"deleted": True})
        self.assertEqual(left(cid), (0, 0, 0))
        self.assertEqual(one("select status from proposals where id=?", prop), "pending")
        self.assertEqual(self.m.get(f"/ai/conversations/{cid}").status_code, 404)
        self.assertIsNone(self.m.get("/ai/state").get_json()["conversation"])

    def test_gone_after_ninety_days_unless_kept(self):
        old = self.talk("old")
        kept = self.talk("old but kept")
        recent = self.talk("recent")
        aged(old, 91)
        aged(kept, 400)
        aged(recent, 89)
        self.m.post(f"/ai/conversations/{kept}/keep", json={"kept": True})
        ids = [c["id"] for c in self.m.get("/ai/conversations").get_json()["conversations"]]
        self.assertNotIn(old, ids)
        self.assertEqual(left(old), (0, 0, 0))
        self.assertIn(kept, ids)
        self.assertIn(recent, ids)

    def test_gone_for_someone_who_never_opens_the_panel_again(self):
        # Anyone's first page of the day deletes everyone's expired ones.
        self.model(self.o)
        theirs = self.talk("someone else's, long ago", client=self.o)
        aged(theirs, 120)
        with self.m.session_transaction() as sess:
            sess.pop("reminded_on", None)
        self.get_ok(self.m, "/colony")
        self.assertEqual(left(theirs), (0, 0, 0))

    def test_purge_by_the_day(self):
        cid = self.talk("a question")
        with SessionLocal() as s:
            ai_history.purge(s, now=datetime.utcnow() + timedelta(days=89))
            s.commit()
        self.assertEqual(left(cid)[0], 1)
        with SessionLocal() as s:
            self.assertGreaterEqual(ai_history.purge(s, now=datetime.utcnow() + timedelta(days=91)), 1)
            s.commit()
        self.assertEqual(left(cid), (0, 0, 0))
