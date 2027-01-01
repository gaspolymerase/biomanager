"""The AI's shared package (packages/biofamily-ai, docs/adr/0017): it stands
on its own, so BioAnalyst can pin it; an app tells it what it calls things;
and what BioManager told it is what its CLIs and errors say."""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import app  # noqa: F401 (puts the package on sys.path and configures it, as the app does)
from biofamily_ai import addresses, cli, host, providers

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "packages" / "biofamily-ai"


class OnItsOwn(unittest.TestCase):
    def test_it_imports_nothing_of_the_app(self):
        """Imported alone, as BioAnalyst imports it: no app, no Flask, no database."""
        code = ("import sys; sys.path[:0] = [sys.argv[1]]; "
                "import biofamily_ai, biofamily_ai.providers, biofamily_ai.cli, biofamily_ai.addresses; "
                "bad = sorted(m for m in sys.modules if m.split('.')[0] in ('app', 'flask', 'sqlalchemy')); "
                "print(bad); sys.exit(1 if bad else 0)")
        r = subprocess.run([sys.executable, "-I", "-c", code, str(PACKAGE)], capture_output=True, text=True,
                           cwd=str(PACKAGE), timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_its_sources_name_no_app_module(self):
        for path in (PACKAGE / "biofamily_ai").glob("*.py"):
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"(?m)^\s*(from|import) (app|flask|sqlalchemy)\b", path.name)

    def test_the_browser_files_are_where_it_says(self):
        import biofamily_ai
        for name in ("ai-text.js", "ai-blocks.js", "ai-attach.js", "ai-proposal.js", "ai-cell.js"):
            self.assertTrue((biofamily_ai.UI_DIR / name).is_file(), name)


class WhatBioManagerToldIt(unittest.TestCase):
    def test_its_names(self):
        self.assertEqual((host.name, host.server, host.token_env), ("BioManager", "biomanager", "BIOMANAGER_MCP_TOKEN"))
        self.assertEqual(cli._tool_name("mcp__biomanager__list_cages"), "list_cages")
        with self.assertRaises(TypeError):
            host.configure(nmae="typo")

    def test_the_cli_is_given_only_its_server_and_no_web(self):
        args = cli._claude_command("/bin/claude", Path("/tmp"), "http://127.0.0.1:5000/api/v1/mcp", "tok", "sys", "")
        self.assertEqual(args[args.index("--tools") + 1], "")
        self.assertEqual(args[args.index("--allowedTools") + 1], "mcp__biomanager")
        codex = cli._codex_command("/bin/codex", Path("/tmp"), "http://x/mcp", "tok", "", "gpt-5")
        self.assertIn('mcp_servers.biomanager.bearer_token_env_var="BIOMANAGER_MCP_TOKEN"', codex)
        self.assertFalse(any("tool_timeout_sec" in a for a in codex), "Codex's own default, as before")

    def test_an_app_whose_tools_take_long_says_so(self):
        """BioAnalyst: an analysis step can take an hour, and it may look things up on the web."""
        with mock.patch.multiple(host, tool_timeout_s=7200, server="benchanalyst"):
            args = cli._claude_command("/bin/claude", Path("/tmp"), "http://x/mcp", "tok", "sys", "", web=True)
            self.assertEqual(args[args.index("--tools") + 1], "WebSearch,WebFetch")
            self.assertEqual(args[args.index("--allowedTools") + 1], "mcp__benchanalyst,WebSearch,WebFetch")
            codex = cli._codex_command("/bin/codex", Path("/tmp"), "http://x/mcp", "tok", "", "gpt-5")
            self.assertIn("mcp_servers.benchanalyst.tool_timeout_sec=7200", codex)
            self.assertEqual(codex[-1], "-", "the words still come on stdin")

    def test_errors_name_the_app_and_where_to_fix_it(self):
        err = providers.ProviderError
        with self.assertRaisesRegex(err, r"Settings → AI panel"):
            list(providers.OpenAIProvider("http://127.0.0.1:1/v1", "").stream([], []))
        with self.assertRaises(addresses.RemoteRefused):
            addresses.check_local("https://api.openai.com/v1")
