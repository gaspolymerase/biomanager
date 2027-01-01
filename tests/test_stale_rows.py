"""A sheet row open since before a colleague's edit must not undo it.

A row's form sends every cell it has (the ones opened on that page, and the
always-live ones: Owner, several-choice columns), each with a "<name>_was"
copy of what the row showed (app/formutil.py). The server takes only the
cells that differ from their copy. These tests post what the page itself
draws: the row's form and its cells, read from the sheet's HTML."""
from __future__ import annotations

import json
import unittest
from html.parser import HTMLParser

from werkzeug.datastructures import MultiDict

from tests.base import *  # noqa: F401,F403
from tests.base import AppTestCase, client_for, make_user, one, row as rows_of, uniq
from tests.test_zebrafish import make_clutch, make_fish
from tests.test_inventory import InventoryCase, attrs_of, item


class _RowForm(HTMLParser):
    """What a browser would post for the form `form_id`: the fields inside
    it and the cells that join it through form="…"."""

    def __init__(self, form_id: str):
        super().__init__(convert_charrefs=True)
        self.form_id = form_id
        self.inside = False
        self.select: str | None = None
        self.first_option: str | None = None
        self.chosen = False
        self.textarea: str | None = None
        self.text = ""
        self.data = MultiDict()
        self.cells: list[str] = []   # the names of the row's cells (not its hidden copies)

    def _ours(self, attrs: dict) -> bool:
        return self.inside or attrs.get("form") == self.form_id

    def handle_starttag(self, tag, attrs):
        a = {k: (v if v is not None else "") for k, v in attrs}
        if tag == "form":
            self.inside = a.get("id") == self.form_id
        elif tag == "input" and self._ours(a) and a.get("name") and "disabled" not in a:
            if a.get("type") in ("checkbox", "radio") and "checked" not in a:
                return
            self.data.add(a["name"], a.get("value", ""))
            if not self.inside and a.get("type") not in ("hidden", "checkbox", "radio"):
                self.cells.append(a["name"])
            elif a["name"].endswith("__several"):
                self.cells.append(a["name"][:-len("__several")])
        elif tag == "select" and self._ours(a) and a.get("name") and "disabled" not in a:
            self.select, self.first_option, self.chosen = a["name"], None, False
            if not self.inside:
                self.cells.append(a["name"])
        elif tag == "option" and self.select:
            value = a.get("value", "")
            if self.first_option is None:
                self.first_option = value
            if "selected" in a and not self.chosen:
                self.data.add(self.select, value)
                self.chosen = True
        elif tag == "textarea" and self._ours(a) and a.get("name"):
            self.textarea, self.text = a["name"], ""
            if not self.inside:
                self.cells.append(a["name"])

    def handle_data(self, data):
        if self.textarea:
            self.text += data

    def handle_endtag(self, tag):
        if tag == "form":
            self.inside = False
        elif tag == "select" and self.select:
            if not self.chosen and self.first_option is not None:
                self.data.add(self.select, self.first_option)
            self.select = None
        elif tag == "textarea" and self.textarea:
            self.data.add(self.textarea, self.text)
            self.textarea = None


def _parse(html: str, form_id: str) -> _RowForm:
    parser = _RowForm(form_id)
    parser.feed(html)
    assert parser.data, f"no form {form_id} on the page"
    return parser


def row_post(html: str, form_id: str) -> MultiDict:
    return _parse(html, form_id).data


class CopiesMixin:
    def assertCopies(self, html: str, form_id: str) -> MultiDict:
        """Every cell the row posts has a "_was" copy of what it shows."""
        parser = _parse(html, form_id)
        sent = parser.data
        self.assertTrue(parser.cells, form_id)
        for name in parser.cells:
            self.assertIn(f"{name}_was", sent, f"{form_id}: no copy of {name}")
            shown = ", ".join(sent.getlist(name)) if len(sent.getlist(name)) != 1 else sent[name]
            self.assertEqual(sent[f"{name}_was"].strip(), shown.strip(), f"{form_id}: {name}")
        return sent


