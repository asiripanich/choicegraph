"""Starting, watching and stopping a validation from the app: `choicegraph validate` in a child process (child.py).

It runs no model and saves no run: it reads the base run and writes what it found in it, runs/base/validation/, which the
Results screen shows (validation_setup.py). A browser tab, which starts no process, compares in its own.
"""

from __future__ import annotations

from ..core.settings import validation
from ..errors import SpecError
from .child import Child, refuse_beside


class Validating(Child):
    """The validation that the app started last, if any."""

    def start(self) -> dict:
        from ..core import validate
        from ..core.saved import runs
        from ..core.settings.project_decl import ProjectDecl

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
        return self.begin(val.run, ["validate", str(self.root)], "choicegraph validate")
