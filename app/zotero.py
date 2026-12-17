"""Paper notes made from a Zotero library: each paper added to it (or to one
of its collections) becomes a Reading page in its owner's notebook.

A person connects with a read-only API key from zotero.org (Settings →
Security → Create new private key, with "Allow library access"). The key
says whose it is (/keys/current), so it is all they type; they then pick
the library (their own or a group's), a collection or the whole library,
and the topic the notes go in. Zotero has to sync to zotero.org: the app
reads its web API (api.zotero.org, the only host it reaches here), never
the Zotero program on the computer.

A check asks only for what changed since the library version last read
(`since`), so a check with nothing new is one short request. It runs when
the person opens the notebook, at most every few minutes, and on **Check
now**. A paper gets one note, ever: its item key is kept in `seen` once a
note is made, so editing the paper in Zotero, or deleting the note, does
not make another.

A paper's PDF and its highlights come along (§2 of docs/plans/papers.md),
read from the library's child items changed since `files_version`:
- A PDF Zotero stores on zotero.org (an attachment `imported_file` or
  `imported_url`) is fetched once into the note's Paper slot
  (lab_notebook.PDF), and again only when Zotero has a new file for the
  same attachment (its md5). A Paper slot the person filled, changed or
  emptied themselves is theirs: Zotero leaves it alone. Libraries that sync
  files through WebDAV, and linked files, have none on zotero.org. Off when
  the person unticks Bring PDFs.
- A highlight, underline or comment made in Zotero's reader (an
  `annotation` item, Zotero 6 and later) is added under ## Highlights in
  its paper's note: the text quoted with its page, the comment under it.
  Each once, ever (`marked`): the section is BioManager's to add to, never
  to rewrite, so what the person wrote there stays.
A key with only "Allow library access" reads both: Zotero grants files with
library access, and annotations are not notes (which need notes access).
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

from sqlalchemy import select, update

from .i18n import gettext
from .models import NotebookPage, NotebookTab, ZoteroLink

API = "https://api.zotero.org"
WAIT = 10
PAGE = 100
MOST_AT_ONCE = 200          # notes made in one check; the rest come in the next
EVERY = timedelta(minutes=5)
SKIP_TYPES = {"note", "attachment", "annotation"}
FILE_MODES = {"imported_file", "imported_url"}     # attachments whose file Zotero stores
MOST_FILES = 5             # PDFs fetched in one check; the rest come in the next
MOST_CHILDREN = 1000       # attachments and highlights read in one check, oldest first
KEYS_AT_ONCE = 100         # Zotero's most for itemKey=
FILE_WAIT = 60
MARKS = {"highlight", "underline", "note"}         # not ink or image: no text to quote
# A note's property: "<attachment key> <md5> <address>" of the PDF Zotero put there.
FROM_ZOTERO = "zotero_pdf"
AGENT = "BioManager (lab notebook; paper notes)"
SOURCE_FIELDS = ("publicationTitle", "proceedingsTitle", "bookTitle", "websiteTitle", "repository",
                 "university", "publisher")


class ZoteroError(Exception):
    """Said to the person in words."""


class _Later(Exception):
    """A file Zotero could not hand over now: tried again next check."""


def _get(path: str, key: str, params: dict | None = None):
    """(JSON, headers) of a GET to Zotero's web API."""
    url = API + path + ("?" + urlencode(params) if params else "")
    req = Request(url, headers={"Zotero-API-Key": key, "Zotero-API-Version": "3",
                                "User-Agent": AGENT})
    try:
        with urlopen(req, timeout=WAIT) as r:  # noqa: S310 (always api.zotero.org)
            return json.loads(r.read().decode("utf-8") or "null"), dict(r.headers)
    except HTTPError as e:
        if e.code in (401, 403):
            raise ZoteroError(gettext("Zotero refused that key. Make a new one with library access.")) from e
        if e.code == 404:
            raise ZoteroError(gettext("Zotero has no such library or collection any more.")) from e
        raise ZoteroError(gettext("Zotero answered %(code)s. Try again in a while.", code=e.code)) from e
    except (OSError, ValueError) as e:
        raise ZoteroError(gettext("Could not reach Zotero. Check the internet connection.")) from e


def _all(path: str, key: str, params: dict | None = None, most: int = 1000) -> list:
    out, start = [], 0
    while len(out) < most:
        page, _headers = _get(path, key, {**(params or {}), "limit": PAGE, "start": start})
        out += page or []
        if not page or len(page) < PAGE:
            break
        start += PAGE
    return out


