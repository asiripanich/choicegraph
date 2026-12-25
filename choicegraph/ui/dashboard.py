"""What the Compare screen asks: runs beside a base, for everyone or for one part of the population.

The numbers are core.dashboard's, as `choicegraph compare A,B --segment NAME` prints them: one `Board` for the server,
which keeps the runs it has read, asked by one request at a time. What the screen adds is plain words for the names
(words.py) and the lines a segment adds to segments.yaml, shown before they are written.

A click while an answer is being worked out asks again before the first answer is there. Of the questions of one page that
wait for their turn only the newest is worked out; the others are answered with {"superseded": true}.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import math
import re
import threading
from collections.abc import Collection, Mapping, Sequence
from typing import TYPE_CHECKING

from ..errors import DataError, SpecError
from . import files
from .edits import EditError
from .words import Words, plain_name

if TYPE_CHECKING:
    from ..core.dashboard.board import Board
    from ..core.packages.decl import Declarations
    from .workspace import Workspace

SUPERSEDED = {"superseded": True}
_NAME = re.compile(r"[A-Za-z0-9]*[a-z0-9_][A-Za-z0-9_]*|[A-Z0-9_]+")  # a name as a file has it, not a text for people


class Dashboard:
    def __init__(self, workspace: Workspace) -> None:
        self.workspace = workspace
        self._made = threading.Lock()  # held while the board is made
        self._asked = threading.Lock()  # held while a question about the panels is worked out
        self._board: Board | None = None
        self._newest: dict[str, int] = {}  # page -> the number of its latest question

    @property
    def board(self) -> Board:
        """The one board of this server, made at the first question."""
        with self._made:
            if self._board is None:
                from ..core.dashboard.board import Board

                self._board = Board(self.workspace.root)
            return self._board

    # ------------------------------------------------------------------ questions
    def view(
        self,
        base: str,
        runs: Sequence[str],
        filters: Mapping[str, str],
        anyway: Collection[str] = (),
        page: str = "",
        asked: int = 0,
    ) -> dict:
        """These runs beside the base, as Board.view says it, with plain words for what it names. page, asked: the page
        that asks, and the number of its question."""
        self._newest[page] = max(asked, self._newest.get(page, 0))
        with self._asked:
            if asked < self._newest[page]:
                return SUPERSEDED
            return self._said(self.board.view(base, runs, filters, anyway=anyway))

    def reading(self) -> dict:
        """The run that is being read, as runs/ has it, for a page that waits; None when none is."""
        run = self.board.reading
        if run is None:
            return {"reading": None}
        from ..core.saved.seeds import is_seeds

        return {"reading": f"{run.parent.name}/{run.name}" if is_seeds(run.parent) else run.name}

    def columns(self, run: str, table: str) -> dict:
        """What a filter on this table can be on."""
        columns, words = self.board.columns(run, table), self._words()
        for c in columns:
            c["says"] = c["says"] or words.columns.get(f"{table}.{c['name']}", "")
        return {"table": table, "columns": columns}

    def values(self, run: str, table: str, column: str, filters: Mapping[str, str]) -> dict:
        """What a column holds in the rows of the run that these filters keep."""
        out, words = self.board.values(run, table, column, filters), self._words()
        for v in out.get("values", ()):
            v["said"] = _plain(words, v["value"], v["label"], column)
        return out

    def rows(self, run: str, table: str, filters: Mapping[str, str]) -> dict:
        """How many rows of a table these filters keep in the run, and how many it has; `error` where a filter can't be
        read, which is an answer to a person who is still typing it."""
        try:
            kept, rows = self.board.rows(run, table, filters)
        except (SpecError, DataError) as exc:
            return {"error": str(exc)}
        return {"kept": kept, "rows": rows}

    def beside(self, base: str, run: str, anyway: bool = False) -> dict:
        """What no filter reaches, of one run beside the base: roads, transit, trips in the matrices, time and memory, and
        what else the two were told differently."""
        from ..core.compare import OtherPeople, compare
        from ..core.saved.runs import run_folder
        from .results import frame

        root = self.workspace.root
        try:
            found = compare(run_folder(root, run), run_folder(root, base), anyway=anyway)
        except OtherPeople as exc:
            return {"base": base, "run": run, "refused": exc.why}
        tables = {"roads": found.roads, "transit": found.transit, "trips": found.trips, "runs": found.costs}
        return {
            "base": base,
            "run": run,
            "told": found.told,
            "left_out": found.left_out,
            "tables": {name: frame(df) for name, df in tables.items() if df is not None and df.height},
        }

    # ------------------------------------------------------------------ segments.yaml
    def segment(
        self,
        name: str,
        filters: Mapping[str, str],
        description: str = "",
        replace: bool = False,
        dry: bool = False,
        seen: str | None = None,
    ) -> dict:
        """The lines that a segment adds to segments.yaml (and takes out, when it takes the place of one of its name); without `dry`,
        written there too. seen: what an answer said of the file, so that lines go only into the file they were shown for."""
        from ..core.settings import segments

        segment = segments.parse(name, {**filters, segments.DESCRIPTION: description})
        decl, made = self._project()
        wrong = segments.problems(segment, decl, made)
        if wrong:
            raise EditError(wrong[0])
        path = self.workspace.root / segments.FILE
        with self.workspace.writing():
            was = files.read(path) if path.is_file() else ""
            before, now = files.plain(was), hashlib.sha1(was.encode()).hexdigest()
            taken = segments.has(before, name)
            after = segments.put(before, segment, replace=taken)
            out = {"name": name, "file": segments.FILE, "lines": _changed(before, after), "taken": taken, "seen": now}
            if dry:
                return out
            if seen != now:
                raise EditError(f"{segments.FILE} changed since these lines were shown; look at them again")
            if taken and not replace:
                raise EditError(
                    f"{segments.FILE} has a segment {name!r} already; give this one another name, or replace it"
                )
            files.write(path, files.as_was(was, after))
        return out

    def save(self, base: str, runs: Sequence[str], segment: str | None, anyway: Collection[str] = ()) -> dict:
        """Write the tables of these runs beside the base where `choicegraph compare` writes them."""
        from ..core.compare_many import save

        folders = save(self.board, base, runs, segment, anyway).values()
        root = self.workspace.root.resolve()
        found = [folder.resolve() for folder in folders]  # runs_dir: of local.yaml may be anywhere
        return {"saved": [str(f.relative_to(root) if f.is_relative_to(root) else f) for f in found]}

    # ------------------------------------------------------------------ words
    def _words(self) -> Words:
        loaded = self.workspace.state().loaded
        return Words() if loaded is None else loaded.words

    def _project(self) -> tuple[Declarations, dict[str, set[str]]]:
        """What the project declares, and the columns that its steps make, by table."""
        state = self.workspace.state()
        if state.loaded is None:
            raise EditError(state.error or "the project does not read")
        made: dict[str, set[str]] = {}
        for step in state.loaded.graph.touched:
            for table, column in step.writes:
                made.setdefault(table, set()).add(column)
        return state.loaded.declarations, made

    def _said(self, view: dict) -> dict:
        """The view with plain words: `said` of a panel (what its model chooses) and of each of its rows."""
        words = self._words()
        for panel in [*view["heads"], *view["panels"]]:
            step = panel["step"] or ""
            panel["said"] = words.steps.get(step) or words.tables.get(panel["name"], "")
            for row in [*panel["alternatives"], *panel["groups"]]:
                row["said"] = _row(words, row, panel["by"], step)
        for head in view["heads"]:
            head["said"] = head["said"] or plain_name(head["name"])
        return view


def _changed(before: str, after: str) -> list[str]:
    """The lines an edit takes out of a file (`- `) and puts into it (`+ `)."""
    lines = difflib.ndiff(before.splitlines(), after.splitlines())
    return [line for line in lines if line[:2] in ("- ", "+ ") and line[2:].strip()]


def _row(words: Words, row: dict, by: Sequence[str], step: str) -> str:
    """A row's plain name: each of its values in words, joined as the label is; the label where that says more already."""
    key, label = row["key"], row["label"]
    if len(key) == 1:
        return _plain(words, key[0], label, *by, step)
    if label != ", ".join(str(k) for k in key):  # a bin, or codes with a meaning of their own
        return label
    under = by if len(by) == len(key) else [""] * len(key)
    return ", ".join(_plain(words, k, str(k), column) for k, column in zip(key, under, strict=True))


