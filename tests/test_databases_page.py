"""All databases, and the buttons by every database's name.

The mouse colony, zebrafish and plasmid pages are databases like any other:
listed only when the lab has them, added from New database, configured and
taken out by an admin (nothing is deleted)."""
from __future__ import annotations

import re

from tests.base import AppTestCase, one, uniq


class DatabasesPageTests(AppTestCase):
    def switch(self, key, on):
        return self.a.post(f"/organisms/builtin/{key}/switch", data={"on": "1" if on else "0"})

    def tearDown(self):
        for key in ("colony", "zebrafish", "plasmids"):
            self.switch(key, True)
        super().tearDown()

    def test_there_is_no_built_in_section(self):
        html = self.get_ok(self.a, "/organisms/")
        self.assertNotIn("Built in", html)
        self.assertIn("Animals", html)
        self.assertIn("Molecular &amp; supplies", html)

    def test_a_database_the_lab_took_out_is_not_listed_even_for_admins(self):
        self.switch("zebrafish", False)
        html = self.get_ok(self.a, "/organisms/")
        self.assertNotIn('href="/zebrafish"', html)
        self.assertEqual(self.a.get("/zebrafish").status_code in (302, 403, 404), True)

    def test_new_database_offers_it_back_and_adding_it_restores_it(self):
        self.switch("plasmids", False)
        html = self.get_ok(self.a, "/organisms/new")
        self.assertIn('data-pick="builtin:plasmids"', html)
        self.assertIn('action="/organisms/builtin/plasmids/switch"', html)
        r = self.switch("plasmids", True)
        self.assertEqual(r.status_code, 302)
        self.assertIn("/plasmids", r.headers["Location"])
        self.assertIn('href="/plasmids"', self.get_ok(self.a, "/organisms/"))
        self.assertNotIn('action="/organisms/builtin/plasmids/switch"', self.get_ok(self.a, "/organisms/new"))

    def test_members_are_not_offered_the_ready_made_ones(self):
        self.switch("plasmids", False)
        self.assertNotIn('data-pick="builtin:', self.get_ok(self.m, "/organisms/new"))

    def test_only_admins_configure_or_take_out(self):
        r = self.m.get("/organisms/builtin/colony/configure")
        self.assertEqual(r.status_code, 302)
        self.m.post("/organisms/builtin/colony/switch", data={"on": "0"})
        self.assertIn('href="/colony?view=mice"', self.get_ok(self.a, "/organisms/"))
        html = self.get_ok(self.a, "/organisms/builtin/colony/configure")
        self.assertIn("Take out of the lab", html)

    def test_renaming_comes_back_to_the_configure_page(self):
        r = self.a.post("/organisms/builtin/zebrafish/rename", data={"label": uniq("Fish room")})
        self.assertIn("/organisms/builtin/zebrafish/configure", r.headers["Location"])
        self.a.post("/organisms/builtin/zebrafish/rename", data={"label": ""})


class DatabaseButtonsTests(AppTestCase):
    """Every database page: Configure (for whoever may) and All databases."""

    def buttons(self, client, path):
        html = self.get_ok(client, path)
        bar = html[html.index('class="toolbar-actions"'):]
        bar = bar[:bar.index("</div>")]
        return "All databases" in bar, "Configure" in bar

    def test_every_kind_of_database_has_both_for_an_admin(self):
        for path in ("/colony?view=mice", "/zebrafish", "/plasmids", "/stocks/drosophila",
                     "/inventory/reagents", "/inventory/orders"):
            self.assertEqual(self.buttons(self.a, path), (True, True), path)

    def test_members_see_all_databases_but_not_configure_the_colony(self):
        self.assertEqual(self.buttons(self.m, "/colony?view=mice"), (True, False))


class IconPickerTests(AppTestCase):
    def test_configuring_an_inventory_picks_the_icon_by_looking_at_it(self):
        html = self.get_ok(self.a, "/inventory/reagents/configure")
        picker = html[html.index('class="icon-picker"'):]
        picker = picker[:picker.index("</fieldset>")]
        radios = re.findall(r'<input type="radio" name="icon" value="([\w-]+)"', picker)
        self.assertIn("flask", radios)
        self.assertIn('<use href="#i-flask">', picker)
        self.assertIn('<symbol id="i-flask"', html)
        self.assertNotIn("<select", picker)


