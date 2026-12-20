"""Projects and their folders (ProjectFolder): the lab's experiments kept by
the work they are for.

A project is a folder with no parent. It holds folders the lab names as it
likes ("Aim 1", "Pilot", "Reviewer requests"), and folders hold folders. An
experiment is in exactly one of them, or in none (Experiment.folder_id), and
everything of it goes with it: its animals and readings, the notebook pages
that show it or link to it, and the analyses sent back to it. An order can be
filed in one too (InventoryItem.folder_id). A folder's page adds all of this
up for itself and every folder inside it, so nothing is counted twice:
experiments, animals used, notebook pages, analyses and what its orders cost.
It also links the folder's notebook topic and says where its files are kept.

The lab shares them, as it shares the protocol library's folders: anyone but
a guest may make one, and file in it what they may change (their own
experiments, orders they may edit); its maker, the project's maker or an
admin renames, moves or deletes it. Deleting a folder moves what was in it
up to the folder it was in; deleting a project takes its folders with it,
and its experiments and orders are then in no project. Either is one batch
of the change history, so Undo takes it back.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for
from sqlalchemy import func, select

from . import access, audit
from .db import SessionLocal
from .i18n import gettext, ngettext
from .models import (Experiment, ExperimentMouse, ExperimentSubject, InventoryItem, InventoryModule,
                     NotebookPage, NotebookPageInfo, NotebookTab, ProjectFolder)

bp = Blueprint("projects", __name__, url_prefix="/projects")

SEP = " › "
NAME_MAX = 120
PATH_MAX = 500
DEPTH_MAX = 8        # a folder this deep at most (a project is depth 1)
STATUS_ORDER = ("active", "planned", "paused", "done", "cancelled")


@bp.before_request
def require_login():
    if g.get("user") is None:
        return redirect(url_for("login", next=request.path))
    return None


# ---------------------------------------------------------------- the tree

@dataclass
class Node:
    id: int
    name: str
    parent_id: int | None
    position: int
    created_by: str
    children: list[int] = field(default_factory=list)


@dataclass
class Tree:
    nodes: dict[int, Node]
    roots: list[int]

    def get(self, folder_id) -> Node | None:
        try:
            return self.nodes.get(int(folder_id))
        except (TypeError, ValueError):
            return None

    def path(self, folder_id) -> list[Node]:
        """From its project down to it; empty for one that isn't there."""
        out, seen = [], set()
        node = self.get(folder_id)
        while node is not None and node.id not in seen:
            seen.add(node.id)
            out.append(node)
            node = self.nodes.get(node.parent_id) if node.parent_id is not None else None
        return list(reversed(out))

    def project(self, folder_id) -> Node | None:
        path = self.path(folder_id)
        return path[0] if path else None

    def label(self, folder_id, start: int = 0) -> str:
        return SEP.join(n.name for n in self.path(folder_id)[start:])

    def below(self, folder_id) -> list[int]:
        """It and every folder inside it, at any depth."""
        out, todo = [], [int(folder_id)]
        while todo:
            fid = todo.pop()
            if fid in self.nodes and fid not in out:
                out.append(fid)
                todo.extend(self.nodes[fid].children)
        return out

    def walk(self, ids: list[int] | None = None, depth: int = 0):
        """(node, depth), each folder after the one it is in, in order."""
        for fid in (self.roots if ids is None else ids):
            node = self.nodes[fid]
            yield node, depth
            yield from self.walk(node.children, depth + 1)


def load_tree(session) -> Tree:
    rows = session.execute(select(ProjectFolder.id, ProjectFolder.name, ProjectFolder.parent_id,
                                  ProjectFolder.position, ProjectFolder.created_by)).all()
    nodes = {r.id: Node(r.id, r.name or "", r.parent_id, r.position or 0, r.created_by or "") for r in rows}
    roots = []
    for node in nodes.values():
        parent = nodes.get(node.parent_id) if node.parent_id is not None else None
        (parent.children if parent is not None else roots).append(node.id)

    def order(ids):
        ids.sort(key=lambda i: (nodes[i].position, nodes[i].name.casefold(), i))
    order(roots)
    for node in nodes.values():
        order(node.children)
    return Tree(nodes, roots)


def request_tree() -> Tree:
    """The tree for this request, read once (the API's experiment_json asks
    for each experiment's folder)."""
    if "project_tree" not in g:
        with SessionLocal() as session:
            g.project_tree = load_tree(session)
    return g.project_tree


