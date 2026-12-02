"""Already in the lab (GitHub #163, #167; app/already.py): a primer whose
sequence the lab has, a plasmid named as one it has, a paper whose DOI is
in the person's Reading. Said where it is typed and when it is saved,
never refused."""
from __future__ import annotations

import json
import random
from unittest import mock

from tests.base import AppTestCase, client_for, count, flashes, make_user, one, uniq
from tests import test_sheet_import as sheet_tests
from tests.test_api import Base as ApiBase
from tests.test_inventory import InventoryCase
from tests.test_notebook import Notebook

from app import actions, citations  # noqa: E402  (after tests.base sets up the test database)
from app.app import app
from app.primer_records import reverse_complement


def seq(n: int = 22) -> str:
    """A sequence no other test uses."""
    return "".join(random.choice("ACGT") for _ in range(n))


def warnings(response) -> list[str]:
    return [text for kind, text in flashes(response) if kind == "warning"]


class Primers(InventoryCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.key = cls.new_module(cls.a, "primers")

    def primer(self, client, sequence, name=None, key=None) -> tuple[int, str]:
        name = name or uniq("GFP-F ")
        return self.make_item(client, key or self.key, name, attr_sequence=sequence), name

    def lookup(self, client, q, **params):
        r = client.get(f"/inventory/{self.key}/same-sequence", query_string={"q": q, **params})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()["notes"]

    def test_the_line_under_sequence_names_the_same_primer_whatever_its_case_and_spaces(self):
        s = seq()
        pid, name = self.primer(self.m, s)
        number = one("select number from inventory_items where id=?", pid)
        spaced = "5'- " + " ".join(s[i:i + 3].lower() for i in range(0, len(s), 3)) + " -3'"
        notes = self.lookup(self.a, spaced)
        self.assertEqual(len(notes), 1)
        self.assertIn("Already in the lab:", notes[0])
        self.assertIn(f"#{number} {name}", notes[0])
        self.assertIn(f"open={pid}", notes[0])               # a link to it
        self.assertIn(self.member, notes[0])                  # whose
        # The record being edited isn't news; nor is too short a sequence, or another.
        self.assertEqual(self.lookup(self.a, s, id=str(pid)), [])
        self.assertEqual(self.lookup(self.a, s[:6]), [])
        self.assertEqual(self.lookup(self.a, seq()), [])

    def test_its_reverse_complement_is_said_apart(self):
        s = seq()
        _pid, name = self.primer(self.m, s)
        notes = self.lookup(self.m, reverse_complement(s))
        self.assertEqual(len(notes), 1)
        self.assertIn("reverse complement", notes[0])
        self.assertIn(name, notes[0])

    def test_a_primer_in_someone_else_s_own_database_is_not_named(self):
        r = self.o.post("/inventory/new", data={"preset": "primers", "label": uniq("My primers "), "audience": "me"})
        theirs = r.headers["Location"].split("?")[0].rsplit("/", 1)[1]
        s = seq()
        self.primer(self.o, s, key=theirs)
        self.assertEqual(self.lookup(self.m, s), [])
        self.assertTrue(self.o.get(f"/inventory/{self.key}/same-sequence", query_string={"q": s}).get_json()["notes"])

    def test_saving_says_it_once_with_a_link_and_still_saves(self):
        s = seq()
        first, name = self.primer(self.m, s)
        second = uniq("GFP-F again ")
        r = self.post(self.a, f"/inventory/{self.key}/items/save", data={"id": "", "name": second, "attr_sequence": s})
        self.assertTrue(any("Already in the lab:" in w and name in w for w in warnings(r)), warnings(r))
        self.assertIn(f"open={first}", r.get_data(as_text=True))
        self.assertTrue(one("select id from inventory_items where name=?", second))
        # The dialog's line showed it already: the save doesn't say it again.
        r = self.post(self.a, f"/inventory/{self.key}/items/save",
                      data={"id": "", "name": uniq("third "), "attr_sequence": s, "seen_sequence": s.lower()})
        self.assertFalse([w for w in warnings(r) if "Already in the lab" in w], warnings(r))

    def test_the_sheet_answers_a_changed_sequence_with_a_note_and_an_unchanged_one_without(self):
        s = seq()
        _first, name = self.primer(self.m, s)
        other, _n = self.primer(self.m, seq())
        r = self.autosave(self.m, f"/inventory/{self.key}/items/{other}/update", {"attr_sequence": s})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        notes = r.get_json()["notes"]
        self.assertEqual(len(notes), 1)
        self.assertIn(name, notes[0]["html"])
        self.assertIn("<a href=", notes[0]["html"])
        r = self.autosave(self.m, f"/inventory/{self.key}/items/{other}/update", {"name": uniq("renamed ")})
        self.assertNotIn("notes", r.get_json())

    def test_add_many_and_a_pair_say_it_but_not_of_each_other(self):
        s, f, rv = seq(), seq(), seq()
        _pid, name = self.primer(self.m, s)
        r = self.post(self.m, f"/inventory/{self.key}/items/save", data={"id": "", "names": "a\nb", "attr_sequence": s})
        said = [w for w in warnings(r) if "Already in the lab" in w]
        self.assertEqual(len(said), 1, warnings(r))
        self.assertIn(name, said[0])
        self.assertNotIn(";", said[0])                       # the one there before, not the two just made
        r = self.post(self.m, f"/inventory/{self.key}/items/pair", data={"name": uniq("pair "), "forward": f, "reverse": rv})
        self.assertFalse([w for w in warnings(r) if "Already in the lab" in w], warnings(r))
        r = self.post(self.m, f"/inventory/{self.key}/items/pair", data={"name": uniq("again "), "forward": f, "reverse": seq()})
        self.assertEqual(len([w for w in warnings(r) if "Already in the lab" in w]), 1, warnings(r))

    def test_the_assistant_s_proposal_warns_and_still_makes_it(self):
        s = seq()
        _pid, name = self.primer(self.m, s)
        out = actions.run(app, self.member, [{"action": "primer_new", "fields": {
            "database": self.key, "name": uniq("from notes "), "sequence": s}}])
        self.assertTrue(out.ok, [c.as_dict() for c in out.changes])
        said = " ".join(out.changes[0].warnings)
        self.assertIn("Already in the lab:", said)
        self.assertIn(name, said)
        self.assertNotIn("<a", said)                          # words, not HTML


class Plasmids(InventoryCase):
    def new_plasmid(self, client, name, **fields):
        return self.post(client, "/plasmids", data={"count": "1", "plasmid_id": "", "name": name, **fields})

    def test_a_new_plasmid_named_as_one_the_lab_has_is_made_and_said(self):
        name = uniq("pAAV-CAG-GFP ")
        self.new_plasmid(self.m, name)
        number = one("select plasmid_id from plasmids where name=?", name)
        r = self.new_plasmid(self.a, "  " + name.upper().replace(" ", "  "))
        said = [w for w in warnings(r) if "already has a plasmid named" in w]
        self.assertEqual(len(said), 1, warnings(r))
        self.assertIn(f"#{number} {name}", said[0])
        self.assertEqual(count("plasmids", "lower(name) like ?", name.lower().split()[0] + " %"), 2)
        second = one("select max(plasmid_id) from plasmids")
        # The dialog's line names both, but not the plasmid being edited.
        notes = self.a.get("/plasmids/same-name", query_string={"q": name}).get_json()["notes"]
        self.assertEqual(len(notes), 1)
        self.assertIn(f'/plasmid/{number}"', notes[0])
        self.assertIn(f'/plasmid/{second}"', notes[0])
        row_id = one("select id from plasmids where plasmid_id=?", number)
        notes = self.a.get("/plasmids/same-name", query_string={"q": name, "id": str(row_id)}).get_json()["notes"]
        self.assertNotIn(f'/plasmid/{number}"', notes[0])
        self.assertEqual(self.a.get("/plasmids/same-name", query_string={"q": uniq("pNew")}).get_json()["notes"], [])
        # Seen in the dialog: not said again.
        r = self.new_plasmid(self.a, name, seen_name=name)
        self.assertFalse([w for w in warnings(r) if "already has a plasmid named" in w], warnings(r))


class FromExcel(AppTestCase):
    upload = sheet_tests.Importing.upload
    chosen = staticmethod(sheet_tests.Importing.chosen)

    def test_primer_rows_already_in_the_lab_or_twice_in_the_file_are_named_in_the_preview(self):
        key = InventoryCase.new_module(self.a, "primers")
        s, again = seq(), seq()
        InventoryCase.make_item(self.a, key, uniq("there "), attr_sequence=s)
        data = (f"Name,Sequence\n{uniq('A ')},{s.lower()}\n{uniq('B ')},{again}\n{uniq('C ')},{again}\n"
                f"{uniq('D ')},{seq()}\n").encode()
        token, html = self.upload(self.a, f"inventory:{key}", "primers.csv", data)
        form = {**self.chosen(html), "sheet": "Sheet 1"}
        preview = self.a.post(f"/import-sheet/file/{token}/preview", data=form).get_data(as_text=True)
        self.assertEqual(preview.count("Already in the lab:"), 1)   # row 2, not the rows the preview made
        self.assertEqual(preview.count("earlier in this file"), 1)  # row 4
        self.assertIn("4 of 4 rows", preview)

    def test_plasmid_rows_named_as_one_the_lab_has_are_named_in_the_preview(self):
        name = uniq("pLenti-")
        self.post(self.a, "/plasmids", data={"count": "1", "plasmid_id": "", "name": name})
        twice = uniq("pTwice-")
        data = f"Plasmid #,Construct\n,{name}\n,{twice}\n,{twice}\n".encode()
        token, html = self.upload(self.a, "plasmids", "plasmids.csv", data)
        form = {**self.chosen(html), "sheet": "Sheet 1"}
        preview = self.a.post(f"/import-sheet/file/{token}/preview", data=form).get_data(as_text=True)
        self.assertEqual(preview.count("already has a plasmid named"), 1)
        self.assertEqual(preview.count("earlier in this file"), 1)


class Papers(Notebook):
    def paper(self, client, doi, title=None):
        return self.new_page(client, kind="reading", title=title or uniq("Paper "),
                             properties=[{"key": "doi", "value": doi}])

    def cite(self, text, page=None):
        with mock.patch.object(citations, "crossref", return_value={"title": "Looked up", "doi": text}):
            r = self.post_json(self.m, "/notebook/api/cite", {"text": text, "page": page})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()

    def test_a_doi_already_in_reading_is_named_when_it_is_looked_up(self):
        doi = f"10.1038/{uniq('Nature')}"
        title = uniq("Mine ")
        mine = self.paper(self.m, doi, title)
        got = self.cite(f"https://doi.org/{doi.upper()}")
        self.assertEqual(got["fields"]["title"], "Looked up")
        self.assertEqual(len(got["already"]), 1)
        self.assertIn("Already in your Reading:", got["already"][0])
        self.assertIn(title, got["already"][0])
        self.assertEqual(self.cite(doi, page=mine)["already"], [])        # filling that very page in
        self.assertEqual(self.cite(f"10.1038/{uniq('other')}")["already"], [])
        # Someone else's paper, not shared with them: not theirs to know of.
        doi2 = f"10.1126/{uniq('science')}"
        self.paper(client_for(make_user()), doi2)
        self.assertEqual(self.cite(doi2)["already"], [])


class ThroughTheApi(ApiBase):
    def test_a_script_hears_it_in_the_answer_s_warnings(self):
        key = InventoryCase.new_module(self.a, "primers")
        s = seq()
        self.make_item(self.a, key, uniq("there "), attr_sequence=s)
        r = self.call("post", f"/inventories/{key}/items", self.token(self.a),
                      json={"name": uniq("via api "), "fields": {"sequence": s}})
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        self.assertTrue(any("Already in the lab:" in w for w in r.get_json()["warnings"]), r.get_json())
        json.dumps(r.get_json())                              # plain words, nothing that isn't JSON

