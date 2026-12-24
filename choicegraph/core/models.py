"""The models of a project's model steps, loaded and compiled: each once, when it is first asked for.

    model, compiled = Models(decl, decl.declarations(packages)).of(step)

Compiled is ready to run: it reads the project's constants (c.name), the coefficients with the rows the project
changes, and the models whose logsums or sample its spec names, compiled in the same way. No table is read, so
`choicegraph status` asks here without a run.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..engine import SAMPLE_KEY
from ..errors import SpecError
from ..spec import ChoiceModel
from ..spec_files import load_logsum_spec, load_sample_spec
from ..yaml_lines import at_file
from .choice import EntityChoice, ExtensionModel, compile_any, overlay_constants, specs_of
from .constants import Constants
from .decl import Declarations, PackageDecl

if TYPE_CHECKING:
    from .project_decl import ProjectDecl
    from .steps import ModelStep


class Models:
    """The compiled model of each step of a project's packages."""

    def __init__(self, decl: ProjectDecl, declarations: Declarations):
        self.decl, self.declarations = decl, declarations
        self._compiled: dict[tuple[str, str | None, str | None], tuple[Any, Any]] = {}

    def of(self, step: ModelStep) -> tuple[Any, Any]:
        """The step's model and its compiled form. An error in the spec or its coefficients names the file."""
        key = step.spec_key
        if key not in self._compiled:
            with at_file(step.target):
                model = step.load()
                _overlay_coefficients(model, self.declarations.packages[step.package], step.target)
                overlay_constants(model, self.decl.constants)
                self._compiled[key] = (model, self.compile(model, step))
        return self._compiled[key]

    def compile(self, model: ChoiceModel | EntityChoice | ExtensionModel, step: ModelStep) -> Any:
        """The step's model compiled, or one made from it (a sample of another size)."""
        return compile_any(model, _logsum_models(model, self.declarations.packages[step.package], self.decl.constants))


def _overlay_coefficients(model: ChoiceModel | EntityChoice | ExtensionModel, pkg: PackageDecl, spec_path: str) -> None:
    """The specs read the coefficients files whose rows the project changes (core.coefficient_rows)."""
    if not pkg.changed:
        return
    for spec in specs_of(model):
        if not spec.coefficients:
            continue
        rel = pkg.relative(spec_path).parent / Path(spec.coefficients).name
        found = pkg.changed.get(rel)
        if found is not None:
            object.__setattr__(spec, "coefficients", str(found.resolve()))


def _logsum_models(model, pkg: PackageDecl, constants: Constants, seen: tuple[str, ...] = ()) -> dict:
    """The compiled models whose logsums a spec reads (logsums: name: file.yaml), each
    with its own logsum models and the project's coefficients overlay."""
    if isinstance(model, (EntityChoice, ExtensionModel)):
        return {}
    wanted = sorted({r.name for r in model.requires() if r.ns == "logsum"})
    missing = [n for n in wanted if n not in model.logsums]
    if missing:
        raise SpecError(
            f"{model.name}: reads logsum.{missing[0]}; name its spec under logsums:, "
            f"e.g. logsums: {{{missing[0]}: {missing[0]}.yaml}}"
        )
    out = {}
    for name, path in model.logsums.items():
        if name in seen:
            raise SpecError(f"{model.name}: logsums go round in a loop through {name}")
        sub = load_logsum_spec(model, name)
        _overlay_coefficients(sub, pkg, path)
        overlay_constants(sub, constants)
        out[name] = compile_any(sub, _logsum_models(sub, pkg, constants, (*seen, model.name)))
    if model.sample:
        sub = load_sample_spec(model)
        _overlay_coefficients(sub, pkg, model.sample.spec)
        overlay_constants(sub, constants)
        out[SAMPLE_KEY] = compile_any(sub, _logsum_models(sub, pkg, constants, (*seen, model.name)))
    return out
