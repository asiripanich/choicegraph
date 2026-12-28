"""Starting, watching and stopping an estimation from the app: `choicegraph estimate NAME` in a child process (child.py).

An estimation is no run: its folder holds the fit and no tables, and it prints a line for each model. So the page shows
those lines, and once it has ended the report of its files (estimation_setup.py).
"""

from __future__ import annotations

from pathlib import Path

from .child import Child, refuse_beside
from .runner import Runner


class Estimating(Child):
    """The estimation that the app started last, if any."""

    def __init__(self, root: Path, runner: Runner, beside: list[Child]) -> None:
        super().__init__(root, runner, "the estimation", beside)

    def start(self, name: str) -> dict:
        from ..core.estimation import estimation
        from ..core.settings.project_decl import ProjectDecl

        refuse_beside(self.beside)
        estimation.read(
            ProjectDecl.load(self.root).chain, name
        )  # refused here, not in the child, when it does not read
        return self.begin(name, ["estimate", name, str(self.root)], f"choicegraph estimate {name}")
