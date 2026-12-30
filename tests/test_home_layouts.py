"""Home's views: Overview, Timeline and By place (app/home_layouts.py),
kept under their first names: classic, tracks and freezer.

Each person picks one; it is kept for them alone. Timeline and By place
read the same agenda the Overview cards show."""
from __future__ import annotations

import re

from tests.base import AppTestCase, client_for, days_ago, make_user, uniq


class HomeLayoutTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.post(self.m, "/home/layout", {"layout": "classic"})

    def home(self, client=None, query=""):
        return self.get_ok(client or self.m, "/home" + query)

    def test_classic_is_the_default(self):
        fresh = client_for(make_user(uniq("fresh")))
        html = self.get_ok(fresh, "/home")
        self.assertIn("Mice older than 30 weeks", html)
        self.assertRegex(html, re.compile(r'value="classic"[^>]*aria-pressed="true"'))
        self.assertNotIn('class="trk"', html)

    def test_switching_is_kept_per_person(self):
        self.post(self.m, "/home/layout", {"layout": "tracks"})
        self.assertIn('class="trk"', self.home())
        self.assertIn('class="trk"', self.home())
        self.assertNotIn('class="trk"', self.home(self.o))

    def test_an_unknown_layout_falls_back_to_classic(self):
        self.post(self.m, "/home/layout", {"layout": "tracks"})
        self.post(self.m, "/home/layout", {"layout": "nonsense"})
        self.assertIn("Mice older than 30 weeks", self.home())

    def test_settings_saves_the_layout_too(self):
        self.post(self.m, "/settings", {"action": "profile", "display_name": "", "home_layout": "freezer"})
        self.assertIn('class="frz"', self.home())
        # Home's own tabs choose it; Settings no longer repeats them.
        self.assertNotIn('name="home_layout"', self.get_ok(self.m, "/settings"))

    def test_settings_without_the_field_leaves_the_layout_alone(self):
        self.post(self.m, "/home/layout", {"layout": "tracks"})
        self.post(self.m, "/settings", {"action": "profile", "display_name": ""})
        self.assertIn('class="trk"', self.home())


class TracksTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.post(self.m, "/home/layout", {"layout": "tracks"})

    def test_a_weaning_lands_on_its_day(self):
        colony = self.make_colony(self.m, self.member, n_mice=1, dob=days_ago(19))
        html = self.get_ok(self.m, "/home")
        self.assertIn(f"Wean Litter {colony['litter']} · cage {colony['cage']}", html)
        self.assertIn("Weaning · P21", html)

    def test_mice_past_30_weeks_are_overdue(self):
        colony = self.make_colony(self.m, self.member, n_mice=1, dob=days_ago(30 * 7 + 10))
        html = self.get_ok(self.m, "/home")
        self.assertIn("Past 30 w:", html)
        self.assertIn(f"cage {colony['cage']}", html)

    def test_span_chooses_the_days_and_ignores_odd_values(self):
        def shown(query):
            html = self.get_ok(self.m, "/home" + query)
            return int(re.search(r'class="seg-item is-active" href="[^"]*span=(\d+)"', html).group(1))
        self.assertEqual(shown("?span=7"), 7)
        self.assertEqual(shown("?span=28"), 28)
        self.assertEqual(shown("?span=999"), 14)
        self.assertEqual(shown("?span=abc"), 14)


class FreezerTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.post(self.m, "/home/layout", {"layout": "freezer"})

    def test_work_in_a_placed_cage_is_on_the_pull_list_and_ringed_on_the_rack(self):
        rack = uniq("Rack")
        self.m.post("/colony/racks/save", data={"id": "", "name": rack, "rows": "3", "cols": "3"})
        rack_id = self.get_rack(rack)
        colony = self.make_colony(self.m, self.member, n_mice=1, dob=days_ago(30 * 7 + 10),
                                  rack_id=str(rack_id), position="B2")
        html = self.get_ok(self.m, "/home")
        self.assertIn(f"cage {colony['cage']} · {rack} · B2", html)
        box = html[html.index(f">{rack}<"):]
        self.assertIn("frz-hole is-full is-red", box[:box.index("</article>")])
        self.assertIn(f"<span>{colony['cage']}</span>", box)

    def test_a_place_with_two_cages_in_use_shows_the_latest_and_a_mark(self):
        rack = uniq("Rack")
        self.m.post("/colony/racks/save", data={"id": "", "name": rack, "rows": "3", "cols": "3"})
        rack_id = self.get_rack(rack)
        colony = self.make_colony(self.m, self.member, n_mice=1, dob=days_ago(30 * 7 + 10),
                                  rack_id=str(rack_id), position="B2")
        newer = uniq("C")
        self.make_cage(self.m, newer, rack_id=str(rack_id), position="B2")

        def box(html):
            html = html[html.index(f">{rack}<"):]
            return html[:html.index("</article>")]
        # Empty, the new cage doesn't hide the one in use.
        html = box(self.get_ok(self.m, "/home"))
        self.assertIn(f"<span>{colony['cage']}</span>", html)
        self.assertNotIn("frz-crowd", html)
        self.make_mouse(self.m, self.member, cage=newer)
        html = box(self.get_ok(self.m, "/home"))
        self.assertIn(f"<span>{newer}</span>", html)
        self.assertNotIn(f"<span>{colony['cage']}</span>", html)
        self.assertIn("frz-crowd", html)

    @staticmethod
    def get_rack(name: str) -> int:
        from tests.base import one
        return one("select id from mouse_racks where name=?", name)


class CustomizeHomeTests(AppTestCase):
    """Each person chooses Home's cards, their order and which are wide."""

    def cards(self, html):
        return re.findall(r'data-home-card="([a-z_]+)"', html)

    def save(self, client, order, show, wide=()):
        return self.post(client, "/home/cards", {"order": order, "show": show, "wide": list(wide)})

    def test_a_new_person_gets_the_usual_cards_and_the_optional_ones_off(self):
        fresh = client_for(make_user(uniq("fresh")))
        got = self.cards(self.get_ok(fresh, "/home"))
        self.assertLess(got.index("stats"), got.index("sac"))
        for off in ("bookings", "notebook", "utilities"):
            self.assertNotIn(off, got)
        self.assertIn('id="home-customize"', self.get_ok(fresh, "/home"))

    def test_hiding_reordering_and_widening_is_kept_for_that_person_only(self):
        who = client_for(make_user(uniq("picky")))
        order = ["utilities", "bookings", "sac", "stats", "databases", "weanings", "geno", "orders"]
        self.save(who, order, show=["utilities", "bookings", "sac", "stats"], wide=["bookings"])
        html = self.get_ok(who, "/home")
        self.assertEqual([k for k in self.cards(html) if k in order], ["utilities", "bookings", "sac", "stats"])
        self.assertIn('class="home-card is-wide" data-home-card="bookings"', html)
        self.assertIn("All utilities", html)                     # the Calculators card is on
        self.assertIn("weanings", self.cards(self.get_ok(self.m, "/home")))
        # Back to the usual.
        self.post(who, "/home/cards", {"reset": "1"})
        self.assertIn("weanings", self.cards(self.get_ok(who, "/home")))

    def test_customize_draws_home_as_a_map_with_the_cards_that_are_off_underneath(self):
        who = client_for(make_user(uniq("mapper")))
        self.save(who, ["bookings", "sac", "stats", "utilities", "for_you"], show=["bookings", "sac"], wide=["bookings"])
        html = self.get_ok(who, "/home")
        keys = lambda part: re.findall(r'data-key="([a-z_:]+)"', part)  # noqa: E731
        on = html[html.index("data-home-map-grid"):html.index("data-home-map-none")]
        off = html[html.index("data-home-map-tray"):html.index("data-home-map-all")]
        self.assertLess(keys(on).index("bookings"), keys(on).index("sac"))
        self.assertIn('class="home-map-card is-wide" data-key="bookings"', on)
        self.assertTrue({"stats", "utilities"} <= set(keys(off)))
        self.assertFalse({"stats", "utilities"} & set(keys(on)))
        # What sits in Overview's top is a switch there, not a card to drag.
        self.assertFalse({"for_you", "welfare", "databases", "notebook"} & set(keys(on) + keys(off)))
        switch = re.search(r'<input type="checkbox" class="set-switch" name="show" value="for_you"([^>]*)>', html)
        self.assertNotIn("checked", switch.group(1))
        # Every card is sent once, so saving the map as it stands changes nothing.
        form = html[html.index('id="home-customize"'):]
        sent = re.findall(r'name="order" value="([a-z_:]+)"', form)
        self.assertEqual(len(sent), len(set(sent)))
        self.assertIn("home-customize.js", html)

    def test_the_optional_cards_show_their_own_things(self):
        who_name = make_user(uniq("busy"))
        who = client_for(who_name)
        title = uniq("Order primers ")
        who.post("/calendar/items", data='{"kind": "task", "title": "%s", "start": "%sT00:00:00", "isAllday": true}' % (title, days_ago(0)),
                 content_type="application/json")
        order = ["notebook", "bookings"]
        self.save(who, order, show=order)
        html = self.get_ok(who, "/home")
        self.assertIn(title, html)                        # a to-do due today, in the daily brief
        self.assertIn('aria-label="Notebook"', html)      # in Overview's bento, always
        self.assertIn("No instrument booked in the next week.", html)