class InventoryStaleRowTests(CopiesMixin, InventoryCase):
    """B changes a reagent; A, on a page drawn before, saves another cell of
    its row. A's save keeps B's change."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.key = cls.new_module(cls.a, "reagents")
        cls.b_name = make_user(uniq("colleague"))
        cls.b = client_for(cls.b_name)

    def reagent(self) -> int:
        return self.make_item(self.a, self.key, uniq("R"), owner=self.admin, is_shared="1", status="in stock",
                              quantity="20", unit="mL", vendor="Acme", catalog_number="A-1", lot="L1",
                              notes="first", attr_cas="64-17-5", attr_concentration="1 M",
                              attr_hazard="flammable", attr_hazard__several="1")

    def stale_row(self, rid: int) -> MultiDict:
        html = self.get_ok(self.a, f"/inventory/{self.key}")
        return row_post(html, f"inv-{rid}")

    def save(self, client, rid: int, data) -> None:
        self.assertSaved(self.autosave(client, f"/inventory/{self.key}/items/{rid}/update", data))

    def test_the_row_form_carries_what_each_cell_showed(self):
        rid = self.reagent()
        sent = self.assertCopies(self.get_ok(self.a, f"/inventory/{self.key}"), f"inv-{rid}")
        for name in ("name", "category", "owner", "is_shared", "quantity", "unit", "vendor", "catalog_number",
                     "lot", "notes", "expires_on", "attr_cas", "attr_concentration", "attr_storage_temp",
                     "attr_hazard"):
            self.assertIn(f"{name}_was", sent, name)
        self.assertEqual(sent["quantity_was"], "20")
        self.assertEqual(sent["attr_hazard_was"], "flammable")

    def test_saving_notes_from_a_stale_row_keeps_a_colleagues_quantity_and_owner(self):
        rid = self.reagent()
        stale = self.stale_row(rid)
        self.save(self.b, rid, {"quantity": "5", "vendor": "Sigma", "lot": "L2", "attr_cas": "67-56-1",
                                "attr_concentration": "2 M", "attr_hazard": ["flammable", "toxic"],
                                "attr_hazard__several": "1"})
        self.save(self.a, rid, {"owner": self.b_name})
        stale["notes"] = "second"
        self.save(self.a, rid, stale)
        now = item(rid)
        self.assertEqual((now["notes"], now["quantity"], now["vendor"], now["lot"], now["owner"]),
                         ("second", "5", "Sigma", "L2", self.b_name))
        attrs = attrs_of(rid)
        self.assertEqual((attrs["cas"], attrs["concentration"], attrs["hazard"]), ("67-56-1", "2 M", "flammable, toxic"))

    def test_a_cell_changed_on_the_stale_row_is_still_saved(self):
        rid = self.reagent()
        stale = self.stale_row(rid)
        self.save(self.b, rid, {"quantity": "5"})
        stale["quantity"] = "12"
        stale.setlist("attr_hazard", ["flammable", "corrosive"])
        self.save(self.a, rid, stale)
        self.assertEqual(item(rid)["quantity"], "12")
        self.assertEqual(attrs_of(rid)["hazard"], "flammable, corrosive")

    def test_a_form_without_copies_still_changes_everything_it_sends(self):
        rid = self.reagent()
        self.save(self.a, rid, {"quantity": "3", "notes": "dialog", "attr_cas": "1-1-1"})
        self.assertEqual((item(rid)["quantity"], item(rid)["notes"], attrs_of(rid)["cas"]), ("3", "dialog", "1-1-1"))


class SourceStaleRowTests(CopiesMixin, InventoryCase):
    """A sample's Source (which colony, the ID in it) is two cells."""

    def test_a_stale_row_keeps_a_colleagues_source(self):
        key = self.new_module(self.a, "samples")
        sid = self.make_item(self.a, key, uniq("S"), owner=self.admin, is_shared="1",
                             attr_source_kind="other", attr_source_ref="A1")
        stale = self.assertCopies(self.get_ok(self.a, f"/inventory/{key}"), f"inv-{sid}")
        self.assertIn("attr_source_ref_was", stale)
        self.assertSaved(self.autosave(self.a, f"/inventory/{key}/items/{sid}/update",
                                       {"attr_source_kind": "other", "attr_source_ref": "B2"}))
        stale["notes"] = "later"
        self.assertSaved(self.autosave(self.a, f"/inventory/{key}/items/{sid}/update", stale))
        self.assertEqual(json.loads(one("select attrs from inventory_items where id=?", sid))["source"]["ref"], "B2")



