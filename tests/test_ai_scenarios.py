"""The AI panel and the lab's database, scenario by scenario.

1. Every kind of change goes through the panel's own path and leaves the
   database as the page would: each test of the actions (they apply their
   changes with actions.run) runs again with its changes proposed as the
   panel's AI proposes them, drawn as the panel's card, and approved as the
   card's Approve does. The tests' own checks then say the database is as
   when the change was applied directly.
2. What happens around an approval: undo and redo, a record changed after
   the proposal, two proposals on the same record, a second Approve while
   the first runs, and a send-back after a record changed.
3. An older lab's database upgraded to the panel's revisions keeps its
   rows, and the panel works on it.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import tempfile
import threading
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from tests.base import (ON_POSTGRES, AppTestCase, client_for, count, days_ago, days_ahead, execute, one, row, rows,
                        uniq)
from tests import test_ai_proposals

from app import actions, proposal_preview, proposals
from app.app import app
from app.db import SessionLocal

from tests import (test_actions, test_actions_more, test_actions_pages, test_actions_renumber,  # noqa: E402
                   test_assistant_fixes_propose, test_derived, test_experiments, test_followups, test_injection_lot,
                   test_measures, test_notebook_notes, test_planned_experiments, test_sample_numbering,
                   test_second_litters)

HARVESTED = (test_actions, test_actions_more, test_actions_pages, test_actions_renumber, test_assistant_fixes_propose,
             test_derived, test_experiments, test_followups, test_injection_lot, test_measures, test_notebook_notes,
             test_planned_experiments, test_sample_numbering, test_second_litters)

# ---------------------------------------------------------------- 1. every kind

_real_run = actions.run
_inside = threading.local()


def _table_of_kind() -> dict[str, str]:
    return {kind: table for table, kind in proposal_preview._table_kinds().items()}


class ThroughThePanel:
    """Mixed into a test of the actions: every change it applies is
    proposed as the panel's AI, drawn as the panel's card, and approved as
    its Approve button does (app/ai_routes.py _decide)."""

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(actions, "run", self._through_the_panel)
        patch.start()
        self.addCleanup(patch.stop)

    def _through_the_panel(self, app_, username, changes, apply=False, label="", description="", lang="en",
                           source=""):
        if not apply or getattr(_inside, "on", False):
            return _real_run(app_, username, changes, apply, label, description, lang, source)
        _inside.on = True
        try:
            return self._propose_and_approve(app_, username, changes, label, description, lang, source)
        finally:
            _inside.on = False

    def _propose_and_approve(self, app_, username, changes, label, description, lang, source):
        applied = {}

        def as_the_test_asked(app2, user2, requests, apply=False, **theirs):
            # The batch is labelled as the test labelled it, so its checks of
            # Batch history still read; everything else is the proposal's.
            out = _real_run(app2, user2, requests, apply, label or theirs.get("label", ""),
                            description or theirs.get("description", ""), lang, source)
            if apply:
                applied["out"] = out
            return out

        with SessionLocal() as s:
            p = proposals.create(app_, s, username, changes, summary=uniq("Through the panel"),
                                 source="AI panel")
            card = proposal_preview.panel_card(s, p)
            self._check_card(s, p, card, changes)
            proposal_preview.calendar_items(s, username, date.today() - timedelta(days=800),
                                            date.today() + timedelta(days=800))
            refused = None
            if p.status != "pending":
                with self.assertRaises(proposals.ProposalError):
                    proposals.approve(app_, s, p.id, username)
                refused = True
            else:
                with mock.patch.object(actions, "run", as_the_test_asked):
                    try:
                        proposals.approve(app_, s, p.id, username)
                    except proposals.ProposalError:
                        refused = True
            if refused:
                # Nothing was applied: the test is told why, as by a direct
                # apply, once the panel's session is closed as its route's is.
                s.rollback()
                s.close()
                return applied.get("out") or _real_run(app_, username, changes, True, label, description, lang,
                                                       source)
            done = proposal_preview.panel_card(s, s.get(proposals.Proposal, p.id))
            self.assertEqual(done["status"], "approved")
            self.assertEqual(done["will_change"], [])
            self.assertEqual(s.get(proposals.Proposal, p.id).batch_id_fk, applied["out"].batch_id)
            return applied["out"]

    def _check_card(self, s, p, card, changes):
        self.assertEqual(card["id"], p.id)
        self.assertEqual(len(card["changes"]), len(changes) if isinstance(changes, list) else 1)
        for c in card["changes"]:
            self.assertTrue(c["summary"])
        if p.status == "pending":
            self.assertEqual(card["errors"], [])
        tables = _table_of_kind()
        for ref in card["will_change"]:
            table = tables[ref["kind"]]
            self.assertTrue(one(f"select count(*) from {table} where id=?", ref["id"]),
                            f"the card outlines {ref} but there is no such record")
        json.dumps(card)  # it goes to the page as JSON


def _harvest():
    """Each test class of the actions, again, through the panel."""
    made = {}
    for module in HARVESTED:
        for name, cls in vars(module).items():
            if (isinstance(cls, type) and issubclass(cls, unittest.TestCase) and cls.__module__ == module.__name__
                    and any(n.startswith("test") for n in dir(cls))):
                twin = f"{module.__name__.rsplit('.', 1)[-1]}__{name}"
                made[twin] = type(twin, (ThroughThePanel, cls), {"__module__": __name__})
    return made


globals().update(_harvest())


class ActionsNoOtherTestApplies(ThroughThePanel, AppTestCase):
    """The kinds of change no test of the actions applies, here, through the
    panel: an organism database's lines, crosses, cohorts and readings, and
    a to-do ticked done."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.key = cls.make_organism_module(cls.m)
        cls.mid = cls.organism_module_id(cls.key)

    def apply(self, *changes):
        out = actions.run(app, self.member, list(changes), apply=True, description=uniq("P"))
        self.assertTrue(out.ok, [c.as_dict() for c in out.changes])
        return out

    def test_an_organism_databases_line_cross_and_cohort_changed(self):
        line, other = uniq("LN"), uniq("LN")
        self.apply({"action": "org_line_new", "fields": {"database": self.key, "code": line, "name": "albino"}},
                   {"action": "org_line_new", "fields": {"database": self.key, "code": other, "name": "wild"}},
                   {"action": "org_cross_new", "fields": {"database": self.key, "sire_line": line,
                                                          "dam_label": "wild females"}},
                   {"action": "org_cohort_new", "fields": {"database": self.key, "line": line, "count_initial": 40,
                                                           "stage": "larvae"}})
        cross = one("select id from organism_crosses where module_id_fk=? order by id desc limit 1", self.mid)
        cohort = one("select id from organism_cohorts where module_id_fk=? order by id desc limit 1", self.mid)
        self.apply({"action": "org_line_change", "target": line, "fields": {"genotype": "tyr-/-", "parent_line": other}},
                   {"action": "org_cross_change", "target": {"kind": "org_cross", "id": cross},
                    "fields": {"dam_line": other, "collected_on": days_ago(1)}},
                   {"action": "org_cohort_change", "target": {"kind": "org_cohort", "id": cohort},
                    "fields": {"count_current": 31, "stage": "juvenile"}})
        self.assertEqual(one("select genotype from organism_lines where module_id_fk=? and code=?", self.mid, line),
                         "tyr-/-")
        self.assertEqual(str(one("select collected_on from organism_crosses where id=?", cross))[:10], days_ago(1))
        self.assertEqual(row("select count_initial, count_current, stage from organism_cohorts where id=?", cohort),
                         (40, 31, "juvenile"))

    def test_a_reading_for_a_room(self):
        room = uniq("Room")
        self.post(self.m, f"/organisms/{self.key}/location/save", {"name": room, "kind": "room"})
        loc = one("select id from organism_locations where module_id_fk=? and name=?", self.mid, room)
        self.apply({"action": "org_reading", "fields": {"location": {"kind": "org_location", "id": loc},
                                                        "values": {"ph": 7.1}}})
        self.assertEqual(rows("select metric, value_num from organism_measurements where module_id_fk=? "
                              "and subject_id=?", self.mid, loc), [("ph", 7.1)])

    def test_a_to_do_ticked_done(self):
        title = uniq("Change the water ")
        self.apply({"action": "task_new", "fields": {"title": title, "date": days_ahead(1)}})
        task = one("select id from tasks where title=? and owner=?", title, self.member)
        self.apply({"action": "task_done", "target": {"kind": "task", "id": task}})
        self.assertEqual(one("select status from tasks where id=?", task), "done")


