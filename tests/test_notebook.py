"""The notebook's own features (app/lab_notebook.py): sharing and who may
see or change a page, live-editing sync, version history, comments with
@mentions, tags and search, the daily log, protocols and the experiments
started from them, meeting rotations and action items, recipes, and
Markdown import and export."""
from __future__ import annotations

import base64
import io
import json
from datetime import date, timedelta
from pathlib import Path

from tests.base import AppTestCase, TODAY, client_for, count, make_user, one, only_sqlite, rows, uniq  # first: points the app at a test database
from app import lab_notebook, zotero  # noqa: E402


def b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


class Notebook(AppTestCase):
    def post_json(self, client, url, body=None):
        return client.post(url, data=json.dumps(body or {}), content_type="application/json")

    def new_page(self, client, **body):
        r = self.post_json(client, "/notebook/api/pages/new", body)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()["page_id"]

    def save(self, client, page_id, headers=None, **fields):
        return client.post(f"/notebook/pages/{page_id}/update", data=fields, headers=headers or {})

    def share(self, owner_client, page_id, username, role="view"):
        r = self.post_json(owner_client, f"/notebook/api/pages/{page_id}/shares", {"username": username, "role": role})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))


class SharingTests(Notebook):
    def test_a_page_is_its_owners_until_shared(self):
        page = self.new_page(self.m, title=uniq("private"))
        other = client_for(make_user())
        self.assertEqual(other.get(f"/notebook/api/pages/{page}").status_code, 404)
        self.assertEqual(self.save(other, page, body="mine now").status_code, 404)
        self.assertNotIn("mine now", one("select body from notebook_pages where id=?", page) or "")

    def test_a_viewer_reads_and_comments_but_cannot_edit(self):
        viewer = make_user()
        page = self.new_page(self.m, title=uniq("shared"))
        self.share(self.m, page, viewer, "view")
        v = client_for(viewer)
        self.assertEqual(v.get(f"/notebook/api/pages/{page}").get_json()["page"]["role"], "view")
        self.assertEqual(self.save(v, page, body="changed").status_code, 403)
        r = self.post_json(v, f"/notebook/api/pages/{page}/comments", {"body": "Looks good"})
        self.assertEqual(r.status_code, 200)
        # Only the owner changes who it is shared with.
        r = self.post_json(v, f"/notebook/api/pages/{page}/shares", {"username": viewer, "role": "edit"})
        self.assertEqual(r.status_code, 403)

    def test_an_editor_saves_and_the_page_lists_under_shared_with_me(self):
        editor = make_user()
        title = uniq("together")
        page = self.new_page(self.m, title=title)
        self.share(self.m, page, editor, "edit")
        e = client_for(editor)
        self.assertEqual(self.save(e, page, body="Added by a lab mate").status_code, 200)
        self.assertEqual(one("select body from notebook_pages where id=?", page), "Added by a lab mate")
        html = e.get("/notebook").get_data(as_text=True)
        self.assertIn("Shared with me", html)
        self.assertIn(title, html)
        # They were told.
        self.assertEqual(count("notifications", "recipient_username=? and link like ?", editor, f"%page={page}%"), 1)

    def test_sharing_with_the_whole_lab_leaves_guests_out(self):
        page = self.new_page(self.m, title=uniq("lab-wide"))
        self.share(self.m, page, "*", "view")
        colleague = client_for(make_user())
        self.assertEqual(colleague.get(f"/notebook/api/pages/{page}").status_code, 200)
        guest = make_user()
        from app.db import SessionLocal
        from app.models import UserAccount
        from datetime import datetime
        with SessionLocal() as s:
            u = s.query(UserAccount).filter_by(username=guest).one()
            u.expires_at = datetime.utcnow() + timedelta(days=1)
            s.commit()
        self.assertEqual(client_for(guest).get(f"/notebook/api/pages/{page}").status_code, 404)

    def test_the_notebook_opens_a_shared_page_by_its_id(self):
        viewer = make_user()
        title = uniq("open me")
        page = self.new_page(self.m, title=title)
        self.share(self.m, page, viewer)
        html = client_for(viewer).get(f"/notebook?page={page}").get_data(as_text=True)
        self.assertIn(f'data-page-id="{page}"', html)
        self.assertIn("view only", html)

    def test_global_search_finds_shared_pages(self):
        viewer = make_user()
        word = uniq("zebrablot")
        page = self.new_page(self.m, title=word)
        self.share(self.m, page, viewer)
        r = client_for(viewer).get(f"/search?q={word}")
        self.assertIn(word, r.get_data(as_text=True))

    def test_deleting_a_page_takes_its_history_comments_and_shares(self):
        page = self.new_page(self.m, title=uniq("gone"))
        self.save(self.m, page, body="v1")
        self.share(self.m, page, make_user())
        self.post_json(self.m, f"/notebook/api/pages/{page}/comments", {"body": "note"})
        r = self.m.post(f"/notebook/pages/{page}/delete", headers={"X-Requested-With": "fetch"})
        self.assertTrue(r.get_json()["ok"])
        for table in ("notebook_versions", "notebook_shares", "notebook_comments", "notebook_page_info"):
            self.assertEqual(count(table, "page_id_fk=?", page), 0, table)


def state_vector(clocks: dict) -> str:
    """A Yjs state vector for {client: clock}, as the editor sends it."""
    def varuint(n):
        out = bytearray()
        while True:
            byte, n = n & 0x7F, n >> 7
            out.append(byte | (0x80 if n else 0))
            if not n:
                return bytes(out)
    return b64(varuint(len(clocks)) + b"".join(varuint(c) + varuint(k) for c, k in clocks.items()))


class SyncTests(Notebook):
    def test_a_tab_that_fell_behind_does_not_save_an_older_text(self):
        page = self.new_page(self.m, title=uniq("race"))
        gen = self.m.get(f"/notebook/api/pages/{page}/sync?since=0&gen=-1&client=a").get_json()["gen"]
        live = {"X-Collab-Gen": str(gen), "X-Autosave": "1"}
        # The busy tab saves the newest text: its own edits (client 1) and another's (client 2).
        self.save(self.m, page, headers=live, body="- [ ] one\n- [ ] two\n- [ ] three",
                  collab_state=state_vector({1: 30, 2: 4}))
        # A background tab that has seen less saves late: kept out.
        r = self.save(self.m, page, headers=live, body="- [ ] one", collab_state=state_vector({1: 12, 2: 4}))
        self.assertTrue(r.get_json()["behind"])
        self.assertIn("three", one("select body from notebook_pages where id=?", page))
        # One that holds something the saved text lacks is saved.
        r = self.save(self.m, page, headers=live, body="- [ ] one\n- [ ] two\n- [ ] three\n- [ ] four",
                      collab_state=state_vector({1: 30, 2: 4, 7: 2}))
        self.assertNotIn("behind", r.get_json())
        self.assertIn("four", one("select body from notebook_pages where id=?", page))
        # An unreadable state is ignored rather than refused.
        from app import lab_notebook
        self.assertFalse(lab_notebook.behind(state_vector({1: 5}), "not base64!"))
        self.assertTrue(lab_notebook.behind(state_vector({1: 5, 2: 1}), state_vector({1: 5})))
        self.assertFalse(lab_notebook.behind(state_vector({1: 5}), state_vector({1: 5})))

    def test_editors_exchange_updates_and_the_first_state_is_seeded_once(self):
        editor = make_user()
        page = self.new_page(self.m, title=uniq("live"))
        self.share(self.m, page, editor, "edit")
        e = client_for(editor)
        first = self.m.get(f"/notebook/api/pages/{page}/sync?since=0&gen=-1&client=a").get_json()
        self.assertTrue(first["empty"])
        gen = first["gen"]
        r = self.post_json(self.m, f"/notebook/api/pages/{page}/sync", {"client": "a", "gen": gen, "init": True, "updates": [b64(b"state")]})
        self.assertTrue(r.get_json()["ok"])
        # A second editor seeding at the same moment is turned away.
        r = self.post_json(e, f"/notebook/api/pages/{page}/sync", {"client": "b", "gen": gen, "init": True, "updates": [b64(b"other")]})
        self.assertEqual(r.status_code, 409)
        got = e.get(f"/notebook/api/pages/{page}/sync?since=0&gen=-1&client=b").get_json()
        self.assertEqual([u["data"] for u in got["updates"]], [b64(b"state")])
        self.post_json(e, f"/notebook/api/pages/{page}/sync", {"client": "b", "gen": gen, "updates": [b64(b"typed")], "awareness": b64(b"cursor")})
        mine = self.m.get(f"/notebook/api/pages/{page}/sync?since={got['last']}&gen={gen}&client=a").get_json()
        self.assertEqual([u["data"] for u in mine["updates"]], [b64(b"typed")])
        self.assertEqual([p["username"] for p in mine["peers"]], [editor])

    def test_viewers_cannot_send_changes(self):
        viewer = make_user()
        page = self.new_page(self.m, title=uniq("look"))
        self.share(self.m, page, viewer)
        r = self.post_json(client_for(viewer), f"/notebook/api/pages/{page}/sync", {"client": "v", "gen": 0, "updates": [b64(b"x")]})
        self.assertEqual(r.status_code, 403)

    def test_a_save_from_outside_the_live_editor_starts_editors_again(self):
        page = self.new_page(self.m, title=uniq("reset"))
        self.post_json(self.m, f"/notebook/api/pages/{page}/sync", {"client": "a", "gen": 0, "init": True, "updates": [b64(b"s")]})
        # The live editor's own saves carry its generation…
        self.assertEqual(self.save(self.m, page, headers={"X-Collab-Gen": "0"}, body="from the editor").status_code, 200)
        self.assertEqual(lab_notebook_gen(page), 0)
        # …the plain-text fallback's do not: editing state is dropped.
        self.assertEqual(self.save(self.m, page, body="from the textarea").status_code, 200)
        self.assertEqual(lab_notebook_gen(page), 1)
        self.assertEqual(count("notebook_sync_updates", "page_id_fk=?", page), 0)
        # An editor still on the old state is told to start again.
        r = self.save(self.m, page, headers={"X-Collab-Gen": "0"}, body="stale")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(one("select body from notebook_pages where id=?", page), "from the textarea")
        pull = self.m.get(f"/notebook/api/pages/{page}/sync?since=5&gen=0&client=a").get_json()
        self.assertTrue(pull["reset"])

    def test_compaction_replaces_old_updates_with_one_state(self):
        page = self.new_page(self.m, title=uniq("compact"))
        for i in range(3):
            self.post_json(self.m, f"/notebook/api/pages/{page}/sync", {"client": "a", "gen": 0, "updates": [b64(bytes([i]))]})
        last = one("select max(id) from notebook_sync_updates where page_id_fk=?", page)
        r = self.post_json(self.m, f"/notebook/api/pages/{page}/sync/compact", {"client": "a", "gen": 0, "upto": last, "state": b64(b"all")})
        self.assertTrue(r.get_json()["ok"])
        self.assertEqual([r[0] for r in rows("select data from notebook_sync_updates where page_id_fk=?", page)], [b64(b"all")])


def lab_notebook_gen(page_id):
    return one("select collab_generation from notebook_page_info where page_id_fk=?", page_id)


class VersionTests(Notebook):
    def test_quick_edits_fold_into_one_version_and_another_person_starts_a_new_one(self):
        editor = make_user()
        page = self.new_page(self.m, title=uniq("hist"))
        self.share(self.m, page, editor, "edit")
        self.save(self.m, page, body="one")
        self.save(self.m, page, body="one two")
        self.assertEqual(count("notebook_versions", "page_id_fk=?", page), 1)
        self.save(client_for(editor), page, body="one two three")
        self.assertEqual(count("notebook_versions", "page_id_fk=?", page), 2)
        versions = self.m.get(f"/notebook/api/pages/{page}/versions").get_json()["versions"]
        self.assertEqual([v["saved_by"] for v in versions], [editor, self.member])

    def test_restoring_brings_back_the_text_and_keeps_what_was_there(self):
        page = self.new_page(self.m, title=uniq("restore"))
        self.save(self.m, page, body="original")
        first = self.post_json(self.m, f"/notebook/api/pages/{page}/versions", {"label": "before"}).get_json()["id"]
        self.save(self.m, page, body="rewritten")
        r = self.post_json(self.m, f"/notebook/api/versions/{first}/restore")
        self.assertTrue(r.get_json()["ok"])
        self.assertEqual(one("select body from notebook_pages where id=?", page), "original")
        bodies = [r[0] for r in rows("select body from notebook_versions where page_id_fk=? order by id", page)]
        self.assertIn("rewritten", bodies)
        self.assertEqual(one("select kind from notebook_versions where page_id_fk=? order by id desc limit 1", page), "restore")

    def test_versions_of_a_page_you_cannot_see_stay_hidden(self):
        page = self.new_page(self.m, title=uniq("secret"))
        self.save(self.m, page, body="secret text")
        vid = one("select id from notebook_versions where page_id_fk=?", page)
        self.assertEqual(client_for(make_user()).get(f"/notebook/api/versions/{vid}").status_code, 404)


