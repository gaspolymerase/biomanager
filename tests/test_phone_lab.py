"""A lab on this phone (app/static/offline/lab.js, docs/adr/0011): its rules,
checked in Node, and its Export sheets, read by the desktop app's Import a
spreadsheet (app/sheet_import.py) as a lab moving to a computer does."""
from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

# tests.base first: it points the app at a throwaway database before app is imported.
from tests.base import AppTestCase, count, flash_text, row  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
CHECK = ROOT / "tests" / "js" / "phone-lab.check.mjs"


def run_check(out: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["node", str(CHECK)] + ([str(out)] if out else []), capture_output=True, text=True,
                          timeout=120)


@unittest.skipUnless(shutil.which("node"), "needs Node")
class ItsRules(unittest.TestCase):
    def test_racks_cages_mice_litters_weaning_tanks_vials_and_backups(self):
        r = run_check()
        self.assertEqual(r.returncode, 0, r.stderr or r.stdout)


class EveryPhoneAppKeepsIt(unittest.TestCase):
    """The screens make the same calls of the iPhone, Android and HarmonyOS
    stores; each must answer them, and know the lab's file when it sees one."""
    STORES = {
        "iPhone": (ROOT / "ios" / "BioManager" / "LabWebView.swift", r'case "(\w+)":'),
        "Android": (ROOT / "android" / "app" / "src" / "main" / "java" / "org" / "biomanager" / "app" / "MainActivity.java",
                    r'case "(\w+)":'),
        "HarmonyOS": (ROOT / "harmony" / "entry" / "src" / "main" / "ets" / "common" / "OfflineStore.ts", r"case '(\w+)':"),
    }

    def test_each_store_answers_every_call_the_screens_make(self):
        calls = set(re.findall(r'native\("(\w+)"', (ROOT / "app" / "static" / "offline" / "offline.js").read_text(encoding="utf-8")))
        self.assertTrue({"save", "export", "restore"} <= calls)
        for name, (path, pattern) in self.STORES.items():
            with self.subTest(name):
                answered = set(re.findall(pattern, path.read_text(encoding="utf-8")))
                self.assertEqual(calls - answered, set())

    def test_each_store_saves_only_a_phone_lab(self):
        for name, (path, _pattern) in self.STORES.items():
            with self.subTest(name):
                folder = path.parent
                source = "".join(p.read_text(encoding="utf-8") for p in folder.iterdir() if p.suffix in (".swift", ".java", ".ts"))
                self.assertIn("biomanager-phone-lab", source)

    def test_each_setup_screen_offers_a_lab_on_the_phone(self):
        for path in (ROOT / "ios" / "BioManager" / "SetupView.swift",
                     ROOT / "android" / "app" / "src" / "main" / "res" / "values" / "strings.xml",
                     ROOT / "harmony" / "entry" / "src" / "main" / "resources" / "base" / "element" / "string.json"):
            with self.subTest(path.name):
                self.assertIn("Start a lab on this phone", path.read_text(encoding="utf-8"))


@unittest.skipUnless(shutil.which("node"), "needs Node")
class ItsSheetsMoveToAComputer(AppTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "sheets.json"
            r = run_check(out)
            if r.returncode != 0:
                raise AssertionError(r.stderr or r.stdout)
            cls.sheets = json.loads(out.read_text(encoding="utf-8"))

    def upload(self, target: str, name: str) -> tuple[str, dict]:
        data = self.sheets[name].encode("utf-8")
        r = self.a.post(f"/import-sheet/{target}/upload", data={"file": (io.BytesIO(data), name)},
                        content_type="multipart/form-data")
        self.assertEqual(r.status_code, 302, r.get_data(as_text=True)[:500])
        token = r.headers["Location"].rsplit("/", 1)[1]
        html = self.get_ok(self.a, f"/import-sheet/file/{token}")
        chosen = {}
        for field, body in re.findall(r'<select name="((?:map|kind)-\d+)"[^>]*>(.*?)</select>', html, re.S):
            picked = re.search(r'<option value="([^"]*)" selected', body)
            chosen[field] = picked.group(1) if picked else ""
        return token, chosen

    def matched(self, chosen: dict, n: int) -> list[str]:
        return [chosen[f"map-{i}"] for i in range(n)]

    def test_every_column_of_the_mice_matches_and_every_mouse_arrives(self):
        token, chosen = self.upload("mice", "mice.csv")
        self.assertEqual(self.matched(chosen, 18),
                         ["mouse_id", "ear_tag", "strain", "gender", "genotype", "transgene_2", "transgene_3",
                          "transgene_4", "date_of_birth", "cage_id", "cage_rack", "cage_position", "cage_location",
                          "litter_id", "status", "owner", "date_of_death", "note"])
        before = count("mice")
        r = self.post(self.a, f"/import-sheet/file/{token}/run", data={**chosen, "sheet": "Sheet 1"})
        self.assertIn("Imported 7 mice", flash_text(r))
        self.assertEqual(count("mice"), before + 7)
        self.assertEqual(row("select m.gender, m.status, m.strain, c.cage_id from mice m join mouse_cages c "
                             "on c.id=m.cage_id_fk where m.transgene_1='Ai14' order by m.id desc limit 1"),
                         ("M", "breeder", "C57BL/6J", "200"))
        # The pups, weaned by sex: the males into cage 300.
        self.assertEqual(row("select count(*) from mice m join mouse_cages c on c.id=m.cage_id_fk "
                             "where c.cage_id='300' and m.gender='M' and m.status='geno'"), (3,))

    def test_the_fish_and_the_fly_vials_match_too(self):
        token, chosen = self.upload("fish", "fish.csv")
        self.assertEqual(self.matched(chosen, 11),
                         ["tank", "line", "genotype", "count", "sex", "status", "date_of_fertilization", "rack",
                          "position", "owner", "notes"])
        key = self.make_stock_module(self.a)
        token, chosen = self.upload(f"stocks:{key}", "flies.csv")
        self.assertEqual(self.matched(chosen, 7), ["genotype", "purpose", "set_up_on", "rack", "position", "owner",
                                                   "notes"])
        r = self.post(self.a, f"/import-sheet/file/{token}/run", data={**chosen, "sheet": "Sheet 1"})
        self.assertIn("Imported 1", flash_text(r))
        self.assertIn("No. 1 on the phone", row("select notes from stock_units where genotype='w1118' "
                                                "order by id desc limit 1")[0])


if __name__ == "__main__":
    unittest.main()