class PerDatabaseHomeTests(AppTestCase):
    """Home is built from the lab's databases: each fly, worm and animal
    database has a card of its own, the Counts card a tile per database,
    and both follow the sidebar's order."""

    @staticmethod
    def cards(html):
        return re.findall(r'data-home-card="([^"]+)"', html)

    @staticmethod
    def tiles(html):
        return re.findall(r'data-tile="([^"]+)"', html)

    def test_each_fly_and_worm_database_has_its_own_card(self):
        flies = self.make_stock_module(self.a, "fly", label=uniq("Fly room "))
        worms = self.make_stock_module(self.a, "worm", label=uniq("Worm bench "))
        html = self.get_ok(client_for(make_user(uniq("bench"))), "/home")
        got = self.cards(html)
        self.assertIn(f"stock:{flies}", got)
        self.assertIn(f"stock:{worms}", got)
        self.assertNotIn("stocks", got)
        worm_card = html.split(f'data-home-card="stock:{worms}"', 1)[1].split('data-home-card="', 1)[0]
        self.assertIn("No chunks, picks or shifts due in the next two days.", worm_card)

    def test_the_cards_follow_the_sidebar_order(self):
        from types import SimpleNamespace
        from app import home_layouts
        flies = SimpleNamespace(kind="fly", settings="", key="flyroom", label="Fly room", icon="fly")
        dbs = [{"key": "stock:flyroom", "kind": "stock", "module": flies},
               {"key": "plasmids", "kind": "plasmids", "module": None},
               {"key": "colony", "kind": "colony", "module": None}]
        keys = [c[0] for c in home_layouts.lab_cards(dbs)]
        top = len(home_layouts.TOP_CARDS)
        self.assertEqual(keys[:top], list(home_layouts.TOP_CARDS))
        self.assertEqual(keys[top:top + 6], ["stock:flyroom", "plasmids", "welfare", "sac", "weanings", "geno"])
        self.assertLess(keys.index("geno"), keys.index("bookings"))
        self.assertNotIn("todos", keys)                   # the daily brief holds them now
        self.assertNotIn("calendar", keys)

    def test_an_arrangement_saved_with_the_shared_card_keeps_its_place_and_choice(self):
        import json
        from types import SimpleNamespace
        from app import home_layouts, inventory_service
        from app.db import SessionLocal
        fly = SimpleNamespace(kind="fly", settings="", key="a", label="A", icon="fly")
        worm = SimpleNamespace(kind="worm", settings="", key="b", label="B", icon="worm")
        cards = home_layouts.lab_cards([{"key": "stock:a", "kind": "stock", "module": fly},
                                        {"key": "stock:b", "kind": "stock", "module": worm},
                                        {"key": "colony", "kind": "colony", "module": None}])
        who = uniq("before")
        with SessionLocal() as s:
            inventory_service.set_setting(s, f"home_cards:{who}", json.dumps(
                {"order": ["stocks", "stats", "sac"], "hidden": ["stocks"], "wide": ["stocks"],
                 "seen": home_layouts.CARD_KEYS}))
            s.flush()
            got = home_layouts.get_cards(s, who, cards)
            s.rollback()
        self.assertEqual([k for k in got["order"] if k in ("stock:a", "stock:b", "stats", "sac")],
                         ["stock:a", "stock:b", "stats", "sac"])
        self.assertIn("stock:a", got["hidden"])
        self.assertIn("stock:b", got["wide"])

    def test_counts_show_the_first_five_tiles_until_you_choose(self):
        self.make_stock_module(self.a, "fly")
        who = client_for(make_user(uniq("counter")))
        tiles = self.tiles(self.get_ok(who, "/home"))
        self.assertEqual(len(tiles), 5)
        self.assertEqual(tiles[0], "colony")
        self.post(who, "/home/cards", {"order": ["stats"], "show": ["stats"], "tiles": "1", "tile": ["notebook"]})
        self.assertEqual(self.tiles(self.get_ok(who, "/home")), ["notebook"])
        # Saving the cards without the tiles leaves the choice alone.
        self.post(who, "/home/cards", {"order": ["stats"], "show": ["stats"]})
        self.assertEqual(self.tiles(self.get_ok(who, "/home")), ["notebook"])
        self.post(who, "/home/cards", {"order": ["stats"], "show": ["stats"], "tiles": "1"})
        self.assertNotIn("stats", self.cards(self.get_ok(who, "/home")))

    def test_recent_plasmids_lists_yours_and_marks_one_without_a_sequence(self):
        name = make_user(uniq("cloner"))
        who = client_for(name)
        plasmid = uniq("pHome-")
        self.make_plasmid(who, plasmid)
        html = self.get_ok(who, "/home")
        self.assertIn("plasmids", self.cards(html))
        card = html.split('data-home-card="plasmids"', 1)[1].split('data-home-card="', 1)[0]
        self.assertIn(plasmid, card.split('class="row-line"', 2)[1])  # yours first
        self.assertIn("No sequence", card)

    def test_the_button_opens_the_first_database_in_the_sidebar(self):
        html = self.get_ok(self.m, "/home")
        first = re.search(r'<div class="rail-group-label">Databases</div>.*?href="([^"]+)"', html, re.S).group(1)
        self.assertRegex(html, r'<a class="btn btn-primary" href="%s">' % re.escape(first))


