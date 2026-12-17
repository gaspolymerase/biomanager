"""The desktop app's version, update check, menus and downloads
(desktop_updates.py, desktop_menu.py, desktop.py). Nothing here reaches
GitHub or opens a window."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

# tests.base first: it points the app at a throwaway database (and data folder).
from tests.base import AppTestCase  # noqa: F401
import desktop_menu  # noqa: E402
import desktop_updates as du  # noqa: E402

RELEASE = {"version": "0.6.0", "notes": "New things", "page": "https://example.org/r", "download": "https://example.org/d.zip"}


class Versions(unittest.TestCase):
    def test_comparing(self):
        self.assertTrue(du.is_newer("0.6.0", "0.5.0"))
        self.assertTrue(du.is_newer("v0.5.1", "0.5"))
        self.assertTrue(du.is_newer("0.10.0", "0.9.9"))
        self.assertFalse(du.is_newer("0.5.0", "0.5.0+dev"))
        self.assertFalse(du.is_newer("0.4.2", "0.5.0"))
        self.assertFalse(du.is_newer("nonsense", "0.5.0"))

    def test_a_release_candidate_comes_before_its_release(self):
        self.assertTrue(du.is_newer("1.0.0", "1.0.0-rc.1"))       # an app on the candidate is offered 1.0.0
        self.assertTrue(du.is_newer("1.0.0-rc.2", "1.0.0-rc.1"))
        self.assertFalse(du.is_newer("1.0.0-rc.1", "1.0.0"))
        self.assertTrue(du.is_newer("1.0.0-rc.1", "0.10.2"))
        self.assertFalse(du.is_newer("1.0.0", "1.0.0+dev"))

    def test_a_build_reads_its_version_file(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "VERSION").write_text("0.7.1\n")
            with mock.patch.object(sys, "_MEIPASS", tmp, create=True):
                self.assertEqual(du.version(), "0.7.1")

    def test_notes_become_plain_text(self):
        text = du.summary("## What's new\n\n- **Import** from [Excel](https://x)\n<!-- hidden -->\n`code`")
        self.assertEqual(text, "What's new\n\n- Import from Excel\n\ncode")
        self.assertTrue(du.summary("word " * 400).endswith("…"))

    def test_notes_show_what_is_new_not_the_downloads(self):
        notes = ("**Download** the file below.\n\n| File | For |\n| --- | --- |\n| `a.zip` | Macs |\n\n"
                 "**New in 0.6.0: sheets**\n\n- **Import from Excel** in every database.\n\n"
                 "Update a lab server: unpack it.\n\n**First launch:** right-click.")
        self.assertEqual(du.summary(notes), "New in 0.6.0: sheets\n\n- Import from Excel in every database.")

    def test_the_file_for_this_computer(self):
        names = ["BioManager-macOS-AppleSilicon.zip", "BioManager-macOS-Intel.zip", "BioManager-Windows.zip",
                 "BioManager-Linux.AppImage"]
        with mock.patch.object(du.sys, "platform", "darwin"), mock.patch.object(du.platform, "machine", return_value="arm64"):
            self.assertEqual(du.asset_for_this_computer(names), "BioManager-macOS-AppleSilicon.zip")
        with mock.patch.object(du.sys, "platform", "win32"):
            self.assertEqual(du.asset_for_this_computer(names), "BioManager-Windows.zip")
        with mock.patch.object(du.sys, "platform", "linux"):
            self.assertEqual(du.asset_for_this_computer(names[:3]), None)


class Preferences(unittest.TestCase):
    """desktop-prefs.json holds the lab this computer joined (its token) as
    well as the window's settings, and the relay and the offline copy read it
    while other parts save it."""

    def setUp(self):
        du.save_prefs(**du.DEFAULT_PREFS)

    def test_a_save_that_cannot_finish_leaves_them_as_they_were(self):
        du.save_prefs(window_url="relay")
        real = du.Path.write_text

        def half_then_disk_full(path, text, *args, **kwargs):
            real(path, text[:len(text) // 2], *args, **kwargs)
            raise OSError("No space left on device")

        with mock.patch.object(du.Path, "write_text", half_then_disk_full):
            du.save_prefs(window_url="", zoom=2.0)
        self.assertEqual(du.load_prefs()["window_url"], "relay")
        self.assertEqual([p.name for p in du._prefs_path().parent.glob("desktop-prefs*")], ["desktop-prefs.json"])


class Checking(unittest.TestCase):
    def setUp(self):
        du.save_prefs(**du.DEFAULT_PREFS)

    def check(self, manual, fetch=lambda: RELEASE, now=1_000_000.0, current="0.5.0"):
        with mock.patch.object(du, "version", return_value=current):
            return du.check(manual=manual, now=now, fetch=fetch)

    def test_asking_says_newer_current_or_why_not(self):
        self.assertEqual(self.check(True)["state"], "newer")
        self.assertEqual(self.check(True, current="0.6.0"), {"state": "current", "version": "0.6.0"})

        def offline():
            raise OSError("no network")
        answer = self.check(True, fetch=offline)
        self.assertEqual(answer["state"], "error")
        self.assertIn("no network", answer["message"])

    def test_the_automatic_check_is_daily_quiet_and_can_be_off(self):
        self.assertEqual(self.check(False)["state"], "newer")
        self.assertEqual(self.check(False, now=1_000_000.0 + 3600)["state"], "quiet")      # checked an hour ago
        self.assertEqual(self.check(False, now=1_000_000.0 + 2 * 86400)["state"], "newer")

        def offline():
            raise OSError("no network")
        self.assertEqual(self.check(False, fetch=offline, now=5_000_000.0)["state"], "quiet")
        du.save_prefs(check_updates=False)
        self.assertEqual(self.check(False, now=9_000_000.0)["state"], "quiet")

    def test_a_skipped_version_is_only_offered_when_asked(self):
        du.save_prefs(skip_version="0.6.0")
        self.assertEqual(self.check(False)["state"], "quiet")
        self.assertEqual(self.check(True)["state"], "newer")


    def test_a_newer_lab_server_is_checked_for_at_once_and_its_version_offered_even_if_skipped(self):
        self.assertEqual(self.check(False)["state"], "newer")                      # the daily check, just now
        du.save_prefs(skip_version="0.6.0")
        self.assertEqual(self.check(False, now=1_000_000.0 + 60)["state"], "quiet")
        with mock.patch.object(du, "version", return_value="0.5.0"):
            answer = du.check(manual=False, now=1_000_000.0 + 60, fetch=lambda: RELEASE, server="0.6.0")
        self.assertEqual((answer["state"], answer["server"]), ("newer", "0.6.0"))
        title, said = desktop_menu._newer_words(answer)
        self.assertIn("lab’s server is now on BioManager 0.6.0", title)
        self.assertIn("This computer has 0.5.0", said)
        du.save_prefs(check_updates=False)                                          # off stays off
        with mock.patch.object(du, "version", return_value="0.5.0"):
            self.assertEqual(du.check(manual=False, fetch=lambda: RELEASE, server="0.6.0")["state"], "quiet")

    def test_the_app_offers_a_version_once_while_it_runs(self):
        shown = []
        answer = {"state": "newer", "release": RELEASE, "current": "0.5.0"}
        desktop_menu._offered.clear()
        with mock.patch.object(du, "check", return_value=answer), mock.patch.object(desktop_menu.sys, "platform", "linux"), \
                mock.patch.object(desktop_menu, "_plain_update_dialog", side_effect=shown.append), \
                mock.patch.object(desktop_menu.threading, "Thread", side_effect=lambda target, daemon: mock.Mock(start=target)):
            desktop_menu.check_for_updates(manual=False)
            desktop_menu.server_is_newer("0.6.0")
            self.assertEqual(len(shown), 1)                 # opening and the server didn't both ask
            desktop_menu.check_for_updates(manual=True)
            self.assertEqual(len(shown), 2)                 # asked for, it always answers


class Bridge(unittest.TestCase):
    def test_the_go_menu_keeps_only_this_app_s_pages(self):
        api = desktop_menu.DesktopApi()
        with mock.patch.dict(sys.modules, {"PyObjCTools": mock.MagicMock(), "PyObjCTools.AppHelper": mock.MagicMock()}):
            api.set_nav([
                {"label": "Databases", "links": [
                    {"label": "Mouse colony", "url": "/colony?view=mice"},
                    {"label": "Elsewhere", "url": "https://evil.example/"},
                    {"label": "Also elsewhere", "url": "//evil.example/x"},
                    {"label": "", "url": "/nameless"},
                ]},
                {"label": "Empty", "links": [{"label": "x", "url": "javascript:alert(1)"}]},
                "not a section",
            ])
        self.assertEqual(desktop_menu._state["nav"],
                         [{"label": "Databases", "links": [{"label": "Mouse colony", "url": "/colony?view=mice"}]}])

    def test_the_dock_takes_a_png_and_keeps_it(self):
        # Settings → Appearance: the page draws the person's icon and the Mac
        # app shows it in the Dock, now and at the next start.
        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        url = "data:image/png;base64," + __import__("base64").b64encode(png).decode()
        api = desktop_menu.DesktopApi()
        helper = mock.MagicMock()
        with mock.patch.object(desktop_menu.sys, "platform", "darwin"), \
                mock.patch.dict(sys.modules, {"PyObjCTools": helper, "PyObjCTools.AppHelper": helper.AppHelper}):
            self.assertTrue(api.set_dock_icon(url, "/app-icon/fly/coral.svg?v=1"))
            self.assertEqual(desktop_menu._dock_icon_path().read_bytes(), png)
            self.assertEqual(du.load_prefs()["dock_icon"], "/app-icon/fly/coral.svg?v=1")
            # Not a PNG, or not a picture at all: refused, the icon kept.
            self.assertFalse(api.set_dock_icon("data:image/png;base64,PHN2Zz4=", "x"))
            self.assertFalse(api.set_dock_icon("https://example.org/icon.png", "x"))
            self.assertEqual(du.load_prefs()["dock_icon"], "/app-icon/fly/coral.svg?v=1")
            # Empty: the app's own icon again.
            self.assertTrue(api.set_dock_icon("", ""))
            self.assertFalse(desktop_menu._dock_icon_path().exists())
            self.assertEqual(du.load_prefs()["dock_icon"], "")
        with mock.patch.object(desktop_menu.sys, "platform", "win32"):
            self.assertFalse(api.set_dock_icon(url, "x"))   # only a Mac has a Dock

    @unittest.skipUnless(__import__("importlib").util.find_spec("webview"), "pywebview isn't installed (CI)")
    def test_windows_and_linux_get_plain_menus(self):
        titles = [m.title for m in desktop_menu.plain_menus()]
        self.assertEqual(titles, ["File", "Go", "Help"])


class Downloads(unittest.TestCase):
    """#183: the window refused every download (pywebview's default), so an
    attachment did nothing, or replaced the window with the bare file, and
    so did a sheet's Export."""

    def test_the_window_saves_files(self):
        root = Path(__file__).resolve().parents[1]
        text = (root / "desktop.py").read_text(encoding="utf-8")
        setting = text.index('webview.settings["ALLOW_DOWNLOADS"] = True')
        self.assertLess(setting, text.index("webview.start("))

    def test_an_attachment_in_a_page_is_a_file_not_an_app_page(self):
        # A link with download is WebKit's own download in the Mac window,
        # which keeps the sign-in; a plain one would save the sign-in page.
        root = Path(__file__).resolve().parents[1]
        links = (root / "frontend/src/extensions/PageLinks.js").read_text(encoding="utf-8")
        self.assertIn("url.pathname.startsWith('/static/uploads/')) openFile(", links)
        util = (root / "frontend/src/util.js").read_text(encoding="utf-8")
        self.assertIn("a.download = name;", util)
        # The committed bundle was rebuilt with it (CI doesn't build it).
        bundle = (root / "app/static/notebook-build/notebook-app.js").read_text(encoding="utf-8")
        self.assertIn('startsWith("/static/uploads/")', bundle)
        self.assertRegex(bundle, r'if\(window\.pywebview\)\{const \w+=document\.createElement\("a"\)')

    def test_every_link_to_a_file_the_server_sends_carries_download(self):
        # A CSV, GenBank, FASTA, ZPL or Markdown file is text WebKit can show:
        # followed as a plain link in the Mac window, it took the place of the
        # page, whatever its Content-Disposition. So every link in a template
        # to a route that sends a file to save carries `download`, and a GET
        # form to one is fetched as such a link (data-selection-download,
        # static/selection-bar.js). The routes are found from their code, so a
        # new one is held to this too.
        import inspect
        import re
        from app.app import app
        sends_file = set()
        for endpoint, view in app.view_functions.items():
            try:
                source = inspect.getsource(inspect.unwrap(view))
            except (OSError, TypeError):
                continue
            if "attachment; filename" in source or "as_attachment=True" in source:
                sends_file.add(endpoint)
        root = Path(__file__).resolve().parents[1]
        linked, plain = set(), []
        for path in sorted((root / "app/templates").rglob("*.html")):
            for tag in re.findall(r"<(?:a|form)\b[^>]*>", path.read_text(encoding="utf-8")):
                named = {e for e in re.findall(r"url_for\(['\"]([\w.]+)['\"]", tag) if e in sends_file}
                if "format='zpl'" in tag:
                    named.add("labels (ZPL)")
                if not named or "format='pdf'" in tag:   # the colony's PDF is a page to print
                    continue
                linked |= named
                if tag.startswith("<form"):
                    if 'method="post"' not in tag and "data-selection-download" not in tag:
                        plain.append(f"{path.name}: {tag}")
                elif not re.search(r"\sdownload\b", tag):
                    plain.append(f"{path.name}: {tag}")
        self.assertEqual(plain, [])
        self.assertLessEqual({"export_mice", "plasmid_download", "plasmid_primers_csv", "inventory.order_sheet",
                              "nb.page_export", "export_my_data", "experiments.export", "batch_mice_template",
                              "labels (ZPL)"}, linked)
        script = (root / "app/static/selection-bar.js").read_text(encoding="utf-8")
        self.assertIn("if (form.hasAttribute('data-selection-download')) {", script)


