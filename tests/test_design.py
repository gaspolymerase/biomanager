"""The interface's few rules (docs/DEVELOPMENT.md → Interface design), read
from the source so they don't drift: the app asks with its own dialog,
never the browser's; every dialog is the app's dialog and has a name;
text sizes come from the type scale; and no template has an inline
event handler, which the pages' script policy would block."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from tests.base import AppTestCase

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"

# What people's eyes read in: page scripts, templates, the page stylesheets
# and the sources the built bundles come from (not the bundles themselves).
SCRIPTS = [*APP.glob("static/*.js"), *APP.glob("static/offline/*.js"),
           *(ROOT / "packages" / "biofamily-ai" / "biofamily_ai" / "ui").glob("*.js"),
           *(ROOT / "frontend" / "src").rglob("*.js")]
TEMPLATES = list((APP / "templates").rglob("*.html"))
STYLES = [p for p in APP.glob("static/*.css") if p.name != "tailwind.css"] + list((ROOT / "frontend" / "src").glob("*.css"))

# The type scale (tailwind.css, "Type scale"): 10 for dense grids, 11–17 for
# the interface, 22 and 28 for titles, 16 for a phone's fields, 32 and 40
# for display numbers. 0 hides a label's text and keeps its icon.
SCALE = {0, 10, 11, 12, 13, 15, 16, 17, 22, 28, 32, 40}


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _where(path: Path, text: str, at: int) -> str:
    return f"{path.relative_to(ROOT)}:{text.count(chr(10), 0, at) + 1}"


class AsksInItsOwnDialog(unittest.TestCase):
    # alert( confirm( prompt( on their own or as window.…, not as a method
    # (BioDialog.confirm) or a word in a comment.
    NATIVE = re.compile(r"(?<![\w.$])(?:window\.)?(alert|confirm|prompt)\(")
    # Where the browser's is the fallback when the app's isn't on the page.
    ALLOWED = {"dialogs.js", "util.js"}

    def test_no_native_alert_confirm_or_prompt(self):
        found = []
        for path in SCRIPTS + TEMPLATES:
            if path.name in self.ALLOWED:
                continue
            text = _read(path)
            for m in self.NATIVE.finditer(text):
                line = text[text.rfind("\n", 0, m.start()) + 1:m.start()]
                if "//" in line or line.lstrip().startswith("*"):
                    continue
                found.append(_where(path, text, m.start()))
        self.assertEqual(found, [], "use BioDialog.alert / confirm / prompt (static/dialogs.js)")


class NoInlineHandlers(unittest.TestCase):
    # The pages' Content-Security-Policy allows only scripts with a nonce, so
    # an onclick="…" in a template never runs: a box meant to stay ticked
    # could be unticked. Behaviour goes in the page scripts.
    INLINE = re.compile(r"<[a-z][^>]*[\s}]on[a-z]+\s*=\s*[\"']", re.I)

    def test_no_onclick_or_other_inline_handler(self):
        found = [_where(path, text, m.start()) for path in TEMPLATES
                 for text in [_read(path)] for m in self.INLINE.finditer(text)]
        self.assertEqual(found, [], "inline event handlers the browser blocks")


class EveryDialog(unittest.TestCase):
    def test_has_a_class_and_a_name(self):
        found = []
        for path in TEMPLATES:
            text = _read(path)
            for m in re.finditer(r"<dialog\b[^>]*>", text):
                tag = m.group(0)
                if 'class="' not in tag or not re.search(r"\baria-label(ledby)?=", tag):
                    found.append(_where(path, text, m.start()))
        self.assertEqual(found, [], "a <dialog> needs a class (record-dialog) and aria-labelledby or aria-label")


class Motion(unittest.TestCase):
    """What a click opens settles without overshooting (tailwind.css
    --ease-settle): a bounce is for something thrown, and nothing in the
    interface is. The loading animations (loader.css) are drawings that
    play, not the interface answering, and keep their bounce."""

    CURVE = re.compile(r"cubic-bezier\(\s*([-\d.]+)\s*,\s*([-\d.]+)\s*,\s*([-\d.]+)\s*,\s*([-\d.]+)\s*\)")

    def test_no_curve_overshoots(self):
        found = []
        for path in STYLES:
            if path.name == "loader.css":
                continue
            text = _read(path)
            for m in self.CURVE.finditer(text):
                y1, y2 = float(m.group(2)), float(m.group(4))
                if not (0 <= y1 <= 1 and 0 <= y2 <= 1):
                    found.append(_where(path, text, m.start()))
            if "--ease-spring" in text:
                found.append(f"{path.relative_to(ROOT)}: --ease-spring (use --ease-settle)")
        self.assertEqual(found, [], "an interface curve overshoots: use var(--ease-settle)")

    DURATION = re.compile(r"(?<![\w.-])(\d*\.?\d+)(m?s)\b")

    def test_durations_are_the_motion_tokens(self):
        """Like things move alike, and Slow motion (/design) can slow them
        all: a transition or animation takes a --dur-* token (tailwind.css),
        a script's animation BioMotion.ms or .lasts. A loop that plays (a
        spinner, a loader) and a highlight that lingers a second or more
        keep their own time; Reduce Motion's !important "none" too."""
        found = []
        for path in STYLES:
            if path.name == "loader.css":
                continue
            text = _read(path)
            at = 0
            for line in text.split("\n"):
                code = line.split("/*")[0]
                if (("transition" in code or "animation" in code) and "infinite" not in code
                        and "!important" not in code and not code.strip().startswith("--")):
                    for m in self.DURATION.finditer(code):
                        seconds = float(m.group(1)) / (1000 if m.group(2) == "ms" else 1)
                        if seconds < 1:
                            found.append(f"{_where(path, text, at + m.start())} {m.group(0)}")
                    if re.search(r"\bduration-\d", code):
                        found.append(f"{_where(path, text, at)} a Tailwind duration-<n>: use duration-(--dur-…)")
                at += len(line) + 1
        for path in SCRIPTS:
            text = _read(path)
            for m in re.finditer(r"\bduration:\s*\d", text):
                found.append(f"{_where(path, text, m.start())} a script's own duration: use BioMotion.ms")
        self.assertEqual(found, [], "a duration is a --dur-* token (frontend/src/tailwind.css, Motion)")

    def test_reduce_motion_keeps_a_fade(self):
        """Reduce Motion takes the movement away, not the feedback: what
        comes and goes still fades in and out."""
        text = _read(ROOT / "frontend" / "src" / "tailwind.css")
        block = text[text.index("/* Reduce Motion: nothing slides"):]
        block = block[:block.index("@keyframes fade-in")]
        for piece in ("dialog[open]", "::backdrop", ".menu", ".toast", "animation-name: fade-in"):
            self.assertIn(piece, block)
        self.assertIn("reduced()", _read(APP / "static" / "dialogs.js"), "a dialog fades out under Reduce Motion")


