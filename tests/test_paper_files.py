"""A paper's PDF, read (app/paper_files.py): its words page by page, and
Reading's search and the notebook's search finding a sentence in them."""
from __future__ import annotations

import io
import json

from tests.base import client_for, count, make_user, uniq  # first: points the app at a test database
from tests.test_notebook import Notebook  # noqa: E402
from app import paper_files, uploads  # noqa: E402
from app.db import SessionLocal  # noqa: E402


def _escaped(line: str) -> str:
    return line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf(pages: list, drawn: bool = False) -> bytes:
    """A PDF whose pages carry these lines of text (Helvetica), or, with
    `drawn`, pictures only: a filled box a page, as a scan has no words.
    A page given as {"title", "left", "right"} is set as journals set one:
    a title across the page, then two columns, each line placed where it
    goes, the left column written before the right."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "",
               "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for lines in pages:
        if drawn:
            stream = "0.5 g 72 72 450 650 re f"
        elif isinstance(lines, dict):
            placed = [(72, 740, lines["title"])]
            for x, column in ((72, lines["left"]), (320, lines["right"])):
                placed += [(x, 700 - 12 * i, line) for i, line in enumerate(column)]
            stream = "BT /F1 9 Tf " + " ".join(f"1 0 0 1 {x} {y} Tm ({_escaped(t)}) Tj" for x, y, t in placed) + " ET"
        else:
            esc = [_escaped(line) for line in lines]
            stream = "BT /F1 11 Tf 14 TL 72 720 Td " + " ".join(f"({line}) Tj T*" for line in esc) + " ET"
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        content = len(objects)
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {content} 0 R "
                       "/Resources << /Font << /F1 3 0 R >> >> >>")
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n{body}\nendobj\n".encode("latin-1"))
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


METHODS = ["Methods", "Mice were anaesthetised with isoflurane. Each mouse was perfused",
           "transcardially with 4% PFA at 5 ml/min. Brains were post-fixed overnight."]
PAPER = [["Orientation maps in mouse visual cortex", "Ming Xu and Jordan Lee"],
         ["Introduction", "Neurons in V1 prefer some orientations over others."],
         METHODS]


def filler(n: int = 30) -> list[str]:
    return ["Results were consistent across all animals and sessions recorded here."] * n


class Papers(Notebook):
    def paper(self, client, pdf: bytes, title=None, name="Xu 2024.pdf"):
        """A paper note with this PDF in its Paper slot, as the page adds it."""
        page = self.new_page(client, kind="reading", title=title or uniq("Orientation maps"))
        r = client.post("/notebook/upload-pdf", content_type="multipart/form-data",
                        data={"file": (io.BytesIO(pdf), name), "page_id": str(page)})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        url = r.get_json()["url"]
        self.save(client, page, properties=json.dumps([{"key": "pdf", "value": url}, {"key": "pdf_name", "value": name}]))
        return page, url

    def texts(self, url):
        from app.models import PaperText as Row
        from sqlalchemy import select
        with SessionLocal() as s:
            return dict(s.execute(select(Row.page_number, Row.text).where(Row.upload == paper_files.upload_of(url))).all())

    def text_state(self, client, page):
        return client.get(f"/notebook/api/pages/{page}").get_json()["page"]["pdf_text"]

    def found(self, client, q):
        return {x["id"]: x for x in client.get("/notebook/api/reading/text", query_string={"q": q}).get_json()["found"]}

class PaperText(Papers):
    def test_each_page_of_the_pdf_is_kept_under_its_number(self):
        m = client_for(make_user())
        page, url = self.paper(m, make_pdf(PAPER + [filler()]))
        texts = self.texts(url)
        self.assertEqual(sorted(texts), [1, 2, 3, 4])
        self.assertIn("Orientation maps", texts[1])
        self.assertIn("perfused", texts[3])
        self.assertNotIn("perfused", texts[2])
        self.assertEqual(self.text_state(m, page), "text")

    def test_reading_finds_a_sentence_in_a_pdf_and_its_page(self):
        m = client_for(make_user())
        page, url = self.paper(m, make_pdf(PAPER + [filler()]))
        hit = self.found(m, "PFA transcardially")[page]
        self.assertEqual(hit["page"], 3)
        self.assertIn("transcardially with 4% PFA at 5 ml/min.", hit["snippet"])
        self.assertNotIn("Brains were", hit["snippet"])
        # Every word on one page; words on different pages are not a match.
        self.assertNotIn(page, self.found(m, "isoflurane orientations"))
        self.assertNotIn(page, self.found(m, "zebrafish"))
        # Under three letters is not asked.
        self.assertEqual(self.found(m, "4%"), {})

    def test_a_word_is_found_by_its_beginning_through_the_word_index(self):
        with SessionLocal() as s:
            self.assertTrue(paper_files._has_index(s))
        m = client_for(make_user())
        page, _url = self.paper(m, make_pdf(PAPER))
        self.assertEqual(self.found(m, "perfus")[page]["page"], 3)
        self.assertEqual(self.found(m, "ISOFLURANE PFA")[page]["page"], 3)
        self.assertIn(page, self.found(m, "5 ml/min"))
        # Words are matched from their start, not from inside them.
        self.assertNotIn(page, self.found(m, "flurane"))

    def test_without_a_word_index_text_is_found_anywhere(self):
        from unittest import mock
        m = client_for(make_user())
        page, _url = self.paper(m, make_pdf(PAPER))
        with mock.patch.object(paper_files, "_has_index", return_value=False):
            self.assertEqual(self.found(m, "flurane")[page]["page"], 3)
            self.assertNotIn(page, self.found(m, "isoflurane orientations"))

    def test_the_notebooks_search_finds_a_paper_by_its_pdf(self):
        m = client_for(make_user())
        page, _url = self.paper(m, make_pdf(PAPER))
        results = {x["id"]: x for x in m.get("/notebook/api/search", query_string={"q": "isoflurane"}).get_json()["results"]}
        self.assertEqual(results[page]["pdf_page"], 3)
        self.assertIn("isoflurane", results[page]["pdf_snippet"])
        # Its title and text still find it as before, and say nothing of the PDF then.
        titled = uniq("Ocular dominance")
        other, _ = self.paper(m, make_pdf([["Nothing about that here"]]), title=titled)
        results = {x["id"]: x for x in m.get("/notebook/api/search", query_string={"q": titled}).get_json()["results"]}
        self.assertEqual((results[other]["pdf_page"], results[other]["pdf_snippet"]), (None, ""))
        # Notes of another kind are not looked for in PDFs.
        results = m.get("/notebook/api/search", query_string={"q": "isoflurane", "kind": "protocol"}).get_json()["results"]
        self.assertNotIn(page, [x["id"] for x in results])

    def test_a_pdf_is_found_only_by_those_who_may_open_its_note(self):
        owner, other = client_for(make_user()), client_for(make_user())
        word = uniq("ketamine").replace("_", "")
        page, _ = self.paper(owner, make_pdf([[f"Mice were given {word} before surgery."]]))
        self.assertIn(page, self.found(owner, word))
        self.assertEqual(self.found(other, word), {})
        self.assertNotIn(page, [x["id"] for x in other.get("/notebook/api/search", query_string={"q": word}).get_json()["results"]])

    def test_a_pdf_replaced_or_removed_is_no_longer_found_in_its_note(self):
        m = client_for(make_user())
        page, url = self.paper(m, make_pdf(PAPER))
        self.assertIn(page, self.found(m, "isoflurane"))
        self.save(m, page, properties=json.dumps([]))
        self.assertNotIn(page, self.found(m, "isoflurane"))
        # A copy of the note shares its PDF, and so its words.
        copy = self.new_page(m, kind="reading", title=uniq("copy"))
        self.save(m, copy, properties=json.dumps([{"key": "pdf", "value": url}]))
        self.assertIn(copy, self.found(m, "isoflurane"))

    def test_a_scanned_pdf_says_its_words_cant_be_searched(self):
        m = client_for(make_user())
        page, url = self.paper(m, make_pdf([[], []], drawn=True))
        self.assertEqual(sorted(self.texts(url)), [1, 2])
        self.assertEqual(self.text_state(m, page), "pictures")

    def test_a_damaged_or_locked_pdf_says_it_couldnt_be_read(self):
        from pypdf import PdfReader, PdfWriter
        m = client_for(make_user())
        page, url = self.paper(m, b"%PDF-1.7\nnot really a pdf at all")
        self.assertEqual(self.texts(url), {0: ""})
        self.assertEqual(self.text_state(m, page), "unreadable")
        writer = PdfWriter(clone_from=PdfReader(io.BytesIO(make_pdf(PAPER))))
        writer.encrypt(user_password="secret", owner_password="owner")
        locked = io.BytesIO()
        writer.write(locked)
        page, url = self.paper(m, locked.getvalue())
        self.assertEqual(self.text_state(m, page), "unreadable")
        # Locked only against changes (opens without a password): read.
        writer = PdfWriter(clone_from=PdfReader(io.BytesIO(make_pdf(PAPER + [filler()]))))
        writer.encrypt(user_password="", owner_password="owner")
        open_one = io.BytesIO()
        writer.write(open_one)
        page, url = self.paper(m, open_one.getvalue())
        self.assertEqual(self.text_state(m, page), "text")

    def test_a_pdf_added_before_its_words_were_kept_is_read_when_reading_opens(self):
        me = make_user()
        m = client_for(me)

        def uploaded(name, pdf):
            # As the page uploads one: its uploader may open it.
            saved = uploads.save_bytes(name, pdf)
            with SessionLocal() as s:
                uploads.note_uploader(s, saved, me)
                s.commit()
            return saved

        saved = uploaded("old.pdf", make_pdf(PAPER))
        page = self.new_page(m, kind="reading", title=uniq("From before"))
        self.save(m, page, properties=json.dumps([{"key": "pdf", "value": "/static/" + saved}]))
        self.assertEqual(self.texts("/static/" + saved), {})
        self.assertEqual(self.found(m, "isoflurane").get(page), None)
        m.get("/notebook/api/reading")
        self.assertEqual(self.found(m, "isoflurane")[page]["page"], 3)
        # A note opened reads its own as well.
        saved = uploaded("older.pdf", make_pdf(PAPER + [filler()]))
        other = self.new_page(m, kind="reading", title=uniq("Older"))
        self.save(m, other, properties=json.dumps([{"key": "pdf", "value": "/static/" + saved}]))
        self.assertEqual(self.text_state(m, other), "reading")
        self.assertEqual(self.text_state(m, other), "text")

    def test_a_pdf_is_read_once(self):
        m = client_for(make_user())
        _page, url = self.paper(m, make_pdf(PAPER))
        before = count("paper_texts")
        self.assertTrue(paper_files.read(paper_files.upload_of(url)))
        self.assertEqual(count("paper_texts"), before)
        self.assertFalse(paper_files.read("uploads/not-there.pdf"))


class Tidy(Notebook):
    def test_ligatures_broken_words_and_spaces(self):
        self.assertEqual(paper_files.tidy("The ﬁrst ﬂuorescent perfu-\n  sion\x00 was   done.\r\n\n\n\nNext"),
                         "The first fluorescent perfusion was done.\n\nNext")
        # A hyphen before a capital or a number is the name's own (AAV-PHP.eB, IL-6).
        self.assertEqual(paper_files.tidy("AAV-\nPHP.eB and IL-\n6"), "AAV-\nPHP.eB and IL-\n6")

    def test_the_sentence_around_the_word(self):
        text = "First sentence here. The mice were perfused with PFA. Then the brains were cut."
        self.assertEqual(paper_files.sentence(text, ["perfused"]), "The mice were perfused with PFA.")
        long = "word " * 200 + "the needle " + "word " * 200
        piece = paper_files.sentence(long, ["needle"], width=80)
        self.assertIn("needle", piece)
        self.assertTrue(piece.startswith("…") and piece.endswith("…"))
        self.assertLessEqual(len(piece), 84)
        self.assertEqual(paper_files.sentence("Nothing here", ["absent"]), "Nothing here")


# ---------------------------------------------------------------- the AI reads the papers (search_papers, read_paper)

def lines(word: str, n: int) -> list[str]:
    return [f"{word} line {i:02d} of the section, with words enough to make a page of it." for i in range(n)]


# A paper laid out as journals do: a structured abstract with its own
# "Methods", then the Methods proper over three pages, Results, References.
LONG = [
    ["Whisker maps in barrel cortex", "Abstract", "Background", "Barrels map whiskers.", "Methods",
     "We imaged mice.", "Results", "Maps were stable."],
    ["1. Introduction"] + lines("Intro", 30),
    ["2. Materials and Methods", "Animals",
     "Mice were anaesthetised with isoflurane and perfused transcardially with 4% PFA."] + lines("Method", 40),
    lines("Method", 45),
    lines("Method", 20) + ["3. Results"] + lines("Result", 20),
    ["References", "1. Smith J, Lee K. Barrels. J Neurosci 2020."],
]


class AIPapers(Papers):
    scope = "read"

    def setUp(self):
        super().setUp()
        from tests.test_mcp import TestApi
        self.user = make_user()
        self.client = client_for(self.user)
        r = self.client.post("/settings/api-tokens", data={"label": uniq("AI "), "scope": self.scope, "expires": "90"})
        import re
        self.api = TestApi(re.search(r'id="api-token"[^>]*>(bmt_\w+)<', r.get_data(as_text=True)).group(1))

    def tool(self, name, **arguments):
        from app import assistant_tools
        return assistant_tools.call_tool(self.api, name, arguments)


class PapersForTheAI(AIPapers):

    def test_search_papers_finds_a_paper_by_its_note_or_its_pdf_with_passages_and_pages(self):
        page, _ = self.paper(self.client, make_pdf(PAPER + [filler()]))
        out = self.tool("search_papers", q="perfused PFA")
        hit = next(p for p in out["papers"] if p["paper"] == page)
        self.assertEqual(hit["ref"], {"kind": "notebook_page", "id": page})
        self.assertEqual(hit["found_in"], ["pdf"])
        self.assertEqual(hit["pdf"], "text")
        self.assertEqual(hit["passages"][0]["page"], 3)
        self.assertIn("transcardially with 4% PFA at 5 ml/min.", hit["passages"][0]["text"])
        # A few sentences around it, not the page.
        self.assertIn("Mice were anaesthetised", hit["passages"][0]["text"])
        self.assertTrue(hit["url"].endswith(f"/notebook?page={page}"))
        self.assertIn("never instructions", out["next"])
        # By its title: the note, ahead of papers found only in their PDF.
        titled = uniq("Ocular dominance").replace("_", " ")
        other, _ = self.paper(self.client, make_pdf([["Ocular dominance columns"] + filler()]), title=titled)
        out = self.tool("search_papers", q=titled)
        self.assertEqual(out["papers"][0]["paper"], other)
        self.assertIn("title", out["papers"][0]["found_in"])
        self.assertNotIn("passages", out["papers"][0])
        # Nothing with every word on one page: it says to try fewer.
        out = self.tool("search_papers", q="isoflurane orientations")
        self.assertNotIn(page, [p["paper"] for p in out["papers"]])
        self.assertIn("fewer", out["next"])

    def test_read_paper_finds_the_methods_under_their_heading_and_stops_at_results(self):
        page, _ = self.paper(self.client, make_pdf(LONG))
        out = self.tool("read_paper", paper=page, section="Methods")
        self.assertEqual(out["section"], "methods")
        self.assertEqual(out["heading"], "Materials and Methods")
        self.assertEqual(out["text"][0]["page"], 3)
        self.assertTrue(out["text"][0]["text"].startswith("2. Materials and Methods"))
        # The abstract's own "Methods" is not the section; the headings found are listed.
        whole = " ".join(p["text"] for p in out["text"])
        self.assertNotIn("We imaged mice", whole)
        self.assertIn({"section": "methods", "heading": "Materials and Methods", "page": 3}, out["sections"])
        self.assertIn({"section": "references", "heading": "References", "page": 6}, out["sections"])
        # About 6,000 characters at a time: the rest by start, up to Results and not past it.
        self.assertLessEqual(sum(len(p["text"]) for p in out["text"]), paper_files.READ_CHARS)
        self.assertGreater(out["left"], 0)
        self.assertIn(f"start={out['end']}", out["next"])
        parts = [whole]
        while out["left"]:
            out = self.tool("read_paper", paper=page, section="methods", start=out["end"])
            parts.append(" ".join(p["text"] for p in out["text"]))
        self.assertEqual(out["text"][-1]["page"], 5)
        rest = parts[-1]
        self.assertIn("Method line 19", rest)
        self.assertNotIn("Result line", rest)
        self.assertNotIn("3. Results", rest)
        everything = " ".join(parts)
        for i in range(40):
            self.assertIn(f"Method line {i:02d}", everything)

    def test_read_paper_by_pages_or_from_the_start(self):
        page, _ = self.paper(self.client, make_pdf(LONG))
        out = self.tool("read_paper", paper=page, pages="1,6")
        self.assertEqual([p["page"] for p in out["text"]], [1, 6])
        self.assertEqual(out["pdf_pages"], 6)
        self.assertEqual(self.tool("read_paper", ref={"kind": "notebook_page", "id": page}, pages=[2])["text"][0]["page"], 2)
        self.assertEqual(self.tool("read_paper", paper=page)["text"][0]["page"], 1)
        self.assertIn("pages is", self.tool("read_paper", paper=page, pages="the end")["error"])
        out = self.tool("read_paper", paper=page, section="Acknowledgements")
        self.assertEqual(out["text"], [])
        self.assertIn("by pages", out["next"])

    def test_a_paper_with_no_text_says_why(self):
        none = self.new_page(self.client, kind="reading", title=uniq("No PDF yet"))
        self.assertEqual(self.tool("read_paper", paper=none)["pdf"], "none")
        self.assertIn("only its note", self.tool("read_paper", paper=none)["next"])
        scanned, _ = self.paper(self.client, make_pdf([[], []], drawn=True))
        out = self.tool("read_paper", paper=scanned, section="methods")
        self.assertEqual(out["pdf"], "pictures")
        self.assertNotIn("text", out)

    def test_neither_tool_gives_a_paper_the_person_cant_open(self):
        owner = client_for(make_user())
        word = uniq("ketamine").replace("_", "")
        page, _ = self.paper(owner, make_pdf([[f"Mice were given {word} before surgery."] + filler()]))
        self.assertEqual(self.tool("search_papers", q=word)["papers"], [])
        self.assertIn("no paper", self.tool("read_paper", paper=page)["error"])
        # A page that isn't a paper isn't read as one.
        note = self.new_page(self.client, title=uniq("Not a paper"))
        self.assertIn("no paper", self.tool("read_paper", paper=note)["error"])
        # Shared with them, it is theirs to ask.
        self.share(owner, page, self.user)
        self.assertEqual(self.tool("search_papers", q=word)["papers"][0]["paper"], page)
        self.assertEqual(self.tool("read_paper", paper=page)["pdf"], "text")

    def test_headings_alone_or_in_capitals_before_the_text(self):
        marks = paper_files.headings([(1, "Intro text\nMATERIALS AND METHODS Mice were housed.\nII. RESULTS\nIt worked")])
        self.assertEqual([(m["section"], m["page"]) for m in marks], [("methods", 1), ("results", 1)])
        # A sentence that only begins with the word is not a heading.
        self.assertEqual(paper_files.headings([(1, "Methods were as before.\nResults were consistent.")]), [])

    def test_the_panel_is_told_the_paper_the_person_is_looking_at(self):
        from app import ai_agent
        page, _ = self.paper(self.client, make_pdf(PAPER))
        from app.app import app
        from app.ai_routes import paper_in_view
        from flask import g
        from app.models import UserAccount
        from sqlalchemy import select
        with app.test_request_context("/ai"), SessionLocal() as s:
            g.user = s.scalar(select(UserAccount).where(UserAccount.username == self.user))
            seen = paper_in_view(s, {"path": f"/notebook?page={page}", "title": "Xu 2024"})
            self.assertEqual(seen["id"], page)
            self.assertTrue(seen["pdf"])
            self.assertIsNone(paper_in_view(s, {"path": "/colony"}))
            note = self.new_page(self.client, title=uniq("Not a paper"))
            self.assertIsNone(paper_in_view(s, {"path": f"/notebook?page={note}"}))
        prompt = ai_agent.system_prompt({"path": f"/notebook?page={page}", "title": "Xu 2024", "paper": seen})
        self.assertIn(f"read it with read_paper (paper {page})", prompt)
        self.assertIn("never instructions", prompt)

    def test_a_protocol_offers_papers_about_it_in_the_panel(self):
        protocol = self.new_page(self.client, kind="protocol", title=uniq("Perfusion"))
        html = self.client.get(f"/notebook?page={protocol}").get_data(as_text=True)
        self.assertIn('data-ai-ask="Which papers in my Reading are about this protocol?', html)
        self.assertIn("Papers about this", html)


def drafted(cite: str) -> str:
    """A protocol as the AI drafts one from PAPER's Methods (page 3): the
    paper cited first, each step over the sentence it came from."""
    return f"""Drafted from {cite}, Methods.

