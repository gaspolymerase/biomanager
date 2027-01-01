"""Who reaches what, at the edges: a joined device isn't a copy key, a
changed password ends the apps it made, the desktop's own server answers
only to its own address, a lab server doesn't call itself for a person's
model, a calendar colour stays a colour, a guest's feed ends with the pass,
and a file or an item someone may not open stays closed through a reading
note, a lab copy or an experiment step. Each with what still works."""
from __future__ import annotations

import io
import json

import re
import threading
import urllib.request
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

# tests.base first: it points the app at a throwaway database before app is imported.
from tests.base import AppTestCase, app, client_for, execute, location, make_user, one, uniq
from tests.test_paper_files import make_pdf
from app import ai_providers, guests, lab, lab_copy, paper_files, uploads  # noqa: E402
from biofamily_ai import providers as shared_providers  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from werkzeug.security import generate_password_hash  # noqa: E402

PASSWORD = "correct horse battery"


def with_password(username: str) -> str:
    execute("update users set password_hash=? where username=?", generate_password_hash(PASSWORD), username)
    return username


def members_keep_copies():
    with SessionLocal() as s:
        lab._set_flag(s, "members_keep_copies", True)
        s.commit()


class HandOver(AppTestCase):
    def test_a_joined_device_is_never_the_key_the_master_copy_goes_to(self):
        admin, member = make_user(uniq("adm"), role="admin"), with_password(make_user(uniq("mem")))
        members_keep_copies()
        token = app.test_client().post("/api/devices/join", json={"username": member, "password": PASSWORD,
                                                                  "platform": "mac"}).get_json()["token"]
        device_id = one("select id from lab_devices where user_id_fk=(select id from users where username=?) "
                        "and kind='app'", member)
        # The admin's computer's copy key has the same number as the member's device.
        execute("insert into lab_copy_keys (id, user_id_fk, label, key_hash, created_at, last_bytes, uses) "
                "values (?, (select id from users where username=?), 'Admin iMac', ?, ?, 0, 0)",
                device_id, admin, uniq("hash"), datetime.utcnow())
        execute("insert into app_settings (key, value) values ('devices:state', ?)",
                json.dumps({"phase": "asked", "key_id": device_id, "label": "Admin iMac"}))
        headers = {"Authorization": f"Bearer {token}"}
        c = app.test_client()
        self.assertEqual(c.post("/api/devices/handover/freeze", headers=headers, json={}).status_code, 409)
        self.assertEqual(c.post("/api/devices/handover/done", headers=headers,
                                json={"url": "https://elsewhere.example"}).status_code, 409)
        self.assertEqual(json.loads(one("select value from app_settings where key='devices:state'"))["phase"], "asked")
        hello = c.post("/api/devices/hello", headers=headers, json={}).get_json()
        self.assertFalse(hello["for_me"])


