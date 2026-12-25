"""What the Compare screen asks: runs beside a base, for everyone or for one part of the population.

The numbers are core.dashboard's, as `choicegraph compare A,B --segment NAME` prints them: one `Board` for the server,
which keeps the runs it has read, asked by one request at a time. What the screen adds is plain words for the names
(words.py) and the lines a segment adds to segments.yaml, shown before they are written.

A click while an answer is being worked out asks again before the first answer is there. Of the questions of one page that
wait for their turn only the newest is worked out; the others are answered with {"superseded": true}.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from ..errors import SpecError
from . import files
from .edits import EditError
from .words import Words, plain_name

if TYPE_CHECKING:
    from ..core.dashboard.board import Board
    from ..core.dashboard.index import Index
    from ..core.packages.decl import Declarations
    from ..core.tables.summaries import Summary
    from .workspace import Workspace

SUPERSEDED = {"superseded": True}
_NAME = re.compile(r"[A-Za-z0-9]*[a-z0-9_][A-Za-z0-9_]*|[A-Z0-9_]+")  # a name as a file has it, not a text for people


class Dashboard:
    def __init__(self, workspace: Workspace) -> None:
        self.workspace = workspace
        self.reading: dict | None = None  # the run being read, for the page to say so: {run, at, of}
        self._lock = threading.Lock()  # held while the board works something out
        self._board: Board | None = None
        self._stamps: dict[Path, int] = {}  # a run that was read -> when it was written
        self._newest: dict[str, int] = {}  # page -> the number of its latest question

    # ------------------------------------------------------------------ questions
    def runs(self) -> dict:
        """The finished runs a person can pick."""
        with self._lock:
            return {"runs": self._fresh().runs()}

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
        with self._lock:
            if asked < self._newest[page]:
                return SUPERSEDED
            board = self._fresh()
            try:
                self._read(board, [base, *runs])
                out = board.view(base, runs, filters, anyway=anyway)
                shown = board.index(board.folders(base)[0]).shown.shown
            finally:
                self.reading = None
        return self._said(out, {name: _by(panel.summary) for name, panel in shown.items()})

    def columns(self, run: str, table: str) -> dict:
        """What a filter on this table can be on."""
        with self._lock:
            index = self._index(run)
            _known(index, table)
            columns = index.columns(table)
        words = self._words()
        for c in columns:
            c["says"] = c["says"] or words.columns.get(f"{table}.{c['name']}", "")
        return {"table": table, "columns": columns}

    def values(self, run: str, table: str, column: str, filters: Mapping[str, str]) -> dict:
        """What a column holds in the rows of the run that these filters keep."""
        with self._lock:
            index = self._index(run)
            _known(index, table)
            out = index.values(table, column, index.masks(filters))
        words = self._words()
        for v in out.get("values", ()):
            v["said"] = _plain(words, v["value"], v["label"], column)
        return out

    def rows(self, run: str, table: str, filters: Mapping[str, str]) -> dict:
        """How many rows of a table these filters keep in the run, and how many it has; `error` where a filter can't be read,
        which is an answer to a person who is typing it."""
        with self._lock:
            index = self._index(run)
            _known(index, table)
            try:
                kept, rows = index.rows(index.masks(filters))[table]
            except SpecError as exc:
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
        """The lines a segment adds to segments.yaml; without `dry`, written there too. seen: what an answer said of the file, so that
        lines are only written to the file they were shown for."""
        from ..core.settings import segments

        segment = segments.parse(name, {**filters, segments.DESCRIPTION: description})
        wrong = segments.problems(segment, self._declarations())
        if wrong:
            raise EditError(wrong[0])
        path = self.workspace.root / segments.FILE
        with self.workspace.writing():
            was = files.read(path) if path.is_file() else ""
            now = hashlib.sha1(was.encode()).hexdigest()
            taken = segments.has(files.plain(was), name)
            out = {"name": name, "file": segments.FILE, "lines": segment.lines(), "taken": taken, "seen": now}
            if dry:
                return out
            if seen != now:
                raise EditError(f"{segments.FILE} changed since these lines were shown; look at them again")
            files.write(path, files.as_was(was, segments.put(files.plain(was), segment, replace=replace)))
        return out

    def save(self, base: str, runs: Sequence[str], segment: str | None, anyway: Collection[str] = ()) -> dict:
        """Write the tables of these runs beside the base where `choicegraph compare` writes them."""
        with self._lock:
            folder = self._fresh().save(base, runs, segment, anyway=anyway)
        root = self.workspace.root
        folder = folder.resolve()  # runs_dir: of local.yaml may be anywhere
        return {"saved": str(folder.relative_to(root) if folder.is_relative_to(root) else folder)}

    # ------------------------------------------------------------------ the board
    def _fresh(self) -> Board:
        """The board, a new one when a run it has read was replaced since. Called holding the lock."""
        from ..core.dashboard.board import Board

        if self._board is None or any(_stamp(folder) != at for folder, at in self._stamps.items()):
            self._board, self._stamps = Board(self.workspace.root), {}
        return self._board

    def _read(self, board: Board, names: Sequence[str]) -> None:
        """Have the board read the runs it has not read yet, one by one, so that the page can say which one."""
        folders = [(name, folder) for name in dict.fromkeys(names) for folder in board.folders(name)]
        for at, (name, folder) in enumerate(folders, 1):
            if folder in self._stamps:
                continue
            self.reading = {"run": name, "at": at, "of": len(folders)}
            stamp = _stamp(folder)
            board.index(folder)
            self._stamps[folder] = stamp

    def _index(self, run: str) -> Index:
        """The rows of a run; of several seeds, those of the first. Called holding the lock."""
        board = self._fresh()
        folder = board.folders(run)[0]
        self._stamps.setdefault(folder, _stamp(folder))
        return board.index(folder)

    # ------------------------------------------------------------------ words
    def _words(self) -> Words:
        loaded = self.workspace.state().loaded
        return Words() if loaded is None else loaded.words

    def _declarations(self) -> Declarations:
        state = self.workspace.state()
        if state.loaded is None:
            raise EditError(state.error or "the project does not read")
        return state.loaded.declarations

    def _said(self, view: dict, by: Mapping[str, list[str]]) -> dict:
        """The view with plain words: `said` of a panel (what its model chooses) and of each of its rows, and `by`, the columns that
        its rows are the values of."""
        words = self._words()
        for panel in [*view["heads"], *view["panels"]]:
            step, columns = panel["step"] or "", by.get(panel["name"], [])
            panel["by"] = columns
            panel["said"] = words.steps.get(step) or words.tables.get(panel["name"], "")
            for row in [*panel["alternatives"], *panel["groups"]]:
                row["said"] = _row(words, row, columns, step)
        for head in view["heads"]:
            head["said"] = head["said"] or plain_name(head["name"])
        return view


def _by(summary: Summary) -> list[str]:
    """The columns a summary's rows are the values of; none for a histogram's bins and for Python's own."""
    if summary.kind == "python":
        return []
    return [*summary.by, *([summary.share_of] if summary.share_of else [])]


def _stamp(folder: Path) -> int:
    """When a run was written; 0 for one that is gone."""
    try:
        return (folder / "run.json").stat().st_mtime_ns
    except OSError:
        return 0


def _known(index: Index, table: str) -> None:
    if table not in index.tree:
        raise SpecError(f"no filter reaches {table!r}: it belongs to no household; try {', '.join(index.tree)}")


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
        return dashboard.runs()
    if route == "reading":  # asked while the page waits for an answer
        return {"reading": dashboard.reading}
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
