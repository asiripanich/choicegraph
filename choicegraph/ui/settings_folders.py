"""Settings in a folder of their own, calibrations/NAME/ or estimations/NAME/, as the app edits them.

`Texts` holds the files that one edit changes until all of it is known. `Kind` is one kind of such a folder: its operations,
and `edit`, which makes one of them. A folder of a project this one extends is copied here first. Nothing is written that does
not load: settings that read before an edit and do not after it are put back, with the loader's own reason.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .._yaml import load_yaml
from ..core.editing.files import as_was, plain, read
from ..core.editing.spec_edits import Change, EditError
from ..core.editing.step_edits import set_value
from ..errors import SpecError
from .list_entries import with_entry, without_entry

if TYPE_CHECKING:
    from .project_view import Workspace, _Loaded

_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


@dataclass
class Texts:
    """The files that one edit reads and writes, each with its text so far; nothing is written yet."""

    now: dict[Path, str | None] = field(default_factory=dict)
    was: dict[Path, str | None] = field(default_factory=dict)

    def at(self, path: Path) -> str | None:
        """The text, None for a file that is not there."""
        if path not in self.now:
            self.now[path] = self.was[path] = read(path) if path.is_file() else None
        return self.now[path]

    def put(self, path: Path, text: str | None) -> None:
        self.at(path)
        self.now[path] = text

    def edit(self, path: Path, change: Callable[[str], str]) -> None:
        """A file's text changed, with its line ends as they were."""
        text = self.at(path)
        if text is None:
            raise EditError(f"there is no {path.name}")
        self.now[path] = as_was(text, change(plain(text)))

    @property
    def changes(self) -> list[Change]:
        return [Change(p, self.was[p], text) for p, text in self.now.items() if text != self.was[p]]


class _Refused(SpecError):
    """Settings that do not load as the edit would write them."""


Op = Callable[["Workspace", "_Loaded", Texts, Path, Mapping[str, Any]], None]


@dataclass(frozen=True)
class Kind:
    """One kind of settings with a folder for each."""

    what: str  # calibration
    folder: str  # calibrations
    file: str  # calibration.yaml
    names: Callable[["_Loaded"], list[str]]  # those the project has, its own and the projects' it extends
    new: Op
    ops: Mapping[str, Op]
    reads: Callable[["Workspace", "_Loaded", str], str | None]  # why one does not load, None for one that does

    @property
    def one(self) -> str:
        return f"{'an' if self.what[0] in 'aeiou' else 'a'} {self.what}"

    def edit(self, ws: "Workspace", body: Mapping[str, Any]) -> dict:
        """Make one edit, write it, and answer with every change the project makes so far."""
        op, name = str(body.get("op") or ""), str(body.get("name") or "").strip()
        loaded, texts = ws._loaded(), Texts()
        if op == "new":
            folder = self.home(ws, name)
            if folder.exists() or name in self.names(loaded):
                raise EditError(f"the project has {self.one} {name} already")
            self.new(ws, loaded, texts, folder, body)
        elif op in OPS or op in self.ops:
            folder = self._own(ws, loaded, texts, name)
            (self.ops.get(op) or OPS[op])(ws, loaded, texts, folder, body)
        else:
            raise EditError(f"no edit {op!r} of {self.one}")
        before = op == "new" or self.reads(ws, loaded, name) is None

        def write(changes: list[Change]) -> None:
            ws.session.write(changes)
            if before and op != "delete":
                why = self.reads(ws, loaded, name)
                if why is not None:
                    raise _Refused(why.removeprefix(f"{self.folder}/{name}/{self.file}: "))

        ws._write_if_it_loads(texts.changes, write)
        return {"name": name, "changes": ws.changes(), "signature": ws.as_read()}

    def home(self, ws: "Workspace", name: str) -> Path:
        if not _NAME.fullmatch(name) or name.endswith((".yaml", ".yml")):
            raise EditError(f"{self.one}'s name is made of letters, digits, '-', '_' and '.'")
        return Path(ws.root).resolve() / self.folder / name

    def _own(self, ws: "Workspace", loaded: "_Loaded", texts: Texts, name: str) -> Path:
        """The folder in this project. That of a project it extends is copied here by the same edit."""
        from ..core.settings import extends

        folder = self.home(ws, name)
        found = extends.find(loaded.decl.chain, f"{self.folder}/{name}/{self.file}")
        if found is None:
            raise EditError(f"the project has no {self.what} {name}")
        if found.resolve().parent != folder:
            for file in sorted(found.parent.rglob("*")):
                if file.is_file() and file.suffix in (".yaml", ".csv"):
                    texts.put(folder / file.relative_to(found.parent), read(file))
            _same_survey(texts, folder, found.resolve().parent)
        return folder


def way(folder: Path, start: Path) -> str:
    """The way to a folder as a file in `start` writes it; whole when there is none (another drive of Windows)."""
    try:
        return Path(os.path.relpath(folder, start)).as_posix()
    except ValueError:
        return folder.as_posix()


def _same_survey(texts: Texts, folder: Path, was: Path) -> None:
    """survey: of a copy, which is written from the file's own folder, names the folder it did."""
    said = raw(texts, folder).get("survey")
    at, path = (("survey", "project"), said.get("project")) if isinstance(said, dict) else (("survey",), said)
    if isinstance(path, str) and not Path(path).expanduser().is_absolute():
        texts.edit(main_file(folder), lambda text: set_value(text, at, way((was / path).resolve(), folder)))


def main_file(folder: Path) -> Path:
    """The YAML file of a folder: calibrations/NAME/calibration.yaml."""
    return folder / f"{folder.parent.name.removesuffix('s')}.yaml"


def raw(texts: Texts, folder: Path) -> dict:
    return load_yaml(plain(texts.at(main_file(folder)) or "")) or {}


# ---------------------------------------------------------------------------- what every kind can do
def _parameter(ws, loaded, texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    entry, at = body.get("entry"), body.get("index")
    held = raw(texts, folder).get("parameters")
    many = held if isinstance(held, list) else [] if held is None else [held]

    def put(text: str) -> str:
        if at is None or not many:
            return with_entry(text, ("parameters",), entry)
        if not 0 <= int(at) < len(many):
            raise EditError(f"parameters: has no entry {int(at) + 1}")
        if not isinstance(held, list) or many[int(at)] == entry:
            return set_value(text, ("parameters",), [entry])
        return without_entry(with_entry(text, ("parameters",), entry, int(at)), ("parameters",), int(at) + 1)

    texts.edit(main_file(folder), put)


def _no_parameter(ws, loaded, texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    texts.edit(main_file(folder), lambda text: without_entry(text, ("parameters",), int(body.get("index", -1))))


def _delete(ws, loaded, texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    if not folder.is_dir():
        raise EditError("it belongs to a project that this one extends, so it can't be taken away here")
    for file in sorted(folder.rglob("*")):
        if file.is_file() and file.suffix in (".yaml", ".csv"):
            texts.put(file, None)


OPS: dict[str, Op] = {"parameter": _parameter, "no_parameter": _no_parameter, "delete": _delete}