class ColonyPanelTests(AppTestCase):
    """Overview's mouse colony panel: the active mice only (no total), yours,
    and its work due this week apart from what is already overdue."""

    def setUp(self):
        super().setUp()
        self.post(self.m, "/home/layout", {"layout": "classic"})

    def panel(self) -> dict:
        html = self.get_ok(self.m, "/home")
        panel = re.search(r'<a class="home-panel home-colony".*?</a>', html, re.S).group(0)
        self.assertNotIn("not active", panel)
        tiles = dict(re.findall(r"<small>([^<]+)</small><b>(\d+)</b>", panel))
        return {"active": int(re.search(r'class="home-colony-n">(\d+)<', panel).group(1)),
                "mine": int(re.search(r"active mice · (\d+) yours", panel).group(1)),
                "week": int(tiles["Due this week"]), "overdue": int(tiles["Overdue"])}

    def test_only_active_mice_are_counted(self):
        before = self.panel()
        cage = uniq("C")
        self.make_mouse(self.m, self.member, cage=cage, date_of_birth=days_ago(60))
        self.make_mouse(self.m, self.member, cage=cage, date_of_birth=days_ago(60),
                        status="sac", date_of_death=days_ago(1))
        self.make_mouse(self.m, self.admin, cage=cage, date_of_birth=days_ago(60))
        after = self.panel()
        self.assertEqual(after["active"] - before["active"], 2)
        self.assertEqual(after["mine"] - before["mine"], 1)          # the one ended isn't yours to count

    def test_work_long_overdue_is_not_this_weeks(self):
        before = self.panel()
        self.make_colony(self.m, self.member, n_mice=1, dob=days_ago(30 * 7 + 60))      # past 30 w for two months
        # 60 days old: its weaning is long past, so only its genotyping is due,
        # whichever day of the week it is.
        self.make_mouse(self.m, self.member, cage=uniq("C"), date_of_birth=days_ago(60), status="geno")
        after = self.panel()
        self.assertEqual(after["overdue"] - before["overdue"], 1)
        self.assertEqual(after["week"] - before["week"], 1)           # genotyping, due today

    def test_this_week_runs_from_today_to_sunday(self):
        from datetime import date
        from app import home_layouts
        today = date(2026, 11, 4)                                      # a Wednesday
        agenda = [{"track": "colony:wean", "due": date(2026, 11, d)} for d in (2, 3, 4, 8, 9)]
        agenda.append({"track": "calendar", "due": today})
        self.assertEqual(home_layouts.colony_due(agenda, today), {"week": 2, "overdue": 2})