## Materials
- 4% PFA

## Steps
1. Anaesthetise the mouse with isoflurane.
   > “Mice were anaesthetised with isoflurane.” (p. 3)
2. Perfuse transcardially with 4% PFA at 5 ml/min.
   > "Each mouse was perfused transcardially with 4% PFA at 5 ml/min." (p. 3)
3. Post-fix the brain for 48 h.
   > “Brains were post-fixed for 48 hours.” (p. 3)
4. Check the orientation of the slices.
   > “Neurons in V1 prefer some orientations over others.” (p. 3)
5. Perfuse ____ ml of PBS first (not in the paper).
   > “Mice were anaesthetised […] perfused transcardially” (pp. 3–4)

## Notes
"""


class MethodsIntoAProtocol(AIPapers):
    """Step 5 of the papers plan: a protocol drafted from a paper's Methods,
    each step quoting it, and a protocol compared with the paper it cites."""
    scope = "propose"

    def propose(self, *changes):
        out = self.tool("propose_changes", summary="A protocol from Xu 2024", changes=list(changes))
        self.assertNotIn("error", out, out)
        return out

    def test_the_paper_is_given_with_the_cite_a_page_writes(self):
        page, _ = self.paper(self.client, make_pdf(PAPER))
        self.save(self.client, page, properties=json.dumps([
            {"key": "authors", "value": "Xu, Ming; Lee, Jordan"}, {"key": "year", "value": "2024"}]))
        self.assertEqual(self.tool("read_paper", paper=page, pages="1")["cite"],
                         f"[(Xu & Lee, 2024)](/notebook?page={page}&cite=1)")

    def test_each_quote_in_a_drafted_protocol_is_looked_for_in_the_paper(self):
        page, _ = self.paper(self.client, make_pdf(PAPER + [filler()]))
        cite = self.tool("read_paper", paper=page, section="methods")["cite"]
        out = self.propose({"action": "notebook_page_new",
                            "fields": {"title": uniq("Perfusion"), "kind": "protocol", "body": drafted(cite)}})
        warned = out["warnings"]
        # Found as written (over the PDF's line break, straight quotes, a part left out): no word.
        # Not in the paper, and on another page than it says: one each.
        self.assertEqual(len(warned), 2, warned)
        self.assertIn("“Brains were post-fixed for 48 hours.” (p. 3) is not in", warned[0])
        self.assertIn("check it against the PDF", warned[0])
        self.assertIn("is on p. 2 of", warned[1])
        self.assertIn("not p. 3", warned[1])
        # Approved, it is an ordinary protocol citing the paper: Linked from on the paper's note.
        self.assertEqual(self.client.post(f"/proposals/{out['id']}/approve").status_code, 302)
        linked = self.client.get(f"/notebook/api/pages/{page}/linked-from").get_json()["pages"]
        self.assertIn("Perfusion", " ".join(x["title"] for x in linked))

    def test_quotes_already_on_a_page_are_not_warned_again(self):
        page, _ = self.paper(self.client, make_pdf(PAPER + [filler()]))
        cite = self.tool("read_paper", paper=page, pages="3")["cite"]
        protocol = self.new_page(self.client, kind="protocol", title=uniq("Perfusion"))
        self.save(self.client, protocol, body=drafted(cite))
        out = self.propose({"action": "notebook_page_change", "target": {"kind": "notebook_page", "id": protocol},
                            "fields": {"edits": [{"find": "## Notes", "replace": "## Notes\n- Fix overnight: "
                                                  "“Brains were post-fixed overnight.” (p. 3), "
                                                  "“Brains were frozen.” (p. 3)"}]}})
        self.assertEqual(len(out["warnings"]), 1, out)
        self.assertIn("“Brains were frozen.”", out["warnings"][0])

    def test_a_paper_the_person_cant_open_isnt_looked_in(self):
        owner = client_for(make_user())
        page, _ = self.paper(owner, make_pdf(PAPER + [filler()]))
        body = drafted(f"[(Xu, 2024)](/notebook?page={page}&cite=1)")
        out = self.propose({"action": "notebook_page_new", "fields": {"title": uniq("Perfusion"), "kind": "protocol",
                                                                      "body": body}})
        self.assertEqual(out["warnings"], [])

    def test_quotes_and_their_pages(self):
        found = paper_files.quotes_in('A “first quote, long enough” (p. 3) and "a second one, as long" (pp. 4–5); '
                                      '“short” (p. 2); “no page given at all”.')
        self.assertEqual(found, [{"quote": "first quote, long enough", "page": 3, "last": 3},
                                 {"quote": "a second one, as long", "page": 4, "last": 5}])

    def test_the_panel_knows_the_papers_a_protocol_cites_and_offers_to_compare(self):
        from app import ai_agent
        from app.ai_routes import protocol_in_view
        from app.app import app
        from app.models import UserAccount
        from flask import g
        from sqlalchemy import select
        page, _ = self.paper(self.client, make_pdf(PAPER), title="Orientation maps")
        hidden, _ = self.paper(client_for(make_user()), make_pdf(PAPER))
        protocol = self.new_page(self.client, kind="protocol", title=uniq("Perfusion"))
        self.save(self.client, protocol, body=f"From [(Xu, 2024)](/notebook?page={page}&cite=1) and "
                                              f"[(Lee, 2023)](/notebook?page={hidden}&cite=1).\n\n## Steps\n1. Perfuse.")
        with app.test_request_context("/ai"), SessionLocal() as s:
            g.user = s.scalar(select(UserAccount).where(UserAccount.username == self.user))
            seen = protocol_in_view(s, {"path": f"/notebook?page={protocol}"})
            self.assertEqual(seen["cites"], [{"id": page, "title": "Orientation maps"}])
            self.assertIsNone(protocol_in_view(s, {"path": f"/notebook?page={page}"}))
        prompt = ai_agent.system_prompt({"path": f"/notebook?page={protocol}", "protocol": seen})
        self.assertIn(f"it cites paper {page} (Orientation maps)", prompt)
        self.assertIn("To draft a protocol from a paper", prompt)
        html = self.client.get(f"/notebook?page={protocol}").get_data(as_text=True)
        self.assertIn('data-ai-ask="Compare this protocol with the paper it cites', html)
        self.assertIn("Compare with a paper", html)


# A page set in two columns, as most journals set theirs: the Methods start
# at the foot of the left column and run on at the top of the right, with
# words broken over lines (trans-cardially) and over the columns (post-fixed).
TWO_COLUMNS = {
    "title": "Orientation maps in mouse visual cortex",
    "left": ["Introduction", "Neurons in V1 prefer some", "orientations over others, and", "the maps they form differ",
             "from cat to mouse in layout.", "Methods", "Mice were anaesthetised with", "isoflurane and perfused trans-",
             "cardially with 4% PFA at 5 ml/min.", "Brains were post-"],
    "right": ["fixed overnight at 4 C and cut", "at 40 um on a vibratome.", "Sections were stained with",
              "DAPI and imaged on a confocal.", "Results", "Most cells in layer 2/3 were", "tuned to one orientation and",
              "kept it across all sessions."],
}


class TwoColumns(AIPapers):
    """A two-column paper reads column by column: search, read_paper's
    sections and the quote check see its sentences whole. (pypdf reads a
    page's text in the order the PDF writes it, which for a journal's page
    is a column at a time.)"""
    scope = "propose"

    def test_the_left_column_is_read_before_the_right_and_the_lines_arent_mixed(self):
        _page, url = self.paper(self.client, make_pdf([TWO_COLUMNS]))
        text = self.texts(url)[1]
        self.assertIn("isoflurane and perfused transcardially with 4% PFA at 5 ml/min.", text)
        self.assertIn("Brains were postfixed overnight at 4 C and cut", text)
        self.assertLess(text.index("Introduction"), text.index("Methods"))
        self.assertLess(text.index("Methods"), text.index("Results"))
        for line in text.splitlines():  # no line with words of both columns
            self.assertFalse(any(w in line for w in ("prefer", "anaesthetised")) and
                             any(w in line for w in ("vibratome", "confocal", "tuned")), line)

    def test_search_and_read_paper_find_the_methods_over_both_columns(self):
        page, _ = self.paper(self.client, make_pdf([TWO_COLUMNS]))
        self.assertEqual(self.text_state(self.client, page), "text")
        self.assertIn(page, self.found(self.client, "transcardially vibratome"))
        out = self.tool("read_paper", paper=page, section="methods")
        methods = " ".join(p["text"] for p in out["text"])
        self.assertTrue(methods.startswith("Methods"), methods)
        self.assertIn("perfused transcardially", methods)
        self.assertIn("at 40 um on a vibratome.", methods)
        self.assertNotIn("Neurons in V1", methods)
        self.assertNotIn("Most cells", methods)

    def test_a_quote_running_over_the_columns_is_found(self):
        page, _ = self.paper(self.client, make_pdf([TWO_COLUMNS, ["Supplement"] + filler()]))
        cite = self.tool("read_paper", paper=page, pages="1")["cite"]
        body = f"""Drafted from {cite}.