class OtherSheetsStaleRowTests(CopiesMixin, AppTestCase):
    """The same for plasmids, zebrafish tanks, fish, clutches and lines,
    organisms and their housing, and fly / worm stocks: B changes a cell
    (from a dialog, no copies), A saves another cell of a row drawn before."""

    def stale(self, url: str, form_id: str) -> MultiDict:
        return self.assertCopies(self.get_ok(self.a, url), form_id)

    def check(self, update_url: str, stale: MultiDict, colleague: dict, mine: dict, table: str, row_id: int):
        self.assertLess(self.autosave(self.a, update_url, colleague).status_code, 400)
        for name, value in mine.items():
            stale[name] = value
        self.assertLess(self.autosave(self.a, update_url, stale).status_code, 400)
        names = [*colleague, *mine]
        got = dict(zip(names, rows_of(f"select {', '.join(names)} from {table} where id=?", row_id)))
        self.assertEqual({k: str(v) for k, v in got.items()}, {**colleague, **mine})

    def test_plasmids(self):
        pid = self.make_plasmid(self.a, backbone="pUC19", resistance="Amp", notes="first", owner=self.admin)
        stale = self.stale("/plasmids", f"plasmid-{pid}")
        self.check(f"/plasmids/{pid}/update", stale, {"backbone": "pAAV", "resistance": "Kan"},
                   {"notes": "second"}, "plasmids", pid)

    def test_zebrafish_tanks(self):
        tid = self.make_tank(self.a, card_id="C1", notes="first", owner=self.admin)
        stale = self.stale("/zebrafish?view=tanks", f"utank-{tid}")
        self.check(f"/zebrafish/tanks/{tid}/update", stale, {"card_id": "C2"}, {"notes": "second"}, "tanks", tid)

    def test_zebrafish_fish(self):
        tid = self.make_tank(self.a, owner=self.admin)
        fid = make_fish(self.a, tid, 5, genotype="wt", notes="first")
        stale = self.stale("/zebrafish?view=fish", f"ufish-{fid}")
        self.check(f"/zebrafish/fish/{fid}/update", stale, {"genotype": "het", "count": "7"},
                   {"notes": "second"}, "fish", fid)

    def test_zebrafish_clutches(self):
        cid = make_clutch(self.a, embryo_count="40", notes="first")
        stale = self.stale("/zebrafish?view=clutches", f"uclutch-{cid}")
        self.check(f"/zebrafish/clutches/{cid}/update", stale, {"embryo_count": "50"}, {"notes": "second"},
                   "clutches", cid)

    def test_zebrafish_lines(self):
        lid = self.make_line(self.a, background="AB", notes="first")
        stale = self.stale("/zebrafish?view=lines", f"uline-{lid}")
        self.check(f"/zebrafish/lines/{lid}/update", stale, {"background": "TU"}, {"notes": "second"},
                   "fish_lines", lid)

    def test_organisms(self):
        key = self.make_organism_module(self.a)
        aid = self.make_animal(self.a, key, genotype="wt", count="3")
        stale = self.stale(f"/organisms/{key}", f"row-a-{aid}")
        self.autosave(self.a, f"/organisms/{key}/animal/save", {"id": str(aid), "genotype": "het"})
        stale["count"] = "4"
        self.autosave(self.a, f"/organisms/{key}/animal/save", stale)
        self.assertEqual(rows_of("select genotype, count from organisms where id=?", aid), ("het", 4))

    def test_organism_housing(self):
        key = self.make_organism_module(self.a)
        hid = self.make_housing(self.a, key, purpose="", notes="first", owner=self.admin)
        stale = self.stale(f"/organisms/{key}?view=housing", f"row-h-{hid}")
        self.autosave(self.a, f"/organisms/{key}/housing/save", {"id": str(hid), "last_serviced_on": "2026-01-02"})
        stale["notes"] = "second"
        self.autosave(self.a, f"/organisms/{key}/housing/save", stale)
        self.assertEqual(rows_of("select last_serviced_on, notes from organism_housing where id=?", hid),
                         ("2026-01-02", "second"))

    def test_stocks(self):
        key = self.make_stock_module(self.a)
        vid = self.make_vial(self.a, key, genotype="w1118", notes="first", owner=self.admin)
        stale = self.stale(f"/stocks/{key}", f"unit-{vid}")
        self.check(f"/stocks/{key}/units/{vid}/update", stale, {"genotype": "y w"}, {"notes": "second"},
                   "stock_units", vid)


if __name__ == "__main__":
    unittest.main()
