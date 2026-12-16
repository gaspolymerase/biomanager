"""A Samples block in a notebook page (GitHub #170, part C): what an
experiment made, stored in a samples inventory through its own save code,
each sample named after its type when its ID is left empty, the page its
source, and linked back so the sample lists the page."""
from __future__ import annotations

import json
from datetime import date

from tests.base import *  # noqa: F401,F403
from tests.base import execute, one, rows, uniq
from tests.test_inventory import InventoryCase, module_id, settings_of
from tests.test_notebook import Notebook


class SamplesFromAPage(Notebook):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # A chemistry lab's Samples: films numbered F1, F2…; powder named by hand.
        cls.key = InventoryCase.new_module(cls.a, "samples", label=uniq("Polymer samples "),
                                           types={"film": "F", "powder": ""})

    def store(self, client, page, rows, **body):
        return self.post_json(client, f"/notebook/api/pages/{page}/samples",
                              {"inventory": self.key, "rows": rows, **body})

    def test_the_block_is_offered_the_samples_inventories_with_their_types(self):
        found = self.m.get("/notebook/api/sample-inventories").get_json()["inventories"]
        mine = next(x for x in found if x["key"] == self.key)
        self.assertEqual(mine["id_label"], "Sample ID")
        self.assertEqual(mine["types"], [{"name": "film", "label": "film", "prefix": "F"},
                                         {"name": "powder", "label": "powder", "prefix": ""}])
        keys = [f["key"] for f in mine["fields"]]
        # None of Samples' own text columns is a name, so Notes comes first.
        self.assertEqual(keys[0], "notes")
        self.assertIn("attr_condition", keys)
        self.assertNotIn("attr_collected_on", keys)

    def test_rows_are_stored_named_by_type_with_the_page_as_their_source(self):
        title = uniq("PET batch")
        page = self.new_page(self.m, title=title)
        r = self.store(self.m, page, [
            {"id": "", "name": "PET film, 10 µm", "type": "film"},
            {"id": "", "name": "", "type": ""},                     # an empty row: skipped
            {"id": "P-7", "name": "PET powder", "type": "powder"},
            {"id": "", "name": "Annealed film", "type": "film"},
        ], name_field="attr_condition").get_json()
        self.assertEqual(r["problems"], [])
        self.assertEqual([(m["row"], m["name"]) for m in r["made"]], [(0, "F1"), (2, "P-7"), (3, "F2")])
        first = r["made"][0]
        self.assertEqual(first["ref"], f"@{self.key} {first['number']}")
        self.assertIn(f"/inventory/{self.key}", first["url"])
        name, category, attrs, notes, owner = rows(
            "select name, category, attrs, notes, owner from inventory_items where module_id_fk=? and number=?",
            module_id(self.key), first["number"])[0]
        attrs = json.loads(attrs)
        self.assertEqual((name, category, owner), ("F1", "film", self.member))
        self.assertEqual(attrs["condition"], "PET film, 10 µm")
        self.assertEqual(attrs["source"], {"kind": "other", "ref": title})
        self.assertEqual(attrs["collected_on"], date.today().isoformat())
        self.assertIn(title, notes)

    def test_the_name_goes_in_notes_unless_a_text_column_is_picked(self):
        page = self.new_page(self.m, title=uniq("PET"))
        for field in ("", "attr_collected_on", "nonsense"):        # a date column is not a text one
            made = self.store(self.m, page, [{"id": uniq("S"), "name": "Quenched film", "type": "film"}],
                              name_field=field).get_json()["made"][0]
            notes = one("select notes from inventory_items where module_id_fk=? and number=?",
                        module_id(self.key), made["number"])
            self.assertTrue(notes.startswith("Quenched film\n"), (field, notes))

    def test_a_row_the_inventory_refuses_is_said_and_the_rest_are_stored(self):
        key = InventoryCase.new_module(self.a, "samples", label=uniq("Strict samples "), types={"film": ""})
        settings = settings_of(key)
        settings["required"] = ["name"]
        execute("update inventory_modules set settings=? where key=?", json.dumps(settings), key)
        page = self.new_page(self.m, title=uniq("PET"))
        r = self.post_json(self.m, f"/notebook/api/pages/{page}/samples", {"inventory": key, "rows": [
            {"id": "", "name": "No ID", "type": "film"}, {"id": "S-1", "name": "Has one", "type": "film"}]}).get_json()
        self.assertEqual([m["row"] for m in r["made"]], [1])
        self.assertEqual(r["problems"][0]["row"], 0)
        self.assertIn("Sample ID", r["problems"][0]["error"])
        self.assertEqual(one("select count(*) from inventory_items where module_id_fk=?", module_id(key)), 1)

    def test_only_someone_who_may_edit_the_page_stores_from_it(self):
        page = self.new_page(self.m, title=uniq("PET"))
        rows = [{"id": uniq("S"), "name": "Film", "type": "film"}]
        self.assertIn(self.store(client_for(make_user()), page, rows).status_code, (403, 404))
        self.assertEqual(self.post_json(self.m, f"/notebook/api/pages/{page}/samples",
                                        {"inventory": "no-such-thing", "rows": rows}).status_code, 400)

    def test_the_sample_lists_the_page_once_the_page_holds_its_link(self):
        page = self.new_page(self.m, title=uniq("PET"))
        made = self.store(self.m, page, [{"id": uniq("S"), "name": "Film", "type": "film"}]).get_json()["made"][0]
        block = {"inventory": self.key, "nameField": "notes",
                 "rows": [{"id": "", "name": "Film", "type": "film", "stored": {"ref": made["ref"], "number": made["number"]}}]}
        self.save(self.m, page, body=f"# PET\n\n```samples\n{json.dumps(block)}\n```\n")
        linked = self.m.get(f"/notebook/backlinks/{self.key}/{made['number']}").get_json()
        self.assertIn(page, [p["page_id"] for p in linked["items"]])

    def test_a_template_keeps_where_samples_go_not_the_ones_stored(self):
        from app.lab_notebook import structure_only
        block = {"inventory": self.key, "nameField": "notes", "rows": [
            {"id": "F1", "name": "Film", "type": "film", "stored": {"ref": f"@{self.key} 1", "number": 1}}]}
        out = structure_only(f"```samples\n{json.dumps(block)}\n```")
        kept = json.loads(out.split("\n")[1])
        self.assertEqual(kept, {"inventory": self.key, "nameField": "notes", "rows": [{"name": "Film", "type": "film"}]})