class APasswordEndsWhatItMade(AppTestCase):
    def join(self, username):
        r = app.test_client().post("/api/devices/join", json={"username": username, "password": PASSWORD,
                                                               "platform": "ios"})
        return r.get_json()["token"]

    def works(self, token) -> bool:
        return app.test_client().get("/api/devices/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200

    def test_an_admins_reset_ends_the_apps_and_tokens(self):
        member = with_password(make_user(uniq("mem")))
        token = self.join(member)
        execute("insert into api_tokens (user_id_fk, label, token_hash, hint, scope, kind, created_at, uses) "
                "values ((select id from users where username=?), 'Balance', ?, 'bmt_x', 'read', '', ?, 0)",
                member, uniq("hash"), datetime.utcnow())
        self.assertTrue(self.works(token))
        admin = client_for(make_user(uniq("adm"), role="admin"))
        admin.post(f"/admin/users/{one('select id from users where username=?', member)}/reset-password",
                   data={"new_password": "a-brand-new-pass-123"})
        self.assertFalse(self.works(token))
        self.assertIsNotNone(one("select revoked_at from api_tokens where label='Balance' and user_id_fk="
                                 "(select id from users where username=?)", member))

    def test_disabling_ends_them_for_good(self):
        member = with_password(make_user(uniq("mem")))
        token = self.join(member)
        admin = client_for(make_user(uniq("adm"), role="admin"))
        member_id = one("select id from users where username=?", member)
        admin.post(f"/admin/users/{member_id}/disable")
        admin.post(f"/admin/users/{member_id}/disable")
        self.assertEqual(one("select disabled from users where id=?", member_id) in (0, False), True)
        self.assertFalse(self.works(token))

    def test_changing_ones_own_ends_them_unless_kept(self):
        for keep in (False, True):
            member = with_password(make_user(uniq("mem")))
            token = self.join(member)
            form = {"action": "password", "current_password": PASSWORD, "new_password": "another-good-pass-456",
                    "confirm_password": "another-good-pass-456"}
            if not keep:
                form["end_apps"] = "1"
            client_for(member).post("/settings", data=form)
            self.assertEqual(self.works(token), keep)


class TheDesktopsOwnServer(AppTestCase):
    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(app.config, {"LOCAL_SETUP": True})
        patch.start()
        self.addCleanup(patch.stop)

    def test_answers_its_own_address_only(self):
        c = app.test_client()
        local = {"REMOTE_ADDR": "127.0.0.1"}
        for host in ("127.0.0.1:5466", "localhost:5466", "[::1]:5466"):
            self.assertEqual(c.get("/open-lab", headers={"Host": host}, environ_base=local).status_code, 200, host)
        for host in ("rebind.example:5466", "127.0.0.1.example:5466", "192.168.1.20:5466"):
            r = c.post("/start-new-lab", headers={"Host": host, "Origin": f"http://{host}",
                                                  "Sec-Fetch-Site": "same-origin"}, environ_base=local)
            self.assertEqual(r.status_code, 403, host)

    def test_what_comes_from_the_network_keeps_its_own_address(self):
        r = app.test_client().get("/open-lab", headers={"Host": "192.168.1.20:5470"},
                                  environ_base={"REMOTE_ADDR": "192.168.1.30", "biomanager.lan": "1"})
        self.assertNotEqual(r.status_code, 403)


class _Model(BaseHTTPRequestHandler):
    hits: list[str] = []

    def do_GET(self):
        _Model.hits.append(self.path)
        body = json.dumps({"data": [{"id": "qwen3"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class AModelOnTheServerItself(AppTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Model)
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}/v1"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        _Model.hits = []
        # Straight to the test's model server, whatever proxy this machine has.
        opener = mock.patch.object(shared_providers, "_opener",     # where every call to a model goes out
                                   urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                                               ai_providers._NoRedirect))
        opener.start()
        self.addCleanup(opener.stop)

    def save(self):
        return client_for(make_user(uniq("mem"))).post("/ai/settings", json={
            "provider": "local", "base_url": self.url, "model": "qwen3"}).get_json()

    def test_a_lab_server_doesnt_call_its_own_loopback_for_a_member(self):
        out = self.save()
        self.assertEqual(out["models"], [])
        self.assertIn("this server itself", out["message"])
        self.assertEqual(_Model.hits, [])
        for url in ("http://169.254.169.254/latest/", "http://[::1]:9/v1", "http://0.0.0.0:9/v1"):
            with self.assertRaises(urllib.error.URLError, msg=url):
                ai_providers._refuse_the_server_itself(url)
        ai_providers._refuse_the_server_itself("http://10.0.0.5:11434/v1")   # the lab's own network

    def test_the_desktop_calls_a_model_on_its_own_computer(self):
        with mock.patch.dict(app.config, {"LOCAL_SETUP": True}):
            out = self.save()
        self.assertEqual(out["models"], ["qwen3"])
        self.assertEqual(_Model.hits, ["/v1/models"])


class CalendarColours(AppTestCase):
    def test_a_colour_is_kept_only_as_a_colour(self):
        c = client_for(make_user(uniq("mem")))
        body = {"kind": "event", "title": uniq("Retreat"), "start": "2026-12-24T09:00", "end": "2026-12-24T10:00",
                "isAllday": False, "audience": "1"}
        bad = 'x"><b class="z'
        made = c.post("/calendar/items", json={**body, "backgroundColor": bad}).get_json()
        self.assertTrue(made["ok"])
        self.assertEqual(one("select color from calendar_events where title=?", body["title"]), "")
        made = c.post("/calendar/items", json={**body, "title": uniq("Retreat"), "backgroundColor": "#30b0c7"})
        self.assertEqual(made.get_json()["item"]["backgroundColor"], "#30b0c7")
        row_id = made.get_json()["item"]["raw"]["rowId"]
        c.post(f"/calendar/items/event-{row_id}", json={"backgroundColor": bad})
        self.assertEqual(one("select color from calendar_events where id=?", row_id), "")

    def test_the_page_paints_only_colours(self):
        with open("app/static/calendar-page.js", encoding="utf-8") as f:
            script = f.read()
        self.assertIn("safeColor(item.backgroundColor)", script)
        self.assertNotRegex(script, r"style=\"background:\$\{s\.color\}\"")


class AGuestsFeed(AppTestCase):
    def setUp(self):
        super().setUp()
        guests.guest_throttle.reset()

    def test_ends_with_the_pass(self):
        admin = client_for(make_user(uniq("adm"), role="admin"))
        r = admin.post("/admin/guests", data={"label": uniq("Visitor"), "days": "1"})
        code = re.search(r"[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}", r.get_data(as_text=True)).group(0)
        guest = app.test_client()
        guest.post("/guest", data={"code": code})
        url = guest.post("/calendar/phone-feed", json={"action": "create", "scope": "lab"}).get_json()["url"]
        path = "/calendar/feed/" + url.split("/calendar/feed/", 1)[1]
        self.assertEqual(app.test_client().get(path).status_code, 200)
        admin.post(f"/admin/guests/{one('select max(id) from guest_passes')}/end")
        self.assertEqual(app.test_client().get(path, headers={"X-BioManager-Entry": "internet"}).status_code, 404)


class FilesSomeoneMayNotOpen(AppTestCase):
    def setUp(self):
        super().setUp()
        lab_copy._member_files.clear()
        for patch in (mock.patch.object(paper_files, "BACKGROUND", False),
                      mock.patch.object(lab_copy, "uploads_dir", lambda: uploads.UPLOAD_DIR)):
            patch.start()
            self.addCleanup(patch.stop)

    def page(self, c, **body):
        return c.post("/notebook/api/pages/new", json=body).get_json()["page_id"]

    def test_a_reading_note_doesnt_read_someone_elses_pdf(self):
        a, b = make_user(uniq("a")), make_user(uniq("b"))
        ca, cb = client_for(a), client_for(b)
        word = uniq("zorbaflux").lower()
        pa = self.page(ca, kind="reading", title="A's paper")
        url = ca.post("/notebook/upload-pdf", content_type="multipart/form-data",
                      data={"file": (io.BytesIO(make_pdf([[f"Secret method {word} at 37C"]])), "x.pdf"),
                            "page_id": str(pa)}).get_json()["url"]
        props = json.dumps([{"key": "pdf", "value": url}])
        ca.post(f"/notebook/pages/{pa}/update", data={"properties": props})
        pb = self.page(cb, kind="reading", title="B's note")
        cb.post(f"/notebook/pages/{pb}/update", data={"properties": props})
        cb.get(f"/notebook/api/pages/{pb}")
        self.assertEqual(cb.get("/notebook/api/reading/text", query_string={"q": word}).get_json()["found"], [])
        found = ca.get("/notebook/api/reading/text", query_string={"q": word}).get_json()["found"]
        self.assertEqual([f["id"] for f in found], [pa])

    def test_a_copy_holds_only_files_its_member_may_open(self):
        members_keep_copies()
        a, b = make_user(uniq("a")), make_user(uniq("b"))
        ca, cb = client_for(a), client_for(b)
        urls = {}
        for who, c in (("a", ca), ("b", cb)):
            page = self.page(c, title=f"{who}'s page")
            url = c.post("/notebook/upload-pdf", content_type="multipart/form-data",
                         data={"file": (io.BytesIO(b"%PDF-1.4 " + who.encode()), "x.pdf"),
                               "page_id": str(page)}).get_json()["url"]
            c.post(f"/notebook/pages/{page}/update", data={"body": f"[file]({url})"})
            urls[who] = url
        pb = self.page(cb, title="B names A's file")
        cb.post(f"/notebook/pages/{pb}/update", data={"body": f"see {urls['a']}"})
        page = cb.post("/settings/lab-copies", data={"label": "laptop"}).get_data(as_text=True)
        key = re.search(r'id="lab-copy-key"[^>]*>(bmk_[a-z0-9]+)<', page).group(1)
        headers = {"Authorization": f"Bearer {key}"}
        listed = {f["path"] for f in app.test_client().get("/api/lab-copy/files", headers=headers).get_json()["files"]}
        a_name, b_name = (u.split("uploads/", 1)[1] for u in (urls["a"], urls["b"]))
        self.assertIn(b_name, listed)
        self.assertNotIn(a_name, listed)
        self.assertEqual(app.test_client().get(f"/api/lab-copy/files/{a_name}", headers=headers).status_code, 404)
        self.assertEqual(app.test_client().get(f"/api/lab-copy/files/{b_name}", headers=headers).status_code, 200)


class AStepsReagent(AppTestCase):
    def test_comes_only_from_a_database_its_person_may_open(self):
        sam, mal = make_user(uniq("sam")), make_user(uniq("mal"))
        S, M = client_for(sam), client_for(mal)
        label = uniq("SamPrivate")
        S.post("/inventory/new", data={"preset": "custom", "label": label, "audience": "me"})
        key = one("select key from inventory_modules where label=?", label)
        name = uniq("Secret clone")
        S.post(f"/inventory/{key}/items/save", data={"id": "", "name": name, "lot": "LOT-998"})
        item = one("select id from inventory_items where name=?", name)
        exp = int(location(M.post("/colony/experiments/create", data={"name": uniq("Exp ")})).rsplit("/", 1)[1])
        r = M.post(f"/colony/experiments/{exp}/steps/save",
                   json={"kind": "injection", "agent": "x", "days": "1", "reagent_id": str(item)})
        self.assertNotIn(name, json.dumps(r.get_json()))
        exp = int(location(S.post("/colony/experiments/create", data={"name": uniq("Exp ")})).rsplit("/", 1)[1])
        r = S.post(f"/colony/experiments/{exp}/steps/save",
                   json={"kind": "injection", "agent": "x", "days": "1", "reagent_id": str(item)})
        self.assertIn(name, json.dumps(r.get_json()))