def libraries(key: str) -> dict:
    """Whose key it is, and the libraries it may read with their collections."""
    me, _ = _get("/keys/current", key)
    user_id = str((me or {}).get("userID") or "")
    access = (me or {}).get("access") or {}
    if not user_id:
        raise ZoteroError(gettext("Zotero refused that key. Make a new one with library access."))
    found = []
    if (access.get("user") or {}).get("library"):
        found.append({"library": f"users/{user_id}", "name": gettext("My library")})
    if access.get("groups"):
        for group in _all(f"/users/{user_id}/groups", key):
            found.append({"library": f"groups/{group.get('id')}", "name": (group.get("data") or {}).get("name") or str(group.get("id"))})
    if not found:
        raise ZoteroError(gettext("That key can't read any library. Allow library access when you make it."))
    for lib in found:
        cols = _all(f"/{lib['library']}/collections", key)
        names = {c["key"]: (c.get("data") or {}).get("name", "") for c in cols}
        parents = {c["key"]: (c.get("data") or {}).get("parentCollection") or None for c in cols}

        def path(k, depth=0):
            up = parents.get(k)
            return (path(up, depth + 1) + " › " if up and up in names and depth < 8 else "") + names.get(k, "")
        lib["collections"] = sorted(({"key": k, "name": path(k)} for k in names), key=lambda c: c["name"].lower())
    return {"user_id": user_id, "username": (me or {}).get("username", ""), "libraries": found}


def latest_version(link: ZoteroLink) -> int:
    _items, headers = _get(f"/{link.library}/items/top", link.api_key, {"limit": 1, "format": "json"})
    return int(headers.get("Last-Modified-Version") or 0)


# ---------------------------------------------------------------- an item as a paper note

def zotero_link(library: str, key: str) -> str:
    where, number = library.split("/", 1)
    return f"zotero://select/groups/{number}/items/{key}" if where == "groups" else f"zotero://select/library/items/{key}"


def fields(data: dict, library: str) -> dict:
    """A Zotero item's data as a reading note's fields (lab_notebook.KIND_FIELDS)."""
    people = [c for c in data.get("creators") or [] if c.get("creatorType") == "author"] or data.get("creators") or []
    names = [c.get("name") or " ".join(x for x in (c.get("firstName"), c.get("lastName")) if x) for c in people]
    doi = data.get("DOI") or ""
    if not doi:
        found = re.search(r"^DOI:\s*(\S+)", data.get("extra") or "", re.I | re.M)
        doi = found.group(1) if found else ""
    year = re.search(r"\d{4}", data.get("date") or "")
    source = next((data[f] for f in SOURCE_FIELDS if data.get(f)), "")
    out = {"title": " ".join((data.get("title") or "").split())[:200],
           "authors": "; ".join(n for n in names if n)[:2000],
           "journal": source, "year": year.group(0) if year else "", "doi": doi, "url": data.get("url") or "",
           "zotero": zotero_link(library, data.get("key") or "")}
    return {k: v for k, v in out.items() if v}


def note_body(data: dict, starter_body: str) -> str:
    abstract = " ".join((data.get("abstractNote") or "").split())
    return (f"## Abstract\n\n{abstract}\n\n" if abstract else "") + starter_body


# ---------------------------------------------------------------- a check

def due(link: ZoteroLink | None, now: datetime | None = None) -> bool:
    return link is not None and (link.checked_at is None or (now or datetime.utcnow()) - link.checked_at >= EVERY)


def claim(session, link: ZoteroLink, now: bool = False) -> bool:
    """Take the next check for this request, or not: two notebook tabs
    opened at once must not both make a note of the same paper. The
    check's time moves only if nobody else moved it since it was read
    (committed at once), so one of them goes ahead. Without `now`, only
    once a check is due."""
    if not now and not due(link):
        return False
    read_at = link.checked_at
    same = ZoteroLink.checked_at.is_(None) if read_at is None else ZoteroLink.checked_at == read_at
    took = session.execute(update(ZoteroLink).where(ZoteroLink.id == link.id, same)
                           .values(checked_at=datetime.utcnow()))
    session.commit()
    if not took.rowcount:
        return False
    session.refresh(link)
    return True


