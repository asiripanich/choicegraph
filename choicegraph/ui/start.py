"""The first page of the app: the projects that were opened on this computer, another folder, a new project and an import.

    GET start                  the projects opened before, the starters and examples, and the folder that new ones go in
    GET start/folder?path=     one folder: those in it, and which of them hold a project, ActivitySim's configs or its run
    POST start/open            {folder}: opens the project there; answers the address of its page
    POST start/forget          {folder}: takes it off the list, and leaves the folder as it is
    POST start/new             {name, folder, source, extend}: makes a project, as `choicegraph new` does. One of a starter
                               or an example begins at once to bring the data files that its fetch: has a way to
    POST start/import          {name, folder, configs: [...]}: one from ActivitySim's configs, as `choicegraph import activitysim`
                               does; answers what came over and what is left

The list is a file of this computer (`recent_file`), in no project. A folder is sent as its path, since a browser gives none:
the page shows the folders that the server sees, and `~` and a path from the folder that the command was started in work too.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
import threading
import time
from collections.abc import Callable, Mapping
from contextlib import suppress
from pathlib import Path

from .. import built
from .._yaml import load_yaml
from ..errors import SpecError

PROJECT, CONFIGS = "project.yaml", "settings.yaml"  # the file that a project has, and a folder of ActivitySim's configs
PIPELINE, TABLES = "pipeline.parquetpipeline", "checkpoints.parquet"  # what a finished ActivitySim run keeps
KEPT = 12  # projects on the list
SHOWN = 500  # folders in one, which is more than anybody reads


def recent_file() -> Path:
    """Where the list of projects is kept, beside the settings of other programs."""
    home = os.environ.get("XDG_CONFIG_HOME") or (os.environ.get("APPDATA") if sys.platform == "win32" else None)
    return (Path(home) if home else Path.home() / ".config") / "choicegraph" / "recent.json"


class Recent:
    """The projects that were opened on this computer, the last one first. A list that can't be read or written is empty,
    and opening a project never fails for it."""

    def __init__(self, file: Path | None = None) -> None:
        self.file = file or recent_file()
        self._lock = threading.Lock()

    def all(self) -> list[dict]:
        try:
            held = json.loads(self.file.read_text(encoding="utf-8"))
            return [{"path": str(one["path"]), "when": float(one["when"])} for one in held]
        except (OSError, ValueError, TypeError, KeyError):
            return []

    def add(self, folder: Path) -> None:
        self._write(lambda held: [{"path": str(folder), "when": time.time()}, *_without(held, folder)][:KEPT])

    def forget(self, folder: Path) -> None:
        self._write(lambda held: _without(held, folder))

    def _write(self, change: Callable[[list[dict]], list[dict]]) -> None:
        with self._lock, suppress(OSError):
            self.file.parent.mkdir(parents=True, exist_ok=True)
            new = self.file.with_suffix(f".{os.getpid()}.tmp")  # another app may read the list meanwhile
            new.write_text(json.dumps(change(self.all()), indent=1), encoding="utf-8")
            new.replace(self.file)


def _without(held: list[dict], folder: Path) -> list[dict]:
    return [one for one in held if one["path"] != str(folder)]


class Start:
    """What the first page asks. here: the folder that the command was started in. opened: opens a project's folder and gives
    the address of its page (server.App.open). bring: starts to bring the data of an open project (server.App.bring)."""

    def __init__(
        self,
        here: Path,
        opened: Callable[[Path], str],
        bring: Callable[[Path], None],
        recent: Recent | None = None,
    ) -> None:
        self.here, self.opened, self.bring = here.resolve(), opened, bring
        self.recent = recent or Recent()

    def ask(self, route: str, query: Mapping[str, str]) -> object:
        match route:
            case "start":
                return {"here": _shown(self.here), "recent": self._recent(), "starters": _starters(), **built.said()}
            case "start/folder":
                return _folder(self._path(query.get("path", "")))
        return None

    def do(self, route: str, body: Mapping) -> object:
        match route:
            case "start/open":
                return self._open(self._path(body.get("folder")))
            case "start/forget":
                self.recent.forget(Path(str(body.get("folder"))))
                return {"recent": self._recent()}
            case "start/new":
                return self._new(body)
            case "start/import":
                return self._import(body)
        return None

    def _new(self, body: Mapping) -> dict:
        from ..core.examples import examples
        from ..core.new import make

        source = str(body.get("source") or "")
        if not source:
            raise SpecError("pick what the project starts from")
        listed = source in {starter["ref"] for starter in _starters()}
        example = examples().get(source) if listed else None
        if not listed:
            source = str(self._path(source))
        folder = make(self._target(body), source, extend=example is None and bool(body.get("extend")))
        out = self._open(folder)
        if listed:  # choicegraph's own: what a project of somebody's says to run waits for a yes
            self.bring(folder.resolve())
        return out

    def _path(self, said: object) -> Path:
        """A folder as it was typed."""
        return (self.here / Path(str(said or "").strip()).expanduser()).resolve()

    def _target(self, body: Mapping) -> Path:
        """The folder of a new project."""
        name = str(body.get("name") or "").strip()
        if not name:
            raise SpecError("give the project a name")
        if re.search(r"[/\\]", name):
            raise SpecError(f"{name!r} is a path: give a name here, and the folder that it goes in below")
        return self._path(body.get("folder")) / name

    def _open(self, folder: Path) -> dict:
        address = self.opened(folder.resolve())
        self.recent.add(folder.resolve())
        return {"address": address}

    def _recent(self) -> list[dict]:
        """Those that are still there."""
        there = [one for one in self.recent.all() if (Path(one["path"]) / PROJECT).is_file()]
        return [{**one, "name": _name(Path(one["path"])), "shown": _shown(Path(one["path"]))} for one in there]

    def _import(self, body: Mapping) -> dict:
        from ..extensions.activitysim.importer.project import import_project

        configs = [self._path(one) for one in body.get("configs") or [] if str(one).strip()]
        if not configs:
            raise SpecError("name the folder that holds ActivitySim's settings.yaml")
        out = self._target(body)
        report = import_project(configs, out, name=out.name)
        return {
            **self._open(out),
            "steps": sum(1 for m in report.models if m.step),
            "converted": sum(m.rows - m.unconverted for m in report.models),
            "rows": sum(m.rows for m in report.models),
            "left": [
                {"model": r.model, "says": r.label, "expression": r.expression, "why": r.reason} for r in report.rows
            ],
            "models": [{"model": m.model, "why": m.note} for m in report.models if m.model in report.not_imported],
            "notes": list(dict.fromkeys(report.notes)),
            "unfinished": report.unfinished,
        }


def _name(folder: Path) -> str:
    """A project's name, without reading more than its project.yaml."""
    with suppress(Exception):  # a file with a mistake in it can be opened all the same, and mended in the app
        return str((load_yaml((folder / PROJECT).read_text(encoding="utf-8")) or {}).get("name") or folder.name)
    return folder.name


