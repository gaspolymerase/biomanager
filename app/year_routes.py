"""Year in review (Help → Year in review): a year of the lab, or of one
person in it, as a few numbers and a picture of them to save and share.

The numbers are counted in app/year_review.py. The picture is drawn in the
browser (static/year-page.js) from what this page hands it, and saved or
shared from there: the server never makes or keeps it, and nothing about
the year leaves the lab unless someone shares the picture themselves.

These pages hang on the application object from app/flask_app.py. They take
what every page needs from app/web.py and never import app.py, which
imports them.
"""
from __future__ import annotations

from datetime import date

from flask import abort, g, render_template, request, url_for

from .db import SessionLocal
from . import i18n, lab, year_review
from .i18n import gettext, ngettext
from .flask_app import app
from .web import login_required


def _facts(numbers: dict, mine: bool) -> list[str]:
    """How the year went, a line each."""
    out = []
    if numbers["days_active"]:
        out.append(ngettext("%(num)s day with something recorded", "%(num)s days with something recorded",
                            numbers["days_active"]))
    if numbers["busiest"]:
        busiest = numbers["busiest"]["day"]
        # "Apr 8", not the sheets' "Apr 08": this is a sentence.
        day = f"{busiest:%b} {busiest.day}" if i18n.current() == i18n.DEFAULT else i18n.strftime(busiest, "%b %d")
        out.append(ngettext("Busiest day: %(day)s, %(num)s change", "Busiest day: %(day)s, %(num)s changes",
                            numbers["busiest"]["n"], day=day))
    if numbers["streak"] > 1:
        out.append(ngettext("Longest run: %(num)s day in a row", "Longest run: %(num)s days in a row",
                            numbers["streak"]))
    if not mine and (numbers["people"] or 0) > 1:
        out.append(ngettext("%(num)s person kept it going", "%(num)s people kept it going", numbers["people"]))
    return out


@app.route("/year")
@app.route("/year/<int:year>")
@login_required
def year_in_review(year: int | None = None):
    """A year of the lab (or, with ?who=me, of the person signed in). A
    guest sees part of a lab for a while, so not its year."""
    if g.user.expires_at is not None:
        abort(403)
    today = date.today()
    mine = request.args.get("who") == "me"
    with SessionLocal() as db_session:
        first = year_review.first_year(db_session) or today.year
        if year is None:
            year = max(first, year_review.default_year(today))
        if not first <= year <= today.year:
            abort(404)
        numbers = year_review.review(db_session, year, g.user.username if mine else None)
        lab_name = lab.lab_name(db_session)

    who = {"who": "me"} if mine else {}
    title = gettext("My %(year)s in the lab", year=year) if mine else gettext("%(year)s in the lab", year=year)
    months = [i18n.strftime(date(year, m, 1), "%b") for m in range(1, 13)]
    card = {
        "year": year,
        "title": title,
        "lab": "" if mine else lab_name,
        "total": {"n": numbers["total"],
                  "label": ngettext("record added", "records added", numbers["total"])},
        "stats": [{"key": s["key"], "n": s["n"], "label": s["label"]} for s in numbers["stats"]],
        "months": numbers["months"],
        "monthNames": months,
        "facts": _facts(numbers, mine)[:2],
        "line": gettext("Free and open-source lab management"),
        "site": "biomanager.org",
        "icon": url_for("static", filename="icon-512.png"),
        "file": f"biomanager-{year}.png",
        "locale": "zh-CN" if i18n.current() == "zh" else "en-US",
    }
    return render_template(
        "year.html", year=year, mine=mine, numbers=numbers, title=title, card=card, months=months,
        facts=_facts(numbers, mine), lab_name=lab_name,
        earlier=url_for("year_in_review", year=year - 1, **who) if year > first else None,
        later=url_for("year_in_review", year=year + 1, **who) if year < today.year else None,
        peak=max(numbers["months"]) or 1,
    )
