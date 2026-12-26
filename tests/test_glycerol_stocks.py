"""The Glycerol stocks inventory (app/inventory.py PRESETS["glycerol_stocks"]):
bacteria carrying a plasmid, in −80 °C boxes. The plasmid's page lists its
stocks with the box each is in, apart from what was made from it."""
from tests.base import *  # noqa: F401,F403
import json

from tests.base import execute, one, uniq
from tests import test_inventory as inv_tests

from app import inventory, lab


class GlycerolStockTests(inv_tests.InventoryCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.stocks = cls.new_module(cls.a, "glycerol_stocks")

    def plasmid(self):
        """A plasmid; returns its number."""
        return one("select plasmid_id from plasmids where id=?", self.make_plasmid(self.a, uniq("pLenti-")))

    def test_it_is_a_ready_made_database_and_a_survey_choice(self):
        self.assertIn("glycerol_stocks", inventory.PRESETS)
        self.assertIn("glycerol_stocks", lab.INVENTORY_CHOICES)
        self.assertIn("Glycerol stocks", self.get_ok(self.a, "/inventory/new"))
        html = self.get_ok(self.a, f"/inventory/{self.stocks}")
        for column in ("Plasmid", "Strain", "Colony / clone", "Resistance", "Checked by", "Frozen"):
            self.assertIn(column, html)

    def test_the_plasmid_page_lists_its_stocks_with_their_box(self):
        number = self.plasmid()
        box = self.make_rack(self.a, self.stocks, name=uniq("Gly box "))
        stock = uniq("Stbl3 clone ")
        sid = self.make_item(self.a, self.stocks, stock, attr_plasmid=str(number), category="Stbl3",
                             status="in stock", rack_id=str(box), position="A1")
        html = self.get_ok(self.a, f"/plasmid/{number}")
        card = html.split('id="glycerol-stocks"', 1)[1].split("</article>", 1)[0]
        self.assertIn(stock, card)
        self.assertIn(f"/inventory/{self.stocks}?open={sid}", card)
        self.assertIn("Gly box", card)
        # A stock holds the plasmid; it isn't something made from it.
        made = html.split('id="made-from"', 1)[1].split("</article>", 1)[0]
        self.assertNotIn(stock, made)
        self.assertNotIn("Used to make", html)

    def test_a_plasmid_without_stocks_says_where_they_will_show(self):
        html = self.get_ok(self.a, f"/plasmid/{self.plasmid()}")
        self.assertIn("Nothing yet. A glycerol stock whose", html)


class StockResistanceTests(inv_tests.InventoryCase):
    """A stock's Resistance fills from its plasmid's and its strain's (#268)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.stocks = cls.new_module(cls.a, "glycerol_stocks")

    def plasmid(self, resistance="Amp"):
        return one("select plasmid_id from plasmids where id=?",
                   self.make_plasmid(self.a, uniq("pRes-"), resistance=resistance))

    def resistance(self, item_id):
        return json.loads(one("select attrs from inventory_items where id=?", item_id)).get("resistance", "")

    def stock(self, strain, **fields):
        return self.make_item(self.a, self.stocks, uniq("Clone "), category=strain, **fields)

    def update(self, item_id, **data):
        r = self.a.post(f"/inventory/{self.stocks}/items/{item_id}/update", data=data)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()

    def test_a_new_stock_takes_the_plasmids_and_the_strains(self):
        number = self.plasmid("Amp")
        self.assertEqual(self.resistance(self.stock("Stbl3", attr_plasmid=str(number))), "Amp; Str")
        self.assertEqual(self.resistance(self.stock("NEB Stable", attr_plasmid=str(number))), "Amp; Tet; Str")
        self.assertEqual(self.resistance(self.stock("DH5α", attr_plasmid=str(number))), "Amp")

    def test_one_typed_by_hand_is_kept(self):
        number = self.plasmid("Amp")
        sid = self.stock("Stbl3", attr_plasmid=str(number), attr_resistance="Carb")
        self.assertEqual(self.resistance(sid), "Carb")
        self.update(sid, category="XL1-Blue")
        self.assertEqual(self.resistance(sid), "Carb")

    def test_changing_the_plasmid_or_strain_follows_what_was_filled(self):
        amp, kan = self.plasmid("Amp"), self.plasmid("Kan")
        sid = self.stock("DH5α", attr_plasmid=str(amp))
        self.update(sid, category="XL1-Blue")
        self.assertEqual(self.resistance(sid), "Amp; Tet")
        answer = self.update(sid, attr_plasmid=str(kan))
        self.assertEqual(self.resistance(sid), "Kan; Tet")
        self.assertIn("Kan; Tet", json.dumps(answer))   # the sheet's row shows it at once

    def test_configure_sets_what_a_strain_resists(self):
        key = self.new_module(self.a, "glycerol_stocks")
        self.assertIn('name="categories_0_resistance"', self.get_ok(self.a, f"/inventory/{key}/configure"))
        strains = inv_tests.settings_of(key)["categories"]
        form = self.configure_form(key, **{f"categories_{strains.index('DH5α')}_resistance": "Nal",
                                           f"categories_{strains.index('Stbl3')}_resistance": ""})
        self.a.post(f"/inventory/{key}/configure", data=form)
        kept = inv_tests.settings_of(key)["resistances"]
        self.assertEqual(kept.get("DH5α"), "Nal")
        self.assertNotIn("Stbl3", kept)
        self.assertEqual(kept.get("XL1-Blue"), "Tet")       # a row sent without it keeps its own
        number = self.plasmid("Amp")
        self.assertEqual(self.resistance(self.make_item(self.a, key, uniq("C "), category="DH5α",
                                                        attr_plasmid=str(number))), "Amp; Nal")

    def test_a_database_made_before_takes_the_usual_strains(self):
        key = self.new_module(self.a, "glycerol_stocks")
        s = inv_tests.settings_of(key)
        s.pop("resistances", None)
        execute("update inventory_modules set settings=? where key=?", json.dumps(s), key)
        number = self.plasmid("Kan")
        self.assertEqual(self.resistance(self.make_item(self.a, key, uniq("C "), category="TOP10",
                                                        attr_plasmid=str(number))), "Kan; Str")

    def test_resistances_are_named_once_whatever_joins_them(self):
        from app.inventory_service import joined_resistance
        self.assertEqual(joined_resistance("Amp + Kan", "kan, Str"), "Amp; Kan; Str")
        self.assertEqual(joined_resistance("", ""), "")
        self.assertEqual(joined_resistance("氨苄、卡那", "Str"), "氨苄; 卡那; Str")