class CommentTests(Notebook):
    def test_mentioning_someone_who_can_see_the_page_tells_them(self):
        mate = make_user()
        page = self.new_page(self.m, title=uniq("review"))
        self.share(self.m, page, mate)
        r = self.post_json(self.m, f"/notebook/api/pages/{page}/comments", {"body": f"@{mate} can you check the lot?", "quote": "lot 42"})
        self.assertEqual(r.get_json()["no_access"], [])
        self.assertEqual(count("notifications", "recipient_username=? and title like ?", mate, "%mentioned you%"), 1)
        threads = self.m.get(f"/notebook/api/pages/{page}/comments").get_json()["threads"]
        self.assertEqual(threads[0]["quote"], "lot 42")

    def test_mentioning_someone_without_access_names_them_instead(self):
        outsider = make_user()
        page = self.new_page(self.m, title=uniq("closed"))
        r = self.post_json(self.m, f"/notebook/api/pages/{page}/comments", {"body": f"@{outsider} look"})
        self.assertEqual(r.get_json()["no_access"], [outsider])
        self.assertEqual(count("notifications", "recipient_username=?", outsider), 0)

    def test_replies_resolve_and_the_owner_hears_of_comments(self):
        mate = make_user()
        page = self.new_page(self.m, title=uniq("thread"))
        self.share(self.m, page, mate)
        mc = client_for(mate)
        cid = self.post_json(mc, f"/notebook/api/pages/{page}/comments", {"body": "Why 37 °C?"}).get_json()["id"]
        self.assertEqual(count("notifications", "recipient_username=? and title like ?", self.member, "%commented%"), 1)
        self.post_json(self.m, f"/notebook/api/pages/{page}/comments", {"body": "Per the kit", "parent_id": cid})
        self.post_json(self.m, f"/notebook/api/comments/{cid}/resolve", {"resolved": True})
        thread = self.m.get(f"/notebook/api/pages/{page}/comments").get_json()["threads"][0]
        self.assertTrue(thread["resolved"])
        self.assertEqual([r["body"] for r in thread["replies"]], ["Per the kit"])
        # Someone else's comment is theirs to delete (or the page owner's).
        self.assertEqual(self.post_json(client_for(make_user()), f"/notebook/api/comments/{cid}/delete").status_code, 404)


class TagsAndSearchTests(Notebook):
    def test_tags_are_normalised_and_filter_the_search(self):
        page = self.new_page(self.m, title=uniq("tagged"))
        r = self.post_json(self.m, f"/notebook/api/pages/{page}/meta", {"tags": ["Western", " #western ", "Cell Culture"]})
        self.assertEqual(r.get_json()["page"]["tags"], ["western", "cell culture"])
        found = self.m.get("/notebook/api/search?tag=cell culture").get_json()["results"]
        self.assertIn(page, [x["id"] for x in found])

    def test_search_matches_every_word_and_shows_a_snippet(self):
        word = uniq("uniqword")
        page = self.new_page(self.m, title="Assay")
        self.save(self.m, page, body=f"The {word} sample was spun at 4 °C for 10 min.")
        found = self.m.get(f"/notebook/api/search?q={word} spun").get_json()["results"]
        self.assertEqual([x["id"] for x in found], [page])
        self.assertIn(word, found[0]["snippet"])
        self.assertEqual(self.m.get(f"/notebook/api/search?q={word} centrifuge").get_json()["results"], [])

    def test_search_filters_by_kind_and_status(self):
        page = self.new_page(self.m, starter="experiment", title=uniq("exp"))
        self.post_json(self.m, f"/notebook/api/pages/{page}/meta", {"action": "start"})
        ids = [x["id"] for x in self.m.get("/notebook/api/search?kind=experiment&status=running").get_json()["results"]]
        self.assertIn(page, ids)
        ids = [x["id"] for x in self.m.get("/notebook/api/search?kind=protocol").get_json()["results"]]
        self.assertNotIn(page, ids)


class PageKindTests(Notebook):
    def test_starting_and_finishing_an_experiment_stamps_the_times(self):
        page = self.new_page(self.m, starter="experiment", title=uniq("run"))
        info = self.m.get(f"/notebook/api/pages/{page}").get_json()["page"]
        self.assertEqual((info["kind"], info["status"], info["started_at"]), ("experiment", "planned", ""))
        started = self.post_json(self.m, f"/notebook/api/pages/{page}/meta", {"action": "start"}).get_json()["page"]
        self.assertEqual(started["status"], "running")
        self.assertTrue(started["started_at"])
        done = self.post_json(self.m, f"/notebook/api/pages/{page}/meta", {"action": "finish", "outcome": "failed"}).get_json()["page"]
        self.assertEqual(done["status"], "failed")
        self.assertTrue(done["finished_at"])

    def test_today_makes_one_daily_page_per_day(self):
        user = make_user()
        c = client_for(user)
        first = c.get("/notebook/today")
        second = c.get("/notebook/today")
        self.assertEqual(first.headers["Location"], second.headers["Location"])
        self.assertEqual(one("select count(*) from notebook_page_info i join notebook_pages p on p.id=i.page_id_fk "
                             "join notebook_tabs t on t.id=p.tab_id_fk where t.owner_username=? and i.kind='daily'", user), 1)
        # Its kind picks no folder: with none open, it is in the Inbox.
        self.assertEqual(one("select title from notebook_tabs where owner_username=?", user), "Inbox")

    def test_starters_fill_the_page_and_file_it_in_a_topic(self):
        user = make_user()
        c = client_for(user)
        page = self.new_page(c, starter="qpcr")
        body = one("select body from notebook_pages where id=?", page)
        self.assertIn("```qpcr", body)
        self.assertIn("```calc", body)
        self.assertEqual(one("select t.title from notebook_tabs t join notebook_pages p on p.tab_id_fk=t.id where p.id=?", page), "Inbox")

    def test_a_page_started_with_a_topic_open_goes_in_that_topic(self):
        user = make_user()
        c = client_for(user)
        self.new_page(c)                                         # makes the Inbox
        c.post("/notebook/tabs/create", data={"title": "SOPs"})
        sops = one("select id from notebook_tabs where owner_username=? and title='SOPs'", user)
        topic = lambda page: one("select t.title from notebook_tabs t join notebook_pages p on p.tab_id_fk=t.id "
                                 "where p.id=?", page)
        self.assertEqual(topic(self.new_page(c, starter="blank", open_tab_id=sops)), "SOPs")
        # A protocol is kept in Protocols (Inbox leaves it to the library);
        # any other kind never picks its folder; someone else's topic is no place.
        self.assertEqual(topic(self.new_page(c, starter="protocol", open_tab_id=sops)), "Inbox")
        self.assertEqual(topic(self.new_page(c, starter="experiment", open_tab_id=sops)), "SOPs")
        self.assertEqual(topic(self.new_page(c, starter="meeting", open_tab_id=sops)), "SOPs")
        self.assertNotEqual(topic(self.new_page(self.m, starter="blank", open_tab_id=sops)), "SOPs")

    def test_a_page_started_with_no_topic_open_goes_in_the_inbox(self):
        user = make_user()
        c = client_for(user)
        c.post("/notebook/tabs/create", data={"title": "Photometry"})        # the first topic
        page = self.new_page(c, starter="blank")
        self.assertEqual(one("select t.title from notebook_tabs t join notebook_pages p on p.tab_id_fk=t.id "
                             "where p.id=?", page), "Inbox")

    def test_the_page_shows_times_on_the_lab_s_clock(self):
        from unittest import mock
        from app import lab
        page = self.new_page(self.m, starter="experiment")
        with mock.patch.object(lab, "clock_zone", return_value="America/New_York"):
            html = self.m.get(f"/notebook?page={page}").get_data(as_text=True)
        self.assertIn('"labZone": "America/New_York"', html)

    def test_a_new_page_s_title_box_starts_empty_and_wraps(self):
        page = self.new_page(self.m, starter="blank")
        html = self.m.get(f"/notebook?page={page}").get_data(as_text=True)
        # A box that wraps a long title onto more lines, not a one-line input that cuts it off.
        self.assertRegex(html, r'<textarea id="page-title" class="page-title" rows="1" placeholder="Untitled page"[^>]*></textarea>')

    def test_the_notebook_page_renders_every_kind(self):
        for starter in ("blank", "experiment", "protocol", "reading", "meeting", "seminar", "daily", "cloning", "western"):
            page = self.new_page(self.m, starter=starter)
            r = self.m.get(f"/notebook?page={page}")
            self.assertEqual(r.status_code, 200, starter)
            self.assertIn(f'data-page-id="{page}"', r.get_data(as_text=True))


class ReadingTests(Notebook):
    """Reading notes: a paper's details under the title (the page's
    properties), filled in from a DOI or what Zotero copies, a cover, and
    Reading, which lists the papers and talks with their pictures."""

    BIBTEX = ("@article{xu_2025, title = {Learning reshapes the {Visual} cortex}, author = {Xu, Ming and Lee, Jordan},"
              " journal = {Nature Neuroscience}, year = {2025}, doi = {10.1038/s41593-025-01234-5}}")

    def test_what_zotero_copies_is_read_in_each_format(self):
        from app import citations
        bib = citations.read(self.BIBTEX)
        self.assertEqual(bib["title"], "Learning reshapes the Visual cortex")
        self.assertEqual(bib["authors"], "Ming Xu; Jordan Lee")
        self.assertEqual((bib["journal"], bib["year"], bib["doi"]), ("Nature Neuroscience", "2025", "10.1038/s41593-025-01234-5"))
        ris = citations.read("TY  - JOUR\nTI  - Learning in mice\nAU  - Lee, Jordan\nT2  - Neuron\nPY  - 2023/01/02\nER  - ")
        self.assertEqual((ris["title"], ris["authors"], ris["journal"], ris["year"]), ("Learning in mice", "Jordan Lee", "Neuron", "2023"))
        csl = citations.read(json.dumps([{"id": "http://zotero.org/groups/77/items/ABCD1234", "title": "T", "container-title": "Cell",
                                          "author": [{"family": "Doe", "given": "Jo"}], "issued": {"date-parts": [[2021, 3]]}}]))
        self.assertEqual((csl["authors"], csl["year"]), ("Jo Doe", "2021"))
        # Its Zotero address becomes a link that opens it in Zotero.
        self.assertEqual(csl["zotero"], "zotero://select/groups/77/items/ABCD1234")
        self.assertEqual(citations.read("zotero://select/library/items/WXYZ9876"), {"zotero": "zotero://select/library/items/WXYZ9876"})

    def test_a_doi_alone_is_looked_up_and_a_failed_look_up_is_said_in_words(self):
        from unittest import mock
        from app import citations
        found = {"title": "Looked up", "authors": "A B", "doi": "10.1234/x"}
        with mock.patch.object(citations, "crossref", return_value=dict(found)) as lookup:
            r = self.post_json(self.m, "/notebook/api/cite", {"text": "https://doi.org/10.1234/x"})
        lookup.assert_called_once_with("10.1234/x")
        self.assertEqual(r.get_json()["fields"]["title"], "Looked up")
        with mock.patch.object(citations, "crossref", side_effect=citations.CitationError("offline")):
            r = self.post_json(self.m, "/notebook/api/cite", {"text": "10.1234/x"})
        self.assertEqual(r.status_code, 502)
        self.assertIn("Crossref", r.get_json()["error"])
        self.assertEqual(self.post_json(self.m, "/notebook/api/cite", {"text": "just words"}).status_code, 400)

    def test_a_reading_note_keeps_its_details_and_reading_lists_it(self):
        page = self.new_page(self.m, kind="reading", title=uniq("Visual cortex"), properties=[
            {"key": "authors", "value": "Ming Xu; Jordan Lee"}, {"key": "doi", "value": "10.1/x"},
            {"key": "journal", "value": ""}, {"nonsense": 1}, "nope"])
        info = self.m.get(f"/notebook/api/pages/{page}").get_json()["page"]
        self.assertEqual(info["kind"], "reading")
        # Empty fields and anything not a field are dropped.
        self.assertEqual(info["properties"], [{"key": "authors", "value": "Ming Xu; Jordan Lee"}, {"key": "doi", "value": "10.1/x"}])
        picture = "/static/uploads/fig1.png"
        self.save(self.m, page, body=f"## Key findings\n\n![Fig. 1 orientation maps]({picture})\n",
                  properties=json.dumps(info["properties"] + [{"key": "cover", "value": picture}]))
        self.assertEqual(self.m.get(f"/notebook/api/pages/{page}").get_json()["page"]["cover"], picture)
        listed = {x["id"]: x for x in self.m.get("/notebook/api/reading").get_json()["items"]}
        self.assertEqual(listed[page]["fields"]["authors"], "Ming Xu; Jordan Lee")
        self.assertEqual(listed[page]["fields"]["zotero"], "")
        self.assertEqual(listed[page]["cover"], picture)
        self.assertEqual(listed[page]["images"], [{"src": picture, "alt": "Fig. 1 orientation maps"}])
        # Search reads the details too: a paper is found by its author.
        found = self.m.get("/notebook/api/search?q=Jordan").get_json()["results"]
        self.assertIn(page, [x["id"] for x in found])
        self.assertEqual(next(x for x in found if x["id"] == page)["cover"], picture)

    def upload_pdf(self, client, page_id, content=b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n1 0 obj\n", name="Xu 2024.pdf"):
        return client.post("/notebook/upload-pdf", data={"file": (io.BytesIO(content), name), "page_id": str(page_id)},
                           content_type="multipart/form-data")

    def test_a_paper_note_keeps_its_pdf_and_reading_marks_it(self):
        page = self.new_page(self.m, kind="reading", title=uniq("Orientation maps"))
        r = self.upload_pdf(self.m, page)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        sent = r.get_json()
        self.assertTrue(sent["url"].startswith("/static/uploads/") and sent["url"].endswith(".pdf"), sent["url"])
        self.assertEqual(sent["name"], "Xu 2024.pdf")
        self.save(self.m, page, properties=json.dumps([{"key": "pdf", "value": sent["url"]},
                                                       {"key": "pdf_name", "value": sent["name"]}]))
        listed = {x["id"]: x for x in self.m.get("/notebook/api/reading").get_json()["items"]}
        self.assertEqual(listed[page]["pdf"], sent["url"])
        # It opens in the browser, for whoever may open the note, and no one else.
        opened = self.m.get(sent["url"])
        self.assertEqual((opened.status_code, opened.mimetype), (200, "application/pdf"))
        self.assertNotIn("attachment", opened.headers.get("Content-Disposition", ""))
        self.assertEqual(client_for(make_user()).get(sent["url"]).status_code, 404)
        # A talk has no Paper slot: Reading never marks one.
        talk = self.new_page(self.m, starter="seminar")
        self.save(self.m, talk, properties=json.dumps([{"key": "pdf", "value": sent["url"]}]))
        listed = {x["id"]: x for x in self.m.get("/notebook/api/reading").get_json()["items"]}
        self.assertEqual(listed[talk]["pdf"], "")

    def test_the_paper_slot_takes_only_a_pdf(self):
        page = self.new_page(self.m, kind="reading", title=uniq("paper"))
        r = self.upload_pdf(self.m, page, content=b"\x89PNG\r\n\x1a\n not a pdf", name="figure.pdf")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["error"], "That file is not a PDF.")
        self.assertEqual(self.m.post("/notebook/upload-pdf", data={}, content_type="multipart/form-data").status_code, 400)

    def test_a_pdf_over_the_limit_is_refused_in_words_the_page_can_show(self):
        from unittest import mock
        from app.app import app
        page = self.new_page(self.m, kind="reading", title=uniq("paper"))
        with mock.patch.dict(app.config, {"MAX_CONTENT_LENGTH": 1024 * 1024}):
            r = self.m.post("/notebook/upload-pdf", headers={"Accept": "application/json"}, content_type="multipart/form-data",
                            data={"file": (io.BytesIO(b"%PDF-1.7\n" + b"0" * (1024 * 1024 + 10)), "big.pdf"), "page_id": str(page)})
        self.assertEqual(r.status_code, 413)
        self.assertEqual(r.get_json()["error"], "That upload is too large. The limit is 1 MB.")

    def test_reading_lists_papers_and_talks_the_person_may_open(self):
        mine = self.new_page(self.m, starter="seminar")
        theirs = self.new_page(client_for(make_user()), kind="reading", title=uniq("not shared"))
        note = self.new_page(self.m, kind="note")
        ids = [x["id"] for x in self.m.get("/notebook/api/reading").get_json()["items"]]
        self.assertIn(mine, ids)
        self.assertNotIn(theirs, ids)
        self.assertNotIn(note, ids)

    def test_reading_lists_every_paper_not_the_first_five_hundred(self):
        # A Zotero library brings a thousand papers at once; the page
        # searches what it is sent, so all of them are sent (#142).
        reader = client_for(make_user())
        made = [self.new_page(reader, kind="reading", title=uniq("paper")) for _ in range(505)]
        ids = {x["id"] for x in reader.get("/notebook/api/reading").get_json()["items"]}
        self.assertEqual(ids, set(made))

    def test_a_page_from_before_keeps_its_named_properties(self):
        page = self.new_page(self.m)
        old = [{"name": "Cell line", "type": "text", "value": "HEK293"}]
        self.save(self.m, page, properties=json.dumps(old))
        self.assertEqual(self.m.get(f"/notebook/api/pages/{page}").get_json()["page"]["properties"], old)

    def test_an_empty_page_of_a_kind(self):
        page = self.new_page(self.m, kind="protocol", title=uniq("Blank protocol"))
        info = self.m.get(f"/notebook/api/pages/{page}").get_json()["page"]
        self.assertEqual((info["kind"], info["body"]), ("protocol", ""))
        # A daily log is made by Today, one a day, not here.
        page = self.new_page(self.m, kind="daily")
        self.assertEqual(self.m.get(f"/notebook/api/pages/{page}").get_json()["page"]["kind"], "note")