class TheSidebarOrder(AppTestCase):
    """The lab arranges its databases by the work, not by what it added
    first (issue #39)."""

    def setUp(self):
        super().setUp()
        # The order is one lab-wide setting, so each test starts from none
        # and leaves none behind.
        self.addCleanup(self.forget_order)
        self.forget_order()

    @staticmethod
    def forget_order():
        from app import lab
        from app.db import SessionLocal
        with SessionLocal() as s:
            lab.set_database_order(s, [])
            s.commit()

    def order_on_page(self, client):
        import re
        html = self.get_ok(client, "/organisms/")
        block = html.split('id="database-order"')[-1]
        return re.findall(r'name="keys" value="([^"]+)"', block)

    def test_moving_one_down_changes_the_sidebar(self):
        from app.db import SessionLocal
        from app import lab
        before = self.order_on_page(self.a)
        self.assertEqual(before[:2], ["colony", "zebrafish"])   # as it comes
        first, second = before[0], before[1]
        self.post(self.a, "/organisms/order", {"key": first, "by": "down", "keys": before})
        after = self.order_on_page(self.a)
        self.assertEqual(after[:2], [second, first])
        # The rail follows it, not just this page.
        rail = self.get_ok(self.a, "/home")
        self.assertLess(rail.index(f'data-label="{self._label(second)}"'),
                        rail.index(f'data-label="{self._label(first)}"'))
        with SessionLocal() as s:
            self.assertEqual(lab.database_order(s)[:2], [second, first])

    def _label(self, key):
        return {"colony": "Mouse colony", "zebrafish": "Zebrafish", "plasmids": "Plasmids"}[key]

    def test_dragging_posts_the_whole_order_at_once(self):
        """What a drag sends: the list as it now reads, with no "which one
        moved" to get out of step."""
        before = self.order_on_page(self.a)
        wanted = before[2:] + before[:2]
        self.post(self.a, "/organisms/order", {"keys": wanted})
        self.assertEqual(self.order_on_page(self.a), wanted)

    def test_only_an_admin_arranges_them(self):
        before = self.order_on_page(self.a)
        r = self.post(self.m, "/organisms/order", {"keys": list(reversed(before))})
        self.assertFlash(r, "Only an admin", "error")
        self.assertEqual(self.order_on_page(self.a), before)

    def test_the_ends_do_not_move_past_themselves(self):
        before = self.order_on_page(self.a)
        self.post(self.a, "/organisms/order", {"key": before[0], "by": "up", "keys": before})
        self.assertEqual(self.order_on_page(self.a), before)
        self.post(self.a, "/organisms/order", {"key": before[-1], "by": "down", "keys": before})
        self.assertEqual(self.order_on_page(self.a), before)

    def test_a_database_nobody_arranged_joins_the_end(self):
        from app import lab
        from app.db import SessionLocal
        with SessionLocal() as s:
            lab.set_database_order(s, ["plasmids", "colony"])
            s.commit()
        order = self.order_on_page(self.a)
        self.assertEqual(order[:2], ["plasmids", "colony"])
        self.assertIn("inventory:samples", order[2:])


class DraggingInTheSidebar(AppTestCase):
    """An admin arranges the databases by dragging them in the rail of any
    page (static/shell.js); a member's rail does not drag."""

    def setUp(self):
        super().setUp()
        self.addCleanup(TheSidebarOrder.forget_order)
        TheSidebarOrder.forget_order()

    def rail_keys(self, client):
        html = self.get_ok(client, "/home")
        return re.findall(r'data-db-key="([^"]+)"', html)

    def test_an_admins_rail_drags_and_a_members_does_not(self):
        html = self.get_ok(self.a, "/home")
        self.assertIn('data-rail-order="/organisms/order"', html)
        self.assertIn('draggable="true"', html)
        self.assertNotIn('data-db-key="new-db"', html)
        member = self.get_ok(self.m, "/home")
        self.assertNotIn("data-rail-order", member)
        self.assertNotIn('data-db-key="colony" draggable', member)
        # Every database still says which it is, for its hover card.
        self.assertIn('data-db-key="colony"', member)

    def test_a_drop_saves_the_rails_order_and_keeps_the_rest_in_place(self):
        from app import lab
        from app.db import SessionLocal
        with SessionLocal() as s:
            # Primers is a tab of Plasmids, not in the rail; it keeps its place.
            lab.set_database_order(s, ["colony", "inventory:primers", "plasmids"])
            s.commit()
        shown = self.rail_keys(self.a)
        wanted = [shown[-1]] + shown[:-1]
        r = self.a.post("/organisms/order", data={"rail": "1", "keys": wanted}, headers={"X-Autosave": "1"})
        self.assertEqual(r.get_json(), {"ok": True})
        self.assertEqual(self.rail_keys(self.a), wanted)
        with SessionLocal() as s:
            order = lab.database_order(s)
        self.assertEqual(order.index("inventory:primers"), 1)

    def test_a_member_cannot_save_one(self):
        before = self.rail_keys(self.a)
        r = self.m.post("/organisms/order", data={"rail": "1", "keys": list(reversed(before))},
                        headers={"X-Autosave": "1"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.rail_keys(self.a), before)

    def test_keys_keep_the_places_they_held(self):
        from app import lab
        self.assertEqual(lab.arrange_within(["a", "x", "b", "c"], ["c", "a", "b"]), ["c", "x", "a", "b"])
        self.assertEqual(lab.arrange_within(["a", "b"], ["new", "a", "b"]), ["new", "a", "b"])
        self.assertEqual(lab.arrange_within([], ["b", "a", "b"]), ["b", "a"])
