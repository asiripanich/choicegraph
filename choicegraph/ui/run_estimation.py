"""Starting, watching and stopping an estimation from the app: `choicegraph estimate NAME` in a child process (background_command.py).

An estimation is no run: its folder holds the fit and no tables, and it prints a line for each model. So the page shows
those lines, and once it has ended the report of its files (estimation_setup.py).
"""

from __future__ import annotations

from pathlib import Path

from .background_command import Child, refuse_beside
from .run_queue import Runner


class Estimating(Child):
    """The estimation that the app started last, if any."""

    def __init__(self, root: Path, runner: Runner, beside: list[Child]) -> None:
        super().__init__(root, runner, "the estimation", beside)
        self.specification = ""  # the one of its specifications that is fitted; empty: the project's own model

    def start(self, name: str, specification: str = "") -> dict:
        from ..core.estimation import estimation_file, specifications
        from ..core.settings.project_settings import ProjectDecl

        refuse_beside(self.beside)
        est = estimation_file.read(ProjectDecl.load(self.root).chain, name)  # refused here, not in the child
        if specification:
            specifications.read(est, specification)
        more = ["--specification", specification] if specification else []
        typed = " ".join(["choicegraph", "estimate", name, *more])
        self.begin(name, ["estimate", name, str(self.root), *more], typed)
        self.specification = specification
        return self.status()

    def status(self) -> dict:
        said = super().status()
        return said if said["status"] == "none" else {**said, "specification": self.specification}
