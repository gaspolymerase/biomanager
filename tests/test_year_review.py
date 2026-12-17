"""Year in review (app/year_review.py, app/year_routes.py): what a lab, or
one person in it, recorded in a year, counted from the change history; the
page that shows it, and Home's line about it in December and January."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from unittest import mock

from tests.base import *  # noqa: F401,F403
from tests.base import client_for, execute, make_user, rows, uniq
from tests import test_inventory as inv_tests
from tests.test_uploads_access import make_guest

from app import home_routes, year_review
from app.db import SessionLocal
from app.models import PlasmidRecord


def numbers(year: int, username: str | None = None) -> dict:
    with SessionLocal() as s:
        return year_review.review(s, year, username)


def by_key(review: dict) -> dict:
    return {s["key"]: s["n"] for s in review["stats"]}


class YearNumbersTests(inv_tests.InventoryCase):
    def setUp(self):
        super().setUp()
        # Someone whose year is only what this test gives them.
        self.who = make_user(uniq("yearly"))
        self.c = client_for(self.who)
        self.year = date.today().year

    def test_a_persons_year_is_what_they_added(self):
        self.make_cage(self.c)
        self.make_cage(self.c)
        self.make_plasmid(self.c)
        mine = numbers(self.year, self.who)
        got = by_key(mine)
        self.assertEqual(got["cages"], 2)
        self.assertEqual(got["plasmids"], 1)
        self.assertEqual(mine["total"], 3)
        self.assertEqual(mine["days_active"], 1)
        self.assertEqual(mine["busiest"]["day"], date.today())
        self.assertIsNone(mine["people"])
        # The largest number comes first, and each has its words.
        self.assertEqual([s["n"] for s in mine["stats"]], sorted((s["n"] for s in mine["stats"]), reverse=True))
        self.assertTrue(all(s["label"] and s["icon"] for s in mine["stats"]))
        # Nobody else's year has them.
        self.assertNotIn("cages", by_key(numbers(self.year, make_user(uniq("idle")))))
        # The lab's year holds at least as much.
        lab = numbers(self.year)
        self.assertGreaterEqual(by_key(lab)["cages"], 2)
        self.assertGreaterEqual(lab["people"], 1)

    def test_a_record_deleted_afterwards_is_not_counted(self):
        kept = self.make_plasmid(self.c)
        gone = self.make_plasmid(self.c)
        self.assertEqual(by_key(numbers(self.year, self.who))["plasmids"], 2)
        with SessionLocal() as s:
            s.delete(s.get(PlasmidRecord, gone))
            s.commit()
        mine = numbers(self.year, self.who)
        self.assertEqual(by_key(mine)["plasmids"], 1)
        self.assertEqual(mine["total"], 1)
        self.assertTrue(kept)

    def test_a_private_database_is_named_only_on_its_owners_page(self):
        key = self.new_module(self.c, "custom")
        self.make_item(self.c, key)
        self.make_item(self.c, key)
        tile = f"inventory_items:{key}"
        self.assertEqual(by_key(numbers(self.year, self.who))[tile], 2)
        self.assertEqual(by_key(numbers(self.year))[tile], 2)
        execute("update inventory_modules set private_to=? where key=?", self.who, key)
        self.assertEqual(by_key(numbers(self.year, self.who))[tile], 2)
        lab = numbers(self.year)
        self.assertNotIn(tile, by_key(lab))
        self.assertGreaterEqual(lab["total"], 2)   # counted, not named

    def test_the_year_is_read_in_the_labs_own_days(self):
        self.make_cage(self.c)
        self.make_cage(self.c)
        self.make_plasmid(self.c)
        # A year no other test writes in: the three changes on three days
        # in a row in June, and one in March.
        rows = [r[0] for r in rows_of(self.who)]
        noon = datetime(2011, 6, 14, 12).astimezone(timezone.utc).replace(tzinfo=None)
        for i, row in enumerate(rows[:3]):
            execute("update audit_log set changed_at=? where id=?", noon + timedelta(days=i), row)
        lab = numbers(2011)
        self.assertEqual(lab["months"][5], 3)
        self.assertEqual(sum(lab["months"]), 3)
        self.assertEqual((lab["changes"], lab["days_active"], lab["streak"], lab["people"]), (3, 3, 3, 1))
        self.assertEqual(lab["busiest"], {"day": date(2011, 6, 16), "n": 1})
        self.assertEqual(lab["total"], 3)
        with SessionLocal() as s:
            self.assertLessEqual(year_review.first_year(s), 2011)
            self.assertTrue(year_review.anything_in(s, 2011))
            self.assertFalse(year_review.anything_in(s, 2010))
        self.assertEqual(numbers(2010)["total"], 0)
        # The year's edges are the lab's midnight, as the app stamps it.
        start, end = year_review.window(2011)
        self.assertEqual(start.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None), datetime(2011, 1, 1))
        self.assertEqual(end.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None), datetime(2012, 1, 1))

    def test_runs_and_the_year_the_page_opens_on(self):
        days = [date(2026, 3, 1), date(2026, 3, 2), date(2026, 3, 4), date(2026, 3, 5), date(2026, 3, 6)]
        self.assertEqual(year_review.longest_run(days), 3)
        self.assertEqual(year_review.longest_run([]), 0)
        self.assertEqual(year_review.default_year(date(2026, 12, 31)), 2026)
        self.assertEqual(year_review.default_year(date(2027, 1, 20)), 2026)
        self.assertEqual(year_review.default_year(date(2027, 2, 1)), 2027)


def rows_of(username: str) -> list[tuple]:
    return rows("select id from audit_log where changed_by=? order by id", username)


class YearPageTests(AppTestCase):
    def test_the_page_shows_the_lab_and_you(self):
        self.make_cage(self.m)
        year = date.today().year
        html = self.get_ok(self.m, f"/year/{year}")
        self.assertIn(f"{year} in the lab", html)
        self.assertIn("year-page.js", html)
        self.assertIn('id="year-page-data"', html)
        self.assertIn("set up</span>", html)
        mine = self.get_ok(self.m, f"/year/{year}?who=me")
        self.assertIn(f"My {year} in the lab", mine)
        # Help lists it.
        self.assertIn("Year in review", self.get_ok(self.m, "/utilities"))

    def test_a_year_outside_the_history_is_not_a_page(self):
        self.make_cage(self.m)
        self.assertEqual(self.m.get(f"/year/{date.today().year + 1}").status_code, 404)
        self.assertEqual(self.m.get("/year/1990").status_code, 404)

    def test_someone_with_nothing_yet_is_told_so(self):
        idle = client_for(make_user(uniq("idle")))
        html = self.get_ok(idle, f"/year/{date.today().year}?who=me")
        self.assertIn("Nothing was recorded", html)
        self.assertNotIn("year-page.js", html)

    def test_a_guest_does_not_see_the_labs_year(self):
        guest = client_for(make_guest())
        self.assertEqual(guest.get("/year").status_code, 403)
        # Help doesn't list it. (What's new may name it: its note is in every page.)
        self.assertNotIn('href="/year"', self.get_ok(guest, "/utilities"))

    def test_home_says_so_in_december_and_january_only(self):
        self.make_cage(self.m)
        this = date.today().year

        def home_on(month: int, year: int) -> str:
            class Day(date):
                @classmethod
                def today(cls):
                    return cls(year, month, 5)
            with mock.patch.object(home_routes, "date", Day):
                return self.get_ok(self.m, "/home")

        self.assertIn(f'data-home-year="{this}"', home_on(12, this))
        self.assertIn(f'data-home-year="{this}"', home_on(1, this + 1))
        self.assertNotIn("data-home-year", home_on(6, this))
        self.assertNotIn("data-home-year", home_on(12, this + 3))   # nothing in that year
        guest = client_for(make_guest())

        class December(date):
            @classmethod
            def today(cls):
                return cls(this, 12, 5)
        with mock.patch.object(home_routes, "date", December):
            self.assertNotIn("data-home-year", self.get_ok(guest, "/home"))
