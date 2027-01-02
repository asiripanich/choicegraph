"""A scenario made the project in the app (promote.py): what the question says before it, and one Undo of all that it wrote.

    GET scenarios/promotion?name=&keep=&others=   the tree and the saved runs as they would be (`ahead`)
    POST promote {name, keep, others}             makes it the project (`make`)
    POST undo {turned: true}                      puts every file and every run back (`back`)

The bar offers the Undo on every screen, for as long as the files and the runs are as the promotion left them: what was changed since, or
a run that was made since, would not fit the project as it was. The way back is then to make what the project was the project again.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from ..core.editing import change_log
from ..core.editing.spec_edits import EditError, Session
from ..core.saved import runs
from . import promote, promote_runs, scenario_sheet as sheet
from .background_command import refuse_beside
from .promote import Promoted, Turn
from .swap_with_project import columns_of

if TYPE_CHECKING:
    from .project_view import Workspace

UNNAMED = "…"  # what the project was, in the tree, while it has no name that can be
OFFERED = "today"  # what it may be called, where nothing says what it is
# keys of a scenario that change no more than how people choose
NO_YEAR = {sheet.DESCRIPTION, sheet.EXTENDS, sheet.COEFFICIENTS, "parts"}


@dataclass
class Turned:
    """A scenario that was made the project, with what takes it back."""

    out: Promoted
    session: Session  # what the app had written before
    left: str  # the files and the runs as this left them (`_stamp`)


def ahead(ws: "Workspace", query: Mapping[str, str]) -> dict:
    """What making a scenario the project would do, or an error where it can't be. The question asks with {name}, and again with
    {name, keep, others} for each other answer: keep, what the project is called as a scenario from then on; others: keep or follow.

    keep: the name that is offered, "" for none; unfit: why the one that was asked can't be; others: the scenarios that start from the
    project besides; tree: as it is then, each {name, depth, was: it is what the project was}; again: the scenarios that get other
    numbers; runs: {along, names, old, studies} (`promote_runs.Ahead`); observed: what is matched with what was observed of the
    project as it is now."""
    root, name = ws.root, query.get("name", "")
    path = promote.way_to(root, name)
    keep = query["keep"].strip() if "keep" in query else _offered(root)
    unfit = promote.not_free(root, keep) if keep else ""
    others = promote.beside(root, name)
    turn = Turn(path, UNNAMED if unfit or not keep else keep, tuple(others) if query.get("others") == "follow" else ())
    columns = columns_of(root)
    chains = {c.name: [*(b.name for b in reversed(sheet._starts_from(c, columns))), c.name] for c in columns}
    then = [turn.now([]), *(turn.now(chain) for one, chain in chains.items() if one != name)]
    below = {chain[-1]: chain[-2] if len(chain) > 1 else "" for chain in sorted(then, key=lambda chain: chain[-1])}
    its = [c for c in columns if c.name in path]
    return {
        "keep": keep,
        "unfit": unfit,
        "others": others,
        "tree": [{"name": n, "depth": d, "was": n == turn.keep} for n, d in sheet.in_tree(below).items()],
        "again": [one for one, chain in chains.items() if chain[0] in turn.follow],
        "runs": vars(promote_runs.ahead(root, turn)),
        "observed": promote.matched(root) if any(c.raw.keys() - NO_YEAR for c in its) else [],
    }


def _offered(root: Path) -> str:
    """The name that the question comes with; "" for none."""
    return promote.default_name(root) or ("" if promote.not_free(root, OFFERED) else OFFERED)


def make(ws: "Workspace", args: Mapping) -> dict:
    """Make a scenario the project: {name, keep, others}. The answer has the sheet as an edit's has."""
    name, keep = str(args.get("name") or ""), str(args.get("keep") or "").strip()
    with ws._at_once():
        _nothing_goes(ws)
        follow = promote.beside(ws.root, name) if args.get("others") == "follow" else ()
        out = promote.promote(ws.root, name, keep, follow)
        ws.turned, ws.session = Turned(out, ws.session, _stamp(ws)), Session()
        ws.runner.forget()
        ws._reread()
        return {"sheet": sheet.sheet(ws), "changes": ws.changes()}


def back(ws: "Workspace") -> dict:
    """Take the promotion back: every file, every saved run, and what the app had written before it."""
    with ws._at_once():
        _nothing_goes(ws)
        turned = ws.turned
        if turned is None or turned.left != _stamp(ws):
            raise EditError(
                "something was changed or run since, which the project as it was would not fit: make what it was the project again"
            )
        made = next((e.id for e in reversed(change_log.of(ws.root).entries()) if e.how == change_log.PROMOTED), None)
        with change_log.written(ws.root, change_log.APP, about={"unmark": made} if made else None):
            turned.out.back()
        ws.turned, ws.session = None, turned.session
        ws.runner.forget()
        ws._reread()
        return {"changes": ws.changes()}


def said(ws: "Workspace") -> dict | None:
    """What the bar says of the promotion while it can be taken back; else None."""
    turned = ws.turned
    if turned is None or turned.left != _stamp(ws):
        return None
    out = turned.out
    return {
        "name": out.name,
        "keep": out.turn.keep,
        "others": out.others,
        "names": out.runs.names,
        "along": out.runs.along,
        "left": out.runs.left,
    }


def _nothing_goes(ws: "Workspace") -> None:
    if ws.runner.running():
        raise EditError("a run is still going, or waits for its turn: wait until it ends, or stop it")
    refuse_beside(ws.beside)


def _stamp(ws: "Workspace") -> str:
    """What the settings files of the project hold, and which runs are saved."""
    said = hashlib.sha256()
    for path in ws._watched():
        if path.is_relative_to(ws.root):
            data = path.read_bytes()
            said.update(f"{path}\0{len(data)}\n".encode() + data)
    home: Path = runs.run_folder(ws.root, None).parent
    for marker in sorted(p for m in runs.MARKERS for p in home.glob(f"*/{m}")):
        about = marker.stat()
        said.update(f"{marker}\0{about.st_mtime_ns}\0{about.st_size}\n".encode())
    return said.hexdigest()
