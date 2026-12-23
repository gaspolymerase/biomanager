"""Calendar subscriptions (app/calendar_feeds.py): the server reads a
person's iCal address for them, so it reads only calendars on the internet.
No file:// or ftp://, nothing inside the lab's network or on the server
itself (after redirects too), nothing too large, and no error text that
quotes what was read."""
from __future__ import annotations

import ipaddress
import json
import os
import threading
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

# tests.base first: it points the app at a throwaway database before app is imported.
from tests.base import AppTestCase, client_for, execute, make_user, one, uniq
from app import calendar_feeds  # noqa: E402

ICS = (b"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:1\r\nSUMMARY:Lab retreat\r\n"
       b"DTSTART:20261222T100000Z\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
NOT_ICS = b"FAKE_TOKEN=do-not-show-this\nsecond line\n"
NO_PROXY = {k: "" for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY")}


class _Feed(BaseHTTPRequestHandler):
    hits: list[str] = []

    def do_GET(self):
        _Feed.hits.append(self.path)
        port = self.server.server_address[1]
        if self.path == "/cal.ics":
            body = ICS
        elif self.path == "/not-a-calendar":
            body = NOT_ICS
        elif self.path == "/big":
            body = ICS + b"X" * 4096
        elif self.path == "/inside":
            # Out to another loopback address: refused before it connects.
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.2:{port}/cal.ics")
            self.end_headers()
            return
        elif self.path == "/to-a-file":
            self.send_response(302)
            self.send_header("Location", "file:///etc/hostname")
            self.end_headers()
            return
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/calendar")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class Subscriptions(AppTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Feed)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        _Feed.hits = []
        self.me = make_user()
        self.client = client_for(self.me)
        env = mock.patch.dict(os.environ, NO_PROXY)
        env.start()
        self.addCleanup(env.stop)

    def allow_test_server(self):
        real = calendar_feeds._address_refused
        patch = mock.patch.object(calendar_feeds, "_address_refused",
                                  lambda ip: str(ip) != "127.0.0.1" and real(ip))
        patch.start()
        self.addCleanup(patch.stop)

    def add(self, url, client=None):
        r = (client or self.client).post("/calendar/subscriptions", data=json.dumps({"name": "Feed", "url": url}),
                                         content_type="application/json")
        return r.status_code, r.get_json()

    def count_mine(self):
        return one("select count(*) from calendar_subscriptions where owner=?", self.me)

    # -- what may be saved ------------------------------------------------

    def test_only_http_and_https_addresses_are_kept(self):
        for url in ("file:///etc/passwd", "FILE:///etc/passwd", "ftp://example.org/cal.ics",
                    "data:text/calendar,BEGIN", "gopher://example.org/", "/etc/passwd", "https://"):
            status, j = self.add(url)
            self.assertEqual(status, 400, url)
            self.assertFalse(j["ok"])
            self.assertIn("https://", j["error"])
        self.assertEqual(self.count_mine(), 0)

    def test_webcal_is_kept_as_https(self):
        with mock.patch.object(calendar_feeds, "_download", return_value=ICS):
            status, j = self.add("webcal://calendar.example.org/lab.ics")
        self.assertEqual(status, 200)
        self.assertEqual(j["subscription"]["url"], "https://calendar.example.org/lab.ics")
        self.assertEqual(j["subscription"]["event_count"], 1)

    def test_changing_the_address_is_checked_too(self):
        with mock.patch.object(calendar_feeds, "_download", return_value=ICS):
            sub_id = self.add("https://calendar.example.org/lab.ics")[1]["subscription"]["id"]
        r = self.client.post(f"/calendar/subscriptions/{sub_id}", data=json.dumps({"url": "file:///etc/passwd"}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(one("select url from calendar_subscriptions where id=?", sub_id),
                         "https://calendar.example.org/lab.ics")

    def test_a_file_address_saved_before_the_check_is_not_read_and_its_events_go(self):
        execute("insert into calendar_subscriptions (owner, name, url, color, enabled, cached_payload, last_error, "
                "created_at) values (?, 'Old', 'file:///etc/passwd', '#10b981', ?, ?, '', ?)",
                self.me, True, json.dumps([{"id": "sub-x", "title": "root:x:0:0"}]), datetime.utcnow())
        sub_id = one("select id from calendar_subscriptions where owner=?", self.me)
        r = self.client.post(f"/calendar/subscriptions/{sub_id}/refresh")
        self.assertEqual(r.get_json()["event_count"], 0)
        self.assertIn("https://", r.get_json()["last_error"])
        self.assertEqual(one("select cached_payload from calendar_subscriptions where id=?", sub_id), "")

    # -- where it may be read from -----------------------------------------

    def test_addresses_inside_the_lab_or_on_the_server_are_refused_before_connecting(self):
        port = self.server.server_address[1]
        for url in (f"{self.base}/cal.ics", "https://127.0.0.1:1/cal.ics", f"http://localhost:{port}/cal.ics", f"http://[::1]:{port}/cal.ics",
                    "http://10.0.0.1/cal.ics", "http://192.168.1.1/cal.ics", "http://169.254.169.254/latest/",
                    "http://100.100.100.100/cal.ics", "http://0.0.0.0/cal.ics", f"http://[::ffff:127.0.0.1]:{port}/"):
            status, j = self.add(url)
            self.assertEqual(status, 200, url)
            self.assertEqual(j["subscription"]["event_count"], 0, url)
            self.assertIn("inside the lab's network", j["subscription"]["last_error"], url)
        self.assertEqual(_Feed.hits, [])

    def test_a_redirect_inside_is_refused(self):
        self.allow_test_server()
        j = self.add(f"{self.base}/inside")[1]
        self.assertEqual(j["subscription"]["event_count"], 0)
        self.assertIn("inside the lab's network", j["subscription"]["last_error"])
        self.assertEqual(_Feed.hits, ["/inside"])

    def test_a_redirect_to_a_file_is_refused(self):
        self.allow_test_server()
        j = self.add(f"{self.base}/to-a-file")[1]
        self.assertEqual(j["subscription"]["event_count"], 0)
        self.assertIn("https://", j["subscription"]["last_error"])

    def test_through_a_proxy_the_calendars_own_name_is_checked(self):
        with mock.patch.dict(os.environ, {"http_proxy": "http://127.0.0.1:9", "no_proxy": ""}):
            j = self.add("http://localhost/cal.ics")[1]
        self.assertIn("inside the lab's network", j["subscription"]["last_error"])

    def test_the_public_internet_is_allowed(self):
        refused = calendar_feeds._address_refused
        for text in ("8.8.8.8", "1.1.1.1", "2606:4700:4700::1111"):
            self.assertFalse(refused(ipaddress.ip_address(text)), text)
        for text in ("127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.0.1", "169.254.169.254", "100.64.0.1",
                     "0.0.0.0", "224.0.0.1", "255.255.255.255", "::1", "fe80::1", "fc00::1", "::ffff:10.0.0.1", "::"):
            self.assertTrue(refused(ipaddress.ip_address(text)), text)

    # -- what is read, and what the person is told --------------------------

    def test_a_calendar_is_read(self):
        self.allow_test_server()
        j = self.add(f"{self.base}/cal.ics")[1]
        self.assertEqual(j["subscription"]["event_count"], 1)
        self.assertEqual(j["subscription"]["last_error"], "")

    def test_an_error_does_not_quote_what_was_read(self):
        self.allow_test_server()
        j = self.add(f"{self.base}/not-a-calendar")[1]
        self.assertEqual(j["subscription"]["last_error"], "That address isn't an iCal calendar.")
        self.assertNotIn("do-not-show-this", json.dumps(j))
        listed = self.client.get("/calendar/subscriptions").get_json()
        self.assertNotIn("do-not-show-this", json.dumps(listed))

    def test_a_server_error_gives_its_code_only(self):
        self.allow_test_server()
        j = self.add(f"{self.base}/missing")[1]
        self.assertEqual(j["subscription"]["last_error"], "The calendar's server answered with an error (404).")

    def test_a_calendar_too_large_is_not_read(self):
        self.allow_test_server()
        with mock.patch.object(calendar_feeds, "ICS_MAX_BYTES", 1024):
            j = self.add(f"{self.base}/big")[1]
        self.assertEqual(j["subscription"]["event_count"], 0)
        self.assertIn("larger than", j["subscription"]["last_error"])

    def test_a_guest_is_held_to_the_same(self):
        guest = make_user(uniq("guest"))
        execute("update users set expires_at=? where username=?", datetime.utcnow() + timedelta(hours=2), guest)
        status, j = self.add("file:///etc/passwd", client=client_for(guest))
        self.assertEqual(status, 400)
