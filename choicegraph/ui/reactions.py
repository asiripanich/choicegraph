"""Does it react like real life: what the Results screen shows of the tests of reactions.yaml, and the edits of that file.

    GET reactions?base=&filters=   the tests with what their runs say (core.react `answer`), for everyone or for a segment
    GET reactions/settings         the settings of each test, one row each (setting.js), and what a new one can change

    POST edit  {op: new_reaction, name, says}      a test put into the project's reactions.yaml
               {op: new_result, test, name, says}  one more result to look at in a test
               {op: drop_reaction, path}           a test, or one of its results, out: one of a project that this one extends
                                                   gets `NAME: null`
    A key of a test is changed as any other setting is ({op: set_key}, settings.py).

The runs are made by `choicegraph react`, which the queue of the Run screen starts (commands.py). What a test looks at and the
range beside it are read as the file has them now, so to change those needs no run.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..core.saved import batches, runs
from ..core.settings import reactions, segments
from ..errors import SpecError
from .edits import EditError
from .files import plain, read
from .settings import GONE, change_of, held, note_at, row_of, schema_at, value_at, with_key, without_key, write

if TYPE_CHECKING:
    from ..core.dashboard.board import Board
    from .workspace import Workspace

FILE = reactions.FILE
TEST = ("description", "constants", "skims", "by", "share")  # its settings, in the order of the page
RESULT = ("summary", "rows", "range", "range_for", "source", "link", "note", "value")
OF_CONSTANTS = ("share", "range_for")  # these mean nothing where a test changes skims alone
SAYS = {  # where the schema's words are for who writes the file
    "skims": "names of skims without the period: * for any text, a|b for either",
    "rows": "values of the table, or nests of the model; none: all of them",
    "range": "the lower and the higher elasticity",
}


class Reactions:
    """The questions about the tests, one at a time. It keeps the runs of the batch that it read last."""

    def __init__(self, workspace: Workspace) -> None:
        self.workspace = workspace
        self._asked = threading.Lock()
        self._newest: dict[str, int] = {}  # page -> the number of its latest question
        self._read: tuple[object, Board] | None = None

    def ask(self, route: str, query: Mapping[str, str]) -> dict | None:
        """The answer to GET reactions/`route`."""
        if route == "settings":
            return settings(self.workspace)
        if route:
            return None
        page, asked = query.get("page", ""), int(query.get("asked") or 0)
        self._newest[page] = max(asked, self._newest.get(page, 0))
        with self._asked:
            if asked < self._newest[page]:
                return {"superseded": True}
            filters = {t: str(f) for t, f in json.loads(query.get("filters") or "{}").items() if str(f).strip()}
            return {**self.said(query.get("base") or None, filters), "of": query.get("base", "")}

    def said(self, base: str | None, filters: Mapping[str, str]) -> dict:
        """What the runs say. unsaid: why they can't say it of the people that the filters keep; empty when they can."""
        from ..core.react import answer

        root, unsaid = self.workspace.root, ""
        asked = segments.parse("filter", dict(filters)).filters if filters else {}
        try:
            out = answer(root, base, asked, board=self._board)
        except SpecError:
            if not asked:
                raise
            unsaid = (
                "The test runs keep what everyone does, and what each saved segment does. Save these filters as a segment, "
                "then test again."
            )
            out = answer(root, base, {}, board=self._board)
        return {**out, "unsaid": unsaid, "several": self.workspace.runner.several}

    def _board(self, folder: Path) -> Board:
        from ..core.batch import board_of

        file = folder / batches.FILE
        key = (str(folder), file.stat().st_mtime_ns, self.workspace.signature())
        if self._read is None or self._read[0] != key:
            self._read = key, board_of(folder)
        return self._read[1]


# ---------------------------------------------------------------------------- the settings
def _texts(ws: Workspace) -> tuple[str, dict]:
    path = ws.root / FILE
    text = plain(read(path)) if path.is_file() else ""
    return text, held(text)


