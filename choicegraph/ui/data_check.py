"""The check of the input data from the app: `choicegraph check --data` in a child process (background_command.py), and what it found.

    shown(ws)   {going, report, at, changed, scenarios}: report: of the one that has ended, None for none; at: when it ended;
                changed: whether a file of the project was written since; scenarios: those that read other data than the project

The command ends with one line of JSON, the report (`--report-line`). It stays with the app: nothing is written to the project.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..core.data_check import REPORT
from ..core.settings import scenarios
from ..core.settings.project_settings import ProjectDecl
from ..core.world.skim_catalog import INPUTS_OPTION, SKIMS_OPTION
from ..errors import ChoicegraphError, SpecError
from .background_command import Child, refuse_beside
from .run_queue import Runner

if TYPE_CHECKING:
    from .project_view import Workspace


class Checking(Child):
    """The check that the app started last, if any. Its name is the scenario, empty for the project as it is."""

    def __init__(self, root: Path, runner: Runner, beside: list[Child]) -> None:
        super().__init__(root, runner, "the data check", beside)

    def start(self, asked: Mapping) -> dict:
        """asked: scenario, whose data is checked; none for the project's."""
        scenario = str(asked.get("scenario") or "")
        if scenario and scenario not in scenarios.names(ProjectDecl.load(self.root).chain):
            raise SpecError(f"the project has no scenario {scenario}")
        refuse_beside(self.beside)
        more = ["--scenario", scenario] if scenario else []
        typed = " ".join(["choicegraph check . --data", *more])
        return self.begin(scenario, ["check", str(self.root), "--data", "--report-line", *more], typed)

    def found(self) -> dict[str, Any] | None:
        """The report of the one that started last, None while there is none."""
        if self.output is None:
            return None
        with suppress(OSError, ValueError):
            text = self.output.read_text(encoding="utf-8", errors="replace")
            line = next((x for x in reversed(text.splitlines()) if x.startswith(REPORT)), None)
            return None if line is None else json.loads(line.removeprefix(REPORT))
        return None

    def went_well(self, code: int | None) -> bool:
        """It ends with 1 where it found a problem, and also where it broke, which leaves no report."""
        return code in (0, 1) and self.found() is not None

    def status(self) -> dict:
        said = super().status()
        if "lines" in said:
            said["lines"] = [x for x in said["lines"] if not x.startswith(REPORT)]
        return said


def shown(ws: "Workspace") -> dict:
    checking = ws.checking
    going = checking.status()
    report = checking.found() if going["status"] == "finished" else None
    return {
        "going": going,
        "report": report,
        "at": checking.ended if report else None,
        "changed": report is not None and ws.changed_since(checking.started),
        "scenarios": _other_data(ws.root),
    }


def _other_data(root: Path) -> list[str]:
    """The scenarios that read other input tables or skims than the project, so that a check of theirs says something else."""

    def reads(decl: ProjectDecl) -> tuple:
        return decl.inputs, decl.skims, decl.options.get(INPUTS_OPTION), decl.options.get(SKIMS_OPTION)

    try:
        base = ProjectDecl.load(root)
    except ChoicegraphError:
        return []
    out = []
    for name in scenarios.names(base.chain):
        with suppress(ChoicegraphError):  # one that doesn't read is a problem that the Scenarios page shows
            if reads(ProjectDecl.load(root, scenario=name)) != reads(base):
                out.append(name)
    return out