class TextSizes(unittest.TestCase):
    TAILWIND = re.compile(r"text-\[(\d+(?:\.\d+)?)px\]")
    CSS = re.compile(r"font-size:\s*(\d+(?:\.\d+)?)px")

    def test_on_the_type_scale(self):
        found = []
        for path in SCRIPTS + TEMPLATES + STYLES + list(APP.glob("*.py")):
            text = _read(path)
            for pattern in (self.TAILWIND, self.CSS):
                for m in pattern.finditer(text):
                    if float(m.group(1)) not in SCALE:
                        found.append(f"{_where(path, text, m.start())} {m.group(0)}")
        self.assertEqual(found, [], f"text sizes come from the scale: {sorted(SCALE)}")


class TextColours(unittest.TestCase):
    """Text tokens are readable on what they sit on: 4.5:1 (WCAG AA) in light
    and dark mode, read from the tokens in frontend/src/tailwind.css."""

    # (text, background): the pairs the interface uses for words.
    PAIRS = [("muted", bg) for bg in ("canvas", "surface", "recess", "sand-200")] + [
        ("ink-soft", "canvas"), ("ink-soft", "surface"),
        ("brand-700", "canvas"), ("brand-700", "surface"), ("brand-700", "brand-50"),
        ("info-700", "info-50"), ("ok-700", "ok-50"), ("warn-700", "warn-50"), ("danger-700", "danger-50"),
        ("on-brand", "brand-700"),
    ]

    @staticmethod
    def tokens(block: str) -> dict:
        return dict(re.findall(r"--color-([a-z0-9-]+):\s*(#[0-9A-Fa-f]{6})", block))

    @staticmethod
    def ratio(a: str, b: str) -> float:
        def lum(h):
            c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            c = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
            return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
        hi, lo = sorted((lum(a), lum(b)), reverse=True)
        return (hi + 0.05) / (lo + 0.05)

    def test_text_is_readable_in_light_and_dark(self):
        css = _read(ROOT / "frontend" / "src" / "tailwind.css")
        light = self.tokens(css[css.index("@theme {"):css.index("@media (prefers-color-scheme: dark)")])
        dark_block = css[css.index("@media (prefers-color-scheme: dark)"):]
        dark = {**light, **self.tokens(dark_block[:dark_block.index("\n}\n")])}
        low = [f"{mode}: {fg} on {bg} {self.ratio(colours[fg], colours[bg]):.2f}"
               for mode, colours in (("light", light), ("dark", dark)) for fg, bg in self.PAIRS
               if self.ratio(colours[fg], colours[bg]) < 4.5]
        self.assertEqual(low, [], "text needs 4.5:1 on its background")

    def test_the_mono_look_with_ink_is_readable_in_light_and_dark(self):
        # The Mono theme: the look's greys (static/appearance.css) over the
        # app's own tokens, and Ink's accent (app/appearance.py).
        from app import appearance
        css = _read(ROOT / "frontend" / "src" / "tailwind.css")
        light = self.tokens(css[css.index("@theme {"):css.index("@media (prefers-color-scheme: dark)")])
        dark_block = css[css.index("@media (prefers-color-scheme: dark)"):]
        dark = {**light, **self.tokens(dark_block[:dark_block.index("\n}\n")])}
        mono = _read(APP / "static" / "appearance.css")
        mono = mono[mono.index(':root[data-look="mono"] {'):]
        mono_dark = mono[mono.index("@media (prefers-color-scheme: dark)"):]
        ink = lambda ramp, on: {**{f"brand-{k}": v for k, v in ramp.items()}, "on-brand": on}
        light = {**light, **self.tokens(mono[:mono.index("\n}\n")]), **ink(appearance.INK_LIGHT, "#FFFFFF")}
        dark = {**dark, **self.tokens(mono_dark[:mono_dark.index("\n  }\n")]), **ink(appearance.INK_DARK, "#0D0D0D")}
        low = [f"{mode}: {fg} on {bg} {self.ratio(colours[fg], colours[bg]):.2f}"
               for mode, colours in (("light", light), ("dark", dark)) for fg, bg in self.PAIRS
               if self.ratio(colours[fg], colours[bg]) < 4.5]
        self.assertEqual(low, [], "text needs 4.5:1 on its background")


class Gallery(AppTestCase):
    """/design shows the shared pieces to an admin, and to no one else."""

    def test_an_admin_sees_every_piece(self):
        html = self.get_ok(self.a, "/design")
        for piece in ('class="record-dialog', 'class="seg', 'class="dt-chips"', 'class="menu"', 'data-tone="brand"',
                      'class="empty-state"', 'class="dt-empty"', '<datalist id="gallery-strains">'):
            self.assertIn(piece, html)

    def test_a_member_is_turned_away(self):
        response = self.m.get("/design")
        self.assertEqual(response.status_code, 302)


if __name__ == "__main__":
    unittest.main()