class EveryKind(unittest.TestCase):
    def test_every_action_is_applied_by_a_test_the_panel_runs_again(self):
        source = "\n".join(Path(m.__file__).read_text(encoding="utf-8") for m in HARVESTED + (sys.modules[__name__],))
        named = set(re.findall(r"""["']action["']\s*:\s*["'](\w+)["']""", source))
        missing = sorted(set(actions.CATALOGUE) - named)
        self.assertEqual(missing, [], "these actions have no test the panel runs again")

    def test_the_harvest_found_the_tests(self):
        twins = [v for v in globals().values() if isinstance(v, type) and issubclass(v, ThroughThePanel)
                 and v is not ThroughThePanel]
        self.assertGreater(len(twins), 30)


# ---------------------------------------------------------------- 2. around an approval

class AroundAnApproval(test_ai_proposals.Base):
    def two_proposals(self, cage):
        _c1, first = self.proposed(cage)
        _c2, second = self.proposed(cage)
        return first, second

    def test_undone_from_batch_history_and_redone(self):
        cage = self.make_cage(self.m, uniq("C"), purpose="Breeding")
        _cid, card = self.proposed(cage)
        self.assertEqual(self.m.post(f"/ai/proposals/{card['id']}/approve").status_code, 200)
        batch = one("select batch_id_fk from proposals where id=?", card["id"])
        self.assertIsNotNone(one("select date_give_birth from mouse_cages where id=?", cage))
        self.post(self.m, f"/batches/{batch}/undo")
        self.assertIsNone(one("select date_give_birth from mouse_cages where id=?", cage))
        self.assertIsNotNone(one("select undone_at from batches where id=?", batch))
        # The card stays approved: it was, and Batch history says it was undone.
        state = self.m.get("/ai/state").get_json()["conversation"]["messages"]
        self.assertEqual(next(m for m in state if m["role"] == "proposal")["status"], "approved")
        redo = one("select max(id) from batches where actor=?", self.member)
        self.post(self.m, f"/batches/{redo}/undo")    # undoing the undo puts it back
        self.assertIsNone(one("select undone_at from batches where id=?", batch))
        self.assertIsNotNone(one("select date_give_birth from mouse_cages where id=?", cage))

    def test_someone_else_cannot_undo_it(self):
        cage = self.make_cage(self.m, uniq("C"), purpose="Breeding")
        _cid, card = self.proposed(cage)
        self.m.post(f"/ai/proposals/{card['id']}/approve")
        batch = one("select batch_id_fk from proposals where id=?", card["id"])
        self.o.post(f"/batches/{batch}/undo")
        self.assertIsNotNone(one("select date_give_birth from mouse_cages where id=?", cage))

    def test_a_record_changed_after_the_proposal_stops_the_approval(self):
        cage = self.make_cage(self.m, uniq("C"), purpose="Breeding")
        _cid, card = self.proposed(cage)
        changed = _real_run(self.app_, self.member, [{"action": "cage_change", "target": {"kind": "cage", "id": cage},
                                                      "fields": {"notes": "Changed by hand"}}],
                            apply=True, description=uniq("By hand"))
        self.assertTrue(changed.ok, changed.errors)
        r = self.m.post(f"/ai/proposals/{card['id']}/approve")
        self.assertEqual(r.status_code, 409)
        self.assertIn("changed after this proposal was made", r.get_json()["error"])
        self.assertEqual(r.get_json()["card"]["status"], "pending")
        self.assertIsNone(one("select date_give_birth from mouse_cages where id=?", cage))
        self.assertEqual(one("select notes from mouse_cages where id=?", cage), "Changed by hand")
        # Discarding it still works, and nothing changes.
        self.assertEqual(self.m.post(f"/ai/proposals/{card['id']}/discard").get_json()["card"]["status"],
                         "discarded")

    def test_of_two_proposals_on_one_cage_the_second_is_stopped_once_the_first_is_in(self):
        cage = self.make_cage(self.m, uniq("C"), purpose="Breeding")
        first, second = self.two_proposals(cage)
        self.assertEqual(self.m.post(f"/ai/proposals/{first['id']}/approve").status_code, 200)
        r = self.m.post(f"/ai/proposals/{second['id']}/approve")
        self.assertEqual(r.status_code, 409)
        self.assertIn("changed after this proposal was made", r.get_json()["error"])
        self.assertEqual(one("select count(*) from proposals where id=? and status='pending'", second["id"]), 1)
        self.assertEqual(count("batches", "id=?", one("select batch_id_fk from proposals where id=?", first["id"])), 1)

    def test_a_second_approve_while_the_first_runs_is_refused(self):
        cage = self.make_cage(self.m, uniq("C"), purpose="Breeding")
        _cid, card = self.proposed(cage)
        execute("update proposals set status='applying' where id=?", card["id"])
        r = self.m.post(f"/ai/proposals/{card['id']}/approve")
        self.assertEqual(r.status_code, 409)
        self.assertIn("being approved already", r.get_json()["error"])
        self.assertIsNone(one("select date_give_birth from mouse_cages where id=?", cage))

    @unittest.skipIf(not ON_POSTGRES, "SQLite takes one writer at a time, so two can't race")
    def test_two_approves_at_once_apply_it_once(self):
        cage = self.make_cage(self.m, uniq("C"), purpose="Breeding")
        _cid, card = self.proposed(cage)
        batches = count("batches")
        codes = []

        def press():
            client = client_for(self.member)
            codes.append(client.post(f"/ai/proposals/{card['id']}/approve").status_code)

        both = [threading.Thread(target=press) for _ in range(2)]
        for t in both:
            t.start()
        for t in both:
            t.join()
        self.assertEqual(sorted(codes), [200, 409])
        self.assertEqual(count("batches"), batches + 1)

    def test_a_failed_approval_leaves_it_waiting_and_nothing_written(self):
        cage = self.make_cage(self.m, uniq("C"), purpose="Breeding")
        _cid, card = self.proposed(cage)
        batches = count("batches")
        with mock.patch.object(actions, "run", side_effect=RuntimeError("the page broke")):
            with self.assertRaises(RuntimeError):
                with SessionLocal() as s:
                    proposals.approve(self.app_, s, card["id"], self.member)
        self.assertEqual(one("select status from proposals where id=?", card["id"]), "pending")
        self.assertEqual(count("batches"), batches)
        self.assertEqual(self.m.post(f"/ai/proposals/{card['id']}/approve").status_code, 200)

    def test_sent_back_after_a_record_changed_the_new_one_goes_in(self):
        cage = self.make_cage(self.m, uniq("C"), purpose="Breeding")
        cid, card = self.proposed(cage)
        _real_run(self.app_, self.member, [{"action": "cage_change", "target": {"kind": "cage", "id": cage},
                                            "fields": {"notes": "Moved shelf"}}], apply=True,
                  description=uniq("By hand"))
        self.script([test_ai_proposals.call("c2", "propose_changes", summary="Litter two days ago",
                                            replaces=card["id"], changes=[test_ai_proposals.litter(cage)])],
                    test_ai_proposals.say("Proposed again."))
        _cid, events = self.turn("It was two days ago", cid=cid, revise=card["id"])
        fresh = [e for e in events if e["kind"] == "proposal" and e["id"] != card["id"]][-1]
        self.assertEqual(fresh["replaces"], card["id"])
        self.assertEqual(self.m.post(f"/ai/proposals/{fresh['id']}/approve").status_code, 200)
        self.assertIsNotNone(one("select date_give_birth from mouse_cages where id=?", cage))
        self.assertEqual(one("select notes from mouse_cages where id=?", cage), "Moved shelf")

    def test_a_disabled_account_cant_approve_what_it_left(self):
        cage = self.make_cage(self.m, uniq("C"), purpose="Breeding")
        _cid, card = self.proposed(cage)
        execute("update users set disabled=? where username=?", True, self.member)
        try:
            with SessionLocal() as s:
                with self.assertRaises(Exception):
                    proposals.approve(self.app_, s, card["id"], self.member)
        finally:
            execute("update users set disabled=? where username=?", False, self.member)
        self.assertIsNone(one("select date_give_birth from mouse_cages where id=?", cage))

    app_ = app


