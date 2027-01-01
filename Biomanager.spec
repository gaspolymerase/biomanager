# PyInstaller spec for BioManager desktop build.
#
# Build:   pyinstaller Biomanager.spec --clean --noconfirm
# Output:  dist/BioManager.app  (macOS)  /  dist/BioManager/  (Win/Linux)
#
# The spec bundles app/static, app/templates and app/translations as read-only
# resources (tests/test_i18n.py checks every folder in app/ is here). SQLite
# DB and user uploads land in ~/Library/Application Support/Biomanager/ at
# runtime (see app/paths.py).

import os
import sys

# noinspection PyUnresolvedReferences
from PyInstaller.utils.hooks import collect_submodules

block_cipher = None

datas = [
    ("app/static", "app/static"),
    ("app/templates", "app/templates"),
    # The Chinese (app/i18n.py): without it the desktop app is English whatever is chosen.
    ("app/translations", "app/translations"),
    # Opening a database an older version made upgrades it (app/upgrade.py).
    ("migrations", "migrations"),
    # The AI panel's shared scripts (packages/biofamily-ai, served at /static/ai/).
    ("packages/biofamily-ai/biofamily_ai/ui", "biofamily_ai/ui"),
]

# The version the app shows in About and compares in Check for Updates
# (desktop_updates.version()), from the release tag.
import tempfile
_version_dir = tempfile.mkdtemp(prefix="biomanager-version-")
with open(os.path.join(_version_dir, "VERSION"), "w") as _f:
    _f.write(os.environ.get("BIOMANAGER_VERSION", "0.1.0"))
datas.append((os.path.join(_version_dir, "VERSION"), "."))

# pywebview backends + Flask use a few modules PyInstaller's static analysis
# can miss.
hiddenimports = (
    collect_submodules("webview")
    + collect_submodules("sqlalchemy.dialects.sqlite")
    + ["psycopg"]
    + collect_submodules("alembic")
    # migrations/ ships as files that Alembic runs (datas above), so the
    # analysis never sees what they import: env.py's logging.config, and
    # each revision's migrations.helpers.
    + ["json", "logging.config", "logging.handlers", "migrations", "migrations.helpers"]
    # The AI's shared package (packages/biofamily-ai, on pathex below).
    + ["biofamily_ai", "biofamily_ai.addresses", "biofamily_ai.cli", "biofamily_ai.host", "biofamily_ai.providers"]
)
if sys.platform == "darwin":
    # The Mac's own Calendar (app/mac_calendar.py), imported only once asked for.
    hiddenimports += ["EventKit", "Foundation", "objc"]
if sys.platform.startswith("linux"):
    # On Linux the window is Qt WebEngine (pip install "pywebview[qt]"),
    # which pywebview imports only once it has picked a backend.
    hiddenimports += collect_submodules("qtpy") + [
        "PyQt6.QtWebEngineWidgets", "PyQt6.QtWebEngineCore", "PyQt6.QtWebChannel",
        "PyQt6.QtNetwork", "PyQt6.QtPrintSupport",
    ]


a = Analysis(
    ["desktop.py"],
    # packages/biofamily-ai: the AI's shared package (app/__init__.py), bundled as a module.
    pathex=[".", "packages/biofamily-ai"],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
# app/static/uploads/ holds the lab's own uploaded files on a machine that has
# run the app from source. It is data, not part of the app: never ship it.
_uploads = os.path.join("app", "static", "uploads")
a.datas = [entry for entry in a.datas if not entry[0].startswith(_uploads)]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

# Python's UTF-8 mode, as on macOS and Linux. Without it a file opened with no
# encoding is read in the Windows code page: GBK on a Chinese PC, where the
# app's own UTF-8 files then fail to read and it never starts.
exe = EXE(
    pyz,
    a.scripts,
    [("X utf8", None, "OPTION")],
    exclude_binaries=True,
    name="BioManager",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="desktop/BioManager.ico" if sys.platform == "win32" else None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="BioManager",
)
app = BUNDLE(
    coll,
    name="BioManager.app",
    icon="desktop/BioManager.icns",
    bundle_identifier="org.biomanager.desktop",
    info_plist={
        "NSHighResolutionCapable": "True",
        "LSBackgroundOnly": "False",
        "CFBundleShortVersionString": os.environ.get("BIOMANAGER_VERSION", "0.1.0"),
        "CFBundleVersion": os.environ.get("BIOMANAGER_VERSION", "0.1.0"),
        # The languages the app speaks. Without them a Mac runs it, and its
        # window, in English whatever the Mac is set to (app/i18n.py).
        "CFBundleDevelopmentRegion": "en",
        "CFBundleLocalizations": ["en", "zh-Hans"],
        "CFBundleAllowMixedLocalizations": True,
        # What macOS says when the app first asks for the calendars (Calendar
        # → Mac Calendar, app/mac_calendar.py). Without them macOS stops the
        # app the moment it asks. The first for macOS 14 and later.
        "NSCalendarsFullAccessUsageDescription": "BioManager keeps a calendar called BioManager up to date with your lab's calendar.",
        "NSCalendarsUsageDescription": "BioManager keeps a calendar called BioManager up to date with your lab's calendar.",
    },
)