@unittest.skipUnless(__import__("importlib").util.find_spec("webview"), "pywebview isn't installed (CI)")
class Port(unittest.TestCase):
    def test_the_window_comes_back_on_last_time_s_port(self):
        from app.app import app
        was = app.config.get("LOCAL_SETUP")
        import desktop                      # it switches the app to desktop mode: undo that for the other tests
        if was is None:
            app.config.pop("LOCAL_SETUP", None)
        else:
            app.config["LOCAL_SETUP"] = was
        du.save_prefs(port=0)
        with mock.patch.dict("os.environ", {"BIOMANAGER_PORT": ""}):
            first = desktop._choose_port()
            self.assertEqual(desktop._choose_port(), first)
            with mock.patch.object(desktop, "_port_free", return_value=False):
                self.assertNotEqual(desktop._choose_port(), first)          # taken: another one, remembered
            self.assertEqual(du.load_prefs()["port"], desktop._choose_port())
        with mock.patch.dict("os.environ", {"BIOMANAGER_PORT": "5999"}):
            self.assertEqual(desktop._choose_port(), 5999)


class Installing(unittest.TestCase):
    def test_run_from_source_it_offers_the_download_instead(self):
        self.assertIsNone(du.installed_location())
        self.assertFalse(du.can_install({"download": "https://example.org/x.zip"}))

    def test_a_download_must_match_its_published_checksum(self):
        import hashlib
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "BioManager.zip"
            source.write_bytes(b"new version")
            good = hashlib.sha256(b"new version").hexdigest()
            du._download(source.as_uri(), Path(tmp) / "a.zip", good)
            self.assertTrue((Path(tmp) / "a.zip").exists())
            with self.assertRaises(ValueError):
                du._download(source.as_uri(), Path(tmp) / "b.zip", "0" * 64)
            self.assertFalse((Path(tmp) / "b.zip").exists())

    def test_the_swap_waits_for_this_app_then_keeps_the_old_one(self):
        from pathlib import Path
        name, script = du.swap_script("darwin", 4242, Path("/Applications/BioManager.app"),
                                      Path("/Applications/.BioManager-0.9.0.app"), Path("/tmp/keep.app"))
        self.assertEqual(name, "biomanager-update.sh")
        self.assertIn("kill -0 4242", script)
        self.assertIn('mv "/Applications/BioManager.app" "/tmp/keep.app"', script)
        self.assertIn('open "/Applications/BioManager.app"', script)
        name, script = du.swap_script("win32", 4242, Path("C:/Apps/BioManager"), Path("C:/Apps/new"), Path("C:/Apps/keep"))
        self.assertTrue(name.endswith(".cmd"))
        self.assertIn('PID eq 4242', script)
