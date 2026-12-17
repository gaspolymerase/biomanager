"""The HarmonyOS app (harmony/) is not built here (.github/workflows/harmony.yml
compiles it): these check what a compiler cannot see, that it still fits the
server and its pages, and that every resource it names is there in both
languages."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

import tests.base  # noqa: F401  (before app: the tests' own database)  # isort: skip

ROOT = Path(__file__).resolve().parent.parent
HARMONY = ROOT / "harmony"
MAIN = HARMONY / "entry" / "src" / "main"
CODE = sorted((MAIN / "ets").rglob("*.ets")) + sorted((MAIN / "ets").rglob("*.ts"))


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _names(path: Path, kind: str) -> set[str]:
    return {item["name"] for item in json.loads(_text(path))[kind]}


class Resources(unittest.TestCase):
    def test_every_resource_the_code_names_is_there(self):
        strings = _names(MAIN / "resources" / "base" / "element" / "string.json", "string")
        colors = _names(MAIN / "resources" / "base" / "element" / "color.json", "color")
        plurals = _names(MAIN / "resources" / "base" / "element" / "plural.json", "plural")
        media = {p.stem for p in (MAIN / "resources" / "base" / "media").iterdir()}
        wanted = {"string": strings, "color": colors, "plural": plurals, "media": media}
        module = _text(MAIN / "module.json5")
        for path in CODE + [MAIN / "module.json5"]:
            for kind, name in re.findall(r"app\.(string|color|plural|media)\.(\w+)", _text(path)):
                self.assertIn(name, wanted[kind], f"{path.name} names app.{kind}.{name}")
            for kind, name in re.findall(r"\$(string|color|media):(\w+)", _text(path)):
                self.assertIn(name, wanted[kind], f"{path.name} names ${kind}:{name}")
        self.assertIn("ohos.permission.INTERNET", module)

    def test_both_languages_and_both_themes_have_every_word_and_colour(self):
        base = MAIN / "resources" / "base" / "element"
        self.assertEqual(_names(base / "string.json", "string"),
                         _names(MAIN / "resources" / "zh_CN" / "element" / "string.json", "string"))
        self.assertEqual(_names(base / "plural.json", "plural"),
                         _names(MAIN / "resources" / "zh_CN" / "element" / "plural.json", "plural"))
        self.assertEqual(_names(base / "color.json", "color"),
                         _names(MAIN / "resources" / "dark" / "element" / "color.json", "color"))

    def test_the_pages_are_listed(self):
        pages = json.loads(_text(MAIN / "resources" / "base" / "profile" / "main_pages.json"))["src"]
        entries = {f"pages/{p.stem}" for p in (MAIN / "ets" / "pages").glob("*.ets") if "@Entry" in _text(p)}
        self.assertEqual(set(pages), entries)


class ThePrivacyNotice(unittest.TestCase):
    """AppGallery's review wants the notice agreed to before the app does anything."""

    def test_it_comes_before_any_other_page(self):
        self.assertIn("Server.firstPage()", _text(MAIN / "ets" / "entryability" / "EntryAbility.ets"))
        first = re.search(r"export function firstPage\(\): string \{(.*?)\n\}", _text(MAIN / "ets" / "common" / "Server.ts"), re.S)
        self.assertRegex(first.group(1).strip(), r"^if \(!agreedToPrivacy\(\)\) return 'pages/Privacy';")

    def test_it_can_be_declined(self):
        page = _text(MAIN / "ets" / "pages" / "Privacy.ets")
        self.assertIn("app.string.privacy_decline", page)
        self.assertIn("terminateSelf()", page)

    def test_its_links_are_the_website_s_privacy_pages(self):
        for folder, page in (("base", "privacy.html"), ("zh_CN", "zh/privacy.html")):
            strings = json.loads(_text(MAIN / "resources" / folder / "element" / "string.json"))["string"]
            link = next(s["value"] for s in strings if s["name"] == "privacy_url")
            self.assertEqual(link, "https://biomanager.org/" + page.removesuffix(".html"))
            self.assertIn("HarmonyOS" if folder == "base" else "鸿蒙", _text(ROOT / "site" / page))