class FakeZotero:
    """Zotero's web API as app/zotero.py reads it: a key, a library with one
    collection, a group, and items that each carry the library version they
    were last changed in."""

    def __init__(self):
        self.version = 5
        self.items = [self.item("OLDPAPER", "A paper already there", 5)]
        self.children = []          # attachments and highlights
        self.files = {}             # attachment key -> its stored file (None: none on zotero.org)
        self.calls = []

    @staticmethod
    def item(key, title, version, **data):
        return {"key": key, "version": version, "data": {
            "key": key, "itemType": "journalArticle", "title": title, "publicationTitle": "Neuron", "date": "2024-05-01",
            "creators": [{"creatorType": "author", "firstName": "Jordan", "lastName": "Lee"},
                         {"creatorType": "editor", "name": "Not An Author"}],
            "extra": "DOI: 10.1016/j.neuron.2024.01.002", "abstractNote": "We watched mice learn.",
            "tags": [{"tag": "Visual cortex"}], **data}}

    def add(self, key, title, **data):
        self.version += 1
        self.items.append(self.item(key, title, self.version, **data))

    def pdf(self, key, parent, md5="md5-one", content=b"%PDF-1.7\nthe paper\n", **data):
        """A PDF stored on zotero.org, attached to a paper."""
        self.version += 1
        self.children = [c for c in self.children if c["key"] != key]
        self.children.append({"key": key, "version": self.version, "data": {
            "key": key, "itemType": "attachment", "parentItem": parent, "linkMode": "imported_file",
            "contentType": "application/pdf", "filename": "Lee 2024.pdf", "md5": md5, "title": "Full Text PDF",
            "dateAdded": f"2024-06-0{len(self.children) % 9 + 1}T10:00:00Z", **data}})
        self.files[key] = content

    def mark(self, key, pdf, text="", comment="", page="1", kind="highlight", index="00000|000100|00100"):
        """A highlight (or comment) made in Zotero's reader on a PDF."""
        self.version += 1
        self.children.append({"key": key, "version": self.version, "data": {
            "key": key, "itemType": "annotation", "parentItem": pdf, "annotationType": kind,
            "annotationText": text, "annotationComment": comment, "annotationPageLabel": page,
            "annotationSortIndex": index, "annotationColor": "#ffd400"}})

    def file(self, link, key):
        self.calls.append(f"file {key}")
        return self.files.get(key)

    def get(self, path, key, params=None):
        from app.zotero import ZoteroError
        self.calls.append(path)
        if key != "secret-key-1":
            raise ZoteroError("Zotero refused that key. Make a new one with library access.")
        if path == "/keys/current":
            return {"userID": 123, "username": "jlee", "access": {"user": {"library": True}, "groups": {"all": {"library": True}}}}, {}
        if path == "/users/123/groups":
            return [{"id": 77, "data": {"name": "Lab group"}}], {}
        if path == "/users/123/collections":
            return [{"key": "COLL0001", "data": {"name": "BioManager", "parentCollection": False}}], {}
        if path == "/groups/77/collections":
            return [], {}
        if path == "/users/123/items":
            params = params or {}
            if params.get("itemKey"):
                keys = params["itemKey"].split(",")
                assert len(keys) <= 100, keys
                return [c for c in self.children if c["key"] in keys], {"Last-Modified-Version": str(self.version)}
            assert (params.get("format"), params.get("itemType")) == ("versions", "attachment || annotation"), params
            since = int(params.get("since") or 0)
            return {c["key"]: c["version"] for c in self.children if c["version"] > since}, \
                {"Last-Modified-Version": str(self.version)}
        if path.endswith("/items/top"):
            since = int((params or {}).get("since") or 0)
            fresh = [i for i in self.items if i["version"] > since]
            start, limit = int((params or {}).get("start") or 0), int((params or {}).get("limit") or 100)
            return fresh[start:start + limit], {"Last-Modified-Version": str(self.version)}
        raise AssertionError(path)


# app.zotero._file itself: ZoteroTests stand a fake in for it.
REAL_FILE = zotero._file


def mock_locked(page_id):
    """The page signed (signatures.is_locked), and only it."""
    from unittest import mock
    from app import signatures
    real = signatures.is_locked
    return mock.patch.object(signatures, "is_locked", side_effect=lambda s, pid: pid == page_id or real(s, pid))