def _plain(words: Words, value: object, label: str, *under: str) -> str:
    """A value in words: what the project says of its code, else what words.yaml says, under the column or the step it is of,
    else its name tidied."""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if value is None:
        return "None of them"
    text = str(value)
    if label != text:
        return label
    known = (words.codes.get(name.rpartition(".")[2], {}).get(text) for name in under)
    said = next((k for k in known if k), None) or words.names.get(text)
    if said:
        return str(said)
    return plain_name(text) if isinstance(value, str) and _NAME.fullmatch(text) and not _is_number(text) else text


def _is_number(text: str) -> bool:
    try:
        return math.isfinite(float(text))
    except ValueError:
        return False


# --------------------------------------------------------------------------- the routes
def ask(dashboard: Dashboard, route: str, query: Mapping[str, str]) -> dict | None:
    """The answer to GET /api/dashboard[/route]; None for no such route."""
    if route == "":
        return dashboard.view(
            query.get("base", ""),
            _names(query.get("runs", "")),
            _filters(query.get("filters", "")),
            _names(query.get("anyway", "")),
            query.get("page", ""),
            int(query.get("asked") or 0),
        )
    run, table = query.get("run", ""), query.get("table", "")
    if route == "runs":
        return {"runs": dashboard.board.runs()}
    if route == "reading":
        return dashboard.reading()
    if route == "columns":
        return dashboard.columns(run, table)
    if route == "values":
        return dashboard.values(run, table, query.get("column", ""), _filters(query.get("filters", "")))
    if route == "rows":
        return dashboard.rows(run, table, _filters(query.get("filters", "")))
    if route == "beside":
        return dashboard.beside(query.get("base", ""), run, query.get("anyway") == "1")
    return None


