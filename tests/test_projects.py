"""Projects and their folders (app/projects.py): experiments kept by the work
they are for, a folder's totals for itself and every folder inside it, who
may change what, and the API's projects and folders."""
from __future__ import annotations

import os
import re
from datetime import date
from unittest import mock

# tests.base first: it points the app at a throwaway database before app is imported.
from tests.base import AppTestCase, count, location, one, uniq
from tests.test_inventory import InventoryCase

from app.db import SessionLocal  # noqa: E402
from app.models import NotebookPage, NotebookPageInfo, NotebookTab  # noqa: E402

TODAY = date.today()
FETCH = {"X-Requested-With": "fetch"}


class Base(AppTestCase):
    def make(self, client, name=None, parent=None):
        r = client.post("/projects/create", data={"name": name or uniq("Project "), "parent_id": parent or ""},
                        headers=FETCH)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:300])
        return r.get_json()["id"]

    def experiment(self, client, folder="", name=None):
        r = client.post("/colony/experiments/create", data={"name": name or uniq("Exp "), "folder_id": folder,
                                                            "start_date": TODAY.isoformat()})
        self.assertEqual(r.status_code, 302)
        return int(location(r).rsplit("/", 1)[1])

    def folder_of(self, exp):
        return one("select folder_id from experiments where id=?", exp)

    def file(self, client, exp, folder):
        return client.post("/projects/file", data={"experiment_id": exp, "folder_id": folder}, headers=FETCH)


class Folders(Base):
    def test_a_project_holds_folders_named_as_you_like_and_folders_hold_folders(self):
        project = self.make(self.m, "MC38 immunotherapy")
        aim = self.make(self.m, "Aim 1 · PD-1", project)
        pilot = self.make(self.m, "Pilot", aim)
        self.assertEqual(one("select parent_id from project_folders where id=?", pilot), aim)
        page = self.get_ok(self.m, f"/projects/{pilot}")
        self.assertIn("MC38 immunotherapy", page)                     # the path above it
        self.assertIn("Aim 1 · PD-1", page)
        listing = self.get_ok(self.o, "/projects")                    # the lab's: anyone sees it
        self.assertIn("MC38 immunotherapy", listing)
        self.assertNotIn("Pilot", listing)                            # folders are inside their project

    def test_the_same_name_twice_in_one_place_is_refused(self):
        project = self.make(self.m)
        self.make(self.m, "Aim 1", project)
        r = self.m.post("/projects/create", data={"name": "aim 1", "parent_id": project}, headers=FETCH)
        self.assertEqual(r.status_code, 409)
        self.assertIn("already", r.get_json()["error"])
        other = self.make(self.m)
        self.make(self.m, "Aim 1", other)                             # in another project it may

    def test_only_its_maker_the_project_s_maker_or_an_admin_renames_it(self):
        project = self.make(self.m)
        folder = self.make(self.o, "Theirs", project)                 # anyone may make a folder in it
        r = self.o.post(f"/projects/{project}/update", data={"name": "Mine now"}, headers=FETCH)
        self.assertEqual(r.status_code, 403)
        for client, name in ((self.o, "Theirs, renamed"), (self.m, "By the project's maker"), (self.a, "By an admin")):
            r = client.post(f"/projects/{folder}/update", data={"name": name}, headers=FETCH)
            self.assertEqual(r.status_code, 200, r.get_json())
            self.assertEqual(one("select name from project_folders where id=?", folder), name)

    def test_a_folder_moves_but_never_into_itself(self):
        project = self.make(self.m)
        a = self.make(self.m, "A", project)
        b = self.make(self.m, "B", a)
        r = self.m.post(f"/projects/{a}/move", data={"parent_id": b}, headers=FETCH)
        self.assertEqual(r.status_code, 409)
        c = self.make(self.m, "C", project)
        r = self.m.post(f"/projects/{b}/move", data={"parent_id": c}, headers=FETCH)
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(one("select parent_id from project_folders where id=?", b), c)

    def test_deleting_a_folder_moves_what_was_in_it_up(self):
        project = self.make(self.m)
        aim = self.make(self.m, "Aim", project)
        inner = self.make(self.m, "Inner", aim)
        exp = self.experiment(self.m, aim)
        r = self.post(self.m, f"/projects/{aim}/delete")
        self.assertIn("in the folder it was in", r.get_data(as_text=True))
        self.assertEqual(self.folder_of(exp), project)
        self.assertEqual(one("select parent_id from project_folders where id=?", inner), project)
        self.assertEqual(count("experiments", "id=?", exp), 1)       # no experiment is deleted

    def test_deleting_a_project_takes_its_folders_and_keeps_its_experiments(self):
        project = self.make(self.m)
        aim = self.make(self.m, "Aim", project)
        exp = self.experiment(self.m, aim)
        self.assertEqual(self.o.post(f"/projects/{project}/delete", headers=FETCH).status_code, 403)
        self.post(self.m, f"/projects/{project}/delete")
        self.assertEqual(count("project_folders", "id in (?, ?)", project, aim), 0)
        self.assertIsNone(self.folder_of(exp))
        self.assertEqual(count("experiments", "id=?", exp), 1)