class ZoteroTests(Notebook):
    """Paper notes made from a Zotero library (app/zotero.py): the key is all
    a person types, a paper added to Zotero becomes one note, ever."""

    def setUp(self):
        super().setUp()
        from unittest import mock
        from app import zotero
        self.fake = FakeZotero()
        for name, fake in (("_get", self.fake.get), ("_file", self.fake.file)):
            patcher = mock.patch.object(zotero, name, side_effect=fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.who = make_user()
        self.c = client_for(self.who)

    def connect(self, **extra):
        r = self.post_json(self.c, "/notebook/api/zotero", {"api_key": "secret-key-1", "library": "users/123",
                                                            "library_name": "My library", "collection": "COLL0001",
                                                            "collection_name": "BioManager", **extra})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()

    def reading(self):
        return [x for x in self.c.get("/notebook/api/reading").get_json()["items"]]

    def test_the_key_says_which_libraries_and_collections_it_reads(self):
        d = self.post_json(self.c, "/notebook/api/zotero/libraries", {"api_key": "secret-key-1"}).get_json()
        self.assertEqual(d["username"], "jlee")
        self.assertEqual([(l["library"], l["name"]) for l in d["libraries"]], [("users/123", "My library"), ("groups/77", "Lab group")])
        self.assertEqual(d["libraries"][0]["collections"], [{"key": "COLL0001", "name": "BioManager"}])
        bad = self.post_json(self.c, "/notebook/api/zotero/libraries", {"api_key": "wrong"})
        self.assertEqual(bad.status_code, 502)
        self.assertIn("refused", bad.get_json()["error"])

    def test_a_paper_added_to_zotero_becomes_one_note(self):
        tab = self.c.post("/notebook/tabs/create", data={"title": "Papers"}).get_json()["id"]
        d = self.connect(tab_id=tab)
        # From now on: the paper already there makes no note.
        self.assertEqual(d["made"], [])
        self.assertEqual(self.reading(), [])
        self.fake.add("NEWPAPER", "Mice learn to see")
        made = self.post_json(self.c, "/notebook/api/zotero/check", {"now": True}).get_json()["made"]
        self.assertEqual([m["title"] for m in made], ["Mice learn to see"])
        page = self.c.get(f"/notebook/api/pages/{made[0]['id']}").get_json()["page"]
        self.assertEqual((page["kind"], page["tab_id"]), ("reading", tab))
        props = {p["key"]: p["value"] for p in page["properties"]}
        self.assertEqual(props["authors"], "Jordan Lee")         # authors, not the editor
        self.assertEqual((props["journal"], props["year"]), ("Neuron", "2024"))
        self.assertEqual(props["doi"], "10.1016/j.neuron.2024.01.002")       # from Zotero's Extra
        self.assertEqual(props["zotero"], "zotero://select/library/items/NEWPAPER")
        self.assertEqual(page["tags"], ["visual cortex"])
        self.assertTrue(page["body"].startswith("## Abstract\n\nWe watched mice learn."))
        # Changed in Zotero, or its note deleted: no second note.
        self.fake.items[-1]["version"] = self.fake.version = self.fake.version + 1
        self.c.post(f"/notebook/pages/{made[0]['id']}/delete", headers={"X-Requested-With": "fetch"})
        again = self.post_json(self.c, "/notebook/api/zotero/check", {"now": True}).get_json()
        self.assertEqual(again["made"], [])

    def test_the_papers_already_there_too_when_asked(self):
        d = self.connect(include_existing=True)
        self.assertEqual([m["title"] for m in d["made"]], ["A paper already there"])

    def test_a_check_waits_a_few_minutes_unless_asked_now(self):
        self.connect()
        calls = len(self.fake.calls)
        self.post_json(self.c, "/notebook/api/zotero/check", {})
        self.assertEqual(len(self.fake.calls), calls)
        self.post_json(self.c, "/notebook/api/zotero/check", {"now": True})
        self.assertGreater(len(self.fake.calls), calls)

    def test_the_key_is_kept_encrypted_and_never_shown(self):
        self.connect()
        shown = self.c.get("/notebook/api/zotero").get_json()["zotero"]
        self.assertTrue(shown["connected"])
        self.assertNotIn("secret-key-1", json.dumps(shown))
        self.assertNotIn("secret-key-1", one("select api_key from zotero_links where owner=?", self.who))
        # Someone else has no connection of their own.
        self.assertFalse(self.m.get("/notebook/api/zotero").get_json()["zotero"]["connected"])

    def test_zotero_out_of_reach_is_said_and_kept(self):
        from unittest import mock
        from app import zotero
        self.connect()
        with mock.patch.object(zotero, "_get", side_effect=zotero.ZoteroError("Could not reach Zotero.")):
            d = self.post_json(self.c, "/notebook/api/zotero/check", {"now": True}).get_json()
        self.assertEqual(d["error"], "Could not reach Zotero.")
        self.assertEqual(self.c.get("/notebook/api/zotero").get_json()["zotero"]["error"], "Could not reach Zotero.")

    def test_two_checks_at_once_make_one_note(self):
        from app import zotero
        from app.db import SessionLocal
        self.connect()
        self.fake.add("NEWPAPER", "Mice learn to see")
        with SessionLocal() as a, SessionLocal() as b:
            first, second = zotero.link_for(a, self.who), zotero.link_for(b, self.who)
            self.assertTrue(zotero.claim(a, first, now=True))
            # The other tab read the link before the first claimed it.
            self.assertFalse(zotero.claim(b, second, now=True))

    def check(self):
        d = self.post_json(self.c, "/notebook/api/zotero/check", {"now": True}).get_json()
        self.assertEqual(d.get("error"), "", d)
        return d

    def note(self, page_id):
        page = self.c.get(f"/notebook/api/pages/{page_id}").get_json()["page"]
        return page, {p["key"]: p["value"] for p in page["properties"]}

    def paper(self, key="NEWPAPER"):
        self.connect()
        self.fake.add(key, "Mice learn to see")
        return self.check()["made"][0]["id"]

    def test_a_papers_pdf_and_highlights_come_into_its_note(self):
        page_id = self.paper()
        self.fake.pdf("PDFKEY01", "NEWPAPER")
        self.fake.mark("MARK0001", "PDFKEY01", text="Mice  learn\nto see in a week.", comment="Our timeline is shorter.",
                       page="3", index="00002|000100|00100")
        self.fake.mark("MARK0002", "PDFKEY01", comment="Check the methods.", page="1", kind="note", index="00000|000100|00100")
        self.fake.mark("MARK0003", "PDFKEY01", kind="ink", page="2")
        d = self.check()
        self.assertEqual(d["brought"], {"pdfs": 1, "highlights": 2})
        page, props = self.note(page_id)
        self.assertTrue(props["pdf"].startswith("/static/uploads/") and props["pdf"].endswith(".pdf"), props)
        self.assertEqual(props["pdf_name"], "Lee 2024.pdf")
        opened = self.c.get(props["pdf"])
        self.assertEqual((opened.status_code, opened.data), (200, b"%PDF-1.7\nthe paper\n"))
        # Only the note's people may open it.
        self.assertEqual(client_for(make_user()).get(props["pdf"]).status_code, 404)
        self.assertEqual({x["id"]: x["pdf"] for x in self.reading()}[page_id], props["pdf"])
        # In page order; the ink drawing has no text to quote.
        self.assertTrue(page["body"].endswith("## Highlights\n\np. 1: Check the methods.\n\n"
                                              "> Mice learn to see in a week. (p. 3)\n\nOur timeline is shorter.\n"), page["body"])
        self.assertIn("## Abstract", page["body"])
        # Nothing new: nothing fetched or written again.
        calls = len(self.fake.calls)
        again = self.check()
        self.assertEqual(again["brought"], {"pdfs": 0, "highlights": 0})
        self.assertNotIn("file PDFKEY01", self.fake.calls[calls:])
        self.assertEqual(self.note(page_id)[0]["body"], page["body"])

    def test_a_paper_added_with_its_pdf_gets_both_in_one_check(self):
        self.connect()
        self.fake.add("NEWPAPER", "Mice learn to see")
        self.fake.pdf("PDFKEY01", "NEWPAPER")
        self.fake.mark("MARK0001", "PDFKEY01", text="Right away.")
        d = self.check()
        self.assertEqual(d["brought"], {"pdfs": 1, "highlights": 1})
        page, props = self.note(d["made"][0]["id"])
        self.assertIn("pdf", props)
        self.assertIn("> Right away. (p. 1)", page["body"])

    def test_a_pdf_from_zotero_is_read_once_the_check_is_saved(self):
        from tests.test_paper_files import PAPER, filler, make_pdf
        page_id = self.paper()
        self.fake.pdf("PDFKEY01", "NEWPAPER", content=make_pdf(PAPER + [filler()]))
        self.check()
        found = self.c.get("/notebook/api/reading/text", query_string={"q": "perfused isoflurane"}).get_json()["found"]
        self.assertEqual([(x["id"], x["page"]) for x in found], [(page_id, 3)])
        self.assertEqual(self.note(page_id)[0]["pdf_text"], "text")

    def test_later_highlights_are_added_and_what_the_person_wrote_stays(self):
        page_id = self.paper()
        self.fake.pdf("PDFKEY01", "NEWPAPER")
        self.fake.mark("MARK0001", "PDFKEY01", text="First finding.", page="2")
        self.check()
        body = self.note(page_id)[0]["body"].replace("> First finding. (p. 2)", "> First finding. (p. 2)\n\nI doubt this.")
        self.save(self.c, page_id, body=body + "\n## My take\n\nWorth a journal club.\n")
        # Edited in Zotero after it came: not written again. A new one goes under the others.
        self.fake.children[-1]["version"] = self.fake.version = self.fake.version + 1
        self.fake.mark("MARK0002", "PDFKEY01", text="Second finding.", page="5")
        self.assertEqual(self.check()["brought"]["highlights"], 1)
        after = self.note(page_id)[0]["body"]
        self.assertIn("> First finding. (p. 2)\n\nI doubt this.\n\n> Second finding. (p. 5)\n\n## My take\n\nWorth a journal club.", after)
        self.assertEqual(after.count("First finding."), 1)

    def test_a_highlight_on_a_pdf_read_in_an_earlier_check_still_finds_its_paper(self):
        page_id = self.paper()
        self.fake.pdf("PDFKEY01", "NEWPAPER")
        self.check()
        self.fake.mark("MARK0001", "PDFKEY01", text="Found later.")
        self.check()
        self.assertIn("> Found later. (p. 1)", self.note(page_id)[0]["body"])

    def test_a_long_backlog_comes_over_several_checks(self):
        from unittest import mock
        from app import zotero
        page_id = self.paper()
        self.fake.pdf("PDFKEY01", "NEWPAPER")
        for n in range(1, 5):
            self.fake.mark(f"MARK000{n}", "PDFKEY01", text=f"Finding {n}.", index=f"0000{n}|000100|00100")
        with mock.patch.object(zotero, "MOST_CHILDREN", 2):
            first = self.check()["brought"]
            second = self.check()["brought"]
            third = self.check()["brought"]
        self.assertEqual((first, second, third), ({"pdfs": 1, "highlights": 1}, {"pdfs": 0, "highlights": 2},
                                                  {"pdfs": 0, "highlights": 1}))
        body = self.note(page_id)[0]["body"]
        self.assertEqual([body.count(f"Finding {n}.") for n in range(1, 5)], [1, 1, 1, 1])

    def test_a_pdf_the_person_put_there_is_theirs(self):
        page_id = self.paper()
        self.save(self.c, page_id, properties=json.dumps(self.note(page_id)[0]["properties"] +
                                                         [{"key": "pdf", "value": "/static/uploads/mine.pdf"}]))
        self.fake.pdf("PDFKEY01", "NEWPAPER")
        self.assertEqual(self.check()["brought"]["pdfs"], 0)
        self.assertEqual(self.note(page_id)[1]["pdf"], "/static/uploads/mine.pdf")
        self.assertNotIn("file PDFKEY01", self.fake.calls)

    def test_a_new_file_for_the_same_pdf_replaces_zoteros_but_not_a_removed_one(self):
        page_id = self.paper()
        self.fake.pdf("PDFKEY01", "NEWPAPER")
        self.check()
        first = self.note(page_id)[1]["pdf"]
        # A supplement is another attachment: the paper's PDF stays.
        self.fake.pdf("SUPPL001", "NEWPAPER", md5="md5-supp", filename="Supplement.pdf")
        self.check()
        self.assertEqual(self.note(page_id)[1]["pdf"], first)
        self.fake.pdf("PDFKEY01", "NEWPAPER", md5="md5-two", content=b"%PDF-1.7\nthe corrected paper\n")
        self.assertEqual(self.check()["brought"]["pdfs"], 1)
        second = self.note(page_id)[1]["pdf"]
        self.assertNotEqual(second, first)
        self.assertEqual(self.c.get(second).data, b"%PDF-1.7\nthe corrected paper\n")
        # Taken off by the person: it stays off.
        page, props = self.note(page_id)
        self.save(self.c, page_id, properties=json.dumps([p for p in page["properties"] if p["key"] not in ("pdf", "pdf_name")]))
        self.fake.pdf("PDFKEY01", "NEWPAPER", md5="md5-three")
        self.check()
        self.assertNotIn("pdf", self.note(page_id)[1])

    def test_without_bring_pdfs_only_the_highlights_come(self):
        page_id = self.paper()
        self.connect(bring_pdfs=False)
        self.assertFalse(self.c.get("/notebook/api/zotero").get_json()["zotero"]["bring_pdfs"])
        self.fake.pdf("PDFKEY01", "NEWPAPER")
        self.fake.mark("MARK0001", "PDFKEY01", text="Still here.")
        self.assertEqual(self.check()["brought"], {"pdfs": 0, "highlights": 1})
        self.assertNotIn("pdf", self.note(page_id)[1])
        self.assertFalse([c for c in self.fake.calls if c.startswith("file ")])

    def test_a_pdf_zotero_does_not_store_is_skipped_and_one_out_of_reach_is_tried_again(self):
        from unittest import mock
        from app import zotero
        page_id = self.paper()
        self.fake.pdf("LINKED01", "NEWPAPER", linkMode="linked_file")
        self.fake.pdf("WEBDAV01", "NEWPAPER")
        self.fake.files["WEBDAV01"] = None          # synced through WebDAV: none on zotero.org
        self.check()
        self.assertNotIn("file LINKED01", self.fake.calls)
        self.assertNotIn("pdf", self.note(page_id)[1])
        self.fake.pdf("PDFKEY01", "NEWPAPER")
        with mock.patch.object(zotero, "_file", side_effect=zotero._Later()):
            self.assertEqual(self.check()["brought"]["pdfs"], 0)
        self.assertEqual(self.check()["brought"]["pdfs"], 1)
        self.assertIn("pdf", self.note(page_id)[1])

    def test_papers_without_a_note_and_other_peoples_notes_get_nothing(self):
        page_id = self.paper()
        # Someone else's note of the same paper.
        theirs = self.new_page(self.m, kind="reading", title=uniq("Same paper"))
        self.save(self.m, theirs, properties=json.dumps([{"key": "zotero", "value": "zotero://select/library/items/NEWPAPER"}]))
        self.fake.pdf("PDFKEY09", "NOTENOTE")
        self.fake.mark("MARK0009", "PDFKEY09", text="Elsewhere.")
        self.fake.pdf("PDFKEY01", "NEWPAPER")
        self.assertEqual(self.check()["brought"], {"pdfs": 1, "highlights": 0})
        self.assertNotIn("file PDFKEY09", self.fake.calls)
        self.assertIn("pdf", self.note(page_id)[1])
        mine = self.m.get(f"/notebook/api/pages/{theirs}").get_json()["page"]
        self.assertNotIn("pdf", {p["key"] for p in mine["properties"]})

    def test_a_signed_note_is_left_as_it_is(self):
        page_id = self.paper()
        before = self.note(page_id)[0]["body"]
        with mock_locked(page_id):
            self.fake.pdf("PDFKEY01", "NEWPAPER")
            self.fake.mark("MARK0001", "PDFKEY01", text="Not here.")
            self.check()
        self.assertEqual(self.note(page_id)[0]["body"], before)
        self.assertNotIn("pdf", self.note(page_id)[1])

    def test_a_file_comes_from_zoteros_storage_without_the_key(self):
        import email.message
        from unittest import mock
        from urllib.error import HTTPError
        from app import zotero
        from app.models import ZoteroLink

        def zotero_says(code, **headers):
            h = email.message.Message()
            for k, v in headers.items():
                h[k.replace("_", "-")] = v

            def answer(req, timeout):
                asked.append(req)
                raise HTTPError(req.full_url, code, "", h, io.BytesIO(b""))
            return answer

        class Stored(io.BytesIO):
            headers = {}

        def storage(req, timeout):
            fetched.append(req)
            return Stored(b"%PDF-1.7 stored")

        link, asked, fetched = ZoteroLink(library="users/123", api_key="secret-key-1"), [], []
        opener = mock.Mock()
        with mock.patch.object(zotero, "build_opener", return_value=opener), \
                mock.patch.object(zotero, "urlopen", side_effect=storage):
            opener.open.side_effect = zotero_says(302, Location="https://files.zotero.net/abc?signature=1")
            self.assertEqual(REAL_FILE(link, "PDFKEY01"), b"%PDF-1.7 stored")
            self.assertEqual(asked[0].full_url, "https://api.zotero.org/users/123/items/PDFKEY01/file")
            self.assertEqual(asked[0].get_header("Zotero-api-key"), "secret-key-1")
            self.assertEqual(fetched[0].full_url, "https://files.zotero.net/abc?signature=1")
            self.assertIsNone(fetched[0].get_header("Zotero-api-key"))
            # Kept zipped (old Zotero), or none on zotero.org: no PDF. Zotero busy: next time.
            opener.open.side_effect = zotero_says(302, Location="https://files.zotero.net/z", Zotero_File_Compressed="Yes")
            self.assertIsNone(REAL_FILE(link, "PDFKEY01"))
            opener.open.side_effect = zotero_says(404)
            self.assertIsNone(REAL_FILE(link, "PDFKEY01"))
            opener.open.side_effect = zotero_says(503)
            with self.assertRaises(zotero._Later):
                REAL_FILE(link, "PDFKEY01")
        self.assertEqual(len(fetched), 1)

    def test_disconnecting_keeps_the_notes(self):
        d = self.connect(include_existing=True)
        self.post_json(self.c, "/notebook/api/zotero/delete", {})
        self.assertFalse(self.c.get("/notebook/api/zotero").get_json()["zotero"]["connected"])
        self.assertEqual(self.c.get(f"/notebook/api/pages/{d['made'][0]['id']}").status_code, 200)


class SubPageTests(Notebook):
    """Pages in pages (/page), topics as folders, and links between pages."""

    def topic(self, page):
        return one("select t.title from notebook_tabs t join notebook_pages p on p.tab_id_fk=t.id where p.id=?", page)

    def parent(self, page):
        return one("select parent_page_id from notebook_page_info where page_id_fk=?", page)

    def test_a_page_made_in_a_page_sits_under_it_in_its_folder(self):
        user = make_user()
        c = client_for(user)
        c.post("/notebook/tabs/create", data={"title": "Photometry"})
        folder = one("select id from notebook_tabs where owner_username=? and title='Photometry'", user)
        top = self.new_page(c, title="Cohort 3", open_tab_id=folder)
        sub = self.new_page(c, parent_page_id=top, title="Day 1")
        self.assertEqual(self.parent(sub), top)
        self.assertEqual(self.topic(sub), "Photometry")
        page = c.get(f"/notebook/api/pages/{sub}").get_json()["page"]
        self.assertEqual(page["parents"], [{"id": top, "title": "Cohort 3"}])
        self.assertEqual(page["tab_title"], "Photometry")
        html = c.get(f"/notebook?page={sub}").get_data(as_text=True)
        self.assertIn('class="nb-crumb-page"', html)
        self.assertIn('class="notebook-page-list notebook-subpages"', html)

    def test_a_page_in_someone_else_s_page_goes_to_your_inbox_and_needs_access(self):
        owner, mate = make_user(), make_user()
        oc, mc = client_for(owner), client_for(mate)
        theirs = self.new_page(oc, title="Shared plan")
        r = self.post_json(mc, "/notebook/api/pages/new", {"parent_page_id": theirs})
        self.assertEqual(r.status_code, 404)
        self.share(oc, theirs, mate, "edit")
        sub = self.new_page(mc, parent_page_id=theirs)
        self.assertEqual(self.topic(sub), "Inbox")
        self.assertEqual(one("select t.owner_username from notebook_tabs t join notebook_pages p on p.tab_id_fk=t.id where p.id=?", sub), mate)

    def test_moving_a_page_takes_its_sub_pages_and_a_sub_page_moved_alone_leaves_its_parent(self):
        user = make_user()
        c = client_for(user)
        top = self.new_page(c, title="Project")
        sub = self.new_page(c, parent_page_id=top)
        subsub = self.new_page(c, parent_page_id=sub)
        c.post("/notebook/tabs/create", data={"title": "Archive"})
        archive = one("select id from notebook_tabs where owner_username=? and title='Archive'", user)
        self.assertTrue(c.post(f"/notebook/pages/{top}/move", data={"tab_id": archive}).get_json()["ok"])
        self.assertEqual({self.topic(p) for p in (top, sub, subsub)}, {"Archive"})
        self.assertEqual(self.parent(sub), top)
        inbox = one("select id from notebook_tabs where owner_username=? and title='Inbox'", user)
        c.post(f"/notebook/pages/{subsub}/move", data={"tab_id": inbox})
        self.assertEqual(self.topic(subsub), "Inbox")
        self.assertIsNone(self.parent(subsub))
        self.assertEqual(self.topic(sub), "Archive")

    def test_deleting_a_page_keeps_its_sub_pages_as_pages_of_the_topic(self):
        c = client_for(make_user())
        top = self.new_page(c, title="Project")
        sub = self.new_page(c, parent_page_id=top)
        c.post(f"/notebook/pages/{top}/delete")
        self.assertEqual(count("notebook_pages", "id=?", top), 0)
        self.assertIsNone(self.parent(sub))
        self.assertEqual(self.topic(sub), "Inbox")

    def test_changing_the_kind_never_moves_the_page(self):
        user = make_user()
        c = client_for(user)
        c.post("/notebook/tabs/create", data={"title": "Ideas"})
        ideas = one("select id from notebook_tabs where owner_username=? and title='Ideas'", user)
        page = self.new_page(c, open_tab_id=ideas)
        for kind in ("experiment", "protocol", "meeting", "daily", "note"):
            self.post_json(c, f"/notebook/api/pages/{page}/meta", {"kind": kind})
            self.assertEqual(self.topic(page), "Ideas", kind)

    def test_linked_from_lists_the_pages_you_can_open_that_link_here(self):
        owner, other = make_user(), make_user()
        c = client_for(owner)
        target = self.new_page(c, title="Buffer prep")
        source = self.new_page(c, title="Western 4")
        self.save(c, source, body=f"Used [Buffer prep](/notebook?page={target}) today.")
        decoy = self.new_page(c, title="Other")
        self.save(c, decoy, body=f"[x](/notebook?page={target}1)")   # a different page's id
        pages = c.get(f"/notebook/api/pages/{target}/linked-from").get_json()["pages"]
        self.assertEqual([p["id"] for p in pages], [source])
        hidden = self.new_page(client_for(other), title="Not shared")
        self.save(client_for(other), hidden, body=f"[Buffer prep](/notebook?page={target})")
        self.assertEqual([p["id"] for p in c.get(f"/notebook/api/pages/{target}/linked-from").get_json()["pages"]], [source])
        self.assertEqual(client_for(other).get(f"/notebook/api/pages/{target}/linked-from").status_code, 404)

    def test_titles_are_given_only_for_pages_you_can_open(self):
        owner, other = make_user(), make_user()
        mine = self.new_page(client_for(owner), title="Mine", starter="experiment")
        theirs = self.new_page(client_for(other), title="Theirs")
        pages = client_for(owner).get(f"/notebook/api/pages/titles?ids={mine},{theirs},x").get_json()["pages"]
        self.assertEqual(pages, {str(mine): {"title": "Mine", "kind": "experiment"}})

    def test_the_tree_nests_sub_pages_and_shows_a_loop_flat(self):
        pages = [{"id": 1}, {"id": 2, "parent_id": 1}, {"id": 3, "parent_id": 2}, {"id": 4, "parent_id": 99},
                 {"id": 5, "parent_id": 6}, {"id": 6, "parent_id": 5}]
        tree = lab_notebook.page_tree(pages)
        self.assertEqual([p["id"] for p in tree], [1, 4, 5, 6])
        self.assertEqual(tree[0]["children"][0]["id"], 2)
        self.assertEqual(tree[0]["children"][0]["children"][0]["id"], 3)


class ProtocolTests(Notebook):
    def test_steps_become_a_checklist(self):
        body = "# PCR\n\n## Steps\n\n1. Thaw primers\n2. Mix 10 min\n   1. Nested\n\n```calc\n1. not a step\n```\n"
        out = lab_notebook.steps_as_checklist(body, "PCR")
        self.assertIn("- [ ] Thaw primers", out)
        self.assertIn("   - [ ] Nested", out)
        self.assertIn("### Steps", out)
        self.assertNotIn("# PCR", out.split("\n")[0])
        self.assertIn("1. not a step", out)

    def test_bullets_under_a_steps_heading_count_when_nothing_is_numbered(self):
        out = lab_notebook.steps_as_checklist("## Materials\n\n- Tris\n\n## Procedure\n\n- Lyse cells\n- Spin\n")
        self.assertIn("- Tris", out)
        self.assertIn("- [ ] Lyse cells", out)

    def test_an_experiment_from_a_protocol_follows_its_numbered_version(self):
        mate = make_user()
        protocol = self.new_page(self.m, starter="protocol", title=uniq("Miniprep"))
        self.save(self.m, protocol, body="## Steps\n\n1. Pellet cells\n2. Resuspend\n")
        self.share(self.m, protocol, "*", "view")
        # The first experiment numbers the protocol v1.
        c = client_for(mate)
        r = self.post_json(c, f"/notebook/api/pages/{protocol}/start-experiment", {"title": "Prep 1"})
        # A viewer cannot number it, so theirs follows the text as it is.
        self.assertEqual(r.status_code, 200)
        v = self.post_json(self.m, f"/notebook/api/pages/{protocol}/versions", {"release": True}).get_json()
        self.assertEqual(v["number"], 1)
        self.save(self.m, protocol, body="## Steps\n\n1. Pellet cells\n2. Resuspend in P1\n")
        exp = self.post_json(self.m, f"/notebook/api/pages/{protocol}/start-experiment", {}).get_json()["page_id"]
        body = one("select body from notebook_pages where id=?", exp)
        self.assertIn("- [ ] Resuspend", body)
        self.assertNotIn("in P1", body)  # v1, not the unnumbered edit
        info = self.m.get(f"/notebook/api/pages/{exp}").get_json()["page"]
        self.assertEqual((info["kind"], info["status"], info["protocol"]["version"]), ("experiment", "running", 1))
        listed = self.m.get(f"/notebook/api/pages/{protocol}/experiments").get_json()["experiments"]
        self.assertIn(exp, [x["id"] for x in listed])


class ProtocolLibraryTests(Notebook):
    """The protocol library: the lab's protocol pages and common protocols
    built in (app/notebook_protocols.py), inserted into a page or copied."""

    def test_the_library_lists_lab_protocols_and_the_built_in_ones(self):
        title = uniq("Perfusion v2")
        self.new_page(self.m, starter="protocol", title=title)
        lib = self.m.get("/notebook/api/protocols").get_json()
        self.assertIn(title, [p["title"] for p in lib["protocols"]])
        keys = [p["key"] for p in lib["presets"]]
        self.assertIn("hotshot", keys)
        self.assertTrue(all(p["title"] and p["category"] and p["summary"] for p in lib["presets"]))

    def test_a_protocol_started_in_a_topic_is_kept_in_protocols(self):
        topic = self.m.post("/notebook/tabs/create", data={"title": uniq("Slice ephys")}).get_json()["id"]
        page = self.new_page(self.m, kind="protocol", tab_id=topic, title=uniq("Cutting solution"))
        self.assertEqual(one("select t.title from notebook_pages p join notebook_tabs t on t.id=p.tab_id_fk where p.id=?", page), "Inbox")
        lib = {p["id"]: p for p in self.m.get("/notebook/api/protocols").get_json()["protocols"]}
        self.assertIsNone(lib[page]["topic"])

    def test_pages_tagged_protocol_are_listed_and_can_be_brought_in(self):
        topic = self.m.post("/notebook/tabs/create", data={"title": uniq("Imaging")}).get_json()["id"]
        page = self.new_page(self.m, tab_id=topic, title=uniq("Two-photon setup"))
        self.post_json(self.m, f"/notebook/api/pages/{page}/meta", {"tags": ["#protocol", "imaging"]})
        lib = {p["id"]: p for p in self.m.get("/notebook/api/protocols").get_json()["protocols"]}
        self.assertEqual((lib[page]["kind"], lib[page]["can_keep"]), ("note", True))
        self.assertTrue(lib[page]["topic"])
        # Only its keeper moves it.
        self.assertNotEqual(self.post_json(self.a, f"/notebook/api/protocols/{page}/keep").status_code, 200)
        self.assertEqual(self.post_json(self.m, f"/notebook/api/protocols/{page}/keep").status_code, 200)
        lib = {p["id"]: p for p in self.m.get("/notebook/api/protocols").get_json()["protocols"]}
        self.assertEqual((lib[page]["kind"], lib[page]["topic"]), ("protocol", None))

    def test_every_built_in_protocol_has_steps_that_become_a_checklist(self):
        from app.notebook_protocols import PRESET_PROTOCOLS
        for key in PRESET_PROTOCOLS:
            text = self.m.get(f"/notebook/api/protocols/text?preset={key}").get_json()
            self.assertIn("(built in)", text["markdown"], key)
            self.assertIn("- [ ] ", text["markdown"], key)
            self.assertIn("### Steps", text["markdown"], key)

    def test_a_lab_protocol_is_inserted_at_its_numbered_version_with_a_link(self):
        title = uniq("Miniprep")
        protocol = self.new_page(self.m, starter="protocol", title=title)
        self.save(self.m, protocol, body="## Steps\n\n1. Pellet cells\n2. Resuspend\n")
        self.post_json(self.m, f"/notebook/api/pages/{protocol}/versions", {"release": True})
        self.save(self.m, protocol, body="## Steps\n\n1. Pellet cells\n2. Resuspend in P1\n")
        text = self.m.get(f"/notebook/api/protocols/text?page={protocol}").get_json()["markdown"]
        self.assertIn(f"[{title}](/notebook?page={protocol}) · v1", text)
        self.assertIn("- [ ] Resuspend", text)
        self.assertNotIn("in P1", text)

    def test_someone_elses_private_protocol_cannot_be_inserted(self):
        protocol = self.new_page(self.m, starter="protocol", title=uniq("Secret"))
        self.assertEqual(client_for(make_user()).get(f"/notebook/api/protocols/text?page={protocol}").status_code, 404)

    def test_copying_a_built_in_protocol_makes_an_editable_protocol_page(self):
        r = self.post_json(self.m, "/notebook/api/protocols/new", {"preset": "western"}).get_json()
        page = self.m.get(f"/notebook/api/pages/{r['page_id']}").get_json()["page"]
        self.assertEqual((page["kind"], page["title"], page["role"]), ("protocol", "Western blot", "owner"))
        self.assertIn("Ponceau", page["body"])
        tab = one("select t.title from notebook_pages p join notebook_tabs t on t.id=p.tab_id_fk where p.id=?", r["page_id"])
        self.assertEqual(tab, "Inbox")

    def test_a_new_blank_protocol_and_an_unknown_preset(self):
        blank = self.post_json(self.m, "/notebook/api/protocols/new", {}).get_json()
        self.assertIn("## Steps", self.m.get(f"/notebook/api/pages/{blank['page_id']}").get_json()["page"]["body"])
        self.assertEqual(self.post_json(self.m, "/notebook/api/protocols/new", {"preset": "nope"}).status_code, 404)
        self.assertEqual(self.m.get("/notebook/api/protocols/text?preset=nope").status_code, 404)

    def test_the_sidebar_opens_each_library_as_a_page(self):
        html = self.get_ok(self.m, "/notebook")
        for key in ("protocols", "recipes", "reading"):
            self.assertIn(f'href="/notebook/{key}"', html)
            page = self.get_ok(self.m, f"/notebook/{key}")
            self.assertIn(f'data-library="{key}"', page)
            self.assertIn("notebook-library.js", page)
            self.assertIn('aria-current="page"', page)
        self.assertEqual(self.m.get("/notebook/other").status_code, 404)

    def test_meetings_are_kept_in_the_calendar(self):
        self.assertIn('href="/notebook/meetings"', self.get_ok(self.m, "/notebook"))
        r = self.m.get("/notebook/meetings")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/calendar?meetings=all", r.headers["Location"])
        calendar = self.get_ok(self.m, "/calendar")
        for part in ('id="cal-meeting-new"', 'id="cal-meetings"', "calendar-meetings.js"):
            self.assertIn(part, calendar)

    def test_a_built_in_protocol_reads_as_it_is_written(self):
        from app.notebook_protocols import PRESET_PROTOCOLS
        text = self.m.get("/notebook/api/protocols/text?preset=hotshot&as=written").get_json()
        self.assertEqual(text["markdown"], PRESET_PROTOCOLS["hotshot"]["body"])


class LibraryFolderTests(Notebook):
    """Folders in the protocol and recipe libraries: the lab's, so anyone
    makes one and files in it what they may edit; its maker or an admin
    renames or deletes it, and what was in it stays."""

    def folder(self, client, kind, name=None):
        r = self.post_json(client, "/notebook/api/folders", {"kind": kind, "name": name or uniq("Cloning")})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()["id"]

    def file(self, client, kind, item_id, folder_id):
        return self.post_json(client, "/notebook/api/folders/file", {"kind": kind, "item_id": item_id, "folder_id": folder_id})

    def recipe(self, client, name=None):
        r = self.post_json(client, "/notebook/api/recipes", {"name": name or uniq("TBS"), "data": {
            "volume": 1, "volumeUnit": "L", "components": [{"name": "Tris", "conc": 50, "unit": "mM", "mw": 121.14}]}})
        return r.get_json()["id"]

    def test_a_protocol_is_filed_in_a_folder_the_lab_sees(self):
        folder = self.folder(self.m, "protocol")
        protocol = self.new_page(self.m, starter="protocol", title=uniq("Gibson"))
        self.assertEqual(self.file(self.m, "protocol", protocol, folder).status_code, 200)
        lib = self.m.get("/notebook/api/protocols").get_json()
        mine = next(p for p in lib["protocols"] if p["id"] == protocol)
        self.assertEqual((mine["folder_id"], mine["can_edit"]), (folder, True))
        self.assertIn(folder, [f["id"] for f in lib["folders"]])
        # A lab mate sees the folder, but not a protocol not shared with them.
        theirs = client_for(make_user()).get("/notebook/api/protocols").get_json()
        self.assertIn(folder, [f["id"] for f in theirs["folders"]])
        self.assertNotIn(protocol, [p["id"] for p in theirs["protocols"]])
        # The page knows its folder; taking it out leaves it in none.
        self.assertEqual(self.m.get(f"/notebook/api/pages/{protocol}").get_json()["page"]["folder_id"], folder)
        self.file(self.m, "protocol", protocol, None)
        self.assertIsNone(one("select folder_id from notebook_page_info where page_id_fk=?", protocol))

    def test_a_new_protocol_made_in_a_folder_goes_in_it(self):
        folder = self.folder(self.m, "protocol")
        r = self.post_json(self.m, "/notebook/api/protocols/new", {"preset": "hotshot", "folder_id": folder}).get_json()
        self.assertEqual(one("select folder_id from notebook_page_info where page_id_fk=?", r["page_id"]), folder)
        # A recipe folder is not a protocol's.
        other = self.folder(self.m, "recipe")
        self.assertEqual(self.post_json(self.m, "/notebook/api/protocols/new", {"folder_id": other}).status_code, 404)

    def test_only_who_may_edit_a_protocol_files_it(self):
        folder = self.folder(self.m, "protocol")
        protocol = self.new_page(self.m, starter="protocol", title=uniq("Shared SOP"))
        viewer, editor = make_user(), make_user()
        self.share(self.m, protocol, viewer, "view")
        self.share(self.m, protocol, editor, "edit")
        self.assertEqual(self.file(client_for(viewer), "protocol", protocol, folder).status_code, 403)
        listed = client_for(viewer).get("/notebook/api/protocols").get_json()["protocols"]
        self.assertFalse(next(p for p in listed if p["id"] == protocol)["can_edit"])
        self.assertEqual(self.file(client_for(editor), "protocol", protocol, folder).status_code, 200)
        self.assertEqual(self.file(client_for(make_user()), "protocol", protocol, folder).status_code, 404)
        note = self.new_page(self.m, title=uniq("not a protocol"))
        self.assertEqual(self.file(self.m, "protocol", note, folder).status_code, 400)

    def test_recipes_are_filed_by_whoever_saved_them(self):
        folder = self.folder(self.m, "recipe", uniq("Buffers"))
        rid = self.recipe(self.m)
        self.assertEqual(self.file(client_for(make_user()), "recipe", rid, folder).status_code, 403)
        self.assertEqual(self.file(self.m, "recipe", rid, folder).status_code, 200)
        lib = self.m.get("/notebook/api/recipes").get_json()
        self.assertEqual(next(r for r in lib["recipes"] if r["id"] == rid)["folder_id"], folder)
        # Saving its text keeps it where it is; a new one can start in a folder.
        self.post_json(self.m, "/notebook/api/recipes", {"id": rid, "name": "TBS, 10×", "data": {"components": []}})
        self.assertEqual(one("select folder_id from notebook_recipes where id=?", rid), folder)
        made = self.post_json(self.m, "/notebook/api/recipes", {"name": uniq("PBS-T"), "data": {"components": []}, "folder_id": folder}).get_json()["id"]
        self.assertEqual(one("select folder_id from notebook_recipes where id=?", made), folder)

    def test_a_folder_is_renamed_or_deleted_by_its_maker_and_its_contents_stay(self):
        name = uniq("Imaging")
        folder = self.folder(self.m, "recipe", name)
        rid = self.recipe(self.m)
        self.file(self.m, "recipe", rid, folder)
        # The same name twice is refused, whatever its case; a protocol folder may share it.
        self.assertEqual(self.post_json(self.m, "/notebook/api/folders", {"kind": "recipe", "name": name.upper()}).status_code, 400)
        self.folder(self.m, "protocol", name)
        other = client_for(make_user())
        self.assertEqual(self.post_json(other, f"/notebook/api/folders/{folder}", {"name": "Mine"}).status_code, 403)
        self.assertEqual(self.post_json(other, f"/notebook/api/folders/{folder}/delete").status_code, 403)
        renamed = uniq("Microscopy")
        self.assertEqual(self.post_json(self.m, f"/notebook/api/folders/{folder}", {"name": renamed}).get_json()["name"], renamed)
        # An admin may too.
        self.assertEqual(self.post_json(self.a, f"/notebook/api/folders/{folder}/delete").status_code, 200)
        self.assertEqual(count("notebook_folders", "id=?", folder), 0)
        self.assertIsNone(one("select folder_id from notebook_recipes where id=?", rid))

    def test_a_folder_has_an_icon_its_maker_can_change(self):
        lib = self.m.get("/notebook/api/recipes").get_json()
        self.assertEqual(lib["folder_icons"][0], "folder")
        plain = self.folder(self.m, "recipe")
        r = self.post_json(self.m, "/notebook/api/folders", {"kind": "recipe", "name": uniq("Media"), "icon": "petri"}).get_json()
        icons = {f["id"]: f["icon"] for f in self.m.get("/notebook/api/recipes").get_json()["folders"]}
        self.assertEqual((icons[plain], icons[r["id"]]), ("folder", "petri"))
        # Changed with the name; only one of the icons offered.
        name = uniq("Bacterial media")
        changed = self.post_json(self.m, f"/notebook/api/folders/{plain}", {"name": name, "icon": "bacterium"}).get_json()
        self.assertEqual((changed["name"], changed["icon"]), (name, "bacterium"))
        self.assertEqual(self.post_json(self.m, f"/notebook/api/folders/{plain}", {"name": name, "icon": "nope"}).status_code, 400)
        self.assertEqual(self.post_json(self.m, "/notebook/api/folders", {"kind": "recipe", "name": uniq("X"), "icon": "nope"}).status_code, 400)
        self.assertEqual(self.post_json(client_for(make_user()), f"/notebook/api/folders/{plain}", {"name": name, "icon": "dna"}).status_code, 403)
        # Back to a plain folder; a rename alone keeps the icon.
        self.post_json(self.m, f"/notebook/api/folders/{r['id']}", {"name": uniq("Plates")})
        self.assertEqual(one("select icon from notebook_folders where id=?", r["id"]), "petri")
        self.post_json(self.m, f"/notebook/api/folders/{plain}", {"name": name, "icon": "folder"})
        self.assertEqual(one("select icon from notebook_folders where id=?", plain), "")

    def test_a_folder_needs_a_name_and_a_kind_and_guests_make_none(self):
        self.assertEqual(self.post_json(self.m, "/notebook/api/folders", {"kind": "protocol", "name": "  "}).status_code, 400)
        self.assertEqual(self.post_json(self.m, "/notebook/api/folders", {"kind": "plasmid", "name": "X"}).status_code, 400)
        guest = make_user()
        from app.db import SessionLocal
        from app.models import UserAccount
        from datetime import datetime
        with SessionLocal() as s:
            s.query(UserAccount).filter_by(username=guest).update({"expires_at": datetime.utcnow() + timedelta(days=30)})
            s.commit()
        self.assertEqual(self.post_json(client_for(guest), "/notebook/api/folders", {"kind": "protocol", "name": uniq("G")}).status_code, 403)


class MeetingTests(Notebook):
    def make_series(self, members, **extra):
        body = {"name": uniq("Lab meeting"), "members": members, "weekday": TODAY.weekday(), "time": "16:00", **extra}
        r = self.post_json(self.m, "/notebook/api/meetings", body)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()["series"]

    def test_notes_name_the_presenter_share_with_everyone_and_move_the_rotation_on(self):
        a, b = make_user(), make_user()
        series = self.make_series([a, b, self.member])
        self.assertEqual(series["next"]["presenter"], a)
        r = self.post_json(self.m, f"/notebook/api/meetings/{series['id']}/note")
        page = r.get_json()["page_id"]
        info = self.m.get(f"/notebook/api/pages/{page}").get_json()["page"]
        self.assertEqual((info["kind"], info["presenter"]), ("meeting", a))
        self.assertEqual(client_for(b).get(f"/notebook/api/pages/{page}").get_json()["page"]["role"], "edit")
        after = self.m.get("/notebook/api/meetings").get_json()["series"]
        self.assertEqual([s for s in after if s["id"] == series["id"]][0]["next"]["presenter"], b)

    def test_the_rotation_can_be_skipped_and_dates_follow_the_weekday(self):
        a, b = make_user(), make_user()
        series = self.make_series([a, b])
        self.assertEqual(series["upcoming"][0]["date"], TODAY.isoformat())
        self.assertEqual(series["upcoming"][1]["date"], (TODAY + timedelta(days=7)).isoformat())
        skipped = self.post_json(self.m, f"/notebook/api/meetings/{series['id']}/advance", {"step": 1}).get_json()["series"]
        self.assertEqual(skipped["next"]["presenter"], b)

    def test_meetings_go_on_the_calendar_and_open_their_notes(self):
        a = make_user()
        series = self.make_series([a, self.member])
        made = self.post_json(self.m, f"/notebook/api/meetings/{series['id']}/calendar", {"count": 2}).get_json()["made"]
        self.assertEqual(made, 2)
        again = self.post_json(self.m, f"/notebook/api/meetings/{series['id']}/calendar", {"count": 2}).get_json()["made"]
        self.assertEqual(again, 0)
        self.assertEqual(count("calendar_events", "title like ? and event_type='meeting'", series["name"] + "%"), 2)
        # The second meeting's notes (from its calendar event) name its own presenter.
        day = (TODAY + timedelta(days=7)).isoformat()
        r = self.m.get(f"/notebook/meetings/{series['id']}/open?date={day}")
        page = int(r.headers["Location"].split("page=")[1])
        self.assertEqual(self.m.get(f"/notebook/api/pages/{page}").get_json()["page"]["presenter"], self.member)
        # Opening it again finds the same page, and the rotation did not move.
        self.assertEqual(self.m.get(f"/notebook/meetings/{series['id']}/open?date={day}").headers["Location"], r.headers["Location"])
        current = [s for s in self.m.get("/notebook/api/meetings").get_json()["series"] if s["id"] == series["id"]][0]
        self.assertEqual(current["next"]["presenter"], a)

    def test_action_items_become_to_dos_once(self):
        a = make_user()
        page = self.new_page(self.m, starter="meeting", title=uniq("minutes"))
        self.save(self.m, page, body=f"## Action items\n\n- [ ] @{a} order primers, due {TODAY.isoformat()}\n- [ ] @nobody-here skip me\n- [x] @{a} already done\n")
        r = self.post_json(self.m, f"/notebook/api/pages/{page}/action-items").get_json()
        self.assertEqual([(m["username"], m["due"]) for m in r["made"]], [(a, TODAY.isoformat())])
        self.assertEqual(count("tasks", "owner=? and title like ?", a, "%order primers%"), 1)
        again = self.post_json(self.m, f"/notebook/api/pages/{page}/action-items").get_json()
        self.assertEqual((again["made"], again["skipped"]), ([], 1))


class RecipeAndMarkdownTests(Notebook):
    def test_recipes_are_saved_to_the_lab_library_beside_the_built_in_ones(self):
        name = uniq("HEPES buffer")
        r = self.post_json(self.m, "/notebook/api/recipes", {"name": name, "data": {"volume": 1, "volumeUnit": "L", "components": [{"name": "HEPES", "conc": 20, "unit": "mM", "mw": 238.3}]}})
        rid = r.get_json()["id"]
        lib = client_for(make_user()).get("/notebook/api/recipes").get_json()
        self.assertIn(name, [x["name"] for x in lib["recipes"]])
        self.assertIn("PBS, 10×", [x["name"] for x in lib["presets"]])
        # Someone else's recipe is not theirs to delete.
        self.assertEqual(self.post_json(client_for(make_user()), f"/notebook/api/recipes/{rid}/delete").status_code, 403)

    def test_a_formulation_made_by_mass_is_kept_in_the_library_as_one(self):
        # GitHub #170: PET by mass, the water given off as a negative mass.
        name = uniq("PET")
        components = [
            {"name": "Ethylene glycol", "ref": "@chemicals 3", "mw": "62", "mass": "186", "unit": "g", "given": "mass"},
            {"name": "Terephthalic acid", "mw": "166", "eq": "0.6667", "unit": "g", "given": "eq"},
            {"name": "Water", "mw": "18", "mass": "-72", "unit": "g", "given": "mass"},
        ]
        rid = self.post_json(self.m, "/notebook/api/recipes", {"name": name, "data": {
            "kind": "formulation", "basis": 0, "notes": "Under nitrogen", "components": components,
            "volume": 1, "ph": "7"}}).get_json()["id"]
        kept = next(x for x in self.m.get("/notebook/api/recipes").get_json()["recipes"] if x["id"] == rid)
        self.assertEqual(kept["data"], {"kind": "formulation", "name": name, "basis": 0, "notes": "Under nitrogen",
                                        "components": components})
        # A kind the library doesn't know is kept as a buffer recipe, by volume.
        other = self.post_json(self.m, "/notebook/api/recipes", {"name": uniq("TBS"), "data": {
            "kind": "nonsense", "basis": 0, "volume": 1, "volumeUnit": "L", "components": []}}).get_json()["id"]
        data = json.loads(one("select data from notebook_recipes where id=?", other))
        self.assertEqual(sorted(data), ["components", "name", "volume", "volumeUnit"])

    def test_export_writes_front_matter_and_import_reads_it_back(self):
        page = self.new_page(self.m, title="Cloning log")
        self.save(self.m, page, body="# Cloning log\n\nSome text")
        self.post_json(self.m, f"/notebook/api/pages/{page}/meta", {"tags": ["cloning"]})
        md = self.m.get(f"/notebook/api/pages/{page}/export.md").get_data(as_text=True)
        self.assertTrue(md.startswith("---\ntitle: \"Cloning log\""))
        self.assertIn('tags: ["cloning"]', md)
        r = self.m.post("/notebook/api/import", data={"file": (io.BytesIO(md.encode()), "log.md")},
                        content_type="multipart/form-data")
        new = r.get_json()["page_id"]
        self.assertEqual(one("select title from notebook_pages where id=?", new), "Cloning log")
        self.assertTrue(one("select body from notebook_pages where id=?", new).startswith("# Cloning log"))
        self.assertEqual(self.m.get(f"/notebook/api/pages/{new}").get_json()["page"]["tags"], ["cloning"])

    def test_the_order_lookup_answers(self):
        # It used to be registered on the wrong function and answered 500.
        r = self.m.get("/notebook/lookup/order/987654")
        self.assertEqual(r.status_code, 404)

    def test_a_template_is_fetched_whole(self):
        body = "x" * 400
        self.m.post("/notebook/templates/create", data={"title": uniq("tpl"), "body": body})
        tid = one("select id from notebook_templates where owner_username=? order by id desc limit 1", self.member)
        self.assertEqual(self.m.get(f"/notebook/templates/{tid}").get_json()["template"]["body"], body)


class NotificationSwitchTests(Notebook):
    def test_turning_notebook_notifications_off_in_settings_silences_them(self):
        mate = make_user()
        c = client_for(mate)
        r = c.post("/settings", data={"action": "notifications", "notify_lab": "1"})  # every box but Notebook
        self.assertIn(r.status_code, (200, 302))
        self.assertEqual(one("select notify_notebook from users where username=?", mate), 0)
        page = self.new_page(self.m, title=uniq("quiet"))
        self.share(self.m, page, mate)
        self.post_json(self.m, f"/notebook/api/pages/{page}/comments", {"body": f"@{mate} look"})
        self.assertEqual(count("notifications", "recipient_username=?", mate), 0)
        # On again: they hear of the next one, filed under Notebook.
        c.post("/settings", data={"action": "notifications", "notify_notebook": "1"})
        self.post_json(self.m, f"/notebook/api/pages/{page}/comments", {"body": f"@{mate} again"})
        self.assertEqual(count("notifications", "recipient_username=? and category='notebook'", mate), 1)

    def test_settings_shows_the_notebook_switch(self):
        html = self.m.get("/settings").get_data(as_text=True)
        self.assertIn('name="notify_notebook"', html)

    @only_sqlite
    def test_an_existing_database_gets_the_column_on_start(self):
        from app import startup
        from app.db import engine
        with engine.begin() as con:
            con.exec_driver_sql("ALTER TABLE users DROP COLUMN notify_notebook")
        startup.ensure_schema_updates()
        with engine.connect() as con:
            cols = [r[1] for r in con.exec_driver_sql("PRAGMA table_info(users)")]
        self.assertIn("notify_notebook", cols)


class MentionLinkTests(AppTestCase):
    """@mouse / @plasmid / @order chips open the record, not its list."""

    def test_a_mouse_mention_opens_that_mouse(self):
        row_id = self.make_mouse(self.m, self.member)
        number = one("select mouse_id from mice where id=?", row_id)
        r = self.m.get(f"/notebook/open/mouse/{number}")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith(f"#mouse-update-{row_id}"), r.headers["Location"])

    def test_a_plasmid_mention_opens_its_page(self):
        pid = self.make_plasmid(self.m)
        number = one("select plasmid_id from plasmids where id=?", pid)
        r = self.m.get(f"/notebook/open/plasmid/{number}")
        self.assertTrue(r.headers["Location"].endswith(f"/plasmid/{number}"), r.headers["Location"])

    def test_an_unknown_number_says_so(self):
        r = self.m.get("/notebook/open/mouse/987654", follow_redirects=True)
        self.assertIn("no mouse #987654", r.get_data(as_text=True))