def settings(ws: Workspace) -> dict:
    """The settings of each test: {file, tests: [{name, own, rows, reacts: [{name, own, rows}]}], out: what a project that this
    one extends has and this one leaves out, taken: the names that a new test can't have, constants: [[name, value]]}."""
    loaded = ws._loaded()
    text, own = _texts(ws)
    below = reactions.merged(loaded.decl.chain[1:])[0]
    now = reactions.merged(loaded.decl.chain)[0]
    numbers = {n: v for n, v in loaded.decl.constants.values.items() if not isinstance(v, bool)}
    tables = reactions.tables(loaded.declarations)

    def rows(at: tuple, keys: tuple[str, ...]) -> list[dict]:
        out = []
        constants = value_at(now, (at[0], "constants"))
        for key in keys if constants not in (GONE, []) else [k for k in keys if k not in OF_CONSTANTS]:
            path = (*at, key)
            written, under = value_at(own, path), value_at(below, path)
            value = under if written is GONE else written
            more: dict[str, Any] = {"says": SAYS[key]} if key in SAYS else {}
            if control := _control(key, value, list(numbers), tables):
                more["control"] = control
            if value is GONE:
                more["from"] = ""
            out.append(
                row_of(
                    FILE, path, schema_at("reactions", path), written=written, below=under, source="the starter",
                    key="", note=note_at(text, path), **more,
                )
            )  # fmt: skip
        return out

    tests = [
        {
            "name": name,
            "own": name not in below,
            "rows": rows((name,), TEST),
            "reacts": [
                {
                    "name": one,
                    "own": value_at(below, (name, "reacts", one)) is GONE,
                    "rows": rows((name, "reacts", one), RESULT),
                }
                for one in body.get("reacts") or {}
            ],
        }
        for name, body in now.items()
    ]
    out = [[name] for name in below if name not in now]
    out += [
        [name, "reacts", one]
        for name, body in below.items()
        if name in now
        for one in body.get("reacts") or {}
        if one not in now[name]["reacts"]
    ]
    return {
        "file": FILE,
        "tests": tests,
        "out": out,
        "taken": sorted({*now, *below}),
        "constants": [[n, None if isinstance(v, dict) else v] for n, v in numbers.items()],
    }


def _control(key: str, value: object, constants: list[str], tables: list[str]) -> dict | None:
    """What the page draws where the schema of a key says too little of it."""
    match key:
        case "constants":
            return {"kind": "names", "choices": constants}
        case "summary":
            return {"kind": "list", "free": True, "choices": tables}
        case "rows":
            return None if isinstance(value, dict) else {"kind": "names"}
        case "range":
            return {"kind": "between"}
        case "description" | "source" | "link" | "note":
            return {"kind": "text", "wide": True}
    return None


# ---------------------------------------------------------------------------- the edits
def new_reaction(ws: Workspace, _step: str, _file: str, args: dict) -> dict:
    """A test of the project's own."""
    name = str(args.get("name") or "")
    runs.check_name(name)
    with ws._at_once():
        if name in settings(ws)["taken"]:
            raise EditError(f"there is a test {name} already; give this one another name")
        return write(ws, [change_of(ws, FILE, lambda text: with_key(text, (name,), args.get("says")))])


def new_result(ws: Workspace, _step: str, _file: str, args: dict) -> dict:
    """One more result that a test looks at."""
    test, name = str(args.get("test") or ""), str(args.get("name") or "")
    if not re.fullmatch(r"[\w-]+", name):
        raise EditError(f"{name!r} is no name: letters, digits, _ and - only")
    with ws._at_once():
        now = reactions.merged(ws._loaded().decl.chain)[0]
        if test not in now:
            raise EditError(f"there is no test {test}")
        if name in now[test]["reacts"]:
            raise EditError(f"{test} looks at {name} already; give this one another name")
        return write(ws, [change_of(ws, FILE, lambda text: with_key(text, (test, "reacts", name), args.get("says")))])


def drop_reaction(ws: Workspace, _step: str, _file: str, args: dict) -> dict:
    """A test, or a result of one, that is not looked at any more."""
    path = tuple(map(str, args.get("path") or ()))
    if len(path) not in (1, 3):
        raise EditError("path: names a test, or a result of one")
    with ws._at_once():
        chain = ws._loaded().decl.chain
        now, below = (reactions.merged(layers)[0] for layers in (chain, chain[1:]))
        if value_at(now, path) is GONE:
            raise EditError(f"{'.'.join(path)} is not there any more")
        if len(path) == 3 and len(now[path[0]]["reacts"]) == 1:
            raise EditError(f"it is all that {path[0]} looks at; take out the test")
        theirs = value_at(below, path) is not GONE

        def edit(text: str) -> str:
            return with_key(text, path, None) if theirs else without_key(text, path)

        return write(ws, [change_of(ws, FILE, edit)])


def check(ws: Workspace, _path: Path) -> None:
    """Raise what is wrong with the tests as the files are now."""
    loaded = ws._loaded()
    for test in reactions.read(loaded.decl.chain).values():
        if wrong := reactions.problems(test, loaded.declarations):
            raise SpecError(wrong[0])
