"""A paper's PDF, read (app/paper_files.py): its words page by page, and
Reading's search and the notebook's search finding a sentence in them."""
from __future__ import annotations

import io
import json

from tests.base import client_for, count, make_user, uniq  # first: points the app at a test database
from tests.test_notebook import Notebook  # noqa: E402
from app import paper_files, uploads  # noqa: E402
from app.db import SessionLocal  # noqa: E402


def make_pdf(pages: list[list[str]], drawn: bool = False) -> bytes:
    """A PDF whose pages carry these lines of text (Helvetica), or, with
    `drawn`, pictures only: a filled box a page, as a scan has no words."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "",
               "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for lines in pages:
        if drawn:
            stream = "0.5 g 72 72 450 650 re f"
        else:
            esc = [line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for line in lines]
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


class PaperText(Notebook):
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
        m = client_for(make_user())
        saved = uploads.save_bytes("old.pdf", make_pdf(PAPER))
        page = self.new_page(m, kind="reading", title=uniq("From before"))
        self.save(m, page, properties=json.dumps([{"key": "pdf", "value": "/static/" + saved}]))
        self.assertEqual(self.texts("/static/" + saved), {})
        self.assertEqual(self.found(m, "isoflurane").get(page), None)
        m.get("/notebook/api/reading")
        self.assertEqual(self.found(m, "isoflurane")[page]["page"], 3)
        # A note opened reads its own as well.
        saved = uploads.save_bytes("older.pdf", make_pdf(PAPER + [filler()]))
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