def folder_ref(folder_id, tree: Tree | None = None) -> dict | None:
    """An experiment's or order's folder as the API gives it: its id and
    name, and the names (and ids) from its project down to it."""
    if folder_id is None:
        return None
    tree = tree or request_tree()
    path = tree.path(folder_id)
    if not path:
        return None
    return {"id": path[-1].id, "name": path[-1].name, "path": [n.name for n in path], "ids": [n.id for n in path],
            "project": {"id": path[0].id, "name": path[0].name}}


def choices(tree: Tree) -> list[dict]:
    """Every project and folder, for a picker: "Project › Folder", in order,
    and `short`, the names below its project (a picker groups them under
    their project, so the project's name isn't said again)."""
    out = []
    for n, d in tree.walk():
        top = tree.project(n.id)
        out.append({"id": n.id, "label": tree.label(n.id), "name": n.name, "depth": d, "project": d == 0,
                    "project_id": top.id, "project_name": top.name,
                    "short": tree.label(n.id, start=1) if d else n.name})
    return out


def picker_choices() -> list[dict]:
    """choices() for the page being drawn: a template's folder pickers."""
    return choices(request_tree())


def asked_folder(tree: Tree, raw) -> int | None:
    """A form's folder_id, if it names one; None for none."""
    node = tree.get(raw) if str(raw or "").strip().isdigit() else None
    return node.id if node is not None else None


# ---------------------------------------------------------------- who may

def may_make(user=None) -> bool:
    user = user or access.current_user()
    return user is not None and getattr(user, "role", "") not in ("guest", "pending")


def may_change(tree: Tree, folder_id, user=None) -> bool:
    """Its maker, the maker of the project it is in, or an admin."""
    if not may_make(user):
        return False
    if access.is_admin(user):
        return True
    me = access.username(user)
    path = tree.path(folder_id)
    return bool(path) and me in (path[-1].created_by, path[0].created_by)


def may_file(exp: Experiment, user=None) -> bool:
    return may_make(user) and access.can_edit_experiment(exp, user)


# ---------------------------------------------------------------- changing them

class Refused(ValueError):
    pass


def clean_name(raw) -> str:
    return " ".join(str(raw or "").split())[:NAME_MAX]


def make(session, tree: Tree, name, parent_id=None, description: str = "") -> ProjectFolder:
    name = clean_name(name)
    if not name:
        raise Refused(gettext("Give it a name."))
    parent = tree.get(parent_id) if parent_id not in (None, "", 0, "0") else None
    if parent_id not in (None, "", 0, "0") and parent is None:
        raise Refused(gettext("That folder no longer exists."))
    if parent is not None and len(tree.path(parent.id)) >= DEPTH_MAX:
        raise Refused(gettext("Folders go %(n)s deep at most.", n=DEPTH_MAX))
    siblings = tree.nodes[parent.id].children if parent is not None else tree.roots
    if any(tree.nodes[i].name.casefold() == name.casefold() for i in siblings):
        raise Refused(gettext("There is already a “%(name)s” here.", name=name))
    last = max((tree.nodes[i].position for i in siblings), default=0)
    row = ProjectFolder(name=name, parent_id=parent.id if parent is not None else None, position=last + 1,
                        description=str(description or "").strip(), created_by=access.username())
    session.add(row)
    session.flush()
    return row


def rename(session, tree: Tree, row: ProjectFolder, name) -> None:
    name = clean_name(name)
    if not name:
        raise Refused(gettext("Give it a name."))
    siblings = tree.nodes[row.parent_id].children if row.parent_id in tree.nodes else tree.roots
    if any(i != row.id and tree.nodes[i].name.casefold() == name.casefold() for i in siblings):
        raise Refused(gettext("There is already a “%(name)s” here.", name=name))
    row.name = name


def move(session, tree: Tree, row: ProjectFolder, parent_id) -> None:
    """Into another folder or project (not into itself or a folder inside it)."""
    parent = tree.get(parent_id)
    if parent is None:
        raise Refused(gettext("That folder no longer exists."))
    if parent.id in tree.below(row.id):
        raise Refused(gettext("A folder can't go inside itself."))
    depth_below = max(len(tree.path(i)) for i in tree.below(row.id)) - len(tree.path(row.id)) + 1
    if len(tree.path(parent.id)) + depth_below > DEPTH_MAX:
        raise Refused(gettext("Folders go %(n)s deep at most.", n=DEPTH_MAX))
    if any(tree.nodes[i].name.casefold() == (row.name or "").casefold() for i in parent.children if i != row.id):
        raise Refused(gettext("There is already a “%(name)s” there.", name=row.name))
    row.parent_id = parent.id
    row.position = max((tree.nodes[i].position for i in parent.children), default=0) + 1


