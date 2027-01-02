"""The summaries that a project reports, as the app shows and writes them: models/summaries.yaml of its packages.

    GET summary/start    what a new one can count (every table with its columns) and the summaries there are
    GET summary/shown    one that is being written: {summary}, with the rows it has in a saved run

    POST summary         one edit of the project's own packages/<package>/models/summaries.yaml
        save             {name, summary}: a new one, or another way to work out the one of that name
        delete           {name}: an own one is taken out; one of a project that this one extends gets `name: null`

A summary is given and answered as the file writes it. One that a project this one extends has is changed by an entry of
its name in the project's own file. Python summaries are shown and not written: their code is a file of its own. Nothing
is written that does not load, that check has something against, or that a calibration can no longer use.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .._yaml import load_yaml
from ..core.editing.spec_edits import Change, EditError
from ..core.editing.step_edits import _children, _lines, flow, set_value
from ..core.steps.package_files import read_summaries, summary_files
from ..core.tables import summaries
from ..core.world.links import partitioned_entities
from ..errors import ChoicegraphError, SpecError
from ..yaml_lines import key_lines
from . import calibration_edit
from .calibration_setup import MOST, _run, _said_rows, for_page, from_page, own, what_it_is
from .plain_names import plain_name
from .settings_folders import Texts

if TYPE_CHECKING:
    from ..core.compare_results.results_screen import Board
    from .project_view import Workspace, _Loaded

FILE = "models/summaries.yaml"
KEYS = (
    "description",
    "from",
    "where",
    "share_of",
    "within",
    "value",
    "bins",
    "stat",
    "by",
)  # in the order they are written
KEY = "summaries"


# ---------------------------------------------------------------------------- what there is
def ask(ws: "Workspace", board: "Board", route: str, query: Mapping[str, str]) -> object:
    """The answer to GET summary/`route`."""
    loaded = ws._loaded()
    match route:
        case "start":
            return for_page(start(ws, loaded, board, query.get("run", "")))
        case "shown":
            return for_page(shown(loaded, board, query.get("run", ""), from_page(json.loads(query["summary"]))))
    return None


def start(ws: "Workspace", loaded: "_Loaded", board: "Board", run: str) -> dict:
    """The tables with their columns, as the run has them where one is saved, and the project's summaries."""
    runs, run = _run(board, [], run)
    tables = [_table(loaded, board, run, name) for name in loaded.declarations.entities]
    return {
        "runs": runs,
        "run": run,
        "tables": sorted(tables, key=lambda t: not t["people"]),  # the households and what is theirs first
        "summaries": [s for name in loaded.graph.packages for s in _listed(ws, loaded, name)],
    }


def _table(loaded: "_Loaded", board: "Board", run: str, name: str) -> dict:
    from ..core.steps.step_checks import known

    decl = loaded.declarations
    made: dict[str, set[str]] = {}
    for step in loaded.graph.touched:
        for table, column in step.writes:
            made.setdefault(table, set()).add(column)
    there = known(decl, made, name)
    try:
        offered = [c for c in board.columns(run, name) if "." not in c["name"]] if run else []
    except ChoicegraphError:  # of places, which no filter reaches
        offered = []
    said = {c["name"]: c for c in offered}
    names = [n for n in said if n in there] or sorted(there)
    return {
        "name": name,
        "people": name in partitioned_entities(decl),
        "columns": [
            {
                "name": n,
                "says": loaded.words.columns.get(f"{name}.{n}") or said.get(n, {}).get("says") or "",
                "more": bool(said.get(n, {}).get("more")),
            }
            for n in names
        ],
    }


def _listed(ws: "Workspace", loaded: "_Loaded", package: str) -> list[dict]:
    """The summaries of a package: each as its file writes it, and whose it is."""
    pkg = loaded.declarations.packages[package]
    files = summary_files(pkg.roots)
    if not files:
        return []
    found, raw, origins = read_summaries(files, package)
    file, out = _file(ws, package), []
    for name, s in found.items():
        at = origins[KEY, name]
        out.append(
            {
                "name": name,
                "said": plain_name(name),
                "says": loaded.words.tables.get(name, ""),
                "package": package,
                "kind": s.kind,
                "summary": raw[KEY][name],
                "own": at[-1].resolve() == file,
                "theirs": any(f.resolve() != file for f in at),  # a project that this one extends has one of this name
                "file": _shown(ws, at[-1]),
                "target": name in pkg.targets,
            }
        )
    return out


def _shown(ws: "Workspace", path: Path) -> str:
    """A file as the page names it; one of another project by its package."""
    root, path = Path(ws.root).resolve(), path.resolve()
    return (path.relative_to(root) if path.is_relative_to(root) else Path(*path.parts[-4:])).as_posix()


def _file(ws: "Workspace", package: str) -> Path:
    return Path(ws.root).resolve() / "packages" / package / FILE


def shown(loaded: "_Loaded", board: "Board", run: str, raw: Mapping[str, Any]) -> dict:
    """What a summary says of a run: its rows, in the order the tables of a run have them."""
    s = summaries._parse("summary", _clean(raw), "the summary")
    if s.kind == "python":
        raise SpecError("a Python summary is worked out by its own code")
    run = _run(board, [], run)[1]
    if not run:
        return {"run": "", "rows": [], "more": 0}
    has = own(board, run, s)
    said = _said_rows(s, has.keys[:MOST], loaded.words, loaded)
    return {
        "run": run,
        **what_it_is(s, loaded.words),
        "rows": [{"said": text, "value": v} for text, v in zip(said, has.values, strict=False)],
        "more": max(0, len(has.keys) - MOST),
    }


