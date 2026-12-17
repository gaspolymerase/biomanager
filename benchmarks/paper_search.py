"""How long Reading takes to search inside a lab's papers (app/paper_files.py).

    .venv/bin/python benchmarks/paper_search.py                       # 3,000 papers of 20 pages
    .venv/bin/python benchmarks/paper_search.py --papers 10000
    BIOMANAGER_TEST_DATABASE_URL=postgresql://localhost/bench .venv/bin/python benchmarks/paper_search.py

A throwaway database (as the tests use: tests/base.py) is filled with the
text of made-up papers, a row a page as paper_files keeps them, about
4,000 characters a page as a journal's page of text is. Then Reading's
search (paper_files.find) is timed for words that are rare (in a few
papers), common (on most pages), two words that must share a page, and a
word in no paper. Each is the middle of five runs.
"""
from __future__ import annotations

import argparse
import os
import random
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("BIOMANAGER_TELEMETRY", "0")

# tests.base first: it points the app at a throwaway database before app is imported.
from tests.base import ON_POSTGRES  # noqa: E402
from app import paper_files  # noqa: E402
from app.db import SessionLocal, engine  # noqa: E402
from app.models import PaperText  # noqa: E402
from sqlalchemy import func, insert, select  # noqa: E402

WORDS = ("the of and in to was were with for mice cells neurons cortex mouse expression protein signal "
         "analysis data figure response activity using group control sample animals tissue after each "
         "between increased decreased significant measured observed treated injected recorded imaging "
         "antibody staining section brain slice culture buffer solution concentration incubated washed").split()
RARE = "tamoxifen"      # in 1 paper in 500
PAIR = ("isoflurane", "perfused")


def page_text(rng: random.Random, chars: int = 4000) -> str:
    out, size = [], 0
    while size < chars:
        sentence = " ".join(rng.choice(WORDS) for _ in range(rng.randint(8, 22))).capitalize() + "."
        out.append(sentence)
        size += len(sentence) + 1
    return " ".join(out)


def fill(papers: int, pages: int, seed: int) -> dict[str, list[int]]:
    rng = random.Random(seed)
    pdfs = {}
    with engine.begin() as conn:
        for n in range(papers):
            upload = f"uploads/bench_{n:06d}.pdf"
            pdfs[upload] = [n + 1]
            rows = []
            for page in range(1, pages + 1):
                text = page_text(rng)
                if n % 500 == 7 and page == 5:
                    text += f" Cre was induced with {RARE} at P10."
                if n % 50 == 3 and page == 4:
                    text += f" Mice under {PAIR[0]} were {PAIR[1]} with PFA."
                rows.append({"upload": upload, "page_number": page, "text": text})
            conn.execute(insert(PaperText), rows)
    return pdfs


def timed(label: str, terms: list[str], pdfs) -> tuple[str, float, int]:
    runs = []
    found = {}
    for _ in range(5):
        with SessionLocal() as s:
            start = time.perf_counter()
            found = paper_files.find(s, terms, pdfs)
            runs.append(time.perf_counter() - start)
    return label, statistics.median(runs), len(found)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--papers", type=int, default=3000)
    ap.add_argument("--pages", type=int, default=20)
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()
    start = time.perf_counter()
    pdfs = fill(args.papers, args.pages, args.seed)
    with SessionLocal() as s:
        rows, chars = s.execute(select(func.count(PaperText.id), func.sum(func.length(PaperText.text)))).one()
    print(f"{engine.dialect.name}{' (PostgreSQL)' if ON_POSTGRES else ''}: {args.papers:,} papers, "
          f"{rows:,} pages, {chars / 1e6:,.0f} MB of text, filled in {time.perf_counter() - start:.0f} s")
    print(f"{'search':34} {'time':>9} {'papers found':>13}")
    for label, terms in ((f"rare word ({RARE})", [RARE]), ("common word (neurons)", ["neurons"]),
                         (f"two words on one page", list(PAIR)), ("in no paper (zebrafish)", ["zebrafish"])):
        label, seconds, found = timed(label, terms, pdfs)
        print(f"{label:34} {seconds * 1000:7.0f} ms {found:13,}")


if __name__ == "__main__":
    main()