class FitsTheServer(unittest.TestCase):
    def test_the_pages_bridges_are_the_android_app_s(self):
        main = _text(MAIN / "ets" / "pages" / "Main.ets")
        self.assertIn("registerJavaScriptProxy(this.pageBridge, 'BioManagerApp', ['pageHasScan', 'scan'])", main)
        self.assertIn("registerJavaScriptProxy(this.storeBridge, 'BMNative', ['post'])", main)
        self.assertIn("window.BioManagerApp", _text(ROOT / "app" / "static" / "shell.js"))
        self.assertIn("window.BMNative.post", _text(ROOT / "app" / "static" / "offline" / "offline.js"))
        self.assertIn("window.BMStoreReply(", _text(MAIN / "ets" / "common" / "OfflineStore.ts"))

    def test_the_store_answers_every_call_the_offline_screens_make(self):
        """The offline screens' Change server once went unanswered here ("unknown call")
        while the iPhone and Android apps took it."""
        calls = set(re.findall(r'native\("(\w+)"', _text(ROOT / "app" / "static" / "offline" / "offline.js")))
        self.assertIn("change_server", calls)
        answered = set(re.findall(r"case '(\w+)':", _text(MAIN / "ets" / "common" / "OfflineStore.ts")))
        self.assertEqual(calls - answered, set())

    def test_the_server_knows_the_app(self):
        from app.lab_devices import APP_AGENTS, PLATFORMS
        main = _text(MAIN / "ets" / "pages" / "Main.ets")
        agent = re.search(r"' (BioManagerHarmony)/'", main).group(1)
        self.assertIn(agent + "/", APP_AGENTS)
        self.assertIn("platform: 'harmony'", _text(MAIN / "ets" / "common" / "OfflineStore.ts"))
        self.assertIn("harmony", PLATFORMS)

    def test_the_build_copies_the_offline_screens_that_exist(self):
        hvigor = _text(HARMONY / "entry" / "hvigorfile.ts")
        self.assertIn("path.join(repo, 'app', 'static', 'offline')", hvigor)
        self.assertTrue((ROOT / "app" / "static" / "offline" / "index.html").is_file())
        self.assertIn("path.join(repo, 'app', 'translations', 'zh', 'js-offline.json')", hvigor)
        self.assertTrue((ROOT / "app" / "translations" / "zh" / "js-offline.json").is_file())


class TheCiCompile(unittest.TestCase):
    """harmony/ci/compile.sh, which CI runs with the OpenHarmony SDK."""

    def test_it_copies_what_the_hvigor_build_copies(self):
        compile_sh = _text(HARMONY / "ci" / "compile.sh")
        self.assertIn('"$REPO/app/static/offline"', compile_sh)
        self.assertIn('"$REPO/app/translations/zh/js-offline.json"', compile_sh)

    def test_the_scan_kit_stand_in_declares_what_the_app_uses(self):
        # The OpenHarmony SDK has no Scan Kit: anything the app starts using
        # from it needs declaring in the stand-in too, or CI cannot compile.
        kit = HARMONY / "ci" / "scankit"
        declared = {
            "scanBarcode": _text(kit / "@hms.core.scan.scanBarcode.d.ts"),
            "scanCore": _text(kit / "@hms.core.scan.scanCore.d.ts"),
        }
        for path in CODE:
            for module, names in re.findall(r"\b(scanBarcode|scanCore)((?:\.\w+)+)", _text(path)):
                for name in names.strip(".").split("."):
                    self.assertRegex(declared[module], rf"\b{name}\b", f"{path.name} uses {module}{names}")


if __name__ == "__main__":
    unittest.main()