def check(session, link: ZoteroLink, brought: dict | None = None) -> list[dict]:
    """Make a note for each paper new to the library (or collection) since
    the last check, then bring the PDFs and highlights of the papers that
    have one; the notes made, as {id, title, url}, and in `brought` how
    many PDFs and highlights came. Errors are kept on the link (`error`)
    and raised."""
    from . import lab_notebook
    path = f"/{link.library}" + (f"/collections/{link.collection}" if link.collection else "") + "/items/top"
    seen = set(filter(None, (link_seen(link))))
    made, start, newest, finished = [], 0, link.version or 0, False
    link.checked_at = datetime.utcnow()
    try:
        while len(made) < MOST_AT_ONCE:
            items, headers = _get(path, link.api_key, {"format": "json", "since": link.version or 0, "limit": PAGE,
                                                        "start": start, "sort": "dateAdded", "direction": "asc"})
            newest = max(newest, int(headers.get("Last-Modified-Version") or 0))
            for item in items or []:
                data = item.get("data") or {}
                key = item.get("key") or data.get("key") or ""
                if not key or key in seen or data.get("itemType") in SKIP_TYPES or data.get("deleted"):
                    continue
                seen.add(key)
                page = _make_note(session, link, data, lab_notebook)
                made.append({"id": page.id, "title": page.title, "url": lab_notebook.page_url(page.id)})
                if len(made) >= MOST_AT_ONCE:
                    break
            if not items or len(items) < PAGE:
                finished = True
                break
            start += PAGE
        if finished:
            link.version = newest
            # Only once every paper has its note: a PDF waits for its paper.
            _children(session, link, lab_notebook, brought if brought is not None else {})
    except ZoteroError as e:
        link.error = str(e)[:300]
        raise
    finally:
        link.seen = ",".join(sorted(seen))
    link.error = ""
    link.made = (link.made or 0) + len(made)
    return made


# ---------------------------------------------------------------- PDFs and highlights

def _children(session, link: ZoteroLink, lab_notebook, brought: dict) -> None:
    """The PDFs and highlights changed since `files_version`, into the notes
    of their papers. `files_version` moves on once all of them are in."""
    brought.setdefault("pdfs", 0)
    brought.setdefault("highlights", 0)
    since = link.files_version or 0
    # Every key changed and its version (one answer, not paged), then the
    # oldest MOST_CHILDREN of them: a library with more moves on that far.
    changed, headers = _get(f"/{link.library}/items", link.api_key,
                            {"format": "versions", "since": since, "itemType": "attachment || annotation"})
    newest = max(since, int(headers.get("Last-Modified-Version") or 0))
    ordered = sorted(((int(v or 0), k) for k, v in (changed or {}).items()))
    if len(ordered) > MOST_CHILDREN:
        newest = ordered[MOST_CHILDREN - 1][0]
        ordered = [(v, k) for v, k in ordered if v <= newest]   # all of that version, so none is skipped
    files, marks, done = {}, [], True
    for data in _by_key(link, [k for _v, k in ordered]):
        if data.get("deleted"):
            continue
        if data.get("itemType") == "attachment":
            files[data["key"]] = data
        elif data.get("itemType") == "annotation":
            marks.append(data)
    notes = _notes(session, link, lab_notebook)
    if notes:
        # The PDFs highlighted, where this check didn't read them: which paper each is of.
        parents = {k: d.get("parentItem") or "" for k, d in files.items()}
        missing = sorted({m.get("parentItem") for m in marks if m.get("parentItem") and m.get("parentItem") not in parents})
        for data in _by_key(link, missing):
            parents[data["key"]] = data.get("parentItem") or ""
        if link.bring_pdfs and not _bring_pdfs(session, link, files, notes, lab_notebook, brought):
            done = False
        _bring_marks(session, link, marks, parents, notes, lab_notebook, brought)
    if done:
        link.files_version = newest


def _by_key(link: ZoteroLink, keys: list[str]) -> list[dict]:
    """The items with these keys (their data), KEYS_AT_ONCE a request."""
    out = []
    for at in range(0, len(keys), KEYS_AT_ONCE):
        items, _headers = _get(f"/{link.library}/items", link.api_key,
                               {"format": "json", "itemKey": ",".join(keys[at:at + KEYS_AT_ONCE]), "includeTrashed": 0})
        out += [i.get("data") or {} for i in items or [] if (i.get("data") or {}).get("key")]
    return out


def _notes(session, link: ZoteroLink, lab_notebook) -> dict[str, NotebookPage]:
    """The person's notes of this library's papers, by item key (from their
    Zotero link, made by a check or typed in)."""
    prefix = zotero_link(link.library, "")
    session.flush()                     # the notes this check made too
    rows = session.scalars(select(NotebookPage).join(NotebookTab, NotebookPage.tab_id_fk == NotebookTab.id)
                           .where(NotebookTab.owner_username == link.owner, NotebookPage.properties.contains(prefix))
                           .order_by(NotebookPage.id))
    out: dict[str, NotebookPage] = {}
    for page in rows:
        value = lab_notebook.property_map(page.properties).get("zotero", "")
        if value.startswith(prefix) and re.fullmatch(r"[A-Z0-9]{8}", value[len(prefix):]):
            out.setdefault(value[len(prefix):], page)
    return out


