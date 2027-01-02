"""Which saved runs of a scenario an edit has put out of date, for its head on the Scenarios sheet and the line under an edit.

    stale(ws, name)   {a finished run of it: the first change since, "" for none, None when nobody can say}
    of_run(ws, run)   the same of one run, also of the project as it is

`choicegraph status` takes about a second for a run, so nothing waits for it. The page asks for one scenario after another
once the typing rests, and an answer is kept until a file that the scenario reads changes: an edit of one scenario asks again
for it and for those that start from it, not for the others.
"""

from __future__ import annotations

import functools
import hashlib
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from ..core.saved import runs, seeds
from ..core.settings import scenarios
from ..errors import SpecError

if TYPE_CHECKING:
    from .project_view import Workspace


def stale(ws: "Workspace", name: str) -> dict[str, str | None]:
    """Each finished run of a scenario -> what changed since, as `choicegraph status` says it: "" for nothing, None when it
    can't tell. Of a run of several seeds the first seed answers, as they all ran the same."""
    files = _stamp(ws, name)
    out: dict[str, str | None] = {}
    for run, folder in _finished(ws.root, name):
        out[run] = _changed(folder, ws.root, (folder / "run.json").stat().st_mtime_ns, files)
    return out


def of_run(ws: "Workspace", run: str) -> str | None:
    """What changed since a run: "" for nothing, None when it can't tell or the run did not finish."""
    folder = _read_by(runs.run_folder(ws.root, run))
    if folder is None:
        return None
    try:
        files = _stamp(ws, runs.scenario_name(runs.read(folder)))
    except SpecError:  # the scenario is gone: the run has a copy of it
        files = ws.signature()
    return _changed(folder, ws.root, (folder / "run.json").stat().st_mtime_ns, files)


def of_each(there: list[dict]) -> dict[str, list[str]]:
    """A scenario's name -> its runs among the saved ones (runs.list_runs), those of several seeds as one."""
    out: dict[str, list[str]] = {}
    for run in there:
        if given := run["meta"].get("scenario"):
            out.setdefault(Path(str(given)).stem, []).append(run["name"])
    return out


def _finished(root: Path, name: str) -> Iterator[tuple[str, Path]]:
    """The runs of a scenario that finished, each with the folder of what it read."""
    for run in of_each(runs.list_runs(root)).get(name, []):
        if (folder := _read_by(runs.run_folder(root, run))) is not None:
            yield run, folder


def _read_by(folder: Path) -> Path | None:
    """The folder of what a finished run read: of several seeds, that of the first. None for a run that did not finish."""
    if seeds.is_seeds(folder):
        folder = next(iter(seeds.finished(folder).values()), folder)
    done = (folder / "run.json").is_file() and runs.status(runs.read(folder)) == "finished"
    return folder if done else None


def _stamp(ws: "Workspace", name: str) -> str:
    """Changes when a file changes that a run of the scenario may read: any but the studies, and the other scenarios that it
    doesn't start from. name: "" for the project as it is."""
    from .scenario_sheet import _columns, _starts_from, column_of

    column = column_of(ws, name) if name else None
    its = {
        p.resolve()
        for c in ((column, *_starts_from(column, _columns(ws))) if column else ())
        for p in (c.path, *(c.path.parent / f for f in c.beside()))
    }
    homes = tuple(Path(folder) / scenarios.FOLDER for folder in ws._folders)
    h = hashlib.sha1()
    for path in ws._watched():
        folder = path.parent.name
        if folder == "studies" or any(path.is_relative_to(home) for home in homes) and path.resolve() not in its:
            continue
        try:
            seen = path.stat()
        except OSError:
            continue
        h.update(f"{path}\0{seen.st_mtime_ns}\0{seen.st_size}\n".encode())
    return h.hexdigest()


@functools.lru_cache(maxsize=256)
def _changed(folder: Path, root: Path, _made: int, _files: str) -> str | None:
    from ..core.status import status

    try:
        now = status(folder, root)
    except (
        SpecError,
        OSError,
        KeyError,
        ValueError,
    ):  # it kept no record of what it read, or the scenario doesn't read
        return None
    if now.stale:
        return next((s for s in now.stale if s.own), now.stale[0]).reason
    return f"{now.gone[0]} is gone" if now.gone else ""