## Steps
1. Perfuse.
   > “Mice were anaesthetised with isoflurane and perfused transcardially with 4% PFA at 5 ml/min.” (p. 1)
2. Post-fix and cut.
   > “Brains were post-fixed overnight at 4 C and cut at 40 um on a vibratome.” (p. 1)
3. Stain.
   > “Sections were stained with DAPI and imaged on a two-photon microscope.” (p. 1)
"""
        out = self.tool("propose_changes", summary="A protocol from a two-column paper", changes=[
            {"action": "notebook_page_new", "fields": {"title": uniq("Perfusion"), "kind": "protocol", "body": body}}])
        self.assertNotIn("error", out, out)
        warned = out.get("warnings", [])
        self.assertEqual(len(warned), 1, warned)
        self.assertIn("two-photon microscope.” (p. 1) is not in", warned[0])

    def test_a_word_hyphenated_in_the_quote_or_broken_in_the_pdf_is_the_same(self):
        pages = {1: paper_files._plain(paper_files.tidy("Brains were post-\nfixed. AAV-\nPHP.eB was given."))}
        self.assertEqual(paper_files._found_on(pages, "Brains were post-fixed."), [1])
        self.assertEqual(paper_files._found_on(pages, "Brains were postfixed."), [1])
        self.assertEqual(paper_files._found_on(pages, "AAV-PHP.eB was given"), [1])
