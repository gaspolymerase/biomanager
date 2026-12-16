"""The year in review: what a lab, or one person in it, recorded in a year.

Help → Year in review (app/year_routes.py) shows a year as a few numbers and
a picture of them to save and share. Every number is counted here, from the
change history (app/audit.py): a record counts as added in the year it was
made, by the person who made it, unless it was deleted afterwards (an Undo
takes its records out again). So the same sums answer for the whole lab and
for one person, and nothing here reads a record's contents: the page shows
how much was done, never what.

What the history does not hold is counted beside it: notebook pages (by
when they were made, and whose notebook they are in), proposals from an AI
assistant that were approved, and batches that were undone.

Days are the lab's own (the server's time zone), as everywhere a stamped
time is shown (web.local_time): the history is stamped in UTC, so it is
read by the hour and each hour put on the lab's day.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import and_, distinct, func, select, text
from sqlalchemy.orm import aliased

from .i18n import gettext, ngettext, translate_value
from .models import (
    AuditEntry,
    BatchRecord,
    CageLitter,
    InventoryItem,
    InventoryModule,
    LitterRecord,
    NotebookPage,
    NotebookTab,
    Organism,
    OrganismModule,
    Proposal,
    StockModule,
    StockUnit,
)

# What a lab sets up rather than records: racks, boxes, databases and their
# fields, people. They are in the history, and not in the year's total.
SETUP_TABLES = {
    "users", "user_identities", "animals",
    "organism_modules", "organism_module_fields", "inventory_modules", "stock_modules",
    "mouse_racks", "inventory_racks", "stock_racks", "stock_incubators", "fish_racks", "water_systems",
    "plasmid_boxes", "plate_layouts", "experiment_steps", "experiment_regimens", "experiment_subjects",
    "experiment_mice", "experiment_deviations", "stock_genotypes", "organism_genotypes",
}

# The built-in records with a number of their own on the page: the history's
# table, the number's key and its icon (static/icons.svg). Litters and the
# databases a lab names itself are counted apart, below.
SHOWN = (
    ("mice", "mice", "mouse"),
    ("mouse_cages", "cages", "cage"),
    ("mouse_weights", "weights", "weight"),
    ("plasmids", "plasmids", "plasmid"),
    ("experiments", "experiments", "flask"),
    ("experiment_step_records", "steps", "list-check"),
    ("experiment_readings", "readings", "gauge"),
    ("plate_reads", "plates", "well-plate"),
    ("tanks", "tanks", "tank"),
    ("fish", "fish", "fish"),
    ("clutches", "clutches", "egg"),
    ("record_signatures", "signatures", "lock"),
)

# Who the history names when no person made a change.
NOT_PEOPLE = {"system", "anonymous", ""}


def _caption(key: str, n: int) -> str:
    """The words under a number, in the page's language."""
    if key == "mice":
        return ngettext("mouse added", "mice added", n)
    if key == "cages":
        return ngettext("cage set up", "cages set up", n)
    if key == "litters":
        return ngettext("litter recorded", "litters recorded", n)
    if key == "pups":
        return ngettext("pup counted", "pups counted", n)
    if key == "weaned":
        return ngettext("litter weaned", "litters weaned", n)
    if key == "weights":
        return ngettext("weight recorded", "weights recorded", n)
    if key == "plasmids":
        return ngettext("plasmid added", "plasmids added", n)
    if key == "experiments":
        return ngettext("experiment set up", "experiments set up", n)
    if key == "steps":
        return ngettext("experiment step done", "experiment steps done", n)
    if key == "readings":
        return ngettext("reading taken", "readings taken", n)
    if key == "plates":
        return ngettext("plate read", "plates read", n)
    if key == "tanks":
        return ngettext("tank set up", "tanks set up", n)
    if key == "fish":
        return ngettext("fish record added", "fish records added", n)
    if key == "clutches":
        return ngettext("clutch recorded", "clutches recorded", n)
    if key == "signatures":
        return ngettext("notebook page signed", "notebook pages signed", n)
    if key == "pages":
        return ngettext("notebook page written", "notebook pages written", n)
    if key == "proposals":
        return ngettext("assistant proposal approved", "assistant proposals approved", n)
    if key == "undone":
        return ngettext("batch undone", "batches undone", n)
    return ""