class TemplateTests(Notebook):
    BODY = """## Samples

| Lane | Sample | µg |
| --- | --- | --- |
| 1 | Ladder | 5 |
| 2 | WT lysate | 30 |

- [x] Lyse 30 min on ice
- [ ] Run gel

![blot](/static/uploads/abc/blot.png)

```sheet
{"columns":[{"name":"Group","type":"text"},{"name":"OD","type":"number"}],"rows":[["WT","0.41"],["KO","0.12"]]}
```

```plate
{"format":96,"values":{"A1":"0.5"},"roles":{"A1":"standard"}}
```

## Observations

Ponceau even; lane 7 slightly low.

### Conclusion

p21 up about 6x at 10 uM.

## Next time

Use fresh ECL.
"""

    def template_from(self, client, page_id, **extra):
        r = client.post("/notebook/templates/create", data={"title": uniq("Western "), "from_page_id": str(page_id), **extra})
        self.assertTrue(r.get_json()["ok"], r.get_data(as_text=True))
        return r.get_json()["template"]["id"]

    def test_a_taken_template_name_is_asked_about_then_replaced(self):
        name = uniq("Miniprep ")
        first = self.m.post("/notebook/templates/create", data={"title": name, "body": "one"}).get_json()
        again = self.m.post("/notebook/templates/create", data={"title": name.upper(), "body": "two"})
        self.assertEqual((again.status_code, again.get_json()["exists"]), (409, True))
        self.assertEqual(count("notebook_templates", "owner_username=? and lower(title)=lower(?)", self.member, name), 1)
        replaced = self.m.post("/notebook/templates/create", data={"title": name, "body": "two", "replace": "1"}).get_json()
        self.assertEqual(replaced["template"]["id"], first["template"]["id"])
        self.assertEqual(one("select body from notebook_templates where id=?", first["template"]["id"]), "two")
        # Someone else may have one of the same name.
        other = client_for(make_user())
        self.assertTrue(other.post("/notebook/templates/create", data={"title": name, "body": "x"}).get_json()["ok"])

    def test_structure_only_takes_a_page_s_length_even_with_unclosed_fences(self):
        import time
        from app import lab_notebook
        start = time.monotonic()
        lab_notebook.structure_only("\n".join("```a" for _ in range(20000)))
        self.assertLess(time.monotonic() - start, 1.0)
        kept = lab_notebook.structure_only("## Steps\n\n```calc\nx = 1\n```\n\n```a\nnever closed")
        self.assertIn("```calc", kept)
        self.assertIn("never closed", kept)

    def test_an_experiment_template_makes_experiments(self):
        page = self.new_page(self.m, starter="western")
        tid = self.template_from(self.m, page)
        self.assertEqual(one("select kind from notebook_templates where id=?", tid), "experiment")
        new = self.post_json(self.m, "/notebook/api/pages/new", {"template_id": tid}).get_json()["page_id"]
        self.assertEqual(one("select kind from notebook_page_info where page_id_fk=?", new), "experiment")

    def test_structure_only_keeps_the_steps_and_leaves_out_the_results(self):
        page = self.new_page(self.m, title=uniq("Blot "))
        self.save(self.m, page, body=self.BODY)
        tid = self.template_from(self.m, page, structure_only="1")
        body = one("select body from notebook_templates where id=?", tid)
        self.assertIn("| Lane | Sample | µg |", body)
        self.assertIn("| 1 |  |  |", body)
        self.assertNotIn("WT lysate", body)
        self.assertIn("- [ ] Lyse 30 min on ice", body)
        self.assertNotIn("[x]", body)
        self.assertNotIn("blot.png", body)
        sheet = json.loads(body.split("```sheet\n", 1)[1].split("\n```", 1)[0])
        self.assertEqual(sheet["rows"], [["WT", ""], ["KO", ""]])
        self.assertEqual(sheet["columns"][1]["name"], "OD")
        plate = json.loads(body.split("```plate\n", 1)[1].split("\n```", 1)[0])
        self.assertEqual((plate["values"], plate["roles"]), ({}, {"A1": "standard"}))
        self.assertIn("## Observations", body)
        self.assertIn("### Conclusion", body)
        self.assertNotIn("Ponceau", body)
        self.assertNotIn("p21 up", body)
        self.assertIn("Use fresh ECL.", body)                       # a later section is kept
        # Without the tick, everything is kept as it was.
        full = one("select body from notebook_templates where id=?", self.template_from(self.m, page))
        self.assertIn("WT lysate", full)

    def test_a_lab_template_is_everyones_to_use_but_only_its_maker_s_to_delete(self):
        page = self.new_page(self.m, title=uniq("Miniprep "))
        mine = self.template_from(self.m, page, lab="1")
        private = self.template_from(self.m, page)
        other = client_for(make_user())
        listed = {t["id"]: t for t in other.get("/notebook/templates").get_json()["templates"]}
        self.assertIn(mine, listed)
        self.assertNotIn(private, listed)
        self.assertFalse(listed[mine]["can_delete"])
        self.assertTrue(self.post_json(other, "/notebook/api/pages/new", {"template_id": mine}).get_json()["ok"])
        self.assertEqual(self.post_json(other, "/notebook/api/pages/new", {"template_id": private}).status_code, 404)
        self.assertEqual(other.post(f"/notebook/templates/{mine}/delete").status_code, 404)
        self.assertEqual(one("select count(*) from notebook_templates where id=?", mine), 1)


