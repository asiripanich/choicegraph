"""Bringing the files that a run needs and does not find: the project's own command under fetch: of project.yaml, in a child
process (background_command.py), or `choicegraph fetch` where the entry has an address, once the reader has pressed for it. The page names an entry and sends the command that it showed, which has
to be the one that the project has: a page starts no command of its own. What installs a Python package is not run here, as it
changes the Python that the app itself runs on.

    said(ws, t)     one thing to get, as the page shows it: {text, how, command, get}; get: {name, whose}, or None
    status()        that of a child process, with
                    size: the bytes of its files that are new, so far
                    left: of one that was stopped or failed, the files that it wrote, which may not be whole
                    lacking: of one that finished, those of its files that the project lacked when it began and still does. An
                             entry may have files that only a project that extends this one reads
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING

from ..core.settings import download
from ..core.settings.fetch import TABLES, in_shell, quoted
from ..errors import SpecError
from .background_command import Child, refuse_beside
from .run_queue import Runner

if TYPE_CHECKING:
    from ..core.check.missing_files import ToGet
    from .project_view import Workspace


class Getting(Child):
    """The command that the app started last, if any."""

    def __init__(self, root: Path, runner: Runner, beside: list[Child]) -> None:
        super().__init__(root, runner, "the command that brings", beside)
        self.lacks: list[ToGet] = []  # what a run lacked when it began, for as long as it goes
        self.files: dict[str, list[Path]] = {}  # each of its files -> where it may be
        self.before: dict[Path, tuple[int, int]] = {}  # those that were there when it began
        self.parts: list[Path] = []  # what its downloads have so far
        self.all = False  # whether it brings every file of the project's, not those of one entry
        self.folder: Path | None = None  # of all of them: the inputs folder, and what it held when it began
        self.held: dict[Path, tuple[int, int]] = {}
        self.needs: dict[str, list[Path]] = {}  # those that the project lacked then -> where it did

    def start(self, ws: "Workspace", asked: Mapping) -> dict:
        """asked: name, of an entry of fetch:, and command, as the page showed it."""
        from ..core.check.missing_files import map_says
        from ..core.world.skim_catalog import inputs_folder

        name, state = str(asked.get("name") or ""), ws.state()
        loaded = state.loaded
        if loaded is None:
            raise SpecError(f"the project does not read: {state.error}")
        inputs = inputs_folder(self.root, loaded.decl.options)
        fetch = next((f for f in loaded.decl.fetch if f.name == name), None)
        if fetch is None or fetch.shown(inputs) != asked.get("command"):
            raise SpecError(f"the project's command for {name or 'these files'} is another one now: look at it again")
        refuse_beside(self.beside)
        self.lacks, self.files = state.lacks, fetch.paths(inputs)
        self.parts, self.all, self.folder = [download.part_of(fetch, inputs)] if fetch.address else [], False, None
        zones, nodes = map_says(loaded.decl, loaded.decl.options)  # no run needs them, so they are not in lacks
        self.needs = _needs(self.files, (p for t in (*state.lacks, *zones, *nodes) for p in t.files))
        self.before = self._there()
        return self.begin(name, fetch.asked(inputs) if fetch.address else in_shell(fetch, inputs), fetch.shown(inputs))

    def start_all(self, ws: "Workspace") -> None:
        """Bring every file that fetch: of the project has a way to and that is not there: `choicegraph fetch --all --run`. Of a project that was just made from a starter or an example alone,
        whose commands are choicegraph's own."""
        from ..core.world.skim_catalog import inputs_folder

        state = ws.state()
        if state.loaded is None:
            return
        inputs = inputs_folder(self.root, state.loaded.decl.options)
        wanted = [f for f in state.loaded.decl.fetch if not download.is_here(f, inputs)]
        if not wanted:
            return
        refuse_beside(self.beside)
        self.lacks = state.lacks
        self.files = {name: places for f in wanted for name, places in f.paths(inputs).items()}
        self.parts, self.all = [download.part_of(f, inputs) for f in wanted if f.address], True
        self.needs = {name: places[:1] for name, places in self.files.items()}
        self.before = self._there()
        self.folder, self.held = inputs, _files_in(inputs)
        args = ["fetch", str(self.root), "--all", "--run"]
        self.begin("the data", args, " ".join(["choicegraph", *map(quoted, args)]))

    def stop(self) -> dict:
        if not self.running():
            raise SpecError("no command that brings files is going")
        return super().stop()

    def close(self, remove: bool = False) -> dict:
        """Forget the one that ended; remove: with what it left."""
        if self.running():
            raise SpecError(f"{self.what} {self.name} is still going; stop it first")
        if remove:
            for path in self._new() if self.proc is not None and not self._done() else {}:
                path.unlink(missing_ok=True)
        self.proc = None
        return self.status()

    def forget(self) -> None:
        """No more of one that did its work: something else is started."""
        if self._done():
            self.proc = None

    def status(self) -> dict:
        out = super().status()
        if out["status"] == "none":
            return out
        new, over = self._new(), out["status"] in ("stopped", "failed")
        return {
            **out,
            "all": self.all,
            "size": sum(size for _, size in self._brought(new).values()),
            "left": [self._shown(p) for p in new] if over else [],
            "lacking": [f for f, places in self.needs.items() if not all(_is_there(p) for p in places)]
            if out["status"] == "finished"
            else [],
        }

    def _brought(self, new: dict[Path, tuple[int, int]]) -> dict[Path, tuple[int, int]]:
        """Of all of a project, everything new in its inputs folder counts too, such as what a command keeps to work from."""
        if self.folder is None:
            return new
        return new | {path: is_ for path, is_ in _files_in(self.folder).items() if self.held.get(path) != is_}

    def _done(self) -> bool:
        return self.proc is not None and not self.running() and self.went_well(self.proc.poll())

    def _there(self) -> dict[Path, tuple[int, int]]:
        """The files of the entry that are there: when each was written, and its bytes."""
        out = {}
        for path in (*(p for places in self.files.values() for p in places), *self.parts):
            with suppress(OSError):
                if path.is_file():
                    out[path] = (path.stat().st_mtime_ns, path.stat().st_size)
        return out

    def _new(self) -> dict[Path, tuple[int, int]]:
        return {path: is_ for path, is_ in self._there().items() if self.before.get(path) != is_}

    def _shown(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix() if path.is_relative_to(self.root) else path.as_posix()


def _files_in(folder: Path) -> dict[Path, tuple[int, int]]:
    """Every file under a folder: when each was written, and its bytes."""
    out = {}
    for path in folder.rglob("*"):
        with suppress(OSError):
            if path.is_file():
                out[path] = (path.stat().st_mtime_ns, path.stat().st_size)
    return out


def _needs(files: Mapping[str, list[Path]], lacked: Iterable[Path]) -> dict[str, list[Path]]:
    """Which of an entry's files the project lacks, and where."""
    out: dict[str, list[Path]] = {}
    for path in dict.fromkeys(lacked):
        for name, places in files.items():
            if any(os.path.abspath(path) == os.path.abspath(p) for p in places):
                out.setdefault(name, []).append(path)
    return out


def _is_there(path: Path) -> bool:
    """A table may have been lacked without its .csv or .parquet."""
    return any(Path(f"{path}{end}").exists() for end in ("", *TABLES))


def said(ws: "Workspace", t: "ToGet") -> dict:
    get = None if t.fetch is None else {"name": t.fetch.name, "whose": ws._shown(t.fetch.here / "project.yaml")}
    return {"text": t.text, "how": t.how, "command": t.command, "get": get}
