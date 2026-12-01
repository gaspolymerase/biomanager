"""Desktop entrypoint: serves the Flask app in a background thread and opens
it inside a native pywebview window.

Run from source:   python desktop.py
Bundled app:       double-click Biomanager.app (built via Biomanager.spec)
"""
from __future__ import annotations

import os
import socket
import sys

# Asked by ssh for a password (SSH_ASKPASS, set by app/server_setup.py when
# the server set-up signs in with one): print it and stop, before anything
# else starts. Windows has no shell script to do this, so the app does it.
if os.environ.get("BIOMANAGER_ASKPASS") == "1":
    # Straight to the pipe ssh gave it: the windowed app may have no sys.stdout.
    os.write(1, (os.environ.get("BIOMANAGER_SSH_PASSWORD", "") + "\n").encode("utf-8"))
    sys.exit(0)

import ssl

# A packaged Python looks for the certificates it trusts where it was built:
# a folder on the build machine that no other computer has. Then every https
# address fails — the lab's server in "Open your lab", updates, moving a lab —
# and plain http too, where the server sends it on to https. When that folder
# isn't here, use certifi's list, which the app carries.
_trust = ssl.get_default_verify_paths()
if not os.environ.get("SSL_CERT_FILE") and _trust.cafile is None and _trust.capath is None:
    try:
        import certifi
        os.environ["SSL_CERT_FILE"] = certifi.where()
    except ImportError:
        pass

import threading
import time
from pathlib import Path
from urllib.request import urlopen

import webview

# Start a new lab, or bring back one set aside, if that was asked for: this
# lab moves aside, whole, before anything opens its database (app/paths.py).
from app import paths as _paths  # noqa: E402
LAB_RESTORED = _paths.restore_asked_for()
LAB_SET_ASIDE = _paths.set_lab_aside()

from app.app import app  # noqa: E402

# Only this machine can reach the desktop app (it binds 127.0.0.1 on a random
# port), so creating its first account does not need the server setup code.
# Sharing the lab on the network (app/devices.py) listens there as well, and
# marks those requests, which never get the desktop's own pages.
app.config["LOCAL_SETUP"] = True
# Said on the sign-in page until the new lab has its first account.
app.config["LAB_SET_ASIDE"] = str(LAB_SET_ASIDE or "")
# A lab brought back: the sign-in says so, and where the one it replaced went.
app.config["LAB_RESTORED"] = LAB_RESTORED if LAB_SET_ASIDE else ""
# "Automatic" language in this window: the computer's (app/i18n.py).
from app import i18n  # noqa: E402
app.config["COMPUTER_LANGUAGE"] = i18n.system_language()


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _choose_port() -> int:
    """The same port as last time, when it is free. The window keeps its
    sign-in and tabs per address (http://127.0.0.1:<port>), so a new port
    each launch would start it afresh every time."""
    pinned = int(os.environ.get("BIOMANAGER_PORT") or 0)
    if pinned:
        return pinned
    import desktop_updates
    saved = int(desktop_updates.load_prefs().get("port") or 0)
    if saved and _port_free(saved):
        return saved
    port = _pick_free_port()
    desktop_updates.save_prefs(port=port)
    return port


def _run_flask(port: int) -> None:
    # threaded=True so concurrent requests (autosave + page navigation) don't
    # deadlock. use_reloader=False because the reloader spawns a child
    # process that webview can't follow.
    app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False, threaded=True)


def _wait_until_ready(url: str, timeout_s: float = 8.0) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            urlopen(url, timeout=0.5).read()
            return
        except Exception:
            time.sleep(0.1)