class PersonCards(AppTestCase):
    """@someone in a page shows who they are (/notebook/api/people/<name>)."""

    def setUp(self):
        super().setUp()
        from tests.base import execute
        self.who = make_user(uniq("pat"))
        execute("update users set display_name=?, role_title=?, email=? where username=?",
                "Pat Lee", "Postdoc", "pat@example.org", self.who)
        from tests.test_groups import make_group
        make_group(uniq("Imaging "), members=(self.who,), leads=(self.who,))

    def test_a_member_sees_name_job_email_and_groups(self):
        card = self.m.get(f"/notebook/api/people/{self.who}").get_json()["person"]
        self.assertEqual((card["name"], card["title"], card["role"], card["email"]),
                         ("Pat Lee", "Postdoc", "member", "pat@example.org"))
        self.assertTrue(any(g["lead"] for g in card["groups"]))
        self.assertTrue(card["since"])

    def test_a_guest_sees_no_email_or_groups(self):
        from tests.base import execute
        guest = make_user(uniq("guest"))
        execute("update users set expires_at=? where username=?", "2099-01-01 00:00:00", guest)
        card = client_for(guest).get(f"/notebook/api/people/{self.who}").get_json()["person"]
        self.assertNotIn("email", card)
        self.assertNotIn("groups", card)
        self.assertEqual(client_for(self.who).get(f"/notebook/api/people/{guest}").get_json()["person"]["role"], "guest")

    def test_someone_not_in_the_lab_is_not_found(self):
        from tests.base import execute
        gone = make_user(uniq("gone"))
        execute("update users set disabled=? where username=?", True, gone)
        self.assertEqual(self.m.get(f"/notebook/api/people/{gone}").status_code, 404)
        self.assertEqual(self.m.get("/notebook/api/people/nobody-at-all").status_code, 404)


