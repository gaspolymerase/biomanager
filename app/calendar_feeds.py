"""The calendars a person brings in from outside: subscriptions to a
remote .ics address (read with `icalendar`, kept ten minutes) and a linked
Google Calendar (OAuth, read only), each turned into the calendar page's
item shape. Only the calendar's pages call these (app/calendar_routes.py).
"""
from __future__ import annotations

import http.client
import ipaddress
import logging
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING

from .i18n import gettext

if TYPE_CHECKING:
    from .models import CalendarSubscription, GoogleCalendarLink


# ---------------------------------------------------------------------------
# Calendar subscriptions (ICS) — fetch a remote .ics URL, parse it with the
# `icalendar` library, cache the parsed events for ~10 min, and surface them
# in TOAST UI Calendar's schedule shape.
# ---------------------------------------------------------------------------

ICS_CACHE_TTL = timedelta(minutes=10)
ICS_MAX_BYTES = 10 * 1024 * 1024   # a busy calendar's whole history is a few MB
ICS_TIMEOUT = 15                   # seconds for any one connect or read
ICS_DEADLINE = 60                  # seconds for the whole download

log = logging.getLogger(__name__)


class FeedRefused(Exception):
    """Why a subscription's address isn't fetched, in the person's words."""


# A subscription is fetched by the server, as the server, for whoever added
# it, and anyone signed in may add one (a guest pass too). So it reads only
# calendars on the internet: no file:// or ftp://, and no address inside the
# lab's network or on the server itself, checked on the address actually
# connected to (after every redirect, and whatever the name resolved to a
# moment earlier). docs/adr/0013.

def feed_url(url: str) -> str:
    """The address to keep for a subscription, or FeedRefused. Calendars
    publish their feeds as webcal://, which is https underneath."""
    url = (url or "").strip()
    if url[:9].lower() == "webcal://":
        url = "https://" + url[9:]
    parts = urllib.parse.urlsplit(url)
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise FeedRefused(gettext("A calendar subscription needs an address starting https://, http:// or webcal://."))
    return url


def _address_refused(ip) -> bool:
    """True for an address that isn't on the public internet: loopback,
    private, link-local (cloud metadata), shared (Tailscale), multicast."""
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_unspecified


def _inside() -> FeedRefused:
    return FeedRefused(gettext("That address is inside the lab's network or on this server, so BioManager won't read it. Subscribe to a calendar on the internet."))


def _ip(text: str):
    return ipaddress.ip_address(text.split("%", 1)[0])


def _connect_checked(address, timeout=None, source_address=None, *args, **kwargs):
    """socket.create_connection, refusing every address that isn't public.
    The check is on the addresses connected to, so a name that answers
    differently the second time it is asked still can't reach inside."""
    host, port = address
    found = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
    if not found or any(_address_refused(_ip(info[4][0])) for info in found):
        raise _inside()
    error: OSError | None = None
    for family, kind, proto, _canon, sockaddr in found:
        sock = socket.socket(family, kind, proto)
        try:
            if isinstance(timeout, (int, float)):
                sock.settimeout(timeout)
            if source_address:
                sock.bind(source_address)
            sock.connect(sockaddr)
            return sock
        except OSError as exc:
            error = exc
            sock.close()
    raise error or OSError(f"no address for {host}")


class _CheckedHTTP(http.client.HTTPConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = _connect_checked


class _CheckedHTTPS(http.client.HTTPSConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = _connect_checked


def _connection_for(req, checked, plain):
    """Through a proxy the server's admin set, the connection is to the
    proxy, which reaches the calendar: check the calendar's name instead
    (a name only the proxy can resolve is let through)."""
    if not (req.has_proxy() or getattr(req, "_tunnel_host", None)):
        return checked
    host = urllib.parse.urlsplit(req.full_url).hostname or ""
    try:
        found = socket.getaddrinfo(host, None, 0, socket.SOCK_STREAM)
    except socket.gaierror:
        return plain
    if any(_address_refused(_ip(info[4][0])) for info in found):
        raise _inside()
    return plain


class _HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_connection_for(req, _CheckedHTTP, http.client.HTTPConnection), req)


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_connection_for(req, _CheckedHTTPS, http.client.HTTPSConnection), req,
                            context=self._context)


class _Redirects(urllib.request.HTTPRedirectHandler):
    max_redirections = 5

    def http_error_302(self, req, fp, code, msg, headers):
        # Before urllib's own check, which refuses file:// too but only says "302".
        location = headers.get("location") or headers.get("uri")
        if location:
            feed_url(urllib.parse.urljoin(req.full_url, location))
        return super().http_error_302(req, fp, code, msg, headers)

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


