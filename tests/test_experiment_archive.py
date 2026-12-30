"""The experiment archive (assistant_compute.experiment_archive, served at
/api/v1/experiments/archive and as the AI's past_experiments): every
experiment the person may read in a few lines, and the notebook's own
experiment pages with what their Results say."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

# tests.base first: it points the app at a throwaway database before app is imported.
from tests.base import AppTestCase, SessionLocal, app, execute, location, one, uniq
from app.models import NotebookPage, NotebookPageInfo, NotebookTab  # noqa: E402

TODAY = date.today()


class Archive(AppTestCase):
    def new(self, name, client=None, start=None):
        r = (client or self.m).post("/experiments/in/colony/create", data={
            "name": name, "start_date": (start or TODAY - timedelta(days=20)).isoformat()})
        self.assertEqual(r.status_code, 302, r.get_data(as_text=True)[:300])
        return int(location(r).rsplit("/", 1)[1])

    def page(self, owner, title, body, kind="", **info):
        with SessionLocal() as s:
            tab = NotebookTab(owner_username=owner, title=uniq("Topic "))
            s.add(tab)
            s.flush()
            page = NotebookPage(tab_id_fk=tab.id, title=title, body=body)
            s.add(page)
            s.flush()
            if kind:
                s.add(NotebookPageInfo(page_id_fk=page.id, kind=kind, **info))
            s.commit()
            return page.id

    def archive(self, client=None, **query):
        from app import api
        api.rate.reset()
        client = client or self.m
        execute("delete from app_settings where key='members_api_tokens'")
        r = client.post("/settings/api-tokens", data={"label": uniq("T"), "scope": "read", "expires": "90"})
        tok = re.search(r'id="api-token"[^>]*>(bmt_\w+)<', r.get_data(as_text=True)).group(1)
        r = app.test_client().get("/api/v1/experiments/archive", query_string=query,
                                  headers={"Authorization": f"Bearer {tok}"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:300])
        return r.get_json()

    def test_an_experiment_comes_with_its_conclusion_and_its_notebook_results(self):
        word = uniq("tamoxifen")
        exp = self.new(f"Dose finding {word}")
        execute("update experiments set conclusion=?, description=? where id=?",
                "75 mg/kg was enough; 100 lost weight.", "Find the lowest dose that recombines.", exp)
        self.page(self.member, "Day 5 weights", f"See /experiments/{exp}\n\n## Results\nAll mice recovered by day 7.\n\n## Next\nRepeat.")
        found = self.archive(q=word)
        self.assertEqual(found["total"], 1)
        e = found["experiments"][0]
        self.assertEqual(e["id"], exp)
        self.assertEqual(e["conclusion"], "75 mg/kg was enough; 100 lost weight.")
        self.assertEqual(e["aim"], "Find the lowest dose that recombines.")
        self.assertEqual(e["owner"], self.member)
        self.assertEqual(e["notebook"][0]["page"], "Day 5 weights")
        self.assertEqual(e["notebook"][0]["results"], "All mice recovered by day 7.")   # only its Results

    def test_every_word_of_the_search_must_match_and_owner_narrows(self):
        word = uniq("cre")
        mine = self.new(f"{word} pilot")
        theirs = self.new(f"{word} pilot", client=self.a)
        both = {e["id"] for e in self.archive(q=f"{word} pilot")["experiments"]}
        self.assertEqual(both, {mine, theirs})                       # the whole lab's, not only one's own
        self.assertEqual(self.archive(q=f"{word} pilot nothing-like-it")["total"], 0)
        only = self.archive(q=word, owner=self.admin)["experiments"]
        self.assertEqual([e["id"] for e in only], [theirs])

    def test_the_notebook_s_experiment_pages_with_their_results(self):
        word = uniq("westernblot")
        mine = self.page(self.member, f"{word} of liver", "Ran the gel.\n\n## 结果\n条带在 50 kDa。", kind="experiment",
                         status="done", started_at=datetime.now() - timedelta(days=3), tags=",blot,")
        private = self.page(self.admin, f"{word} of kidney", "## Results\nSecret.", kind="experiment", status="done")
        pages = self.archive(q=word)["notebook_experiments"]
        self.assertEqual([p["ref"]["id"] for p in pages], [mine])     # the admin's own page is theirs to read only
        self.assertEqual(pages[0]["results"], "条带在 50 kDa。")
        self.assertEqual(pages[0]["status"], "done")
        self.assertEqual(pages[0]["tags"], "blot")
        self.assertIn(private, [p["ref"]["id"] for p in self.archive(client=self.a, q=word)["notebook_experiments"]])

    def test_since_and_status(self):
        word = uniq("old")
        old = self.new(f"{word} one", start=TODAY - timedelta(days=400))
        new = self.new(f"{word} two")
        ids = [e["id"] for e in self.archive(q=word, since=(TODAY - timedelta(days=100)).isoformat())["experiments"]]
        self.assertEqual(ids, [new])
        execute("update experiments set status='done' where id=?", old)
        self.assertEqual([e["id"] for e in self.archive(q=word, status="done")["experiments"]], [old])

    def test_the_ai_has_it_as_a_tool(self):
        from app import assistant_tools, mcp_http
        self.assertIn("past_experiments", assistant_tools.TOOLS)
        self.assertIn("past_experiments", mcp_http.COMPUTE_TITLES)


class Conclusion(Archive):
    def test_written_on_the_page_once_it_is_started(self):
        exp = self.new(uniq("Exp "))
        page = self.get_ok(self.m, f"/colony/experiments/{exp}")
        self.assertIn('name="conclusion"', page)
        dose = uniq("dose")                         # other tests write their own conclusions
        r = self.m.post(f"/experiments/{exp}/update", data={"conclusion": f"Worked at {dose} mg/kg."},
                        headers={"X-Autosave": "1"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:300])
        self.assertIn(f"Worked at {dose} mg/kg.", self.get_ok(self.m, f"/colony/experiments/{exp}"))
        self.assertEqual(self.archive(q=dose)["experiments"][0]["id"], exp)

    def test_the_ai_proposes_it_and_the_person_sees_it_before_it_is_saved(self):
        from app import actions
        exp = self.new(uniq("Exp "))
        out = actions.run(app, self.member, [{"action": "experiment_change", "target": {"kind": "experiment", "id": exp},
                                             "fields": {"status": "done", "conclusion": "Group B lost weight."}}])
        self.assertFalse(out.changes[0].errors, out.changes[0].errors)
        self.assertIn("conclusion → Group B lost weight.", out.changes[0].summary)
        self.assertEqual(one("select conclusion from experiments where id=?", exp), "")   # a preview until applied
        actions.run(app, self.member, [{"action": "experiment_change", "target": {"kind": "experiment", "id": exp},
                                        "fields": {"conclusion": "Group B lost weight."}}], apply=True)
        self.assertEqual(one("select conclusion from experiments where id=?", exp), "Group B lost weight.")
