"""元胞, the AI panel's cell (biofamily-ai's ui/ai-cell.js): on every page with the
panel, in the person's own colours, which they choose in Settings → AI
panel; its motions are checked in Node (tests/js/cell.check.mjs)."""
from __future__ import annotations

import re
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from tests.base import AppTestCase, execute

from app import ai_providers as providers, ai_settings

ROOT = Path(__file__).resolve().parent.parent


class Base(AppTestCase):
    def setUp(self):
        super().setUp()
        execute("delete from app_settings where key='ai_panel'")
        execute("insert into app_settings (key, value) values ('ai_panel', 'on')")
        self.addCleanup(execute, "delete from app_settings where key='ai_panel'")
        execute("delete from app_settings where key like 'ai_cell:%'")
        self.addCleanup(execute, "delete from app_settings where key like 'ai_cell:%'")


class TheCell(Base):
    def test_on_every_page_with_the_panel_in_fluorescence_unless_chosen(self):
        page = self.get_ok(self.m, "/colony")
        self.assertIn("ai-cell.js", page)
        self.assertRegex(page, r'ai-panel\.js[^>]*data-cell="fl"')
        # Before the panel's own script, which draws it.
        self.assertLess(page.index("ai-cell.js"), page.index("ai-panel.js"))
        execute("update app_settings set value='off' where key='ai_panel'")
        self.assertNotIn("ai-cell.js", self.get_ok(self.m, "/colony"))

    def test_each_person_chooses_its_colours(self):
        r = self.m.post("/ai/cell", json={"palette": "ink"})
        self.assertEqual(r.get_json(), {"cell": "ink"})
        self.assertRegex(self.get_ok(self.m, "/colony"), r'data-cell="ink"')
        self.assertEqual(self.m.get("/ai/state").get_json()["cell"], "ink")
        # Someone else's stays the default; an unknown one is the default.
        self.assertRegex(self.get_ok(self.o, "/colony"), r'data-cell="fl"')
        self.assertEqual(self.m.post("/ai/cell", json={"palette": "<script>"}).get_json(), {"cell": "fl"})
        self.assertEqual(self.o.post("/ai/cell", json={}).get_json(), {"cell": "fl"})

    def test_settings_offers_every_palette_and_marks_the_chosen_one(self):
        self.m.post("/ai/cell", json={"palette": "co"})
        page = self.get_ok(self.m, "/settings")
        for key in ai_settings.CELL_PALETTES:
            self.assertIn(f'data-cell-preview="{key}"', page)
        self.assertRegex(page, r'value="co"\s+checked')
        self.assertNotRegex(page, r'value="fl"\s+checked')
        self.assertRegex(page, r'ai-settings\.js[^"]*"\s+defer')

    def test_the_palettes_are_the_same_in_python_and_the_script(self):
        script = (ROOT / "packages/biofamily-ai/biofamily_ai/ui" / "ai-cell.js").read_text(encoding="utf-8")
        block = script[script.index("const PALETTES"):script.index("};", script.index("const PALETTES"))]
        self.assertEqual(tuple(re.findall(r"^\s+(\w+): \{ name:", block, re.M)), ai_settings.CELL_PALETTES)

    def test_its_name_is_its_own_and_a_labs_cell_stays_as_typed(self):
        from app.app import app
        from app import i18n
        with app.test_request_context(headers={"Accept-Language": "zh-CN"}):
            self.assertEqual(app.jinja_env.from_string("{{ v|tr }}").render(v="Cell"), "Cell")
            self.assertEqual(app.jinja_env.from_string("{{ _('Cyto') }}").render(), "元胞")
            self.assertEqual(i18n.js_catalog().get("Cyto"), "元胞")
            self.assertEqual(i18n.js_catalog().get("Cyto (⌘J)"), "元胞（⌘J）")
            self.assertNotIn("Cell", i18n.js_catalog())

    def test_signed_out_it_cannot_be_set(self):
        from app.app import app
        self.assertEqual(app.test_client().post("/ai/cell", json={"palette": "ink"}).status_code, 401)


@unittest.skipUnless(shutil.which("node"), "needs Node")
class ItsMotions(unittest.TestCase):
    def test_every_motion_runs_it_stays_in_its_dish_and_reduced_motion_only_breathes(self):
        r = subprocess.run(["node", str(ROOT / "tests" / "js" / "cell.check.mjs")], capture_output=True, text=True,
                           timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr or r.stdout)
