"""What the look "What did what" of the Results screen asks: how much of a scenario's change each of its parts did (core.change_by_part).

    GET dashboard/parts?base=&run=&filters=
        run, base, scenario     the run that is taken apart, and its scenario
        why                     why it can't be; empty when it can
        lines                   what the scenario changes: {name, says, part}, part being the one that it is in
        parts                   the names of the parts
        needs, there            how many runs tell them apart, with the base, and how many of them are saved
        refused                 why no run can be made beside the base, such as an edit since; its lines after the first are what changed
        changed                 why the runs from before count no more, so that all are made again; empty when they do
        view                    once they are all there: as `Dashboard.view` says it, with core.change_by_part.columns in place of runs
        cannot                  why the filters can't be asked of them

The runs are made as `split/SCENARIO` on the Run screen, and `name_parts` of the Scenarios sheet names the parts.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from ..core.change_by_part import Split, look, out_of_reach
from ..core.saved import runs
from ..core.settings.project_settings import ProjectDecl
from ..core.settings.scenario_parts import Parts, lines_of
from ..errors import ChoicegraphError

if TYPE_CHECKING:
    from ..core.compare_results.results_screen import Board
    from .compare_results import Dashboard


class DidWhat:
    """The split of one scenario at a time, whose board keeps what it has read for the next question."""

    def __init__(self, dashboard: Dashboard) -> None:
        self.dashboard = dashboard
        self._board: tuple[object, Board, str] | None = None  # which runs it is of, and what the base is called on it

    def ask(self, base: str, run: str, filters: Mapping[str, str]) -> dict:
        board = self.dashboard.board
        meta = runs.read(board.folder(run))
        out: dict = {"run": run, "base": base, "scenario": meta.get("scenario"), "why": "", "lines": [], "parts": []}
        out |= {"needs": 0, "there": 0, "refused": "", "changed": "", "view": None, "cannot": ""}
        if not meta.get("scenario"):
            return {**out, "why": f"{run} is a run of no scenario"}
        root = self.dashboard.workspace.root
        try:
            split = Split.of(root, meta["scenario"], meta.get("flow"))
            wrong = split.parts.wrong
        except ChoicegraphError as exc:
            wrong = str(exc)
            if (plain := _one_by_one(root, meta)) is None:
                return {**out, "why": wrong}
            split = plain
        out["lines"] = [
            {"name": x.name, "says": f"{x.short}: {x.says}", "part": p.name} for p in split.parts.parts for x in p.lines
        ]
        out["parts"] = split.names
        if wrong:
            return {**out, "why": wrong}
        out["refused"] = split.refused(board.folder(base))
        if out["refused"]:
            return out
        there, out["changed"] = split.standing(board.folder(base))
        out["needs"], out["there"] = len(there) + 1, 1 + sum(folder is not None for folder in there.values())
        if None in there.values() or out["changed"]:
            return out
        folders = {name: folder for name, folder in there.items() if folder is not None}
        out["cannot"] = out_of_reach(folders, filters)
        if not out["cannot"]:
            on, called = self._of(split, board.folder(base), folders)
            out["view"] = self.dashboard.said(look(on, called, split, filters).said)
        return out

    def _of(self, split: Split, base: Path, there: Mapping[str, Path]) -> tuple[Board, str]:
        which = [(name, str(folder), runs.read(folder).get("key")) for name, folder in {**there, "": base}.items()]
        if self._board is None or self._board[0] != which:
            self._board = (which, *split.board(base, there))
        return self._board[1], self._board[2]


def several(root: Path, scenario: str) -> bool:
    """Whether a scenario changes two things or more in the project itself. With more than can be told apart it does too: the page
    has them put together."""
    try:
        decl = ProjectDecl.load(root, scenario=scenario)
        assert decl.scenario is not None
        return decl.scenario.extends is None and len(lines_of(decl.scenario, ProjectDecl.load(root))) > 1
    except ChoicegraphError:  # its file is gone, or can't be read
        return False


def _one_by_one(root: Path, meta: Mapping) -> Split | None:
    """The split of a scenario whose `parts:` is wrong, as if it said nothing, so that the page can have it mended."""
    try:
        scenario = ProjectDecl.load(root, flow=meta.get("flow"), scenario=meta["scenario"]).scenario
        assert scenario is not None
        return Split(Parts.of(replace(scenario, parts={}), ProjectDecl.load(root, flow=meta.get("flow"))), root)
    except ChoicegraphError:
        return None
