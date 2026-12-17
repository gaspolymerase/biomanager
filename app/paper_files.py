"""A paper's PDF, read: the words on each of its pages, so Reading's search
looks inside the papers and says which page a sentence is on.

A paper note keeps its PDF as the page property "pdf", the upload's address
(lab_notebook.PDF): added by hand (/notebook/upload-pdf) or brought from
Zotero (app/zotero.py). Each is read once, with pypdf, into PaperText: a
row a page of the PDF. Text belongs to the file, not to the note, so a
copied note shares it, and a note whose PDF is replaced or removed stops
finding it, with nothing to keep in step.

Reading happens on a thread of its own (a long PDF takes seconds), as soon
as the file is saved. PDFs added before this was built, or whose reading
was cut short, are read when Reading is next opened, or their note is.

What a PDF's text can be (state):
- "text": its words, searched;
- "pictures": scanned pages, no words to search (OCR is left out);
- "unreadable": damaged, or locked with a password;
- "reading": not read yet.
"""
from __future__ import annotations

import logging
import re
import threading
import unicodedata

from sqlalchemy import and_, event, func, select, tuple_
from sqlalchemy import text as sql_text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from . import uploads
from .db import SessionLocal
from .formutil import like_pattern
from .models import PaperText

log = logging.getLogger(__name__)
# A damaged PDF is said so on its note (state); pypdf's own warnings about
# it ("EOF marker not found") would only fill the server's log.
logging.getLogger("pypdf").setLevel(logging.ERROR)

# Tests read at once, on the request's own thread (tests/base.py).
BACKGROUND = True
MAX_PAGES = 400            # a thesis, a book chapter: enough to find a Methods
PAGE_CHARS = 60_000        # a page's text kept, at most
PICTURES_UNDER = 200       # no page with this many characters: scanned pages
IN_AT_ONCE = 500           # names in one IN (…), well under SQLite's limit
SNIPPET = 240

_busy: set[str] = set()
_lock = threading.Lock()


def upload_of(address: str) -> str:
    """A note's PDF (its "pdf" property, /static/uploads/<name>) as the
    'uploads/<name>' its text is kept under, or "" for none."""
    names = uploads.names_in(address or "")
    return f"uploads/{min(names)}" if names else ""


# ---------------------------------------------------------------- reading a PDF

HYPHEN_BREAK = re.compile(r"(\w)-\n[ \t]*([a-z])")
SPACES = re.compile(r"[ \t  -​]+")


