"""The project beside a finished ActivitySim run: `choicegraph compare activitysim` in a child process (background_command.py), and what the
last one found, which the command leaves in the project's folder:

    compare-activitysim/report.json          of every model, also when it was started from a terminal in that folder
    compare-activitysim/MODEL/report.json    of one model alone, with the utilities behind its first choices that differ

    shown(ws)       {here, report, changed, going}: changed: whether a file of the project was changed since the report was made
    model(ws, name) {report}: the report of that model alone, unless the whole one is newer
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING

from ..errors import SpecError
from .background_command import Child, refuse_beside
from .run_queue import Runner

if TYPE_CHECKING:
    from .project_view import Workspace

FOLDER, REPORT = "compare-activitysim", "report.json"  # as extensions/activitysim/compare/report.py writes them


class Against(Child):
    """The comparison that the app started last, if any."""

    def __init__(self, root: Path, runner: Runner, beside: list[Child]) -> None:
        super().__init__(root, runner, "the comparison with ActivitySim", beside)

    def start(self, asked: Mapping) -> dict:
        """asked: output, the run's folder as it was typed; base_seed; model: that one alone."""
        from ..extensions.activitysim.compare.activitysim_run import AsimRun

        said, model = str(asked.get("output") or "").strip(), str(asked.get("model") or "")
        if not said:
            raise SpecError("give the folder that ActivitySim wrote its output to")
        try:
            seed = int(asked.get("base_seed") or 0)
        except ValueError:
            raise SpecError(f"{asked['base_seed']} is no seed: give the whole number that rng_base_seed says") from None
        refuse_beside(self.beside)
        output = (self.root / Path(said).expanduser()).resolve()
        AsimRun(output)  # refused here, not in the child, when it can't be read
        out = _folder(self.root, model)
        more = [*(["--base-seed", str(seed)] if seed else []), *(["--model", model] if model else [])]
        shown = [*more, *(["-o", f"{FOLDER}/{model}"] if model else [])]
        return self.begin(
            model,
            ["compare", "activitysim", str(output), str(self.root), *more, "-o", str(out)],
            " ".join(["choicegraph compare activitysim", f'"{said}"' if " " in said else said, *shown]),
        )

    def went_well(self, code: int | None) -> bool:
        """It ends with 1 where something differs, and also where it broke, which leaves no report."""
        report = _read(_folder(self.root, self.name))
        return code in (0, 1) and report is not None and report["began"] >= self.started - 1


def shown(ws: "Workspace") -> dict:
    report = _read(_folder(ws.root))
    return {
        "here": str(ws.root.parent),
        "report": report,
        "changed": report is not None and ws.changed_since(report["began"]),
        "going": ws.against.status(),
    }


def model(ws: "Workspace", name: str) -> dict:
    whole, one = _read(_folder(ws.root)), _read(_folder(ws.root, name)) if name else None
    if one and whole and (one["began"] < whole["began"] or one["output"] != whole["output"]):
        one = None  # of a comparison before
    return {"report": one}


def _folder(root: Path, model: str = "") -> Path:
    if model and not re.fullmatch(r"\w+", model):
        raise SpecError(f"{model!r} is no model's name")
    return root / FOLDER / model if model else root / FOLDER


def _read(folder: Path) -> dict | None:
    """The report in a folder; None for none, and while it is being written."""
    with suppress(OSError, ValueError):
        found = json.loads((folder / REPORT).read_text(encoding="utf-8"))
        return found if "began" in found else None
    return None