def delete(session, tree: Tree, row: ProjectFolder) -> dict:
    """A folder: what was in it moves up a level. A project: its folders go
    too, and what was in them is in no project."""
    ids = tree.below(row.id)
    if row.parent_id is not None:
        up = row.parent_id
        for child in session.scalars(select(ProjectFolder).where(ProjectFolder.parent_id == row.id)):
            child.parent_id = up
        moved = {"experiments": _refile(session, Experiment, [row.id], up),
                 "orders": _refile(session, InventoryItem, [row.id], up)}
        session.delete(row)
    else:
        up = None
        moved = {"experiments": _refile(session, Experiment, ids, None),
                 "orders": _refile(session, InventoryItem, ids, None)}
        for gone in session.scalars(select(ProjectFolder).where(ProjectFolder.id.in_(ids))):
            session.delete(gone)
    return {**moved, "to": up}


def _refile(session, model, ids: list[int], to) -> int:
    rows = list(session.scalars(select(model).where(model.folder_id.in_(ids))))
    for r in rows:
        r.folder_id = to
    return len(rows)


# ---------------------------------------------------------------- what is in them

_BLOCK_RE = re.compile(r"```experiment\s*\n\s*\{[^`]*?\"id\"\s*:\s*(\d+)")
_LINK_RE = re.compile(r"/(?:colony/)?experiments/(\d+)(?![\d/])")


_BIOANALYST_RE = re.compile(r"bioanalyst://run/[^\s)\]>\"'<]+")


def bioanalyst_link(body: str) -> str:
    """The bioanalyst:// link an analysis page sent from BioAnalyst carries
    in its first line (it opens the analysis in BioAnalyst on a computer
    that has it); blank for any other page."""
    m = _BIOANALYST_RE.search(body or "")
    return m.group(0) if m else ""


def analyse_link(experiment_id: int) -> dict:
    """Analyse in BioAnalyst, on an experiment's page that has no analysis
    yet: the bioanalyst:// link that opens the experiment in BioAnalyst
    (0.2.1 and later), with the address BioAnalyst connects to (the lab
    server's BIOMANAGER_BASE_URL, else the one this page was opened at), and
    BioAnalyst's page on the website, in the page's language, for a
    computer that doesn't have it."""
    from urllib.parse import urlencode
    from . import lab, security
    server = security.base_url() or request.host_url.rstrip("/")
    return {"app": f"bioanalyst://experiment/{experiment_id}?{urlencode({'server': server})}",
            "site": lab.guide_url().replace("guide.html", "bioanalyst.html#get")}


def analyses_of(session, experiment_id: int) -> list[dict]:
    """The analyses of one experiment the viewer may open, the newest first:
    notebook pages tagged analysis that show or link to it, as BioAnalyst
    sends them. Each with its page address and its bioanalyst:// link."""
    from . import lab_notebook
    about = _pages_about(session, {experiment_id})
    if not about:
        return []
    infos = {i.page_id_fk: i for i in session.scalars(select(NotebookPageInfo).where(
        NotebookPageInfo.page_id_fk.in_(list(about))))}
    out = []
    for page in session.scalars(select(NotebookPage).where(NotebookPage.id.in_(list(about)))
                                .order_by(NotebookPage.updated_at.desc())):
        info = infos.get(page.id)
        if not (info and ",analysis," in (info.tags or "")) or lab_notebook.role_for(session, page) is None:
            continue
        out.append({"id": page.id, "title": page.title or "", "updated_at": page.updated_at,
                    "url": url_for("notebook", tab=page.tab_id_fk, page=page.id),
                    "bioanalyst": bioanalyst_link(page.body)})
    return out


def experiment_ids_in(body: str) -> set[int]:
    """The experiments a notebook page shows (an experiment block) or links to."""
    body = body or ""
    return {int(m) for m in _BLOCK_RE.findall(body)} | {int(m) for m in _LINK_RE.findall(body)}


