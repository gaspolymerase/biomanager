"""One freezer box for several databases (#267): a box's Also holds lets
other inventories' entries go in it, and its grid shows them all."""
from __future__ import annotations

import json

from tests.base import *  # noqa: F401,F403
from tests.base import client_for, execute, make_user, one, uniq
from tests import test_inventory as inv_tests

from app import inventory_service as svc


def module_id(key):
    return one("select id from inventory_modules where key=?", key)


def place(item_id):
    return tuple(one(f"select {c} from inventory_items where id=?", item_id) for c in ("rack_id_fk", "rack_row", "rack_col"))


class SharedBoxTests(inv_tests.InventoryCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.reagents = cls.new_module(cls.a, "reagents")
        cls.antibodies = cls.new_module(cls.a, "antibodies")
        cls.chemicals = cls.new_module(cls.a, "chemicals")

    def shared_box(self, *keys, **fields):
        """A Reagents box that also holds these databases."""
        box = self.make_rack(self.a, self.reagents, name=uniq("Shared "), **fields)
        self.share(box, *keys)
        return box

    def share(self, box, *keys, client=None):
        name, rows, cols = one("select name from inventory_racks where id=?", box), 9, 9
        return (client or self.a).post(f"/inventory/{self.reagents}/racks/save", data={
            "id": str(box), "name": name, "rows": str(rows), "cols": str(cols), "kind": "box",
            **inv_tests.GRID_NAMING, "also_holds_sent": "1", "also_holds": [str(module_id(k)) for k in keys]})

    def grid(self, key, client=None):
        return (client or self.a).get(f"/inventory/{key}/grid").get_json()

    def test_another_database_puts_its_entries_in_the_box(self):
        box = self.shared_box(self.antibodies)
        self.assertEqual(svc.also_holds(type("R", (), {"also_holds": json.dumps([module_id(self.antibodies)]),
                                                        "module_id_fk": module_id(self.reagents)})()),
                         [module_id(self.antibodies)])
        ab = self.make_item(self.a, self.antibodies, uniq("anti-GFP "), rack_id=str(box), position="A2")
        self.assertEqual(place(ab), (box, 1, 2))
        # Add many, and its Box menu lists it with its own.
        self.assertIn(f'value="{box}"', self.get_ok(self.a, f"/inventory/{self.antibodies}"))
        # A database it doesn't hold can't.
        name = uniq("NaCl ")
        self.a.post(f"/inventory/{self.chemicals}/items/save", data={"id": "", "name": name, "rack_id": str(box),
                                                                     "position": "A3"})
        self.assertIsNone(one("select id from inventory_items where name=?", name))

    def test_the_grid_shows_every_tube_with_its_database(self):
        box = self.shared_box(self.antibodies)
        reagent = self.make_item(self.a, self.reagents, uniq("Tris "), rack_id=str(box), position="A1")
        ab = self.make_item(self.a, self.antibodies, uniq("anti-HA "), rack_id=str(box), position="A2")
        tiles = {i["id"]: i for i in self.grid(self.reagents)["items"]}
        self.assertIn(reagent, tiles)
        self.assertTrue(tiles[ab]["locked"])
        self.assertIn(f"/inventory/{self.antibodies}?open={ab}", tiles[ab]["href"])
        self.assertNotIn("edit", tiles[ab])
        # From the antibodies' side, the reagent is the neighbour.
        tiles = {i["id"]: i for i in self.grid(self.antibodies)["items"]}
        self.assertTrue(tiles[reagent]["locked"])
        self.assertIn("edit", tiles[ab])
        # The box is changed only from the database it belongs to.
        [lent] = [r for r in self.grid(self.antibodies)["racks"] if r["id"] == box]
        self.assertNotIn("edit", lent)

    def test_a_cell_taken_by_another_database_is_not_free(self):
        box = self.shared_box(self.antibodies)
        self.make_item(self.a, self.antibodies, uniq("anti-Myc "), rack_id=str(box), position="A1")
        reagent = self.make_item(self.a, self.reagents, uniq("EDTA "), rack_id=str(box))
        self.assertNotEqual(place(reagent)[1:], (1, 1))      # the next free cell, not A1
        mine = self.make_item(self.a, self.reagents, uniq("HEPES "), rack_id=str(box), position="B1")
        r = self.a.post(f"/inventory/{self.reagents}/items/{mine}/place", data={"rack_id": str(box), "row": "1", "col": "1"})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(place(mine)[1:], (2, 1))

    def test_a_private_databases_tube_shows_only_as_taken(self):
        mine = client_for(owner := make_user(uniq("priv")))
        r = mine.post("/inventory/new", data={"preset": "antibodies", "label": uniq("My antibodies "), "audience": "me"})
        private = r.headers["Location"].rstrip("/").split("/inventory/")[1].split("?")[0].split("/")[0]
        box = self.make_rack(self.a, self.reagents, name=uniq("Shared "))
        execute("update inventory_racks set also_holds=? where id=?", json.dumps([module_id(private)]), box)
        secret = uniq("secret-ab ")
        ab = self.make_item(mine, private, secret, rack_id=str(box), position="C3")
        self.assertEqual(place(ab)[0], box, owner)
        tiles = {i["id"]: i for i in self.grid(self.reagents, self.m)["items"]}
        self.assertTrue(tiles[ab]["taken"])
        self.assertNotIn(secret, json.dumps(tiles[ab]))
        self.assertNotIn("href", tiles[ab])

    def test_a_database_with_entries_in_it_stays_until_they_move(self):
        box = self.shared_box(self.antibodies)
        ab = self.make_item(self.a, self.antibodies, uniq("anti-V5 "), rack_id=str(box), position="A1")
        self.share(box)                                       # untick Antibodies
        self.assertIn(module_id(self.antibodies), json.loads(one("select also_holds from inventory_racks where id=?", box)))
        self.a.post(f"/inventory/{self.antibodies}/items/{ab}/place", data={"rack_id": ""})
        self.share(box)
        self.assertEqual(one("select also_holds from inventory_racks where id=?", box), "")

    def test_deleting_the_boxs_database_unplaces_the_others(self):
        lender = self.new_module(self.a, "reagents")
        box = self.make_rack(self.a, lender, name=uniq("Shared "))
        execute("update inventory_racks set also_holds=? where id=?", json.dumps([module_id(self.antibodies)]), box)
        ab = self.make_item(self.a, self.antibodies, uniq("anti-FLAG "), rack_id=str(box), position="A1")
        label = one("select label from inventory_modules where key=?", lender)
        self.a.post(f"/inventory/{lender}/delete", data={"confirm": label})
        self.assertEqual(place(ab), (None, None, None))
        self.assertIsNotNone(one("select id from inventory_items where id=?", ab))

    def test_a_member_can_share_only_a_box_they_may_change(self):
        box = self.make_rack(self.a, self.reagents, name=uniq("Admin's "))
        self.share(box, self.antibodies, client=self.m)
        self.assertEqual(one("select also_holds from inventory_racks where id=?", box), "")

    def test_the_box_dialog_offers_the_other_databases(self):
        html = self.get_ok(self.a, f"/inventory/{self.reagents}")
        self.assertIn('name="also_holds"', html)
        self.assertIn(f'value="{module_id(self.antibodies)}"', html)
