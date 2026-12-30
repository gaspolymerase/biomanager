"""Batch history: every database's batch actions land in one batch that
Batch history can undo, and the undo rules themselves."""
from tests.base import *  # noqa: F401,F403
from tests.base import AppTestCase, batch_of, client_for, last_batch, make_user, one, uniq

import re
import unittest


class EachDatabaseBatchCanBeUndone(AppTestCase):
    """One batch action per database, then its undo from Batch history."""

    def undo(self, batch, client=None):
        self.assertIsNotNone(batch, "no batch was recorded")
        return self.post(client or self.a, f"/batches/{batch}/undo")

    def test_mice_bulk_status(self):
        colony = self.make_colony(self.a, self.admin, n_mice=3)
        self.a.post("/colony/mice/bulk-update", data={"field": "status", "value": "breeder",
                                                      "selected_ids": colony["mice"]})
        self.assertEqual({one("select status from mice where id=?", m) for m in colony["mice"]}, {"breeder"})
        self.undo(batch_of("mice", colony["mice"][0], "update"))
        self.assertEqual({one("select status from mice where id=?", m) for m in colony["mice"]}, {"experiment"})

    def test_undo_redo_undo_puts_mice_back_in_their_cages(self):
        colony = self.make_colony(self.a, self.admin, n_mice=2)
        cage = lambda: [one("select cage_id_fk from mice where id=?", m) for m in colony["mice"]]
        start = cage()
        self.a.post("/colony/mice/bulk-update", data={"field": "cage_id", "value": "new",
                                                      "selected_ids": colony["mice"]})
        moved = cage()
        self.assertNotEqual(moved, start)
        for expected in (start, moved, start):          # undo, undo the undo, undo again
            self.undo(last_batch()[0])
            self.assertEqual(cage(), expected)

    def test_undoing_an_undo_puts_the_batch_back_in_force(self):
        colony = self.make_colony(self.a, self.admin, n_mice=1)
        self.a.post("/colony/mice/bulk-update", data={"field": "status", "value": "breeder",
                                                      "selected_ids": colony["mice"]})
        original = last_batch()[0]
        self.undo(original)
        self.assertIsNotNone(one("select undone_at from batches where id=?", original))
        self.undo(last_batch()[0])                       # the redo
        self.assertIsNone(one("select undone_at from batches where id=?", original))
        self.undo(original)                              # and it can be undone again
        self.assertEqual(one("select status from mice where id=?", colony["mice"][0]), "experiment")

    def test_cages_bulk_purpose(self):
        cages = [self.make_cage(self.a, purpose="Holding") for _ in range(2)]
        self.a.post("/colony/cages/bulk", data={"action": "purpose", "value": "Breeding", "selected_ids": cages})
        self.assertEqual({one("select purpose from mouse_cages where id=?", c) for c in cages}, {"Breeding"})
        self.undo(batch_of("mouse_cages", cages[0], "update"))
        self.assertEqual({one("select purpose from mouse_cages where id=?", c) for c in cages}, {"Holding"})

    def test_several_new_cages_at_once(self):
        start = one("select coalesce(max(id), 0) from mouse_cages")
        self.a.post("/colony/cages/create", data={"cage_id": "", "count": "3"})
        made = [i for (i,) in rows("select id from mouse_cages where id>? and owner=?", start, self.admin)]
        self.assertEqual(len(made), 3)
        self.undo(batch_of("mouse_cages", made[0], "create"))
        self.assertEqual(one(f"select count(*) from mouse_cages where id in ({','.join('?' * 3)})", *made), 0)

    def test_zebrafish_tanks_bulk_purpose(self):
        tanks = [self.make_tank(self.a) for _ in range(2)]
        before = {one("select purpose from tanks where id=?", t) for t in tanks}
        self.a.post("/zebrafish/tanks/bulk", data={"action": "purpose", "value": "quarantine", "selected_ids": tanks})
        self.assertEqual({one("select purpose from tanks where id=?", t) for t in tanks}, {"quarantine"})
        self.undo(batch_of("tanks", tanks[0], "update"))
        self.assertEqual({one("select purpose from tanks where id=?", t) for t in tanks}, before)

    def test_plasmids_bulk_resistance(self):
        plasmids = [self.make_plasmid(self.a, resistance="Amp") for _ in range(2)]
        self.a.post("/plasmids/bulk", data={"action": "resistance", "value": "Kan", "selected_ids": plasmids})
        self.assertEqual({one("select resistance from plasmids where id=?", p) for p in plasmids}, {"Kan"})
        self.undo(batch_of("plasmids", plasmids[0], "update"))
        self.assertEqual({one("select resistance from plasmids where id=?", p) for p in plasmids}, {"Amp"})

    def test_inventory_bulk_status(self):
        items = [self.make_item(self.a, "reagents", status="in stock") for _ in range(2)]
        self.a.post("/inventory/reagents/items/bulk", data={"action": "status", "value": "low", "selected_ids": items})
        self.assertEqual({one("select status from inventory_items where id=?", i) for i in items}, {"low"})
        self.undo(batch_of("inventory_items", items[0], "update"))
        self.assertEqual({one("select status from inventory_items where id=?", i) for i in items}, {"in stock"})

    def test_stocks_bulk_set_notes(self):
        key = self.make_stock_module(self.a)
        vials = [self.make_vial(self.a, key, notes="before") for _ in range(2)]
        self.a.post(f"/stocks/{key}/units/bulk", data={"action": "set", "field": "notes", "value": "after",
                                                        "selected_ids": vials})
        self.assertEqual({one("select notes from stock_units where id=?", v) for v in vials}, {"after"})
        self.undo(batch_of("stock_units", vials[0], "update"))
        self.assertEqual({one("select notes from stock_units where id=?", v) for v in vials}, {"before"})

    def test_organism_animals_bulk_delete(self):
        key = self.make_organism_module(self.a)
        animals = [self.make_animal(self.a, key, owner=self.admin) for _ in range(2)]
        self.a.post(f"/organisms/{key}/animals/bulk", data={"action": "delete", "selected_ids": animals})
        self.assertEqual(one(f"select count(*) from organisms where id in (?, ?)", *animals), 0)
        self.undo(batch_of("organisms", animals[0], "delete"))
        self.assertEqual(one(f"select count(*) from organisms where id in (?, ?)", *animals), 2)