def _pages_about(session, experiment_ids: set[int]) -> dict[int, set[int]]:
    """Notebook page id → the experiments of these it shows or links to."""
    if not experiment_ids:
        return {}
    rows = session.execute(select(NotebookPage.id, NotebookPage.body).where(
        NotebookPage.body.like("%experiment%"))).all()
    out = {}
    for pid, body in rows:
        hits = experiment_ids_in(body) & experiment_ids
        if hits:
            out[pid] = hits
    return out


def _animals(session, ids: list[int]) -> dict[int, int]:
    """Animals in each experiment: its mice, and each other animal or group
    by its count at the start (one where none is written)."""
    if not ids:
        return {}
    out = dict(session.execute(select(ExperimentMouse.experiment_id_fk, func.count(ExperimentMouse.id))
                               .where(ExperimentMouse.experiment_id_fk.in_(ids))
                               .group_by(ExperimentMouse.experiment_id_fk)).all())
    for eid, n in session.execute(select(ExperimentSubject.experiment_id_fk,
                                         func.sum(func.coalesce(ExperimentSubject.start_count, 1)))
                                  .where(ExperimentSubject.experiment_id_fk.in_(ids))
                                  .group_by(ExperimentSubject.experiment_id_fk)).all():
        out[eid] = out.get(eid, 0) + int(n or 0)
    return out


def _orders(session, ids: list[int]) -> tuple[list[dict], dict]:
    """The orders filed in these folders, each with what it cost, and the
    totals: spent (ordered or received), asked for (still requested), and
    how many have no price. Costs as the orders page's Spending works them
    out (app/order_spending.py)."""
    from . import inventory_service as svc
    from . import order_spending as spending
    if not ids:
        return [], {"spent": 0.0, "asked": 0.0, "unpriced": 0, "currency": "", "count": 0}
    rows = list(session.scalars(select(InventoryItem).where(InventoryItem.folder_id.in_(ids))
                                .order_by(InventoryItem.created_at.desc())))
    modules = {m.id: m for m in session.scalars(select(InventoryModule).where(
        InventoryModule.id.in_({r.module_id_fk for r in rows})))} if rows else {}
    settings, statuses, currencies = {}, {}, set()
    out, spent, asked, unpriced = [], 0.0, 0.0, 0
    for item in rows:
        module = modules.get(item.module_id_fk)
        if module is None or module.kind != "orders":
            continue
        if module.id not in settings:
            settings[module.id] = spending.settings_of(session, module)
            statuses[module.id] = svc.view(module).statuses
            currencies.add(settings[module.id]["currency"])
        state = spending.state_of(item.status, statuses[module.id])
        cost = spending.cost(item.attrs_dict, item.quantity, settings[module.id]["price_is"])
        if state == "spent" and cost is not None:
            spent += cost
        elif state == "asked" and cost is not None:
            asked += cost
        if cost is None and state is not None:
            unpriced += 1
        out.append({"id": item.id, "number": item.number, "name": item.name or "", "vendor": item.vendor or "",
                    "status": item.status or "", "state": state, "cost": cost, "folder_id": item.folder_id,
                    "module": module.key, "url": url_for("inventory.module", key=module.key, open=item.id)})
    currency = currencies.pop() if len(currencies) == 1 else ""
    return out, {"spent": spent, "asked": asked, "unpriced": unpriced, "currency": currency, "count": len(out)}


