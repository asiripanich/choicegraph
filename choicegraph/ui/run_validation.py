"""Starting, watching and stopping a validation from the app: `choicegraph validate` in a child process (background_command.py).

It runs no model and saves no run: it reads the base run and writes what it found in it, runs/base/validation/, which the
Results screen shows (validation_setup.py). A browser tab, which starts no process, compares in its own.
"""

from __future__ import annotations

from pathlib import Path

from ..core.settings import validation
from ..errors import SpecError
from .background_command import Child, refuse_beside


class Validating(Child):
    """The validation that the app started last, if any."""

    about: Path  # what it writes last, in the run that the validation file names: not the name that a page can send

    def went_well(self, code: int | None) -> bool:
        """It ends with 1 where a measure could not be compared, and has written what it found of the others."""
        return code == 0 or (code == 1 and self.about.is_file() and self.about.stat().st_mtime >= self.started - 1)

    def start(self) -> dict:
        from ..core import validate
        from ..core.saved import runs
        from ..core.settings.project_settings import ProjectDecl

        refuse_beside(self.beside)
        decl = ProjectDecl.load(self.root)
        val = validation.read(decl.chain)  # refused here, not in the child
        folder = runs.run_folder(decl.root, val.run)
        if not folder.is_dir():
            raise SpecError(f"there is no saved run {val.run}: run the base first, then compare")
        validate._saved(decl, val, folder)
        if not self.runner.several:
            if self.runner.running():
                raise SpecError("a run is still going; stop it first")
            validate.validate(self.root, say=lambda line: None)
            return {"status": "finished", "name": val.run, "lines": [], "command": "choicegraph validate", "seconds": 0}
        self.about = folder / "validation" / "about.json"
        return self.begin(val.run, ["validate", str(self.root)], "choicegraph validate")