def _is_pdf(data: dict) -> bool:
    return data.get("linkMode") in FILE_MODES and (data.get("contentType") or "").lower() == "application/pdf"


def _bring_pdfs(session, link, files: dict, notes: dict, lab_notebook, brought: dict) -> bool:
    """Each paper's stored PDF into its note's Paper slot; False when some
    wait for the next check."""
    from . import paper_files, signatures, uploads
    all_in, fetched = True, 0
    for key, data in sorted(files.items(), key=lambda kv: kv[1].get("dateAdded") or ""):
        page = notes.get(data.get("parentItem") or "")
        if page is None or not _is_pdf(data) or signatures.is_locked(session, page.id):
            continue
        props = lab_notebook.property_map(page.properties)
        ours = (props.get(FROM_ZOTERO) or "").split()
        if props.get(lab_notebook.PDF) or ours:
            # Only the same attachment's new file over the one Zotero put there.
            if not (len(ours) == 3 and ours[0] == key and ours[2] == props.get(lab_notebook.PDF)
                    and ours[1] != (data.get("md5") or "")):
                continue
        if fetched >= MOST_FILES:
            all_in = False
            continue
        try:
            blob = _file(link, key)
        except _Later:
            all_in = False
            continue
        fetched += 1
        if not blob or b"%PDF-" not in blob[:1024]:
            continue
        name = (data.get("filename") or data.get("title") or "paper.pdf")[:200]
        saved = uploads.save_bytes(name, blob)
        address = _address(saved)
        paper_files.after_commit(session, saved)
        _set_props(page, {lab_notebook.PDF: address, lab_notebook.PDF_NAME: name,
                          FROM_ZOTERO: f"{key} {data.get('md5') or '-'} {address}"}, lab_notebook)
        brought["pdfs"] += 1
    return all_in


def _address(path: str) -> str:
    from flask import has_request_context, url_for
    return url_for("static", filename=path) if has_request_context() else "/static/" + path


def _set_props(page: NotebookPage, values: dict, lab_notebook) -> None:
    try:
        items = json.loads(page.properties) if page.properties else []
    except ValueError:
        items = []
    items = [i for i in items if isinstance(i, dict) and i.get("key") not in values] if isinstance(items, list) else []
    page.properties = json.dumps(lab_notebook.clean_properties(items + [{"key": k, "value": v} for k, v in values.items()]))


def _bring_marks(session, link, marks: list, parents: dict, notes: dict, lab_notebook, brought: dict) -> None:
    """The highlights not yet written, under ## Highlights in their notes."""
    from . import signatures
    done = set(filter(None, (link.marked or "").split(",")))
    pages: dict[int, tuple[NotebookPage, list[str]]] = {}
    for data in sorted(marks, key=lambda d: (d.get("parentItem") or "", d.get("annotationSortIndex") or "")):
        key = data.get("key") or ""
        page = notes.get(parents.get(data.get("parentItem") or "") or "")
        if key in done or page is None or data.get("annotationType") not in MARKS:
            continue
        done.add(key)
        text = mark_text(data)
        if text:
            pages.setdefault(page.id, (page, []))[1].append(text)
    for page, texts in pages.values():
        if signatures.is_locked(session, page.id):
            continue
        page.body = add_highlights(page.body or "", texts)
        page.updated_at = datetime.utcnow()
        lab_notebook.record_edit(session, page, link.owner)
        # Open editors start again from the text with the highlights in it.
        lab_notebook.reset_collab(session, page.id)
        brought["highlights"] += len(texts)
    link.marked = ",".join(sorted(done))


def mark_text(data: dict) -> str:
    """A Zotero highlight as the note says it: the text quoted with its
    page, the person's comment under it (a comment alone on its own)."""
    text = " ".join((data.get("annotationText") or "").split())[:2000]
    comment = (data.get("annotationComment") or "").strip()[:2000]
    label = " ".join((data.get("annotationPageLabel") or "").split())[:50]
    where = gettext("p. %(page)s", page=label) if label else ""
    if text:
        return "> " + text + (f" ({where})" if where else "") + ("\n\n" + comment if comment else "")
    if comment:
        return (f"{where}: " if where else "") + comment
    return ""