def main() -> int:
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        # Before pywebview loads .NET, which refuses DLLs a downloaded zip
        # marked as from the internet (desktop_windows.py).
        import desktop_windows
        desktop_windows.unblock(Path(sys._MEIPASS))

    # Linux: the window drawn in software where OpenGL would stop the app
    # (desktop_linux.py); the marker is taken away once the window shows.
    window_marker = None
    if sys.platform.startswith("linux"):
        import desktop_linux
        import desktop_updates
        from app.paths import data_dir as _data_dir
        window_marker = _data_dir() / "window-starting"
        why = desktop_linux.software_rendering(window_marker, desktop_updates.load_prefs())
        if why:
            print(f"BioManager: drawing the window in software ({why}).", file=sys.stderr, flush=True)
            if why == "the window didn't open last time":
                desktop_updates.save_prefs(software_window=True)
        try:
            window_marker.write_text("1", encoding="utf-8")
        except OSError:
            window_marker = None

    # BIOMANAGER_PORT pins the port, so the release workflow can check that a
    # freshly built app answers; otherwise last time's, or any free one.
    port = _choose_port()
    server_thread = threading.Thread(target=_run_flask, args=(port,), daemon=True)
    server_thread.start()

    url = f"http://127.0.0.1:{port}/"
    _wait_until_ready(url)

    # Keep this computer's copy of the lab server fresh, if it is set up to
    # (Settings → Keep a copy of your lab server; app/lab_copy.py).
    from app import lab_copy
    lab_copy.start_background(app)
    # Share this computer's lab on the network again if it was shared, and
    # say hello to the lab it is linked to (app/devices.py).
    from app import devices
    devices.start_background(app)
    # On a Mac, the calendar in the Mac's own Calendar app, if it is set up
    # (Calendar → Mac Calendar; app/mac_calendar.py).
    from app import mac_calendar
    mac_calendar.start_background(app)

    import desktop_menu
    desktop_menu._state["local_url"] = url
    # The lab this computer joined, through its relay, never the server's
    # pages themselves (app/desktop_join.py, app/relay.py); else this
    # computer's own. A window that opened a server's address before joining
    # was a thing asks to join that lab first.
    from urllib.parse import quote
    from app import desktop_join
    shown = devices.window_url()
    lab_url = desktop_join.start_relay() if shown == "relay" else ""
    if lab_url:
        target = lab_url + "/"
    elif shown and shown != "relay":
        target = url + "open-lab?address=" + quote(shown, safe="")
    else:
        target = url
    # Windows 10 may lack what the window needs, and pywebview would then use
    # Internet Explorer's engine, which can't run the app: the web browser
    # instead (desktop_windows.py).
    if sys.platform == "win32":
        import desktop_windows
        reason = desktop_windows.missing()
        if reason:
            # A browser has no Go menu to come back with: when the window
            # would open another lab, the browser opens this computer's page
            # offering that lab or this computer's own (app/door.py elsewhere).
            desktop_windows.run_in_browser(url + "lab-elsewhere" if target != url else url, reason)
            return 0
    window = webview.create_window(
        "BioManager",
        target,
        width=1280,
        height=820,
        min_size=(960, 600),
        confirm_close=False,
        js_api=desktop_menu.DesktopApi(),
    )
    # On a Mac the window draws no title bar: the page runs to the top, with
    # the traffic lights over its sidebar (desktop_mac.py).
    if sys.platform == "darwin":
        import desktop_mac
        window.events.before_show += desktop_mac.prepare
    if window_marker is not None:
        window.events.shown += lambda: window_marker.unlink(missing_ok=True)
    # gui=None lets pywebview pick the native backend (cocoa on macOS,
    # edgechromium on Windows, gtk/qt on Linux). On a Mac the full menu bar
    # replaces pywebview's once the window is up; elsewhere pywebview's own
    # menus carry the same destinations (desktop_menu.py). Either way the
    # app checks for a newer release, at most once a day.
    menus = [] if sys.platform == "darwin" else desktop_menu.plain_menus()
    # Not private mode (pywebview's default), which forgets the sign-in and
    # the open tabs at every launch. Windows and Linux keep that browser data
    # in the data folder; a Mac keeps it where WebKit keeps every app's.
    from app.paths import data_dir
    storage = data_dir() / "window"
    storage.mkdir(parents=True, exist_ok=True)
    # A file the lab keeps (an attachment, a sheet's Export) is saved with
    # the Save dialog. pywebview's default refuses every download, so a
    # click on one did nothing, or replaced the window with the bare file
    # (#183). A link to one carries `download` (frontend/src/util.js
    # openFile), or a picture, a PDF or a CSV would still take the window.
    webview.settings["ALLOW_DOWNLOADS"] = True
    try:
        webview.start(desktop_menu.start, (window,), debug=False, menu=menus,
                      private_mode=False, storage_path=str(storage))
    except Exception as error:
        if sys.platform == "win32":
            desktop_windows.run_in_browser(target, "failed", error)
        elif sys.platform.startswith("linux"):
            # A computer without the graphics libraries Qt's window needs
            # (desktop_linux.py): not a window that failed to draw.
            if window_marker is not None:
                window_marker.unlink(missing_ok=True)
            desktop_linux.run_in_browser(url + "lab-elsewhere" if target != url else url, error)
        else:
            raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