class UndoRules(AppTestCase):
    def bulk_purpose(self, client, cages, value):
        client.post("/colony/cages/bulk", data={"action": "purpose", "value": value, "selected_ids": cages})
        return batch_of("mouse_cages", cages[0], "update")

    def test_only_whoever_ran_a_batch_or_an_admin_can_undo_it(self):
        cage = self.make_cage(self.m, purpose="Holding")
        batch = self.bulk_purpose(self.m, [cage], "Breeding")
        r = self.post(self.o, f"/batches/{batch}/undo")
        self.assertFlash(r, "Only whoever ran a batch", "error")
        self.assertEqual(one("select purpose from mouse_cages where id=?", cage), "Breeding")

    def test_the_member_who_ran_it_can_undo_it(self):
        cage = self.make_cage(self.m, purpose="Holding")
        batch = self.bulk_purpose(self.m, [cage], "Breeding")
        self.post(self.m, f"/batches/{batch}/undo")
        self.assertEqual(one("select purpose from mouse_cages where id=?", cage), "Holding")

    def test_an_admin_can_undo_a_members_batch(self):
        cage = self.make_cage(self.m, purpose="Holding")
        batch = self.bulk_purpose(self.m, [cage], "Breeding")
        self.post(self.a, f"/batches/{batch}/undo")
        self.assertEqual(one("select purpose from mouse_cages where id=?", cage), "Holding")

    def test_a_batch_cannot_be_undone_twice(self):
        cage = self.make_cage(self.a, purpose="Holding")
        batch = self.bulk_purpose(self.a, [cage], "Breeding")
        self.post(self.a, f"/batches/{batch}/undo")
        r = self.post(self.a, f"/batches/{batch}/undo")
        self.assertFlash(r, "Already undone", "error")

    def test_a_record_changed_since_blocks_the_undo(self):
        cage = self.make_cage(self.a, purpose="Holding")
        batch = self.bulk_purpose(self.a, [cage], "Breeding")
        self.bulk_purpose(self.a, [cage], "Retired")
        r = self.post(self.a, f"/batches/{batch}/undo")
        self.assertTrue(errors(r), flashes(r))
        self.assertEqual(one("select purpose from mouse_cages where id=?", cage), "Retired")

    def test_force_undoes_despite_a_later_change(self):
        cage = self.make_cage(self.a, purpose="Holding")
        batch = self.bulk_purpose(self.a, [cage], "Breeding")
        self.bulk_purpose(self.a, [cage], "Retired")
        self.post(self.a, f"/batches/{batch}/undo", data={"force": "1"})
        self.assertEqual(one("select purpose from mouse_cages where id=?", cage), "Holding")

    def test_the_undo_is_itself_recorded_and_the_batch_marked_undone(self):
        cage = self.make_cage(self.a, purpose="Holding")
        batch = self.bulk_purpose(self.a, [cage], "Breeding")
        self.post(self.a, f"/batches/{batch}/undo")
        self.assertEqual(one("select undone_by from batches where id=?", batch), self.admin)
        undo_batch = batch_of("mouse_cages", cage, "update")
        self.assertNotEqual(undo_batch, batch)

    def test_a_missing_batch_is_reported(self):
        r = self.post(self.a, "/batches/987654321/undo")
        self.assertFlash(r, "no longer exists", "error")

    def describe(self, batch):
        """undo.describe for this batch, and the SQL statements it ran."""
        from sqlalchemy import event
        from app import undo as undo_service
        from app.db import SessionLocal, engine as db_engine
        from app.models import BatchRecord
        seen = []

        def note(conn, cursor, statement, parameters, context, executemany):
            seen.append(statement)
        with SessionLocal() as session:
            record = session.get(BatchRecord, batch)
            event.listen(db_engine, "before_cursor_execute", note)
            try:
                summary = undo_service.describe(session, record)
            finally:
                event.remove(db_engine, "before_cursor_execute", note)
        return summary, seen

    def test_describing_a_batch_takes_as_many_queries_however_large_it_is(self):
        # Settings' History describes the latest dozen batches each time it
        # opens; one query per entry made an import of 3000 primers take
        # 10–20 seconds (#166).
        small = self.bulk_purpose(self.a, [self.make_cage(self.a, purpose="Holding")], "Breeding")
        cages = [self.make_cage(self.a, purpose="Holding") for _ in range(12)]
        large = self.bulk_purpose(self.a, cages, "Breeding")
        small_summary, small_sql = self.describe(small)
        large_summary, large_sql = self.describe(large)
        self.assertEqual((small_summary["entries"], large_summary["entries"]), (1, 12))
        self.assertEqual(large_summary["updates"], 12)
        self.assertEqual(len(large_sql), len(small_sql), large_sql)

    def test_it_counts_the_records_changed_after_the_batch(self):
        cages = [self.make_cage(self.a, purpose="Holding") for _ in range(3)]
        batch = self.bulk_purpose(self.a, cages, "Breeding")
        self.assertEqual(self.describe(batch)[0]["blocked"], [])
        self.bulk_purpose(self.a, cages[:2], "Experiment")
        blocked = self.describe(batch)[0]["blocked"]
        self.assertEqual(len(blocked), 1, blocked)
        self.assertIn("2 records changed after this batch", blocked[0])

    def test_its_own_undo_and_redo_are_not_later_edits(self):
        cages = [self.make_cage(self.a, purpose="Holding") for _ in range(2)]
        batch = self.bulk_purpose(self.a, cages, "Breeding")
        self.post(self.a, f"/batches/{batch}/undo")
        self.post(self.a, f"/batches/{last_batch()[0]}/undo")      # the redo
        self.assertEqual(self.describe(batch)[0]["blocked"], [])

    def test_batch_history_lists_a_members_own_batches(self):
        cage = self.make_cage(self.m, purpose="Holding")
        self.bulk_purpose(self.m, [cage], uniq("Purpose "))
        html = self.get_ok(self.m, "/batches")
        self.assertIn("purpose", html.lower())