def _shown(folder: Path) -> str:
    """A folder as people write it, from their own."""
    with suppress(ValueError, RuntimeError):
        return str(Path("~") / folder.relative_to(Path.home()))
    return str(folder)


def _starters() -> list[dict]:
    """What a new project can be made from: the starters of the installed extensions, then the examples. ref, name, says,
    group: its heading, mb: what its data are to download (0: none, or not known), example."""
    from ..core.examples import examples, starters_said
    from ..core.packages import extensions

    named, out = starters_said(), []
    found = extensions.starters()
    for ref in sorted(found, key=lambda ref: list(named).index(ref) if ref in named else len(named)):
        said = named.get(ref) or {"title": found[ref].name, "says": _says(found[ref])}
        out.append(
            {
                "ref": ref,
                "name": said["title"],
                "says": said["says"],
                "group": "Starters",
                "mb": said.get("mb", 0),
                "example": False,
            }
        )
    for name, one in examples().items():
        says = f"{one.says} {_lacking(one.needs)}".strip()
        out.append({"ref": name, "name": one.title, "says": says, "group": one.group, "mb": one.mb, "example": True})
    return out


def _says(folder: Path) -> str:
    """What a starter is: the first sentence of the comment that its file opens with."""
    head = re.match(r"(?:#.*\n)*", (folder / PROJECT).read_text(encoding="utf-8"))
    said = " ".join(line.lstrip("# ") for line in (head[0] if head else "").splitlines())
    return re.split(r"(?<=\.)\s", said)[0]


def _lacking(needs: str) -> str:
    """What to say of a Python package that a run needs and that is not installed."""
    if not needs or importlib.util.find_spec(needs) is not None:
        return ""
    mac = " On a Mac, run `brew install libomp` first." if sys.platform == "darwin" else ""
    return f"Its runs need {needs}, which is not installed: the Run tab shows how.{mac}"


def _folder(folder: Path) -> dict:
    if not folder.is_dir():
        raise SpecError(f"there is no folder {folder}")
    try:
        inside = sorted(_folders(folder), key=str.lower)
    except OSError as exc:
        raise SpecError(f"{folder} can't be read ({exc.strerror})") from None
    return {
        "path": str(folder),
        "shown": _shown(folder),
        "up": str(folder.parent) if folder.parent != folder else None,
        "folders": [{"name": name, "path": str(folder / name), **_holds(folder / name)} for name in inside[:SHOWN]],
        "more": max(0, len(inside) - SHOWN),
        **_holds(folder),
    }


def _folders(folder: Path) -> list[str]:
    with os.scandir(folder) as entries:
        return [e.name for e in entries if not e.name.startswith(".") and _is_folder(e)]


def _is_folder(entry: os.DirEntry) -> bool:
    try:
        return entry.is_dir()
    except OSError:  # a link that leads nowhere, or a folder that is somebody else's
        return False


def _holds(folder: Path) -> dict:
    run = _has(folder / TABLES) or _has(folder / PIPELINE / TABLES)
    return {"project": _has(folder / PROJECT), "configs": _has(folder / CONFIGS), "run": run}


def _has(file: Path) -> bool:
    try:
        return file.is_file()
    except OSError:
        return False