class TopicTests(Notebook):
    """Topics as folders that hold topics, in an order of one's own; a
    topic's page of cards; the notebook's home; favourites; and Inbox,
    which leaves to the libraries what they list."""

    def setUp(self):
        super().setUp()
        self.user = make_user()
        self.c = client_for(self.user)

    def topic(self, title, **form):
        r = self.c.post("/notebook/tabs/create", data={"title": title, **form})
        self.assertTrue(r.get_json()["ok"])
        return r.get_json()["id"]

    def parent_of(self, tab_id):
        return one("select parent_tab_id from notebook_tabs where id=?", tab_id)

    def html(self, url="/notebook"):
        return self.get_ok(self.c, url)

    def test_inbox_leaves_protocols_papers_and_series_notes_to_their_libraries(self):
        note = self.new_page(self.c, starter="blank")
        protocol = self.post_json(self.c, "/notebook/api/protocols/new", {}).get_json()["page_id"]
        paper = self.new_page(self.c, kind="reading")
        talk = self.new_page(self.c, kind="seminar")
        lone_meeting = self.new_page(self.c, kind="meeting")
        series = self.post_json(self.c, "/notebook/api/meetings", {"name": uniq("Lab meeting"), "members": [self.user]}).get_json()["series"]
        series_note = self.post_json(self.c, f"/notebook/api/meetings/{series['id']}/note").get_json()["page_id"]
        inbox = one("select id from notebook_tabs where owner_username=? and title='Inbox'", self.user)
        self.assertEqual(one("select count(*) from notebook_pages where tab_id_fk=?", inbox), 6)
        html = self.html(f"/notebook?tab={inbox}")
        for shown in (note, lone_meeting):
            self.assertIn(f'data-page-id="{shown}"', html)
        for hidden in (protocol, paper, talk, series_note):
            self.assertNotIn(f'data-page-id="{hidden}"', html)
        self.assertIn('<span class="tab-count">2</span>', html)
        # One moved into a topic of one's own is listed there.
        flow = self.topic("Flow")
        self.post_json(self.c, f"/notebook/api/pages/{protocol}/place", {"tab_id": flow})
        self.assertIn(f'data-page-id="{protocol}"', self.html(f"/notebook?tab={flow}"))

    def test_a_topic_goes_inside_another_and_never_inside_itself(self):
        projects, lung, flow = self.topic("Projects"), self.topic("Lung"), self.topic("Flow")
        self.assertEqual(self.post_json(self.c, f"/notebook/api/topics/{lung}/place", {"parent_id": projects}).status_code, 200)
        self.assertEqual(self.parent_of(lung), projects)
        inner = self.topic("Gating", parent_id=lung)
        self.assertEqual(self.parent_of(inner), lung)
        # Not inside itself, nor inside a topic inside it.
        self.assertEqual(self.post_json(self.c, f"/notebook/api/topics/{projects}/place", {"parent_id": projects}).status_code, 400)
        self.assertEqual(self.post_json(self.c, f"/notebook/api/topics/{projects}/place", {"parent_id": inner}).status_code, 400)
        self.assertEqual(self.parent_of(projects), None)
        # Inbox stays at the top, with nothing inside it.
        self.new_page(self.c, starter="blank")
        inbox = one("select id from notebook_tabs where owner_username=? and title='Inbox'", self.user)
        self.assertEqual(self.post_json(self.c, f"/notebook/api/topics/{flow}/place", {"parent_id": inbox}).status_code, 400)
        self.assertEqual(self.post_json(self.c, f"/notebook/api/topics/{inbox}/place", {"parent_id": flow}).status_code, 400)
        self.c.post("/notebook/tabs/create", data={"title": "Not in the inbox", "parent_id": inbox})
        self.assertIsNone(one("select parent_tab_id from notebook_tabs where title='Not in the inbox' and owner_username=?", self.user))
        # The sidebar draws it inside; a page in it shows the whole path.
        html = self.html(f"/notebook?tab={inner}")
        self.assertIn(f'data-tab-id="{inner}" data-parent-id="{lung}"', html)
        page = self.new_page(self.c, starter="blank", tab_id=inner)
        crumbs = self.html(f"/notebook?page={page}").split('aria-label="Where this page is"')[1].split("</nav>")[0]
        self.assertLess(crumbs.index("Projects"), crumbs.index("Lung"))
        self.assertLess(crumbs.index("Lung"), crumbs.index("Gating"))
        # Back to the top, after another topic.
        self.post_json(self.c, f"/notebook/api/topics/{lung}/place", {"parent_id": None, "after_id": flow})
        self.assertIsNone(self.parent_of(lung))
        order = [r[0] for r in rows("select id from notebook_tabs where owner_username=? and parent_tab_id is null "
                                    "order by position", self.user)]
        self.assertEqual(order.index(lung), order.index(flow) + 1)

    def test_someone_elses_topic_cannot_be_changed_or_used(self):
        theirs = self.topic("Theirs")
        mine = client_for(make_user())
        self.assertEqual(self.post_json(mine, f"/notebook/api/topics/{theirs}", {"title": "Mine"}).status_code, 404)
        self.assertEqual(self.post_json(mine, f"/notebook/api/topics/{theirs}/place", {"parent_id": None}).status_code, 404)
        page = self.new_page(self.c, starter="blank")
        self.assertEqual(self.post_json(mine, f"/notebook/api/pages/{page}/place", {"tab_id": theirs}).status_code, 404)

    def test_a_topic_has_a_name_and_an_icon_of_those_offered(self):
        tab = self.topic("Cloning")
        r = self.post_json(self.c, f"/notebook/api/topics/{tab}", {"title": "  Cloning  v2 ", "icon": "dna"})
        self.assertEqual((r.get_json()["title"], r.get_json()["icon"]), ("Cloning v2", "dna"))
        self.assertIn('data-icon="dna"', self.html(f"/notebook?tab={tab}"))
        self.assertEqual(self.post_json(self.c, f"/notebook/api/topics/{tab}", {"icon": "rocket"}).status_code, 400)
        self.assertEqual(self.post_json(self.c, f"/notebook/api/topics/{tab}", {"title": " "}).status_code, 400)

    def test_deleting_a_topic_keeps_the_topics_inside_it_one_level_up(self):
        outer, middle = self.topic("Outer"), self.topic("Middle")
        self.post_json(self.c, f"/notebook/api/topics/{middle}/place", {"parent_id": outer})
        inner = self.topic("Inner", parent_id=middle)
        kept = self.new_page(self.c, starter="blank", tab_id=inner)
        gone = self.new_page(self.c, starter="blank", tab_id=middle)
        self.c.post(f"/notebook/tabs/{middle}/delete")
        self.assertEqual(self.parent_of(inner), outer)
        self.assertEqual(count("notebook_pages", "id=?", kept), 1)
        self.assertEqual(count("notebook_pages", "id=?", gone), 0)

    def test_a_page_goes_before_or_after_another_and_under_the_page_beside_it(self):
        tab = self.topic("Order")
        a, b, c = (self.new_page(self.c, starter="blank", tab_id=tab, title=x) for x in "abc")
        order = lambda: [r[0] for r in rows("select id from notebook_pages where tab_id_fk=? order by position", tab)]
        self.assertEqual(order(), [a, b, c])
        self.post_json(self.c, f"/notebook/api/pages/{c}/place", {"tab_id": tab, "before_id": a})
        self.assertEqual(order(), [c, a, b])
        self.post_json(self.c, f"/notebook/api/pages/{c}/place", {"tab_id": tab, "after_id": b})
        self.assertEqual(order(), [a, b, c])
        # Beside a sub-page: under the same page.
        sub = self.new_page(self.c, starter="blank", parent_page_id=a)
        self.post_json(self.c, f"/notebook/api/pages/{c}/place", {"tab_id": tab, "after_id": sub, "parent_page_id": a})
        self.assertEqual(one("select parent_page_id from notebook_page_info where page_id_fk=?", c), a)
        # Never under itself or a page inside it.
        self.post_json(self.c, f"/notebook/api/pages/{a}/place", {"tab_id": tab, "parent_page_id": sub})
        self.assertIsNone(one("select parent_page_id from notebook_page_info where page_id_fk=?", a))
        # To another topic, with the pages inside it.
        other = self.topic("Other")
        self.post_json(self.c, f"/notebook/api/pages/{a}/place", {"tab_id": other, "parent_page_id": None})
        self.assertEqual({r[0] for r in rows("select id from notebook_pages where tab_id_fk=?", other)}, {a, sub, c})
        # Someone else's page stays where it is.
        theirs = self.new_page(self.m, starter="blank")
        self.share(self.m, theirs, self.user, "edit")
        self.assertEqual(self.post_json(self.c, f"/notebook/api/pages/{theirs}/place", {"tab_id": tab}).status_code, 404)

    def test_a_card_sketches_a_sheet_steps_or_text(self):
        from app.lab_notebook import page_shape
        self.assertEqual(page_shape("Before\n```sheet\n{}\n```"), "sheet")
        self.assertEqual(page_shape("| a | b |\n|---|---|\n| 1 | 2 |"), "sheet")
        self.assertEqual(page_shape("1. Anesthetize\n2. Level the skull"), "steps")
        self.assertEqual(page_shape("- [ ] NMDG\n- [x] KCl"), "steps")
        self.assertEqual(page_shape("Just words."), "text")

    def test_home_has_the_new_page_capsule_and_topics_as_chips(self):
        tab = self.topic("Ephys")
        page = self.new_page(self.c, starter="blank", tab_id=tab, title="Recordings")
        self.save(self.c, page, body="| Cell | Rin |\n|---|---|\n| 1 | 142 |\n")
        html = self.html("/notebook")
        for part in ('class="nb-home-new"', 'data-new-kind="protocol"', 'data-new-kind="reading"', 'data-new-kind="meeting"',
                     'data-shape="sheet"', 'class="nb-topic-chip"', "data-home-new-topic"):
            self.assertIn(part, html)
        self.assertIn('id="nb-wide-btn"', self.html(f"/notebook?page={page}"))

    def test_the_notebook_keeps_the_apps_sidebar_as_the_person_left_it(self):
        # #180: the notebook folded BioManager's sidebar on every page of it,
        # whatever the person had chosen. Now base.html's boot script reads
        # their own choice (biomanager:rail) there as on every other page.
        tab = self.topic("Ephys")
        page = self.new_page(self.c, starter="blank", tab_id=tab, title="Recordings")
        for path in ("/notebook", f"/notebook?tab={tab}", f"/notebook?page={page}", "/notebook/protocols"):
            html = self.html(path)
            self.assertIn("localStorage.getItem('biomanager:rail')", html, path)
            self.assertNotIn("data-rail-mode", html, path)
            self.assertNotIn("railMode", html, path)

    def test_new_page_offers_the_daily_log_and_a_second_create_opens_the_same_page(self):
        # #182: Daily log is the seventh kind in New page, and Home's capsule
        # has Today's log. Picked, it hides Title, Topic and Start from, and
        # Create page goes where Today does: today's log, in Inbox, made the
        # first time only, never one in the topic chosen (which may be a
        # lab mate's, where _daily_page would never find it again).
        tab = self.topic("Ephys")
        self.new_page(self.c, starter="blank", tab_id=tab, title="Recordings")
        html = self.html(f"/notebook?tab={tab}")
        self.assertIn('name="kind" value="daily"', html)
        self.assertIn('data-today-url="/notebook/today"', html)
        self.assertEqual(html.count('data-not-kind="daily"'), 3)
        self.assertIn('<span class="nb-home-mark" data-kind="daily">', self.html("/notebook"))
        js = (Path(__file__).resolve().parents[1] / "app/static/notebook-page.js").read_text(encoding="utf-8")
        self.assertIn("if (kind === 'daily') { go(newForm.dataset.todayUrl); return; }", js)

        first = self.c.get("/notebook/today").headers["Location"]
        second = self.c.get("/notebook/today").headers["Location"]
        self.assertEqual(first, second)
        page = int(first.split("page=")[1])
        self.assertEqual(one("select count(*) from notebook_page_info i join notebook_pages p on p.id=i.page_id_fk "
                             "join notebook_tabs t on t.id=p.tab_id_fk where t.owner_username=? and i.kind='daily'", self.user), 1)
        self.assertEqual(one("select t.title from notebook_pages p join notebook_tabs t on t.id=p.tab_id_fk where p.id=?", page), "Inbox")

    def test_a_topic_page_shows_its_topics_and_its_pages_newest_by_name_or_in_order(self):
        tab = self.topic("Cards")
        inside = self.topic("Inside", parent_id=tab)
        first = self.new_page(self.c, starter="blank", tab_id=tab, title="Zebra")
        second = self.new_page(self.c, starter="blank", tab_id=tab, title="Aardvark")
        self.save(self.c, first, body="Zebra finch song\n")
        html = self.html(f"/notebook?tab={tab}")
        self.assertIn('id="nb-topic"', html)
        self.assertIn(f'data-drop-topic="{inside}"', html)
        self.assertIn("Zebra finch song", html)
        cards = lambda h: [int(x.split('"')[0]) for x in h.split('<article class="nb-card" data-page-id="')[1:]]
        self.assertEqual(cards(html), [first, second])                       # last edited first
        self.assertEqual(cards(self.html(f"/notebook?tab={tab}&sort=name")), [second, first])
        self.assertEqual(cards(self.html(f"/notebook?tab={tab}&sort=order")), [first, second])
        # Opening a topic opens no page.
        self.assertNotIn('id="editor-mount"', html)

    def test_favourites_are_ones_own_and_listed_at_the_top_and_on_the_home(self):
        a = self.new_page(self.c, starter="blank", title=uniq("Starred"))
        b = self.new_page(self.c, starter="blank", title=uniq("Also"))
        for page in (a, b):
            self.assertTrue(self.post_json(self.c, f"/notebook/api/pages/{page}/favorite", {"on": True}).get_json()["favorite"])
        self.post_json(self.c, f"/notebook/api/pages/{a}/favorite", {"on": True})          # twice: once
        self.assertEqual(count("notebook_favorites", "username=?", self.user), 2)
        home = self.html()
        side = home.split('id="nb-favorite-list"')[1].split("</ul>")[0]
        self.assertLess(side.index(f'data-page-id="{a}"'), side.index(f'data-page-id="{b}"'))
        self.assertIn('id="nb-home"', home)
        self.post_json(self.c, f"/notebook/api/favorites/{b}/place", {"before_id": a})
        side = self.html().split('id="nb-favorite-list"')[1].split("</ul>")[0]
        self.assertLess(side.index(f'data-page-id="{b}"'), side.index(f'data-page-id="{a}"'))
        self.assertTrue(self.c.get(f"/notebook/api/pages/{a}").get_json()["page"]["favorite"])
        # Off again; and a page one may not open cannot be starred.
        self.post_json(self.c, f"/notebook/api/pages/{b}/favorite", {"on": False})
        self.assertEqual(count("notebook_favorites", "username=?", self.user), 1)
        private = self.new_page(self.m, starter="blank")
        self.assertEqual(self.post_json(self.c, f"/notebook/api/pages/{private}/favorite", {"on": True}).status_code, 404)
        # Deleting the page takes its star with it.
        tab = one("select tab_id_fk from notebook_pages where id=?", a)
        self.c.post(f"/notebook/tabs/{tab}/delete")
        self.assertEqual(count("notebook_favorites", "username=?", self.user), 0)

    def test_a_star_on_a_shared_page_goes_when_the_sharing_does(self):
        page = self.new_page(self.m, starter="blank", title=uniq("Lab page"))
        self.share(self.m, page, self.user, "view")
        self.post_json(self.c, f"/notebook/api/pages/{page}/favorite", {"on": True})
        self.assertIn(f'data-page-id="{page}"', self.html().split('id="nb-favorite-list"')[1].split("</ul>")[0])
        from app.db import SessionLocal
        from app.models import NotebookShare
        with SessionLocal() as s:
            s.query(NotebookShare).filter_by(page_id_fk=page, username=self.user).delete()
            s.commit()
        self.assertNotIn(f'data-page-id="{page}"', self.html().split('id="nb-favorite-list"')[1].split("</ul>")[0])

    def test_the_home_lists_recent_pages_and_the_topics(self):
        tab = self.topic("Home topic")
        page = self.new_page(self.c, starter="blank", tab_id=tab, title=uniq("Recent"))
        home = self.html()
        recent = home.split("Recently edited")[1]
        self.assertIn(f'data-page-id="{page}"', recent)
        self.assertIn(f'href="/notebook?tab={tab}"', recent)