if __name__ == "__main__":
    unittest.main()


class DeletesOfferUndoRatherThanAsk(AppTestCase):
    """A delete that is one batch asks nothing first: it is done, and its
    message comes with Undo (the toast after the form; a JSON answer's
    X-Undo-Url for a page that stays where it is)."""

    OFFER = re.compile(
        r'data-undo-offer data-url="([^"]+)"><span data-undo-message>(.*?)</span></div>', re.S)

    def offered(self, response):
        found = self.OFFER.search(response.get_data(as_text=True))
        self.assertIsNotNone(found, "no Undo offered after the delete")
        return found.group(1)

    def no_question(self, page_url):
        page = self.get_ok(self.a, page_url)
        self.assertNotRegex(page, r'data-confirm="[^"]*Batch history', "a delete Undo covers still asks first")

    def test_litters(self):
        one_, two, three = (self.make_litter(self.a) for _ in range(3))
        self.no_question("/colony?view=litters")
        url = self.offered(self.post(self.a, "/colony/litters/bulk", {"action": "delete", "selected_ids": [one_, two]}))
        self.assertEqual(count("litters", "id in (?, ?)", one_, two), 0)
        self.a.post(url)
        self.assertEqual(count("litters", "id in (?, ?)", one_, two), 2)
        self.offered(self.post(self.a, f"/colony/litters/bulk?action=delete&selected_ids={three}", {}))

    def test_tanks_clutches_and_lines(self):
        from tests.test_zebrafish import make_clutch
        for view in ("tanks", "clutches", "lines"):
            self.no_question(f"/zebrafish?view={view}")
        made = {"tanks": [self.make_tank(self.a) for _ in range(2)],
                "clutches": [make_clutch(self.a) for _ in range(2)],
                "fish_lines": [self.make_line(self.a) for _ in range(2)]}
        for table, ids in made.items():
            where = "/zebrafish/%s/bulk" % ("lines" if table == "fish_lines" else table)
            url = self.offered(self.post(self.a, where, {"action": "delete", "selected_ids": ids}))
            self.assertEqual(count(table, "id in (?, ?)", *ids), 0, table)
            self.a.post(url)
            self.assertEqual(count(table, "id in (?, ?)", *ids), 2, table)

    def test_plasmids_and_their_box(self):
        box = self.make_box(self.a)
        lone, a, b = self.make_plasmid(self.a), self.make_plasmid(self.a, box_id=box, position="A1"), self.make_plasmid(self.a)
        self.no_question("/plasmids")
        url = self.offered(self.post(self.a, f"/plasmids/{lone}/delete", {}))
        self.a.post(url)
        self.assertEqual(count("plasmids", "id=?", lone), 1)
        page = self.post(self.a, "/plasmids/bulk", {"action": "delete", "selected_ids": [lone, b]}).get_data(as_text=True)
        said = self.OFFER.search(page)
        self.assertIsNotNone(said, "no Undo offered after the delete")
        self.assertNotIn("Batch history", said.group(2), "the toast's own Undo says it")
        url = self.offered(self.post(self.a, f"/plasmids/boxes/{box}/delete", {}))
        self.assertIsNone(one("select box_id_fk from plasmids where id=?", a))
        self.a.post(url)
        self.assertEqual(one("select box_id_fk from plasmids where id=?", a), box)

    def test_a_sheet_deleting_in_place_has_its_undo_in_the_answer(self):
        ids = [self.make_item(self.a) for _ in range(2)]
        self.no_question("/inventory/reagents")
        r = self.a.post("/inventory/reagents/items/bulk", data={"action": "delete", "selected_ids": [str(i) for i in ids]},
                        headers={"X-Autosave": "1", "Accept": "application/json"})
        self.assertTrue(r.get_json()["ok"], r.get_json())
        self.assertNotIn("Batch history", r.get_json()["message"])
        url = r.headers.get("X-Undo-Url")
        self.assertEqual(url, f"/batches/{last_batch()[0]}/undo")
        self.assertEqual(count("inventory_items", "id in (?, ?)", *ids), 0)
        self.a.post(url)
        self.assertEqual(count("inventory_items", "id in (?, ?)", *ids), 2)
        # Only for whoever did it, and not for an answer that changed nothing.
        nothing = self.a.post("/inventory/reagents/items/bulk", data={"action": "delete"},
                              headers={"X-Autosave": "1", "Accept": "application/json"})
        self.assertIsNone(nothing.headers.get("X-Undo-Url"))


