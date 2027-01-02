"""A model as a specification of an estimation has it, on a page like that of a step, and the edits of its terms.

It is the project read once more with the specification's files laid over it (core.estimation.specifications), so what the page
shows, and what an edit may do, is what the page of the step does. An edit is written to the specification's own files, and
one that would write anywhere else is refused: the project stays as it is.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..core.editing.spec_edits import LINE_OPS, ROW_OPS, TERM_OPS, Change, EditError
from ..core.estimation import estimation_file, specifications
from ..errors import SpecError
from . import formula_edits
from .project_view import Workspace

if TYPE_CHECKING:
    from ..core.settings.project_settings import ProjectDecl

# the edits of a step's page that are of its spec and its numbers, and none of the step's own settings
OF_A_MODEL = {*TERM_OPS, *LINE_OPS, *ROW_OPS, *formula_edits.OPS, "set_value"}


class Specified(Workspace):
    """The project with one specification of an estimation laid over it."""

    def __init__(self, main: Workspace, name: str, one: str) -> None:
        super().__init__(main.root, main.flow)
        self.main, self.name, self.one = main, name, one
        self.session = main.session

    @property
    def folder(self) -> Path:
        return self.root / estimation_file.FOLDER / self.name / specifications.FOLDER / self.one

    def _decl(self) -> "ProjectDecl":
        decl = super()._decl()
        return specifications.read(estimation_file.read(decl.chain, self.name), self.one).over(decl)

    def _page(self, step_id: str, file: str | None) -> tuple[str, str]:
        step, spec = super()._page(step_id, file)
        return self._its(step), spec

    def _its(self, step_id: str) -> str:
        return f"{self.folder.relative_to(self.root).as_posix()}|{step_id}"

    def _turns(self, step_id: str, file: str) -> dict:
        return super()._turns(self._its(step_id), file)

    def _write(self, changes: list[Change]) -> None:
        self._write_if_it_loads(changes, self.session.write)  # a file that is as the project's stays: it may change yet

    def _write_if_it_loads(
        self,
        changes: list[Change],
        write: Callable[[list[Change]], None],
        also: Callable[[], None] | None = None,
        whole: bool = False,
    ) -> None:
        folder = self.folder.resolve()
        if other := next((c.path for c in changes if not c.path.resolve().is_relative_to(folder)), None):
            raise EditError(f"{self._shown(other)} is the project's own: {self.one} has no copy of it to change")
        super()._write_if_it_loads(changes, write, also, whole)

    def changes(self) -> dict:
        """What the project changes: a specification is none of it."""
        with self.main._at_once():
            return self.main.changes()

    def shown(self, step_id: str, file: str | None) -> dict:
        return {**self.step(step_id, file), "list": None}


def of(ws: Workspace, name: str, one: str) -> Specified:
    """The specification `one` of an estimation, kept for as long as the app goes: it is read again when a file changes."""
    if not name or not one:
        raise SpecError("say which specification of which estimation")
    with ws._lock:
        if (key := (name, one)) not in ws.specified:
            ws.specified[key] = Specified(ws, name, one)
        return ws.specified[key]


def do(ws: Workspace, body: Mapping[str, Any]) -> dict:
    """One edit of a model of a specification, or with `last` the last one taken back or made again. Answers with the model as it
    now reads."""
    its = of(ws, str(body.get("estimation") or ""), str(body.get("specification") or ""))
    step, file, op = str(body.get("step") or ""), body.get("file") or None, str(body.get("op") or "")
    if not its.folder.is_dir():
        raise EditError(
            f"{its.folder.relative_to(ws.root).as_posix()} is not in this project; one of a project that it extends is copied here by "
            "any change of the estimation's set-up"
        )
    if body.get("last"):
        out = its.undo({"last": True, "again": bool(body.get("again")), "open": {"step": step, "file": file}})
    else:
        if op not in OF_A_MODEL:
            raise EditError("a specification has the project's steps and their settings: change those on Models")
        args = {k: v for k, v in body.items() if k not in ("estimation", "specification", "step", "file", "op")}
        out = its.edit(step, file, op, args)
    if out.get("step"):
        out["step"]["list"] = None
    return out