class Experiments(Base):
    def test_a_new_experiment_goes_in_the_folder_it_was_started_from(self):
        project = self.make(self.m)
        aim = self.make(self.m, "Aim 2", project)
        tab = self.get_ok(self.m, f"/colony?view=experiments&folder={aim}")
        self.assertRegex(tab, rf'<option value="{aim}" selected>[^<]*Aim 2</option>')
        exp = self.experiment(self.m, aim)
        self.assertEqual(self.folder_of(exp), aim)
        page = self.get_ok(self.m, f"/colony/experiments/{exp}")
        self.assertRegex(page, rf'<option value="{aim}" selected>')   # its Folder, on its page
        self.assertIn(f'href="/projects/{aim}"', page)
        self.assertIn("Aim 2", self.get_ok(self.m, "/colony?view=experiments"))   # on its card

    def test_another_database_s_new_experiment_too(self):
        project = self.make(self.m)
        r = self.m.post("/experiments/in/zebrafish/create", data={"name": uniq("Fish "), "folder_id": project})
        exp = int(location(r).rsplit("/", 1)[1])
        self.assertEqual(self.folder_of(exp), project)

    def test_its_page_s_folder_saves_as_you_change_it(self):
        project = self.make(self.m)
        exp = self.experiment(self.m)
        self.assertSaved(self.autosave(self.m, f"/experiments/{exp}/update", {"folder_id": project}))
        self.assertEqual(self.folder_of(exp), project)
        self.assertSaved(self.autosave(self.m, f"/experiments/{exp}/update", {"folder_id": ""}))
        self.assertIsNone(self.folder_of(exp))
        self.assertRefused(self.autosave(self.m, f"/experiments/{exp}/update", {"folder_id": "999999"}))

    def test_only_who_may_change_an_experiment_files_it(self):
        project = self.make(self.m)
        exp = self.experiment(self.m)
        self.assertEqual(self.file(self.o, exp, project).status_code, 403)
        self.assertIsNone(self.folder_of(exp))
        r = self.file(self.m, exp, project)
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.get_json()["folder"]["id"], project)
        self.assertEqual(self.file(self.a, exp, "").status_code, 200)   # an admin may
        self.assertIsNone(self.folder_of(exp))