class UndoOfferedWhereItWasDone(AppTestCase):
    """A form that changed records as one batch comes back to its page with
    Undo beside its message (base.html data-undo-offer, shown as a toast by
    static/shell.js), once; the Undo comes back to that page."""

    OFFER = re.compile(r'data-undo-offer data-url="([^"]+)"><span data-undo-message>(.*?)</span></div>', re.S)

    def retire_purpose(self, cages, value="Breeding"):
        return self.post(self.a, "/colony/cages/bulk",
                         {"action": "purpose", "value": value, "selected_ids": cages})

    def test_the_page_after_a_batch_offers_its_undo_once(self):
        cages = [self.make_cage(self.a, purpose="Holding") for _ in range(2)]
        page = self.retire_purpose(cages).get_data(as_text=True)
        offer = self.OFFER.search(page)
        self.assertIsNotNone(offer, "no Undo offered after a batch")
        self.assertEqual(offer.group(1), f"/batches/{last_batch()[0]}/undo")
        self.assertIn("2", offer.group(2), "the batch's own message goes with its Undo")
        self.assertNotIn('flash-message flash-success', page, "not said twice, as a banner too")
        self.assertIsNone(self.OFFER.search(self.get_ok(self.a, "/colony")), "offered once")

    def test_undo_reverses_the_batch_and_comes_back_to_the_page(self):
        cages = [self.make_cage(self.a, purpose="Holding") for _ in range(2)]
        url = self.OFFER.search(self.retire_purpose(cages).get_data(as_text=True)).group(1)
        r = self.a.post(url, data={"next": "/colony?view=cages"})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/colony?view=cages"))
        self.assertEqual({one("select purpose from mouse_cages where id=?", c) for c in cages}, {"Holding"})
        page = self.get_ok(self.a, "/colony?view=cages")
        self.assertIsNone(self.OFFER.search(page), "an undo isn't offered for undoing")
        self.assertIn("Undid", page)

    def test_next_must_be_a_page_of_this_lab(self):
        cages = [self.make_cage(self.a, purpose="Holding")]
        url = self.OFFER.search(self.retire_purpose(cages).get_data(as_text=True)).group(1)
        r = self.a.post(url, data={"next": "//elsewhere.example/x"})
        self.assertFalse(r.headers["Location"].startswith("//elsewhere"))
        self.assertTrue(r.headers["Location"].endswith("/batches"))

    def test_nothing_changed_offers_nothing(self):
        page = self.post(self.a, "/colony/cages/bulk", {"action": "purpose", "value": "Breeding"}).get_data(as_text=True)
        self.assertIsNone(self.OFFER.search(page))
        self.assertIn("flash-message flash-error", page)

    def test_only_whoever_ran_it_is_offered_it(self):
        cages = [self.make_cage(self.a, purpose="Holding")]
        self.a.post("/colony/cages/bulk", data={"action": "purpose", "value": "Breeding", "selected_ids": cages})
        self.assertIsNone(self.OFFER.search(self.get_ok(self.m, "/colony")))
        self.assertIsNotNone(self.OFFER.search(self.get_ok(self.a, "/colony")))