def contents(session, tree: Tree, folder_id: int, with_pages: bool = True) -> dict:
    """What is in a folder and every folder inside it, and the totals."""
    ids = tree.below(folder_id)
    exps = list(session.scalars(select(Experiment).where(Experiment.folder_id.in_(ids))))
    animals = _animals(session, [e.id for e in exps])
    by_status: dict[str, int] = {}
    for e in exps:
        by_status[e.status or "active"] = by_status.get(e.status or "active", 0) + 1
    pages, analyses = [], []
    if with_pages:
        about = _pages_about(session, {e.id for e in exps})
        if about:
            from . import lab_notebook
            infos = {i.page_id_fk: i for i in session.scalars(select(NotebookPageInfo).where(
                NotebookPageInfo.page_id_fk.in_(list(about))))}
            for page in session.scalars(select(NotebookPage).where(NotebookPage.id.in_(list(about)))
                                        .order_by(NotebookPage.updated_at.desc())):
                info = infos.get(page.id)
                is_analysis = bool(info and ",analysis," in (info.tags or ""))
                row = {"id": page.id, "title": page.title or "", "experiments": sorted(about[page.id]),
                       "analysis": is_analysis, "kind": info.kind if info else "note",
                       "updated_at": page.updated_at, "open": lab_notebook.role_for(session, page) is not None,
                       "url": url_for("notebook", tab=page.tab_id_fk, page=page.id),
                       "bioanalyst": bioanalyst_link(page.body) if is_analysis else ""}
                pages.append(row)
                if is_analysis:
                    analyses.append(row)
    orders, money = _orders(session, ids)
    return {"ids": ids, "experiments": exps, "animals": animals, "by_status": by_status,
            "pages": pages, "analyses": analyses, "orders": orders, "money": money,
            "totals": {"experiments": len(exps), "active": by_status.get("active", 0),
                       "animals": sum(animals.values()), "pages": len(pages), "analyses": len(analyses),
                       "folders": len(ids) - 1, "spent": money["spent"], "asked": money["asked"],
                       "currency": money["currency"], "orders": money["count"]}}


def direct_counts(session, ids: list[int]) -> dict[int, int]:
    """How many experiments each of these folders holds itself."""
    if not ids:
        return {}
    return dict(session.execute(select(Experiment.folder_id, func.count(Experiment.id))
                                .where(Experiment.folder_id.in_(ids)).group_by(Experiment.folder_id)).all())


def card_totals(session, tree: Tree, ids: list[int]) -> dict[int, dict]:
    """For each folder, its experiments (active of them) and animals, with
    every folder inside it: the cards on a project's or folder's page."""
    every = {fid for i in ids for fid in tree.below(i)}
    rows = session.execute(select(Experiment.id, Experiment.folder_id, Experiment.status)
                           .where(Experiment.folder_id.in_(every))).all() if every else []
    animals = _animals(session, [r.id for r in rows])
    out = {}
    for i in ids:
        mine = set(tree.below(i))
        here = [r for r in rows if r.folder_id in mine]
        out[i] = {"experiments": len(here), "active": sum(1 for r in here if (r.status or "active") == "active"),
                  "animals": sum(animals.get(r.id, 0) for r in here), "folders": len(mine) - 1}
    return out


# ---------------------------------------------------------------- the pages

def _experiment_row(tree: Tree, exp: Experiment, animals: dict[int, int], places: dict, under: int) -> dict:
    from . import experiments as xp
    key = exp.db or "colony"
    place = places.get(key)
    return {"id": exp.id, "name": exp.name or "", "status": exp.status or "active", "owner": exp.owner_username or "",
            "database": place.label if place else key, "icon": place.icon if place else "flask",
            "animals": animals.get(exp.id, 0), "start_date": exp.start_date, "folder_id": exp.folder_id,
            "where": tree.label(exp.folder_id, start=len(tree.path(under))) if exp.folder_id != under else "",
            "url": xp.page_url(exp), "movable": may_file(exp)}


def _places(session, exps) -> dict:
    from . import experiments as xp
    out = {}
    for key in {e.db or "colony" for e in exps}:
        place = xp.place_for(session, key)
        if place is not None:
            out[key] = place
    return out


def new_experiment_links(session, folder_id: int) -> list[dict]:
    """Where a new experiment can be started from, for "New experiment here":
    each database with experiments that this person can see."""
    from . import experiments as xp
    from . import lab
    from . import organism_service, stock_service
    keys = []
    features = lab.features_on(session)
    if features.get("colony", True):
        keys.append("colony")
    if features.get("zebrafish", True):
        keys.append("zebrafish")
    keys += [f"stocks:{m.key}" for m in stock_service.list_modules(session)]
    keys += [f"organisms:{m.key}" for m in organism_service.list_modules(session)]
    out = []
    for key in keys:
        place = xp.place_for(session, key)
        if place is None:
            continue
        sep = "&" if "?" in place.list_url else "?"
        out.append({"label": place.label, "icon": place.icon, "url": f"{place.list_url}{sep}folder={folder_id}#new-experiment"})
    return out