def tidy(text: str) -> str:
    """A page's text as pypdf gives it, made searchable: ligatures (ﬁ) and
    full-width letters as plain ones, words broken at a line's end joined,
    runs of spaces as one, nothing a database can't keep (NUL)."""
    text = unicodedata.normalize("NFKC", text or "").replace("\x00", "").replace("­", "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = HYPHEN_BREAK.sub(r"\1\2", text)
    lines = [SPACES.sub(" ", line).strip() for line in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()[:PAGE_CHARS]


def page_texts(path) -> list[str] | None:
    """The text of each page of the PDF at `path`, or None if it can't be
    read (damaged, or locked with a password)."""
    from pypdf import PdfReader
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted and not reader.decrypt(""):
            return None
        out = []
        for number, page in enumerate(reader.pages):
            if number >= MAX_PAGES:
                break
            try:
                out.append(tidy(page.extract_text() or ""))
            except Exception:  # one bad page: the rest still read
                out.append("")
        return out
    except Exception:
        return None


def read(upload: str) -> bool:
    """Read the PDF kept as `upload` ('uploads/<name>') into PaperText,
    unless it already is. False if its file isn't there."""
    path = uploads.UPLOAD_DIR / uploads.stored_name(upload)
    with SessionLocal() as s:
        if s.scalar(select(PaperText.id).where(PaperText.upload == upload).limit(1)) is not None:
            return True
    if not path.is_file():
        return False
    pages = page_texts(path)
    rows = [(n + 1, text) for n, text in enumerate(pages)] if pages else [(0, "")]
    with SessionLocal() as s:
        if s.scalar(select(PaperText.id).where(PaperText.upload == upload).limit(1)) is not None:
            return True
        s.add_all(PaperText(upload=upload, page_number=n, text=text) for n, text in rows)
        try:
            s.commit()
        except SQLAlchemyError:     # read at the same time elsewhere, or the database busy: later
            s.rollback()
    return True


def _read_all(names: list[str]) -> None:
    try:
        for name in names:
            try:
                read(name)
            except Exception:
                log.exception("could not read the PDF %s", name)
    finally:
        with _lock:
            _busy.difference_update(names)


def read_soon(names) -> None:
    """Read these PDFs ('uploads/<name>'), on a thread of their own; one
    already being read is left to it."""
    with _lock:
        names = [n for n in dict.fromkeys(names) if n and n not in _busy]
        _busy.update(names)
    if not names:
        return
    if BACKGROUND:
        threading.Thread(target=_read_all, args=(names,), daemon=True, name="biomanager-paper-text").start()
    else:
        _read_all(names)


def after_commit(session, upload: str) -> None:
    """Read this PDF once `session` has committed: a PDF saved during a
    Zotero check is read after the check's notes are written, not while
    they hold the database (SQLite lets one writer at a time)."""
    session.info.setdefault("paper_pdfs", []).append(upload)


@event.listens_for(Session, "after_commit")
def _read_committed(session):
    names = session.info.pop("paper_pdfs", None)
    if names:
        read_soon(names)


@event.listens_for(Session, "after_rollback")
def _forget_rolled_back(session):
    session.info.pop("paper_pdfs", None)


def _chunks(items: list, size: int = IN_AT_ONCE):
    for at in range(0, len(items), size):
        yield items[at:at + size]


def unread(s, names) -> list[str]:
    """Those of these PDFs whose text isn't kept yet."""
    names = list(dict.fromkeys(n for n in names if n))
    have = set()
    for chunk in _chunks(names):
        have.update(s.scalars(select(PaperText.upload).where(PaperText.upload.in_(chunk)).distinct()))
    return [n for n in names if n not in have]


def read_unread(s, names) -> None:
    """Read, soon, those of these PDFs not read yet (PDFs added before
    their text was kept, or whose reading was cut short)."""
    read_soon(unread(s, names))


def state(s, upload: str) -> str:
    """What a PDF's text is: "text", "pictures", "unreadable" or "reading"."""
    count, broken, longest = s.execute(
        select(func.count(PaperText.id), func.min(PaperText.page_number), func.max(func.length(PaperText.text)))
        .where(PaperText.upload == upload)).one()
    if not count:
        return "reading"
    if broken == 0:
        return "unreadable"
    return "text" if (longest or 0) >= PICTURES_UNDER else "pictures"


# ---------------------------------------------------------------- finding a sentence

def reading_pdfs(s) -> dict[str, list[int]]:
    """The PDFs on the paper notes this person may open: for each, the
    notes ('uploads/<name>' -> page ids)."""
    from .lab_notebook import PDF, accessible_filter, property_map
    from .models import NotebookPage, NotebookPageInfo, NotebookTab
    stmt = accessible_filter(
        select(NotebookPage.id, NotebookPage.properties)
        .join(NotebookTab, NotebookPage.tab_id_fk == NotebookTab.id)
        .join(NotebookPageInfo, NotebookPageInfo.page_id_fk == NotebookPage.id)
        .where(NotebookPageInfo.kind == "reading", NotebookPage.properties.like('%"pdf"%')))
    out: dict[str, list[int]] = {}
    for page_id, props in s.execute(stmt):
        upload = upload_of(property_map(props).get(PDF, ""))
        if upload:
            out.setdefault(upload, []).append(page_id)
    return out


def find(s, terms: list[str], pdfs: dict[str, list[int]], limit: int = 200) -> dict[int, dict]:
    """The notes whose PDF has every term on one of its pages: for each
    note (page id), the first such page and the sentence there,
    {"page": n, "snippet": "…"}. `pdfs` is reading_pdfs(), or part of it.

    A term matches the words it begins ("perfus" finds perfused and
    perfusion), through the database's word index (index_words); where
    there is none, as text anywhere in a word."""
    terms = [t.lower() for t in terms if t][:8]
    if not terms or not pdfs:
        return {}
    has = _has_words(s, terms)
    first = {upload: number for upload, number in s.execute(
        select(PaperText.upload, func.min(PaperText.page_number))
        .where(PaperText.page_number > 0, has).group_by(PaperText.upload)) if upload in pdfs}
    picked = sorted(first.items())[:limit]
    texts: dict[tuple, str] = {}
    for chunk in _chunks(picked, 200):
        for upload, number, text in s.execute(
                select(PaperText.upload, PaperText.page_number, PaperText.text)
                .where(tuple_(PaperText.upload, PaperText.page_number).in_(chunk))):
            texts[(upload, number)] = text
    out = {}
    for upload, number in picked:
        hit = {"page": number, "snippet": sentence(texts.get((upload, number), ""), terms)}
        for page_id in pdfs[upload]:
            out[page_id] = hit
    return out


# ---------------------------------------------------------------- the word index
#
# Searching 250 MB of text (3,000 papers) with ILIKE took over a second on
# PostgreSQL (benchmarks/paper_search.py), and a trigram index made common
# words slower still. A word index answers in milliseconds: on PostgreSQL a
# tsvector column (`words`, generated from the text) with a GIN index, on
# SQLite an FTS5 table (paper_text_words) kept by triggers. Both split text
# into words the same way (at anything not a letter or digit; lower case,
# accents kept) and match a term by the words it begins. They are made
# with the table (after_create, app/models.py), outside the model's
# columns, as create_all can't make them; a database without them (SQLite
# built without FTS5) searches with ILIKE instead.

WORDS_TABLE = "paper_text_words"
_indexed: dict[str, bool] = {}


def index_words(connection) -> None:
    """Make paper_texts' word index, if this database can have one (as the
    table is made: models.PaperText)."""
    try:
        if connection.dialect.name == "postgresql":
            with connection.begin_nested():
                connection.exec_driver_sql(
                    "ALTER TABLE paper_texts ADD COLUMN IF NOT EXISTS words tsvector "
                    # Words split where SQLite's unicode61 splits them: at
                    # anything not a letter or digit (ml/min is ml and min).
                    "GENERATED ALWAYS AS (to_tsvector('simple', regexp_replace(text, '[^[:alnum:]]+', ' ', 'g'))) STORED")
                connection.exec_driver_sql(
                    "CREATE INDEX IF NOT EXISTS ix_paper_texts_words ON paper_texts USING gin (words)")
        elif connection.dialect.name == "sqlite":
            connection.exec_driver_sql(
                f"CREATE VIRTUAL TABLE IF NOT EXISTS {WORDS_TABLE} USING fts5(text, content='paper_texts', "
                "content_rowid='id', tokenize='unicode61 remove_diacritics 0')")
            for name, when, body in (
                    ("paper_texts_words_add", "AFTER INSERT", f"INSERT INTO {WORDS_TABLE}(rowid, text) VALUES (new.id, new.text);"),
                    ("paper_texts_words_drop", "AFTER DELETE",
                     f"INSERT INTO {WORDS_TABLE}({WORDS_TABLE}, rowid, text) VALUES ('delete', old.id, old.text);"),
                    ("paper_texts_words_change", "AFTER UPDATE",
                     f"INSERT INTO {WORDS_TABLE}({WORDS_TABLE}, rowid, text) VALUES ('delete', old.id, old.text); "
                     f"INSERT INTO {WORDS_TABLE}(rowid, text) VALUES (new.id, new.text);")):
                connection.exec_driver_sql(
                    f"CREATE TRIGGER IF NOT EXISTS {name} {when} ON paper_texts BEGIN {body} END")
    except SQLAlchemyError:
        log.warning("no word index for paper_texts: Reading searches PDFs without one", exc_info=True)
    _indexed.clear()


def _has_index(s) -> bool:
    bind = s.get_bind()
    key = str(bind.url)
    if key not in _indexed:
        if bind.dialect.name == "postgresql":
            sql = ("SELECT 1 FROM information_schema.columns "
                   "WHERE table_name = 'paper_texts' AND column_name = 'words'")
        elif bind.dialect.name == "sqlite":
            sql = f"SELECT 1 FROM sqlite_master WHERE name = '{WORDS_TABLE}'"
        else:
            sql = ""
        _indexed[key] = bool(sql and s.execute(sql_text(sql)).first())
    return _indexed[key]


WORD = re.compile(r"[^\W_]+")


def _has_words(s, terms: list[str]):
    """The condition that a page has every term, by the word index if there
    is one."""
    words = [w for t in terms for w in WORD.findall(t)][:12]
    if words and _has_index(s):
        if s.get_bind().dialect.name == "postgresql":
            return sql_text("paper_texts.words @@ to_tsquery('simple', :words)").bindparams(
                words=" & ".join(f"{w}:*" for w in words))
        return PaperText.id.in_(sql_text(f"SELECT rowid FROM {WORDS_TABLE} WHERE {WORDS_TABLE} MATCH :words").bindparams(
            words=" AND ".join(f'"{w}"*' for w in words)))
    return and_(*[PaperText.text.ilike(like_pattern(t), escape="\\") for t in terms])


SENTENCE_END = re.compile(r"[.?!](?=\s+[A-Z(\[\d])")


def sentence(text: str, terms: list[str], width: int = SNIPPET) -> str:
    """The sentence of a page's text where the first of the terms is found,
    cut to about `width` characters around it."""
    flat = " ".join((text or "").split())
    low = flat.lower()
    found = [low.find(t) for t in terms if low.find(t) >= 0]
    if not found:
        return flat[:width] + ("…" if len(flat) > width else "")
    at = min(found)
    ends = [m.end() for m in SENTENCE_END.finditer(flat)]
    start = max((e for e in ends if e <= at), default=0)
    end = min((e for e in ends if e > at), default=len(flat))
    if at - start > width // 2:
        start = flat.find(" ", at - width // 3) + 1 if flat.find(" ", at - width // 3) >= 0 else at
    if end - start > width:
        cut = flat.rfind(" ", start, start + width)
        end = cut if cut > at else start + width
    piece = flat[start:end].strip()
    return ("…" if start > 0 and flat[start - 1] not in ".?!" else "") + piece + \
        ("…" if end < len(flat) and not piece.endswith((".", "?", "!")) else "")