def _opener() -> urllib.request.OpenerDirector:
    """http and https only: none of build_opener's file, ftp or data handlers."""
    opener = urllib.request.OpenerDirector()
    for handler in (urllib.request.ProxyHandler(), _HTTPHandler(), _HTTPSHandler(), _Redirects(),
                    urllib.request.HTTPDefaultErrorHandler(), urllib.request.HTTPErrorProcessor()):
        opener.add_handler(handler)
    return opener


def _download(url: str) -> bytes:
    req = urllib.request.Request(feed_url(url), headers={"User-Agent": "BioManager-Calendar/1.0"})
    deadline = time.monotonic() + ICS_DEADLINE
    chunks: list[bytes] = []
    size = 0
    with _opener().open(req, timeout=ICS_TIMEOUT) as resp:
        while True:
            chunk = resp.read1(65536)
            if not chunk:
                break
            size += len(chunk)
            if size > ICS_MAX_BYTES:
                raise FeedRefused(gettext("That calendar is larger than %(size)s MB, so it wasn't read.",
                                          size=ICS_MAX_BYTES // (1024 * 1024)))
            if time.monotonic() > deadline:
                raise FeedRefused(gettext("That calendar took too long to download."))
            chunks.append(chunk)
    return b"".join(chunks)


def _plain_error(exc: Exception) -> str:
    """What went wrong, without the server's own error text: that can quote
    what was read, or say which ports answer inside the lab's network."""
    if isinstance(exc, FeedRefused):
        return str(exc)
    if isinstance(exc, urllib.error.HTTPError):
        return gettext("The calendar's server answered with an error (%(code)s).", code=exc.code)
    if isinstance(exc, (urllib.error.URLError, OSError)):
        return gettext("Couldn't reach that address.")
    if isinstance(exc, ValueError):
        return gettext("That address isn't an iCal calendar.")
    return gettext("Couldn't read that calendar.")


def fetch_ics_subscription(sub: "CalendarSubscription", session, force: bool = False) -> list[dict]:
    """Fetch + parse `sub.url`. Returns a list of TOAST UI schedule dicts.
    Honors a 10-minute cache so repeated /calendar/events.json hits don't
    hammer the source. Errors are stored on `sub.last_error` (non-fatal —
    we just return whatever the previous cache had)."""
    import json as _json
    now = datetime.utcnow()

    try:
        feed_url(sub.url)
    except FeedRefused as exc:
        # Saved before addresses were checked: keep nothing it read.
        sub.last_error = str(exc)
        sub.cached_payload = ""
        session.add(sub)
        session.commit()
        return []

    if (
        not force
        and sub.cached_payload
        and sub.last_fetched_at
        and now - sub.last_fetched_at < ICS_CACHE_TTL
    ):
        try:
            return _json.loads(sub.cached_payload)
        except _json.JSONDecodeError:
            pass  # fall through to refetch

    try:
        events = _do_fetch_ics(sub.url, sub.color or "#10b981", sub.id)
        sub.cached_payload = _json.dumps(events)
        sub.last_fetched_at = now
        sub.last_error = ""
        session.add(sub)
        session.commit()
        return events
    except Exception as exc:
        log.info("Calendar subscription %s could not be read: %s: %s", sub.id, type(exc).__name__, exc)
        sub.last_error = _plain_error(exc)
        if isinstance(exc, FeedRefused):
            sub.cached_payload = ""
        session.add(sub)
        session.commit()
        # Return whatever's cached if available — better than nothing.
        if sub.cached_payload:
            try:
                return _json.loads(sub.cached_payload)
            except _json.JSONDecodeError:
                return []
        return []


def _do_fetch_ics(url: str, color: str, sub_id: int) -> list[dict]:
    """Fetch one ICS URL and translate VEVENTs into TOAST UI schedule shape."""
    from icalendar import Calendar as _Calendar  # local import to keep cold-start fast

    raw = _download(url)

    cal = _Calendar.from_ical(raw)
    out: list[dict] = []
    for component in cal.walk("VEVENT"):
        try:
            uid = str(component.get("UID") or f"sub-{sub_id}-{len(out)}")
            summary = str(component.get("SUMMARY") or "(no title)")
            description = str(component.get("DESCRIPTION") or "")
            dtstart = component.get("DTSTART")
            dtend = component.get("DTEND") or dtstart
            if dtstart is None:
                continue
            start_val = dtstart.dt
            end_val = dtend.dt if dtend is not None else start_val
            is_all_day = isinstance(start_val, date) and not isinstance(start_val, datetime)
            if is_all_day:
                start_iso = datetime.combine(start_val, datetime.min.time()).isoformat()
                # ICS DTEND for all-day is exclusive; subtract a day for display.
                effective_end = end_val - timedelta(days=1) if isinstance(end_val, date) and end_val > start_val else start_val
                end_iso = datetime.combine(effective_end, datetime.max.time()).isoformat()
            else:
                start_iso = (start_val if isinstance(start_val, datetime) else datetime.combine(start_val, datetime.min.time())).isoformat()
                end_iso = (end_val if isinstance(end_val, datetime) else datetime.combine(end_val, datetime.max.time())).isoformat()
            out.append({
                "id": f"sub-{sub_id}-{uid}",
                "kind": "subscription",
                "calendarId": f"sub-{sub_id}",
                "title": summary,
                "category": "allday" if is_all_day else "time",
                "isAllday": is_all_day,
                "start": start_iso,
                "end": end_iso,
                "backgroundColor": color,
                "borderColor": color,
                "body": description,
                "isReadOnly": True,
                "raw": {"subId": sub_id, "uid": uid},
            })
        except Exception:
            # Skip individual broken VEVENTs but keep the rest.
            continue
    return out


# ---------------------------------------------------------------------------
# Google Calendar OAuth (Pass 3)
# ---------------------------------------------------------------------------

GOOGLE_OAUTH_SCOPES = [
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/userinfo.email",
    "openid",
]


def google_oauth_configured() -> bool:
    import os
    return bool(os.environ.get("GOOGLE_OAUTH_CLIENT_ID") and os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET"))


def google_client_config(redirect_uri: str) -> dict:
    """The dict that google_auth_oauthlib expects when no client_secrets.json
    file is present — we just synthesize it from env vars."""
    import os
    return {
        "web": {
            "client_id": os.environ["GOOGLE_OAUTH_CLIENT_ID"],
            "client_secret": os.environ["GOOGLE_OAUTH_CLIENT_SECRET"],
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [redirect_uri],
        }
    }


def fetch_google_calendar_items(link: "GoogleCalendarLink", session, start_dt=None, end_dt=None) -> list[dict]:
    """Read events from one connected Google Calendar. Returns TOAST UI
    schedule shape. Refresh-token-based — we never need an interactive login
    after the initial OAuth."""
    import os
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    creds = Credentials(
        token=link.access_token or None,
        refresh_token=link.refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=os.environ.get("GOOGLE_OAUTH_CLIENT_ID"),
        client_secret=os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET"),
        scopes=GOOGLE_OAUTH_SCOPES,
    )
    service = build("calendar", "v3", credentials=creds, cache_discovery=False)

    # Default to ±60 days if no window given.
    if start_dt is None:
        start_dt = datetime.utcnow() - timedelta(days=60)
    if end_dt is None:
        end_dt = datetime.utcnow() + timedelta(days=60)
    time_min = start_dt.isoformat() + "Z" if start_dt.tzinfo is None else start_dt.isoformat()
    time_max = end_dt.isoformat() + "Z" if end_dt.tzinfo is None else end_dt.isoformat()

    resp = service.events().list(
        calendarId=link.calendar_id or "primary",
        timeMin=time_min,
        timeMax=time_max,
        singleEvents=True,
        orderBy="startTime",
        maxResults=500,
    ).execute()

    # Persist any refreshed access token so we don't refresh on every call.
    if creds.token and creds.token != link.access_token:
        link.access_token = creds.token
        link.token_expiry = creds.expiry
    link.last_synced_at = datetime.utcnow()
    session.add(link)
    session.commit()

    out: list[dict] = []
    for ev in resp.get("items", []):
        try:
            start = ev["start"]
            end = ev.get("end", start)
            is_all_day = "date" in start
            if is_all_day:
                start_iso = datetime.fromisoformat(start["date"]).isoformat()
                # Google's all-day end is exclusive — subtract a day for display.
                end_date = datetime.fromisoformat(end["date"]) - timedelta(days=1)
                end_iso = datetime.combine(end_date.date(), datetime.max.time()).isoformat()
            else:
                start_iso = start["dateTime"]
                end_iso = end.get("dateTime", start["dateTime"])
            out.append({
                "id": f"google-{link.id}-{ev['id']}",
                "kind": "google",
                "calendarId": "google",
                "title": ev.get("summary") or "(no title)",
                "category": "allday" if is_all_day else "time",
                "isAllday": is_all_day,
                "start": start_iso,
                "end": end_iso,
                "backgroundColor": link.color or "#ef4444",
                "borderColor": link.color or "#ef4444",
                "body": ev.get("description") or "",
                "isReadOnly": True,
                "raw": {"linkId": link.id, "googleEventId": ev["id"], "htmlLink": ev.get("htmlLink", "")},
            })
        except Exception:
            continue
    return out