@bp.get("")
def index():
    with SessionLocal() as s:
        tree = load_tree(s)
        totals = card_totals(s, tree, tree.roots)
        rows = {r.id: r for r in s.scalars(select(ProjectFolder).where(ProjectFolder.id.in_(tree.roots)))} \
            if tree.roots else {}
        projects = [{"id": i, "name": tree.nodes[i].name, "description": rows[i].description or "",
                     "by": tree.nodes[i].created_by, "updated_at": rows[i].updated_at or rows[i].created_at,
                     **totals[i]} for i in tree.roots]
        unfiled = s.scalar(select(func.count(Experiment.id)).where(Experiment.folder_id.is_(None))) or 0
        return render_template("projects.html", projects=projects, unfiled=unfiled, may_make=may_make())


@bp.get("/<int:folder_id>")
def folder(folder_id: int):
    from . import lab, lab_notebook
    from . import order_spending as spending
    with SessionLocal() as s:
        tree = load_tree(s)
        row = s.get(ProjectFolder, folder_id)
        if row is None or folder_id not in tree.nodes:
            flash(gettext("That project or folder no longer exists."), "error")
            return redirect(url_for("projects.index"))
        inside = contents(s, tree, folder_id)
        places = _places(s, inside["experiments"])
        experiments = sorted(
            (_experiment_row(tree, e, inside["animals"], places, folder_id) for e in inside["experiments"]),
            key=lambda x: (STATUS_ORDER.index(x["status"]) if x["status"] in STATUS_ORDER else 9,
                           x["where"].casefold(), x["name"].casefold()))
        node = tree.nodes[folder_id]
        children = node.children
        child_rows = {r.id: r for r in s.scalars(select(ProjectFolder).where(ProjectFolder.id.in_(children)))} \
            if children else {}
        child_totals = card_totals(s, tree, children)
        folders = [{"id": i, "name": tree.nodes[i].name, "description": child_rows[i].description or "",
                    **child_totals[i]} for i in children]
        topic = s.get(NotebookTab, row.notebook_tab_id) if row.notebook_tab_id else None
        topic_info = None
        if topic is not None:
            topic_info = {"id": topic.id, "title": topic.title, "owner": topic.owner_username,
                          "open": lab_notebook.topic_role(s, topic) is not None,
                          "url": url_for("notebook", tab=topic.id)}
        my_topics = []
        notebook_on = lab.feature_on(s, "notebook")
        if notebook_on and may_change(tree, folder_id):
            my_topics = [{"id": t.id, "title": t.title} for t in s.scalars(
                select(NotebookTab).where(NotebookTab.owner_username == access.username())
                .order_by(NotebookTab.position, NotebookTab.id)) if not lab_notebook.is_inbox(t)]
        fileable_orders = _fileable_orders(s, tree, inside["ids"]) if may_make() else []
        path = tree.path(folder_id)
        return render_template(
            "project_folder.html", node=node, row=row, path=path, project=path[0], folders=folders,
            experiments=experiments, totals=inside["totals"], by_status=inside["by_status"],
            pages=[p for p in inside["pages"] if p["open"]], hidden_pages=sum(1 for p in inside["pages"] if not p["open"]),
            orders=inside["orders"], money=inside["money"], topic=topic_info, my_topics=my_topics,
            notebook_on=notebook_on, may_change=may_change(tree, folder_id), may_make=may_make(),
            new_links=new_experiment_links(s, folder_id) if may_make() else [],
            move_choices=[c for c in choices(tree) if c["id"] not in tree.below(folder_id)],
            file_choices=choices(tree), fileable_orders=fileable_orders,
            storage_is_link=bool(re.match(r"https?://", row.storage_path or "")),
            amount_text=spending.amount_text,
            statuses=[st for st in STATUS_ORDER if inside["by_status"].get(st)])


def _fileable_orders(session, tree: Tree, here: list[int], limit: int = 300) -> list[dict]:
    """Orders this person may file here: the lab's newest ones they may
    change, not already in this folder or one inside it."""
    modules = list(session.scalars(select(InventoryModule).where(InventoryModule.kind == "orders")))
    if not modules:
        return []
    by_id = {m.id: m for m in modules}
    rows = session.scalars(select(InventoryItem).where(InventoryItem.module_id_fk.in_(list(by_id)))
                           .order_by(InventoryItem.created_at.desc()).limit(limit))
    out = []
    for item in rows:
        if item.folder_id in here or not access.can_edit_item(item):
            continue
        where = tree.label(item.folder_id) if item.folder_id else ""
        label = f"#{item.number} · {item.name or '?'}" + (f" · {item.vendor}" if item.vendor else "")
        out.append({"id": item.id, "label": label, "where": where})
    return out