# ---------------------------------------------------------------- 3. an older lab's database

@unittest.skipIf(ON_POSTGRES, "made as a SQLite file; the whole path on PostgreSQL is scripts/upgrade-check.py")
class AnOlderLab(unittest.TestCase):
    def test_upgraded_to_the_panels_revisions_it_keeps_its_rows_and_the_panel_works(self):
        from sqlalchemy import create_engine, inspect
        from sqlalchemy.orm import Session
        from app import upgrade
        from app.db import Base
        from app import models
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "biomanager.db"
            url = f"sqlite:///{path}"
            eng = create_engine(url)
            Base.metadata.create_all(eng)
            with Session(eng) as s:
                pi = models.UserAccount(username="pi", password_hash="x", display_name="PI", role="admin")
                s.add(pi)
                s.flush()
                s.add(models.ApiToken(user_id_fk=pi.id, label="Claude Desktop", token_hash="h1", hint="bm_",
                                      scope="propose"))
                s.commit()
            # As a lab was before the panel: no AI tables, tokens without a kind.
            with sqlite3.connect(path) as c:
                for t in ("ai_events", "ai_messages", "ai_conversations", "ai_keys"):
                    c.execute(f"drop table {t}")
                c.execute("drop index if exists ix_api_tokens_kind")
                c.execute("alter table api_tokens drop column kind")
                c.execute("create table alembic_version (version_num varchar(32) not null primary key)")
                c.execute("insert into alembic_version values ('0058_project_folders')")
            self.assertEqual(upgrade.current_revision(eng), "0058_project_folders")
            with mock.patch.dict(os.environ, {"DATABASE_URL": url}):
                the_plan = upgrade.plan(eng)
                self.assertTrue(the_plan.changes)
                upgrade.migrate(eng, the_plan)
            self.assertEqual(upgrade.current_revision(eng), upgrade.head_revision())
            have = set(inspect(eng).get_table_names())
            self.assertLessEqual({"ai_conversations", "ai_messages", "ai_events", "ai_keys"}, have)
            with sqlite3.connect(path) as c:
                # The lab's own token is kept, and is not a panel token.
                self.assertEqual(c.execute("select label, scope, kind from api_tokens").fetchall(),
                                 [("Claude Desktop", "propose", "")])
            with Session(eng) as s:
                conv = models.AiConversation(owner_username="pi", title="First", provider="local", model="qwen3")
                s.add(conv)
                s.flush()
                s.add(models.AiMessage(conversation_id_fk=conv.id, role="user", content="What is due?"))
                s.add(models.AiEvent(conversation_id_fk=conv.id, kind="text", data_json='{"text": "Nothing"}'))
                s.add(models.AiKey(owner_username="pi", provider="anthropic", key="sk-ant-test-0000", last4="0000"))
                s.commit()
            with sqlite3.connect(path) as c:
                stored = c.execute("select key from ai_keys").fetchone()[0]
                self.assertNotIn("sk-ant-test", stored)      # kept encrypted
            with Session(eng) as s:
                self.assertEqual(s.query(models.AiKey).one().key, "sk-ant-test-0000")
                self.assertEqual(s.query(models.AiEvent).count(), 1)
            eng.dispose()


if __name__ == "__main__":
    unittest.main()
