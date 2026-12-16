"""The daily log made for the day (GitHub #181): a new day's Plan holds
what is due that day and what the last log left unticked; someone who asks
for it has the notebook open on each day's log, made the first time they
open it that day; and a bare "@" lists what they made or changed lately
first, so today's samples and reagents are a key away."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from tests.base import *  # noqa: F401,F403
from tests.base import execute, one, uniq
from tests.test_notebook import Notebook

from app.db import SessionLocal
from app.lab_notebook import STARTERS, unticked_plan
from app.models import CalendarEvent, TaskItem


def page_from(response) -> int:
    return int(response.headers["Location"].rsplit("page=", 1)[1])


def body(page: int) -> str:
    return one("select body from notebook_pages where id=?", page)


def plan_of(markdown: str) -> list[str]:
    section = markdown.split("## Plan", 1)[1].split("## Log", 1)[0]
    return [line for line in section.splitlines() if line.strip()]


class ThePlan(Notebook):
    def test_the_lines_left_to_do_are_each_unticked_task_with_what_is_under_it(self):
        markdown = ("# Mon\n\n## Plan\n\n- [ ] Order primers\n  - [ ] ask Sam which vendor\n- [x] Run the gel\n"
                    "  - [ ] stain it\n- [ ] What to get done today\n- [ ] \n\n## Log\n\n- [ ] not a plan line\n")
        self.assertEqual(unticked_plan(markdown), ["- [ ] Order primers", "  - [ ] ask Sam which vendor"])
        self.assertEqual(unticked_plan("## Log\n\n- [ ] no plan here\n"), [])

    def test_a_new_day_plans_what_is_due_and_what_the_last_log_left(self):
        user, today = make_user(), date.today()
        c = client_for(user)
        # The last log, three days ago (a weekend between).
        last = page_from(c.get("/notebook/today"))
        execute("update notebook_page_info set day=? where page_id_fk=?", (today - timedelta(days=3)).isoformat(), last)
        execute("update notebook_pages set body=? where id=?",
                "## Plan\n\n- [ ] Order primers\n  - [ ] ask Sam which vendor\n- [x] Run the gel\n\n## Log\n\n", last)
        with SessionLocal() as s:
            s.add_all([
                TaskItem(title="Feed the cells", owner=user, due_date=today),
                TaskItem(title="Someday: clean the bench", owner=user),                # no day: not today's
                TaskItem(title="Already done", owner=user, due_date=today, status="done", done_at=datetime.utcnow()),
                TaskItem(title="Someone else's", owner=self.member, due_date=today),
                CalendarEvent(title="Lab [meeting]", owner=user, event_date=today, is_all_day=False,
                              start_at=datetime.combine(today, time(10, 0)), end_at=datetime.combine(today, time(11, 0))),
                CalendarEvent(title="Seminar", owner=user, event_date=today, is_all_day=False,
                              start_at=datetime.combine(today, time(9, 0)), end_at=datetime.combine(today, time(10, 0))),
            ])
            s.commit()
        page = page_from(c.get("/notebook/today"))
        self.assertNotEqual(page, last)
        self.assertEqual(plan_of(body(page)), [
            "- [ ] Feed the cells",
            "- [ ] 09:00 Seminar",
            "- [ ] 10:00 Lab \\[meeting\\]",
            "- [ ] Order primers",
            "  - [ ] ask Sam which vendor",
        ])
        # Made once: opening it again changes nothing.
        self.assertEqual(page_from(c.get("/notebook/today")), page)

    def test_with_nothing_due_and_no_earlier_log_the_plan_is_the_starters(self):
        c = client_for(make_user())
        self.assertEqual(body(page_from(c.get("/notebook/today"))), STARTERS["daily"]["body"])


class OpenOnTodaysLog(Notebook):
    def test_the_notebook_opens_on_the_days_log_once_asked_to(self):
        c = client_for(make_user())
        other = self.new_page(c, title=uniq("Notes"))
        self.assertEqual(c.get("/notebook").status_code, 200)             # not unless asked
        self.assertTrue(self.post_json(c, "/notebook/api/daily-start", {"on": True}).get_json()["on"])
        opened = c.get("/notebook")
        self.assertEqual(opened.status_code, 302)
        self.assertTrue(opened.headers["Location"].endswith("/notebook/today"))
        # A page asked for opens as it is.
        self.assertEqual(c.get(f"/notebook?page={other}").status_code, 200)
        daily = page_from(c.get("/notebook/today"))
        # Today's made: the notebook opens on its home again until tomorrow.
        self.assertEqual(c.get("/notebook").status_code, 200)
        page = c.get(f"/notebook/api/pages/{daily}").get_json()["page"]
        self.assertTrue(page["daily_start"])
        self.assertIn('id="nb-daily-start" checked', c.get(f"/notebook?page={daily}").get_data(as_text=True))
        self.post_json(c, "/notebook/api/daily-start", {"on": False})
        self.assertFalse(c.get(f"/notebook/api/pages/{daily}").get_json()["page"]["daily_start"])

    def test_the_choice_is_each_persons_own(self):
        mine, theirs = client_for(make_user()), client_for(make_user())
        self.post_json(mine, "/notebook/api/daily-start", {"on": True})
        self.assertEqual(mine.get("/notebook").status_code, 302)
        self.assertEqual(theirs.get("/notebook").status_code, 200)


class RecentFirst(Notebook):
    def bare_at(self, client):
        return client.get("/notebook/search/all?q=").get_json()["items"]

    def test_a_bare_at_lists_what_you_made_or_changed_lately_first(self):
        user, other = make_user(), make_user()
        c, o = client_for(user), client_for(other)
        mine = one("select plasmid_id from plasmids where id=?", self.make_plasmid(c, name=uniq("pMine")))
        reagent_name = uniq("Taq")
        reagent = one("select number from inventory_items where id=?", self.make_item(c, "reagents", name=reagent_name))
        theirs_name = uniq("pTheirs")
        theirs = one("select plasmid_id from plasmids where id=?", self.make_plasmid(o, name=theirs_name))
        items = self.bare_at(c)
        self.assertEqual([(i["type"], i["id"]) for i in items[:2]], [("reagents", reagent), ("plasmid", mine)])
        self.assertIn(reagent_name, items[0]["label"])
        # Each once: the newest plasmids that follow leave out the one above.
        self.assertEqual(sum(1 for i in items if (i["type"], i["id"]) == ("plasmid", mine)), 1)
        # Someone else's lead their own list, not this one's.
        self.assertEqual((self.bare_at(o)[0]["type"], self.bare_at(o)[0]["id"]), ("plasmid", theirs))
        # What was typed is looked for as before.
        self.assertEqual(c.get(f"/notebook/search/all?q={theirs_name}").get_json()["items"][0]["id"], theirs)

    def test_what_was_changed_long_ago_is_not_recent(self):
        user = make_user()
        c = client_for(user)
        mine = one("select plasmid_id from plasmids where id=?", self.make_plasmid(c, name=uniq("pOld")))
        execute("update audit_log set changed_at=? where changed_by=?",
                (datetime.utcnow() - timedelta(days=40)).isoformat(sep=" "), user)
        self.make_plasmid(client_for(make_user()))         # a newer one, so the newest-first list moves on
        self.assertNotEqual((self.bare_at(c)[0]["type"], self.bare_at(c)[0]["id"]), ("plasmid", mine))