def _back(folder_id: int | None):
    return redirect(url_for("projects.folder", folder_id=folder_id) if folder_id else url_for("projects.index"))


def _wants_json() -> bool:
    return request.is_json or request.headers.get("X-Requested-With") == "fetch"


def _answer(ok: bool, message: str, folder_id: int | None = None, status: int = 200, **extra):
    if _wants_json():
        return jsonify({"ok": ok, ("message" if ok else "error"): message, **extra}), (200 if ok else status)
    if message:
        flash(message, "success" if ok else "error")
    return _back(folder_id)


def _form() -> dict:
    return request.get_json(silent=True) or request.form


@bp.post("/create")
def create():
    """A project (no parent_id) or a folder in one."""
    form = _form()
    parent_id = form.get("parent_id") or None
    if not may_make():
        return _answer(False, gettext("Guests can't make projects or folders."), parent_id, 403)
    with SessionLocal() as s:
        tree = load_tree(s)
        try:
            row = make(s, tree, form.get("name"), parent_id, form.get("description") or "")
        except Refused as refused:
            s.rollback()
            return _answer(False, str(refused), tree.get(parent_id).id if tree.get(parent_id) else None, 409)
        s.commit()
        if _wants_json():
            return jsonify({"ok": True, "id": row.id, "url": url_for("projects.folder", folder_id=row.id)})
        return redirect(url_for("projects.folder", folder_id=row.id))


@bp.post("/<int:folder_id>/update")
def update(folder_id: int):
    """Its name, description, where its files are and its notebook topic,
    one field at a time (the page saves as you type)."""
    from . import lab_notebook
    form = _form()
    with SessionLocal() as s:
        tree = load_tree(s)
        row = s.get(ProjectFolder, folder_id)
        if row is None:
            return _answer(False, gettext("That project or folder no longer exists."), None, 404)
        if not may_change(tree, folder_id):
            return _answer(False, gettext("Only whoever made it, or an admin, can change it."), folder_id, 403)
        try:
            if "name" in form:
                rename(s, tree, row, form.get("name"))
            if "description" in form:
                row.description = str(form.get("description") or "")[:4000]
            if "storage_path" in form:
                row.storage_path = " ".join(str(form.get("storage_path") or "").split())[:PATH_MAX]
            if "notebook_tab_id" in form:
                raw = str(form.get("notebook_tab_id") or "").strip()
                if not raw:
                    row.notebook_tab_id = None
                else:
                    tab = s.get(NotebookTab, int(raw)) if raw.isdigit() else None
                    if tab is None or lab_notebook.topic_role(s, tab) != "owner":
                        raise Refused(gettext("Link one of your own notebook topics."))
                    row.notebook_tab_id = tab.id
        except Refused as refused:
            s.rollback()
            return _answer(False, str(refused), folder_id, 409)
        row.updated_at = datetime.utcnow()
        s.commit()
        return _answer(True, "", folder_id, name=row.name)


@bp.post("/<int:folder_id>/notebook-topic")
def make_topic(folder_id: int):
    """A notebook topic of yours for it, named as it is, and linked: inside
    the topic of the folder it is in, when that one is yours."""
    from . import lab, lab_notebook
    with SessionLocal() as s:
        tree = load_tree(s)
        row = s.get(ProjectFolder, folder_id)
        if row is None:
            return _answer(False, gettext("That project or folder no longer exists."), None, 404)
        if not may_change(tree, folder_id):
            return _answer(False, gettext("Only whoever made it, or an admin, can change it."), folder_id, 403)
        if not lab.feature_on(s, "notebook"):
            return _answer(False, gettext("The notebook is switched off for this lab."), folder_id, 409)
        parent_tab = None
        if row.parent_id:
            above = s.get(ProjectFolder, row.parent_id)
            tab = s.get(NotebookTab, above.notebook_tab_id) if above and above.notebook_tab_id else None
            if tab is not None and lab_notebook.topic_role(s, tab) == "owner":
                parent_tab = tab.id
        last = s.scalar(select(func.max(NotebookTab.position)).where(
            NotebookTab.owner_username == access.username())) or 0
        tab = NotebookTab(owner_username=access.username(), title=row.name, position=last + 1,
                          parent_tab_id=parent_tab)
        s.add(tab)
        s.flush()
        row.notebook_tab_id = tab.id
        row.updated_at = datetime.utcnow()
        s.commit()
        return _answer(True, gettext("Made the topic “%(name)s” in your notebook.", name=row.name), folder_id,
                       url=url_for("notebook", tab=tab.id))