def do(dashboard: Dashboard, route: str, body: Mapping[str, object]) -> dict | None:
    """What POST /api/dashboard/<route> does; None for no such route."""
    if route == "segment":
        seen = body.get("seen")
        return dashboard.segment(
            str(body.get("name") or ""),
            _filters(body.get("filters") or {}),
            str(body.get("description") or ""),
            replace=bool(body.get("replace")),
            dry=bool(body.get("dry")),
            seen=None if seen is None else str(seen),
        )
    if route == "save":
        runs, anyway = body.get("runs") or [], body.get("anyway") or []
        if not isinstance(runs, list) or not isinstance(anyway, list):
            raise SpecError("runs and anyway are lists of names")
        segment = str(body["segment"]) if body.get("segment") else None
        return dashboard.save(str(body.get("base") or ""), [str(r) for r in runs], segment, [str(a) for a in anyway])
    return None


def _names(text: str) -> list[str]:
    return [name for name in text.split(",") if name]


def _filters(given: object) -> dict[str, str]:
    """table -> expression, from JSON; a table whose expression is empty has no filter."""
    try:
        read = json.loads(given) if isinstance(given, str) and given else given or {}
    except ValueError:
        read = None
    if not isinstance(read, dict) or not all(isinstance(v, str) for v in read.values()):
        raise SpecError(f"filters are an expression for each table, not {given!r}")
    return {str(table): text for table, text in read.items() if text.strip()}