def _clean(raw: Mapping[str, Any]) -> dict:
    """A summary of the page as the file has it, without what was left blank."""
    if unknown := set(raw) - set(KEYS):
        raise EditError(f"a summary has no {', '.join(sorted(unknown))}")
    return {k: raw[k] for k in KEYS if raw.get(k) not in (None, "", [], {})}


# ---------------------------------------------------------------------------- the edits
def edit(ws: "Workspace", body: Mapping[str, Any]) -> dict:
    """Make one edit, write it, and answer with every change the project makes so far."""
    op, name = str(body.get("op") or ""), str(body.get("name") or "").strip()
    with ws._at_once():
        loaded, texts = ws._loaded(), Texts()
        there = {s["name"]: s for package in loaded.graph.packages for s in _listed(ws, loaded, package)}
        if op == "save":
            _save(
                ws,
                loaded,
                texts,
                there,
                name,
                _clean(from_page(dict(body.get("summary") or {}))),
                bool(body.get("new")),
            )
        elif op == "delete":
            _delete(ws, texts, there, name)
        else:
            raise EditError(f"no edit {op!r} of a summary")
        before = _against(ws, loaded)

        def write(changes: list[Change]) -> None:
            ws.session.write(changes)
            ws._state = None  # check looks at it before it stays
            now = ws._current().loaded
            if now is not None:
                why = [text for text in _against(ws, now) if text not in before]
                if why:
                    raise SpecError(why[0])

        ws._write_if_it_loads(texts.changes, write)
        return {"name": name, "changes": ws.changes()}


def _against(ws: "Workspace", loaded: "_Loaded") -> list[str]:
    """What check says of the project, and which of its calibrations do not read."""
    kind = calibration_edit.KIND
    read = {name: kind.reads(ws, loaded, name) for name in kind.names(loaded)}
    said = [f"the calibration {name} needs it as it was: {why}" for name, why in read.items() if why is not None]
    return [*map(str, loaded.graph.problems), *said]


def _save(
    ws: "Workspace", loaded: "_Loaded", texts: Texts, there: Mapping[str, dict], name: str, said: dict, new: bool
) -> None:
    if not name:
        raise EditError("give the summary a name")
    was = there.get(name)
    if new and was is not None:
        raise EditError(f"the project has a summary {name} already; give this one another name")
    s = summaries._parse(name, said, name)
    if s.kind == "python" or was is not None and was["kind"] == "python":
        raise EditError("a Python summary is changed in its own code")
    file = _file(ws, was["package"] if was else _home(ws, loaded))
    held = was["summary"] if was and was["own"] else None
    if held is None:
        _start(texts, file)
        texts.edit(file, lambda text: _put(text, name, said))
        return
    for key in [*held, *(k for k in said if k not in held)]:
        if _many(key, held.get(key)) != _many(key, said.get(key)):
            texts.edit(file, lambda text, k=key: set_value(text, (KEY, name, k), said.get(k)))  # type: ignore[misc]


def _many(key: str, value: object) -> object:
    """The value, a column to group by as a list of one: the file may write either."""
    return [value] if key in ("by", "within") and isinstance(value, str) else value


def _home(ws: "Workspace", loaded: "_Loaded") -> str:
    """The package that a new summary goes to: the first with a file of the project's own, or else the first with summaries."""
    names, packages = loaded.graph.packages, loaded.declarations.packages
    own = [n for n in names if _file(ws, n).is_file()]
    return next(iter([*own, *(n for n in names if packages[n].summaries), *names]))


def _put(text: str, name: str, said: Mapping[str, Any] | None) -> str:
    """The text with one more summary on a line of its own, after the others. said: None takes a parent's away."""
    raw, line = load_yaml(text) or {}, f"{name}: {'null' if said is None else flow(dict(said))}\n"
    lines, at = _lines(text), key_lines(text)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    if KEY not in raw:
        out = [*lines, f"{KEY}:\n", f"  {line}"]
    else:
        head = at[(KEY,)]
        firsts = [n for k, n in at.items() if len(k) == 2 and k[0] == KEY]
        if raw[KEY] is not None and (not firsts or min(firsts) == head):
            raise EditError(f"write {KEY}: as a block in the project's {FILE}, one summary to a line, to add one here")
        last = max((end for _, end in _children(text, (KEY,)).values()), default=head)
        like = lines[min(firsts) - 1] if firsts else "  "
        out = [*lines[:last], like[: len(like) - len(like.lstrip(" "))] + line, *lines[last:]]
    put = "".join(out)
    if load_yaml(put) != {**raw, KEY: {**(raw.get(KEY) or {}), name: None if said is None else dict(said)}}:
        raise EditError("the edit did not read back as meant; nothing was written")
    return put


def _delete(ws: "Workspace", texts: Texts, there: Mapping[str, dict], name: str) -> None:
    was = there.get(name)
    if was is None:
        raise EditError(f"the project has no summary {name}")
    file = _file(ws, was["package"])
    if not was["own"]:
        _start(texts, file)
        texts.edit(file, lambda text: _put(text, name, None))
        return
    texts.edit(file, lambda text: set_value(text, (KEY, name), None))
    if not (texts.at(file) or "").strip():
        texts.put(file, None)


def _start(texts: Texts, file: Path) -> None:
    if texts.at(file) is None:
        texts.put(file, "")