def window(year: int) -> tuple[datetime, datetime]:
    """The year in the lab's own time, as the naive UTC the app stamps."""
    def stamped(day: date) -> datetime:
        return datetime(day.year, day.month, day.day).astimezone(timezone.utc).replace(tzinfo=None)
    return stamped(date(year, 1, 1)), stamped(date(year + 1, 1, 1))


def default_year(today: date | None = None) -> int:
    """The year the page opens on: this one, and in January the one that
    just ended, which is the year people look back on then."""
    today = today or date.today()
    return today.year - 1 if today.month == 1 else today.year


def first_year(session) -> int | None:
    """The year of the oldest change in the history, None in an empty lab."""
    oldest = session.scalar(select(func.min(AuditEntry.changed_at)))
    if oldest is None:
        return None
    return oldest.replace(tzinfo=timezone.utc).astimezone().year


def anything_in(session, year: int) -> bool:
    """Whether the history holds any change in the year (Home's banner)."""
    start, end = window(year)
    return session.scalar(select(AuditEntry.id).where(AuditEntry.changed_at >= start, AuditEntry.changed_at < end)
                          .limit(1)) is not None


def _made(start: datetime, end: datetime, username: str | None):
    """The history's rows for records made in the window, by one person or
    by anyone, that were not deleted afterwards."""
    later = aliased(AuditEntry)
    gone = select(later.id).where(later.table_name == AuditEntry.table_name, later.record_id == AuditEntry.record_id,
                                  later.action == "delete", later.id > AuditEntry.id).exists()
    clauses = [AuditEntry.action == "create", AuditEntry.changed_at >= start, AuditEntry.changed_at < end, ~gone]
    if username:
        clauses.append(AuditEntry.changed_by == username)
    return clauses


def _by_database(session, made, table: str, record, module, username: str | None) -> list[dict]:
    """The records made in one kind of database a lab names itself
    (an inventory, a fly or worm stock, an organism), a number per
    database. A database kept private, or for one project group, is named
    only on its owner's own page; the lab's page counts it in the total."""
    rows = session.execute(
        select(record.module_id_fk, func.count())
        .join(AuditEntry, and_(AuditEntry.table_name == table, AuditEntry.record_id == record.id))
        .where(*made).group_by(record.module_id_fk)
    ).all()
    counts = {module_id: n for module_id, n in rows if n}
    if not counts:
        return []
    out = []
    for m in session.scalars(select(module).where(module.id.in_(counts))):
        private = (m.private_to or "") != ""
        grouped = getattr(m, "share_group_id", None) is not None
        if username is None and (private or grouped):
            continue
        if username is not None and private and m.private_to != username:
            continue
        out.append({"key": f"{table}:{m.key}", "n": counts[m.id], "icon": m.icon or "database",
                    "label": gettext("added to %(name)s", name=translate_value(m.label))})
    return out


def _days(session, start: datetime, end: datetime, username: str | None) -> Counter:
    """How many changes each of the lab's days saw."""
    by_hour = (func.to_char(AuditEntry.changed_at, "YYYY-MM-DD HH24")
               if session.get_bind().dialect.name == "postgresql"
               else func.strftime("%Y-%m-%d %H", AuditEntry.changed_at))
    clauses = [AuditEntry.changed_at >= start, AuditEntry.changed_at < end]
    if username:
        clauses.append(AuditEntry.changed_by == username)
    days: Counter = Counter()
    # Grouped by position: PostgreSQL would take the pattern, sent twice, for
    # two different expressions.
    for stamp, n in session.execute(select(by_hour, func.count()).where(*clauses).group_by(text("1"))):
        if not stamp:
            continue
        hour = datetime.strptime(stamp, "%Y-%m-%d %H").replace(tzinfo=timezone.utc).astimezone()
        days[hour.date()] += n
    return days


def longest_run(days) -> int:
    """The most days in a row with a change on each."""
    best = run = 0
    last = None
    for day in sorted(days):
        run = run + 1 if last is not None and day - last == timedelta(days=1) else 1
        best, last = max(best, run), day
    return best