class Totals(InventoryCase, Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.orders = cls.new_module(cls.a, "orders")

    def page(self, owner, title, body, tags=""):
        with SessionLocal() as s:
            tab = NotebookTab(owner_username=owner, title=uniq("Topic "))
            s.add(tab)
            s.flush()
            page = NotebookPage(tab_id_fk=tab.id, title=title, body=body)
            s.add(page)
            s.flush()
            if tags:
                s.add(NotebookPageInfo(page_id_fk=page.id, kind="note", tags=tags))
            s.commit()
            return page.id

    def test_a_folder_adds_up_itself_and_every_folder_inside_it(self):
        project = self.make(self.m, uniq("Grant "))
        aim = self.make(self.m, "Aim 1", project)
        pilot = self.make(self.m, "Pilot", aim)
        cage = self.make_cage(self.m)
        mice = [self.make_mouse(self.m, self.member, cage=one("select cage_id from mouse_cages where id=?", cage))
                for _ in range(3)]
        top = self.experiment(self.m, aim, name="Dose finding")
        low = self.experiment(self.m, pilot, name="First look")
        for mouse in mice[:2]:
            self.m.post(f"/colony/experiments/{top}/add-mouse", data={"mouse_row_id": mouse})
        self.m.post(f"/colony/experiments/{low}/add-mouse", data={"mouse_row_id": mice[2]})
        # A notebook page showing one, and an analysis sent back to the other.
        self.page(self.member, "Day 14 notes", f'```experiment\n{{"id": {top}, "show": ["plan"]}}\n```')
        link = f"bioanalyst://run/20261216-3?experiment={low}&server=http%3A%2F%2Flab"
        self.page(self.member, "Analysis: First look",
                  f"Analysis of [First look](/colony/experiments/{low}) by BioAnalyst. [Open in BioAnalyst]({link})",
                  tags=",analysis,")
        self.page(self.other, "Someone else's", f"See /colony/experiments/{top}")
        # Orders filed in it, one in a folder below.
        bought = self.make_item(self.m, self.orders, uniq("Anti-PD-1 "), status="ordered", attr_price="400",
                                quantity="2")
        asked = self.make_item(self.m, self.orders, uniq("Isotype "), attr_price="150", quantity="1")
        for item, where in ((bought, aim), (asked, pilot)):
            r = self.m.post("/projects/file", data={"item_id": item, "folder_id": where}, headers=FETCH)
            self.assertEqual(r.status_code, 200, r.get_json())

        token = self.token(self.m)
        r = self.bare.get(f"/api/v1/projects/{project}", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:300])
        d = r.get_json()
        t = d["totals"]
        self.assertEqual((t["experiments"], t["active"], t["animals"], t["folders"]), (2, 2, 3, 2))
        self.assertEqual((t["pages"], t["analyses"]), (3, 1))
        self.assertEqual((t["orders"], t["spent"], t["asked"]), (2, 800, 150))
        self.assertEqual([f["name"] for f in d["folders"]], ["Aim 1"])
        self.assertEqual({e["name"]: e["folder"]["path"][1:] for e in d["experiments"]},
                         {"Dose finding": ["Aim 1"], "First look": ["Aim 1", "Pilot"]})
        # Only the pages this person may open are named.
        self.assertEqual(sorted(p["title"] for p in d["notebook_pages"]), ["Analysis: First look", "Day 14 notes"])

        page = self.get_ok(self.m, f"/projects/{aim}")
        self.assertIn("Dose finding", page)
        self.assertIn("First look", page)                             # from the folder inside it
        self.assertIn("1 more page is someone else", page)
        self.assertIn(f'data-pj-drop="{pilot}"', page)
        # the analysis opens in BioAnalyst, from its folder and from its experiment's page
        self.assertIn(f'href="{link.replace("&", "&amp;")}" target="_blank"', page)
        exp_page = self.get_ok(self.m, f"/colony/experiments/{low}")
        self.assertIn(f'href="{link.replace("&", "&amp;")}" target="_blank"', exp_page)
        self.assertIn("in BioAnalyst on this computer", exp_page)
        # with none yet, its page offers to analyse it in BioAnalyst (at this BioManager's address) or to get BioAnalyst
        top_page = self.get_ok(self.m, f"/colony/experiments/{top}")
        self.assertNotIn("bioanalyst://run/", top_page)
        self.assertIn(f'href="bioanalyst://experiment/{top}?server=http%3A%2F%2Flocalhost"', top_page)
        self.assertIn('href="https://biomanager.org/bioanalyst.html#get"', top_page)
        with mock.patch.dict(os.environ, {"BIOMANAGER_BASE_URL": "https://lab.example.org"}):
            self.assertIn(f"bioanalyst://experiment/{top}?server=https%3A%2F%2Flab.example.org",
                          self.get_ok(self.m, f"/colony/experiments/{top}"))

    def token(self, client):
        r = client.post("/settings/api-tokens", data={"label": uniq("Script "), "scope": "read", "expires": "90"})
        return re.search(r'id="api-token"[^>]*>(bmt_\w+)<', r.get_data(as_text=True)).group(1)

    @property
    def bare(self):
        from app.app import app
        return app.test_client()