@bp.post("/<int:folder_id>/move")
def move_folder(folder_id: int):
    form = _form()
    with SessionLocal() as s:
        tree = load_tree(s)
        row = s.get(ProjectFolder, folder_id)
        if row is None:
            return _answer(False, gettext("That project or folder no longer exists."), None, 404)
        if not (may_change(tree, folder_id) and may_change(tree, form.get("parent_id"))):
            return _answer(False, gettext("Only whoever made it, or an admin, can move it, and only into a folder they may change."), folder_id, 403)  # noqa: E501
        try:
            move(s, tree, row, form.get("parent_id"))
        except Refused as refused:
            s.rollback()
            return _answer(False, str(refused), folder_id, 409)
        row.updated_at = datetime.utcnow()
        s.commit()
        return _answer(True, gettext("Moved “%(name)s”.", name=row.name), folder_id)


@bp.post("/<int:folder_id>/delete")
def delete_folder(folder_id: int):
    with SessionLocal() as s:
        tree = load_tree(s)
        row = s.get(ProjectFolder, folder_id)
        if row is None:
            return _answer(False, gettext("That project or folder no longer exists."), None, 404)
        if not may_change(tree, folder_id):
            return _answer(False, gettext("Only whoever made it, or an admin, can delete it."), folder_id, 403)
        name, up = row.name, row.parent_id
        with audit.batch(s, "delete", f"Deleted {'folder' if up else 'project'} {name}", "project_folders"):
            moved = delete(s, tree, row)
        s.commit()
        if up:
            message = ngettext("Deleted the folder “%(name)s”; its %(num)s experiment is in the folder it was in.",
                               "Deleted the folder “%(name)s”; its %(num)s experiments are in the folder it was in.",
                               moved["experiments"], name=name)
        else:
            message = ngettext("Deleted the project “%(name)s”; its %(num)s experiment is in no project now.",
                               "Deleted the project “%(name)s”; its %(num)s experiments are in no project now.",
                               moved["experiments"], name=name)
        return _answer(True, message, up)


@bp.post("/file")
def file():
    """Put an experiment (experiment_id) or an order (item_id) in a folder
    (folder_id), or in none (folder_id empty)."""
    form = _form()
    with SessionLocal() as s:
        tree = load_tree(s)
        raw = str(form.get("folder_id") or "").strip()
        to = asked_folder(tree, raw)
        if raw and to is None:
            return _answer(False, gettext("That folder no longer exists."), None, 404)
        if not may_make():
            return _answer(False, gettext("Guests can't file anything in a project."), to, 403)
        back = str(form.get("back") or "").strip()
        if form.get("experiment_id"):
            exp = s.get(Experiment, int(form.get("experiment_id"))) if str(form.get("experiment_id")).isdigit() else None
            if exp is None:
                return _answer(False, gettext("That experiment no longer exists."), to, 404)
            if not may_file(exp):
                return _answer(False, access.denied_message("experiment", exp.owner_username), to, 403)
            exp.folder_id, exp.updated_at, what = to, datetime.utcnow(), exp.name
        elif form.get("item_id"):
            item = s.get(InventoryItem, int(form.get("item_id"))) if str(form.get("item_id")).isdigit() else None
            if item is None:
                return _answer(False, gettext("That order no longer exists."), to, 404)
            if not access.can_edit_item(item):
                return _answer(False, access.reason_denied(item, noun="order"), to, 403)
            item.folder_id, item.updated_at, item.updated_by = to, datetime.utcnow(), access.username()
            what = f"#{item.number} {item.name or ''}".strip()
        else:
            return _answer(False, gettext("Say what to file."), to, 400)
        s.commit()
        message = (gettext("“%(what)s” is in %(where)s now.", what=what, where=tree.label(to)) if to
                   else gettext("“%(what)s” is in no project now.", what=what))
        if _wants_json():
            return jsonify({"ok": True, "message": message, "folder": folder_ref(to, tree)})
        flash(message, "success")
        if back.startswith("/") and not back.startswith("//"):
            return redirect(back)
        return _back(to)
