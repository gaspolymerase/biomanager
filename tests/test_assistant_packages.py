"""The packages for AI assistants (scripts/assistant-packages.py): the Claude
plugin and the others, made from app/assistant_tools.py's own words."""
from __future__ import annotations

import importlib.util
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("assistant_packages", ROOT / "scripts" / "assistant-packages.py")
packages = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(packages)


class AssistantPackages(unittest.TestCase):
    def test_every_generated_file_is_current(self):
        self.assertEqual([str(p.relative_to(ROOT)) for p in packages.stale()], [],
                         "run python scripts/assistant-packages.py")

    def test_a_changed_skill_has_a_new_version(self):
        self.assertEqual(packages.content_digest(), packages.CONTENT,
                         "the skill or a command changed: raise VERSION in scripts/assistant-packages.py and set "
                         f"CONTENT = \"{packages.content_digest()}\"")

    def test_every_manifest_names_the_same_plugin(self):
        for manifest in (".claude-plugin/plugin.json", "plugin.json", ".cursor-plugin/plugin.json", "kimi.plugin.json"):
            data = json.loads((packages.PLUGIN / manifest).read_text(encoding="utf-8"))
            self.assertEqual((data["name"], data["version"]), ("biomanager", packages.VERSION), manifest)

    def test_the_chatgpt_listing_keeps_within_its_limits(self):
        listing = json.loads((packages.PLUGIN / "plugin.json").read_text(encoding="utf-8"))
        ui = listing["extensions"]["com.openai"]["interface"]
        self.assertLessEqual(len(ui["displayName"]), 30)
        self.assertLessEqual(len(ui["shortDescription"]), 30)
        self.assertLessEqual(len(ui["longDescription"]), 4000)
        self.assertLessEqual(len(ui["defaultPrompt"]), 128)
        self.assertIn(ui["category"], ("Productivity", "Creativity", "Developer Tools", "Business & Operations",
                                       "Data & Analytics", "Communication", "Education & Research", "Security",
                                       "Finance", "Healthcare", "Travel", "Entertainment", "Other"))
        self.assertNotIn("mcpServers", listing)                         # skills only: each lab adds its own server
        for key in ("logo", "composerIcon"):
            svg = (packages.PLUGIN / ui[key]).read_text(encoding="utf-8")
            box = re.search(r'viewBox="0 0 (\d+) (\d+)"', svg)
            self.assertTrue(box and box.group(1) == box.group(2) and int(box.group(1)) >= 48, key)
        for name in packages.OPENAI_FILES:
            self.assertTrue((packages.PLUGIN / name).is_file(), name)

    def test_the_downloads_hold_what_each_app_takes(self):
        import tempfile
        import zipfile
        with tempfile.TemporaryDirectory() as folder:
            claude, chatgpt, kimi = packages.write_zips(Path(folder))
            with zipfile.ZipFile(claude) as z:
                names = set(z.namelist())
            self.assertTrue({".claude-plugin/plugin.json", "skills/biomanager/SKILL.md", "README.md"} <= names)
            self.assertIn("commands/log-today.md", names)
            with zipfile.ZipFile(chatgpt) as z:
                self.assertEqual(sorted(z.namelist()), sorted(packages.OPENAI_FILES))
            self.assertNotIn(".claude-plugin/plugin.json", packages.OPENAI_FILES)  # one manifest, skills only
            with zipfile.ZipFile(kimi) as z:
                names = set(z.namelist())
            self.assertTrue({"kimi.plugin.json", "skills/biomanager/SKILL.md", "commands/log-today.md"} <= names)
            self.assertFalse({n for n in names if n.endswith("plugin.json")} - {"kimi.plugin.json"})

    def test_kimi_code_finds_the_skill_and_the_commands(self):
        manifest = json.loads((packages.PLUGIN / "kimi.plugin.json").read_text(encoding="utf-8"))
        for field, inside in (("skills", "biomanager/SKILL.md"), ("commands", "log-today.md")):
            self.assertTrue(manifest[field].startswith("./"), field)                 # Kimi Code takes only ./ paths
            self.assertTrue((packages.PLUGIN / manifest[field] / inside).is_file(), field)
        self.assertNotIn("mcpServers", manifest)                        # each lab adds its own address

    def test_the_skill_carries_the_instructions_and_says_how_to_connect(self):
        text = (packages.PLUGIN / "skills" / "biomanager" / "SKILL.md").read_text(encoding="utf-8")
        front = re.match(r"---\nname: biomanager\ndescription: (.+)\n---\n", text)
        self.assertIsNotNone(front)
        self.assertLessEqual(len(json.loads(front.group(1))), 1024)
        self.assertIn(packages.INSTRUCTIONS, text)
        self.assertIn("I want to change something in BioManager", text)
        self.assertIn("Help → Connect an AI assistant", text)

    def test_the_plugin_asks_for_the_address_and_holds_no_secret(self):
        manifest = json.loads((packages.PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["mcpServers"]["biomanager"]["url"], "${user_config.mcp_address}")
        self.assertIn("mcp_address", manifest["userConfig"])
        for path in packages.PLUGIN.rglob("*"):
            if path.is_file():
                self.assertNotIn("bmt_", path.read_text(encoding="utf-8"), path)
                self.assertLess(path.stat().st_size, 256 * 1024, path)
        self.assertGreaterEqual(len((packages.PLUGIN / "README.md").read_text(encoding="utf-8").split()), 40)

    def test_each_prompt_is_a_command(self):
        for name in packages.PROMPTS:
            text = (packages.PLUGIN / "commands" / f"{name.replace('_', '-')}.md").read_text(encoding="utf-8")
            self.assertTrue(text.startswith("---\ndescription: "), name)


class OnTheReleaseRunner(unittest.TestCase):
    """The release's publish job checks out only some files (its sparse
    checkout in .github/workflows/release.yml) and runs this script with the
    standard library alone. A module the tools import that isn't in that
    list stops the release (v3.1.0's first run: app/ai_blocks.py)."""

    def test_the_script_runs_from_the_files_the_publish_job_checks_out(self):
        import shutil
        import subprocess
        import sys
        import tempfile
        flow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        block = flow.split("sparse-checkout: |", 1)[1]
        paths = []
        for line in block.splitlines()[1:]:
            if not line.startswith("            ") or not line.strip():
                break
            paths.append(line.strip())
        self.assertIn("scripts/assistant-packages.py", paths)
        with tempfile.TemporaryDirectory() as tmp:
            for rel in paths:
                src, dst = ROOT / rel, Path(tmp) / rel
                if src.is_dir():
                    shutil.copytree(src, dst)
                else:
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
            r = subprocess.run([sys.executable, "-S", "scripts/assistant-packages.py", "--zips", "assets"],
                               cwd=tmp, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])


if __name__ == "__main__":
    unittest.main()