class Notebook(Base):
    def test_a_folder_s_topic_is_made_inside_its_project_s(self):
        project = self.make(self.m, uniq("Grant "))
        aim = self.make(self.m, "Aim 3", project)
        self.post(self.m, f"/projects/{project}/notebook-topic")
        top = one("select notebook_tab_id from project_folders where id=?", project)
        self.assertEqual(one("select owner_username from notebook_tabs where id=?", top), self.member)
        self.post(self.m, f"/projects/{aim}/notebook-topic")
        inner = one("select notebook_tab_id from project_folders where id=?", aim)
        self.assertEqual(one("select parent_tab_id from notebook_tabs where id=?", inner), top)
        self.assertIn(f'href="/notebook?tab={inner}"', self.get_ok(self.m, f"/projects/{aim}"))
        # Someone else sees that it is there, not its pages.
        self.assertIn("not shared with you", self.get_ok(self.o, f"/projects/{aim}"))

    def test_only_one_of_your_own_topics_is_linked(self):
        project = self.make(self.m)
        theirs = self.o.post("/notebook/tabs/create", data={"title": "Theirs"}).get_json()["id"]
        r = self.m.post(f"/projects/{project}/update", data={"notebook_tab_id": theirs}, headers=FETCH)
        self.assertEqual(r.status_code, 409)

    def test_where_its_files_are(self):
        project = self.make(self.m)
        r = self.m.post(f"/projects/{project}/update", data={"storage_path": "  /lab-share/MC38   2026 "},
                        headers=FETCH)
        self.assertEqual(r.status_code, 200)
        self.assertIn("/lab-share/MC38 2026", self.get_ok(self.o, f"/projects/{project}"))


class Api(Base):
    def test_experiments_carry_their_folder_and_are_found_by_it(self):
        from tests.test_api import Base as ApiBase
        project = self.make(self.m, uniq("Grant "))
        aim = self.make(self.m, "Aim 1", project)
        inside = self.experiment(self.m, aim)
        outside = self.experiment(self.m)
        token = ApiBase.token(self, self.m, scope="read")
        from app.app import app
        bare = app.test_client()
        auth = {"Authorization": f"Bearer {token}"}

        def ids(query):
            r = bare.get(f"/api/v1/experiments?{query}&limit=1000", headers=auth)
            self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:300])
            return {e["id"]: e for e in r.get_json()["data"]}
        found = ids(f"folder={project}")
        self.assertIn(inside, found)
        self.assertNotIn(outside, found)
        self.assertEqual(found[inside]["folder"]["path"][1:], ["Aim 1"])
        self.assertIn(outside, ids("folder=none"))
        self.assertEqual(bare.get("/api/v1/experiments?folder=999999", headers=auth).status_code, 404)
        one_exp = bare.get(f"/api/v1/experiments/{inside}", headers=auth).get_json()
        self.assertEqual(one_exp["folder"]["id"], aim)
        listing = bare.get("/api/v1/projects", headers=auth).get_json()["data"]
        mine = [x for x in listing if x["project"] == project]
        self.assertEqual([(x["name"], x["depth"], x["experiments"]) for x in mine],
                         [(one("select name from project_folders where id=?", project), 0, 0), ("Aim 1", 1, 1)])
