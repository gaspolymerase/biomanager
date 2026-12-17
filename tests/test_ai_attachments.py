"""Photos and files with a message in the AI panel (app/ai_routes.py attach,
send): each kept as a capture of its person's, named with the words so the
model reads it with get_capture, and drawn again with the conversation."""
from __future__ import annotations

import io
import zipfile

from openpyxl import Workbook
from werkzeug.datastructures import FileStorage

from tests.base import execute, one
from tests.test_ai_panel import PanelBase, say
from tests.test_captures import PNG

from app import ai_agent as agent, captures
from app.app import app
from app.db import SessionLocal
from app.models import Capture


def docx(*paragraphs: str) -> bytes:
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="w"><w:body>{body}</w:body></w:document>')
    return out.getvalue()


def xlsx(rows) -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "Weights"
    for row in rows:
        sheet.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


class Attachments(PanelBase):
    def attach(self, client, name, body):
        return client.post("/ai/attachments", data={"file": (io.BytesIO(body), name)},
                           content_type="multipart/form-data")

    def test_a_photo_goes_with_the_words_and_comes_back_with_the_conversation(self):
        model = self.script(say("I see cage 88's card."))
        self.model(self.m)
        r = self.attach(self.m, "notebook.jpg", PNG)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        photo = r.get_json()["file"]
        self.assertTrue(photo["image"])
        self.assertEqual(photo["url"], f"/captures/{photo['id']}/file")
        self.assertEqual(one("select owner_username from captures where id=?", photo["id"]), self.member)
        conv = self.m.post("/ai/conversations").get_json()["conversation"]
        r = self.m.post(f"/ai/conversations/{conv['id']}/messages", json={"text": "update", "attachments": [photo["id"]]})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        # The model is told what is attached and how to read it.
        said = model.seen[0][-1]["content"]
        self.assertTrue(said.startswith("update\n\n[The person attached: "))
        self.assertIn(f"capture {photo['id']}, a photo (notebook.jpg)", said)
        self.assertIn("get_capture", said)
        # The page draws it with the words, as sent and when opened again.
        turn = self.m.get(f"/ai/conversations/{conv['id']}/events?since=0").get_json()["events"][0]
        self.assertEqual(turn["files"][0]["id"], photo["id"])
        shown = self.m.get(f"/ai/conversations/{conv['id']}").get_json()["conversation"]["messages"][0]
        self.assertEqual((shown["text"], shown["files"][0]["url"], shown["files"][0]["image"]),
                         ("update", photo["url"], True))
        self.assertEqual(self.m.get(photo["url"]).status_code, 200)
        self.assertEqual(self.o.get(photo["url"]).status_code, 404)      # nobody else's to see

    def test_files_alone_are_a_message_titled_by_them(self):
        model = self.script(say("Read it."))
        self.model(self.m)
        sheet = self.attach(self.m, "weights.csv", b"mouse,grams\n1043,21.5\n").get_json()["file"]
        self.assertFalse(sheet["image"])
        conv = self.m.post("/ai/conversations").get_json()["conversation"]
        r = self.m.post(f"/ai/conversations/{conv['id']}/messages", json={"text": "", "attachments": [sheet["id"]]})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertTrue(model.seen[0][-1]["content"].startswith("[The person attached: capture"))
        self.assertEqual(one("select title from ai_conversations where id=?", conv["id"]), "weights.csv")

    def test_only_your_own_captures_and_not_too_many(self):
        self.model(self.m)
        theirs = self.attach(self.o, "card.png", PNG).get_json()["file"]["id"]
        conv = self.m.post("/ai/conversations").get_json()["conversation"]
        r = self.m.post(f"/ai/conversations/{conv['id']}/messages", json={"text": "hi", "attachments": [theirs]})
        self.assertEqual(r.status_code, 400)
        self.assertIn(f"There is no capture {theirs} of yours", r.get_json()["error"])
        r = self.m.post(f"/ai/conversations/{conv['id']}/messages", json={"text": "hi", "attachments": list(range(11))})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(one("select count(*) from ai_messages where conversation_id_fk=?", conv["id"]), 0)
        self.assertEqual(self.attach(self.m, "setup.exe", b"MZ").status_code, 400)
        self.assertEqual(self.attach(self.m, "page.html", b"<script>").status_code, 400)
        self.assertEqual(self.m.post("/ai/attachments").status_code, 400)

    def test_a_text_only_model_is_told_it_can_t_see_the_photo(self):
        photo = self.attach(self.m, "card.png", PNG).get_json()["file"]["id"]
        with SessionLocal() as s:
            token_id, token = agent._make_token(s, one("select id from users where username=?", self.member), "x")
        self.addCleanup(execute, "delete from api_tokens where id=?", token_id)
        api = agent.ThreadApi(app, "http://localhost/", token)
        cid = self.m.post("/ai/conversations").get_json()["conversation"]["id"]
        result = agent._run_tool(api, cid, {"id": "c1", "name": "get_capture", "arguments": {"capture_id": photo}})
        self.assertNotIn("_content", result)
        self.assertIn("can't see photos", result["photo"])


class TheFilesItReads(PanelBase):
    def keep(self, name, body) -> Capture:
        upload = FileStorage(stream=io.BytesIO(body), filename=name)
        with SessionLocal() as s:
            c = captures.create(s, self.member, upload=upload)
            s.refresh(c)
            s.expunge(c)
            return c

    def test_a_spreadsheet_and_a_word_file_are_read_as_text(self):
        sheet = captures.for_assistant(self.keep("weights.xlsx", xlsx([["mouse", "grams"], [1043, 21.5]])))
        self.assertEqual(sheet["file_text"], "## Weights\nmouse\tgrams\n1043\t21.5")
        doc = captures.for_assistant(self.keep("notes.docx", docx("Weaned cage 88", "4 F &amp; 3 M")))
        self.assertEqual(doc["file_text"], "Weaned cage 88\n4 F & 3 M")

    def test_another_file_is_kept_and_the_assistant_told_it_can_t_read_it(self):
        pdf = self.keep("protocol.pdf", b"%PDF-1.7 ...")
        self.assertEqual(pdf.file_type, "application/pdf")
        got = captures.for_assistant(pdf)
        self.assertNotIn("file_text", got)
        self.assertIn("can't be read here", got["file_note"])
        broken = captures.for_assistant(self.keep("broken.xlsx", b"not a zip"))
        self.assertIn("couldn't be read", broken["file_note"])