def review(session, year: int, username: str | None = None) -> dict:
    """The year's numbers: for the lab, or for `username` alone.

    `stats` are the numbers worth a tile, largest first, each a key, a
    count `n`, its words and an icon; `total` is every record added, those
    with no tile among them; `months` the changes in each month; and
    `changes`, `days_active`, `streak`, `busiest` (a day and its changes)
    and `people` (the lab's page only) say how the year went."""
    start, end = window(year)
    made = _made(start, end, username)

    by_table = dict(session.execute(
        select(AuditEntry.table_name, func.count()).where(*made).group_by(AuditEntry.table_name)).all())
    total = sum(n for table, n in by_table.items() if table not in SETUP_TABLES)

    stats: list[dict] = []

    def add(key: str, n, icon: str) -> None:
        n = int(n or 0)
        if n > 0:
            stats.append({"key": key, "n": n, "icon": icon, "label": _caption(key, n)})

    for table, key, icon in SHOWN:
        add(key, by_table.get(table, 0), icon)

    # A litter is born in a cage (Litter born), or comes in as a litter of
    # mice; genotyping the first makes it the second, which is then not a
    # second litter.
    def of(table: str, record):
        return select(record).join(AuditEntry, and_(AuditEntry.table_name == table,
                                                    AuditEntry.record_id == record.id)).where(*made)
    in_cage = of("cage_litters", CageLitter).with_only_columns(
        func.count(), func.coalesce(func.sum(CageLitter.pups), 0))
    linked = select(CageLitter.litter_id_fk).where(CageLitter.litter_id_fk.is_not(None))
    as_mice = of("litters", LitterRecord).where(LitterRecord.id.not_in(linked)).with_only_columns(
        func.count(), func.coalesce(func.sum(LitterRecord.total_pups), 0))
    cage_litters, cage_pups = session.execute(in_cage).one()
    mouse_litters, mouse_pups = session.execute(as_mice).one()
    add("litters", cage_litters + mouse_litters, "litter")
    add("pups", cage_pups + mouse_pups, "baby")
    # Both kinds of litter are in the total already, as their tables.

    weaned = [AuditEntry.table_name == "cage_litters", AuditEntry.action == "update",
              AuditEntry.changed_at >= start, AuditEntry.changed_at < end,
              AuditEntry.changes_json.like('%"weaned_on":[null,"%')]
    if username:
        weaned.append(AuditEntry.changed_by == username)
    add("weaned", session.scalar(select(func.count(distinct(AuditEntry.record_id))).where(*weaned)), "scissors")

    stats += _by_database(session, made, "inventory_items", InventoryItem, InventoryModule, username)
    stats += _by_database(session, made, "stock_units", StockUnit, StockModule, username)
    stats += _by_database(session, made, "organisms", Organism, OrganismModule, username)

    pages = select(func.count(NotebookPage.id)).where(NotebookPage.created_at >= start, NotebookPage.created_at < end)
    if username:
        pages = pages.join(NotebookTab, NotebookPage.tab_id_fk == NotebookTab.id).where(
            NotebookTab.owner_username == username)
    n_pages = session.scalar(pages) or 0
    add("pages", n_pages, "notebook")
    total += n_pages

    approved = select(func.count(Proposal.id)).where(Proposal.status == "approved", Proposal.decided_at >= start,
                                                     Proposal.decided_at < end)
    if username:
        approved = approved.where(Proposal.owner_username == username)
    add("proposals", session.scalar(approved), "sparkle")

    undone = select(func.count(BatchRecord.id)).where(BatchRecord.undone_at >= start, BatchRecord.undone_at < end)
    if username:
        undone = undone.where(BatchRecord.undone_by == username)
    add("undone", session.scalar(undone), "undo")

    stats.sort(key=lambda s: -s["n"])

    days = _days(session, start, end, username)
    months = [0] * 12
    for day, n in days.items():
        if day.year == year:
            months[day.month - 1] += n
    busiest = max(days.items(), key=lambda item: (item[1], item[0]), default=None)

    people = None
    if username is None:
        people = session.scalar(
            select(func.count(distinct(AuditEntry.changed_by)))
            .where(AuditEntry.changed_at >= start, AuditEntry.changed_at < end,
                   AuditEntry.changed_by.not_in(NOT_PEOPLE))) or 0

    return {
        "year": year,
        "total": total,
        "stats": stats,
        "months": months,
        "changes": sum(days.values()),
        "days_active": len(days),
        "streak": longest_run(days),
        "busiest": {"day": busiest[0], "n": busiest[1]} if busiest else None,
        "people": people,
    }