def add_highlights(body: str, texts: list[str]) -> str:
    """The body with `texts` added at the end of its ## Highlights section
    (made at the end of the page if it has none)."""
    heading = "## " + gettext("Highlights")
    lines = body.split("\n")
    at = next((i for i, line in enumerate(lines) if line.strip() in (heading, "## Highlights")), None)
    added = "\n\n".join(texts)
    if at is None:
        return (body.rstrip() + "\n\n" if body.strip() else "") + heading + "\n\n" + added + "\n"
    end = next((i for i in range(at + 1, len(lines)) if re.match(r"#{1,2} ", lines[i])), len(lines))
    head, rest = "\n".join(lines[:end]).rstrip(), "\n".join(lines[end:]).strip("\n")
    return head + "\n\n" + added + "\n" + ("\n" + rest + "\n" if rest else "")


class _Stay(HTTPRedirectHandler):
    """Zotero's answer to /file is its storage's address: read, not followed
    with the key."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _most_bytes() -> int:
    from flask import current_app, has_app_context
    return int((current_app.config.get("MAX_CONTENT_LENGTH") if has_app_context() else 0) or 64 << 20)


def _read(r, most: int) -> bytes | None:
    if int(r.headers.get("Content-Length") or 0) > most:
        return None
    data = r.read(most + 1)
    return data if len(data) <= most else None


def _file(link: ZoteroLink, key: str) -> bytes | None:
    """An attachment's stored file, or None when Zotero keeps none on
    zotero.org (WebDAV, a linked file) or it is larger than an upload may
    be. Zotero answers with a short-lived address on its storage, fetched
    without the key. Raises _Later when it could not be fetched now."""
    most = _most_bytes()
    req = Request(f"{API}/{link.library}/items/{key}/file",
                  headers={"Zotero-API-Key": link.api_key, "Zotero-API-Version": "3", "User-Agent": AGENT})
    try:
        with build_opener(_Stay).open(req, timeout=WAIT) as r:  # noqa: S310 (always api.zotero.org)
            return _read(r, most)
    except HTTPError as e:
        if e.code not in (301, 302, 303, 307, 308):
            if e.code in (401, 403, 404, 410):
                return None
            raise _Later from e
        if (e.headers.get("Zotero-File-Compressed") or "").lower() == "yes":
            return None
        where = e.headers.get("Location") or ""
    except (OSError, ValueError) as e:
        raise _Later from e
    if not where.startswith("https://"):
        return None
    try:
        with urlopen(Request(where, headers={"User-Agent": AGENT}), timeout=FILE_WAIT) as r:  # noqa: S310 (Zotero's storage)
            return _read(r, most)
    except HTTPError as e:
        if e.code >= 500 or e.code == 429:
            raise _Later from e
        return None
    except (OSError, ValueError) as e:
        raise _Later from e


def link_seen(link: ZoteroLink) -> list[str]:
    return (link.seen or "").split(",")


def _make_note(session, link: ZoteroLink, data: dict, lab_notebook) -> NotebookPage:
    tab = session.get(NotebookTab, link.tab_id_fk) if link.tab_id_fk else None
    if tab is None or tab.owner_username != link.owner:
        tab = lab_notebook.folder_for(session, link.owner)
    found = fields(data, link.library)
    starter = lab_notebook.STARTERS["reading"]
    page = lab_notebook.new_page(session, tab, found.pop("title", "") or starter["title"],
                                 note_body(data, starter["body"]), kind="reading")
    page.properties = json.dumps(lab_notebook.clean_properties([{"key": k, "value": v} for k, v in found.items()]))
    info = lab_notebook.info_for(session, page.id, create=True)
    info.edited_by = link.owner
    info.tags = lab_notebook.normalize_tags([t.get("tag") for t in data.get("tags") or [] if t.get("tag")][:10])
    lab_notebook.record_edit(session, page, link.owner)
    return page


def link_for(session, username: str) -> ZoteroLink | None:
    return session.scalar(select(ZoteroLink).where(ZoteroLink.owner == username))


def state(link: ZoteroLink | None) -> dict:
    """What the page shows of a connection (never the key)."""
    if link is None:
        return {"connected": False}
    return {"connected": True, "library": link.library, "library_name": link.library_name,
            "collection": link.collection, "collection_name": link.collection_name, "tab_id": link.tab_id_fk,
            "checked_at": link.checked_at.isoformat() if link.checked_at else "", "made": link.made or 0,
            "bring_pdfs": link.bring_pdfs is not False, "error": link.error or ""}
