"""The models of a project's model steps, loaded and compiled: each once, when it is first asked for.

    model, compiled = Models(decl, decl.declarations(packages)).of(step)

Compiled is ready to run: it reads the project's constants (c.name), the coefficients with the rows the project
changes, and the models whose logsums or sample its spec names, compiled in the same way. No table is read, so
`choicegraph status` asks here without a run.
"""

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..._yaml import read_spec_yaml
from ...engine import SAMPLE_KEY, compile_model
from ...errors import SpecError
from ...spec import ChoiceModel, model_name
from ...spec_expressions import CONSTANT_PREFIX, is_constant_name
from ...spec_files import load_logsum_spec, load_sample_spec, load_spec, load_via_spec, named_file, reused
from ...via_zone_logsums import VIA_KEY
from ...yaml_lines import at_file
from ..packages.declarations import Declarations, PackageDecl
from ..packages.extensions import ask, find_spec_type
from ..tables import table_formulas as cexpr
from ..tables.constants import Constants
from .entity_choice import EntityChoice, parse_entity_choice

if TYPE_CHECKING:
    from ..settings.project_settings import ProjectDecl
    from ..steps.steps import ModelStep


class ExtensionModel:
    """A spec of `type: <extension>.<type>`: a model the core cannot run itself. The
    extension names the type in its `SPEC_TYPES` and the class loads it (`load`), says
    what the core needs to check and compile it, and runs it through a model kind."""

    name: str
    choosers: str
    coefficients: str | None = None  # the CSV whose rows a calibration and an estimation may change
    member: ChoiceModel | None = None  # where choosers choose together: the model of one of them (Kind.again)
    SCHEMA: dict  # JSON Schema of the spec file, for `choicegraph schema` and the file checks

    @classmethod
    def load(cls, path: Path, folders: tuple[Path, ...] = ()) -> "ExtensionModel":
        raise NotImplementedError

    def compile(self):
        """The compiled model."""
        raise NotImplementedError

    def parts(self) -> list[ChoiceModel]:
        """The named-alternative models this one is built from, to check their expressions."""
        return []

    def specs(self) -> list:
        """Every spec object that names a coefficients file, for a project's overlay."""
        return []

    def filled_by_kind(self) -> set[str]:
        """Columns of the choosers that the model kind fills in before the model runs."""
        return set()

    def check(self, known: set[str] | None, key: str | None) -> tuple[list[str], list[str], set[str]]:
        """For `check` and the graph: lines describing the model, problems with the spec
        against the chooser entity's columns (`known`) and its `key` (None when the
        entity is not declared), and the chooser columns the spec reads."""
        return [], [], set()


def load_model(path: str | Path, filter: str | None = None, name: str | None = None, folders: tuple[Path, ...] = ()):
    """An EntityChoice (plan grammar), an extension's model (type: <extension>.<type>) or a
    ChoiceModel (named alternatives).
    filter and name: an extension model's chooser filter and name, for a ChoiceModel only.
    folders: those of the spec's package, nearest first, where the files it names are looked up (spec.named_file).
    A spec error names the file and line it points at."""
    path = Path(path)

    def load():
        with at_file(path):  # inside reused, which keeps no model of a file that is refused
            return _load_model(path, filter, name, folders)

    return reused("model", path, load, filter, name, folders)


def _load_model(path: Path, filter: str | None, name: str | None, folders: tuple[Path, ...]):
    raw = read_spec_yaml(path)
    own = isinstance(raw, dict) and "." in str(raw.get("type", ""))  # an extension's own type of spec
    if (filter is not None or name is not None) and (own or ("chooser" in raw and "utility" in raw)):
        raise SpecError(f"{path.name}: filter: from the extension's model needs a spec with named alternatives")
    if own:
        if "model" in raw:
            model_name(raw)
        return ask(f"load() of the spec type {raw['type']}", find_spec_type(raw["type"]).load, path, folders)
    if "chooser" in raw and "utility" in raw:
        model = parse_entity_choice(raw, str(path))
        if model.spec.coefficients:
            found = named_file(path, model.spec.coefficients, folders)
            object.__setattr__(model.spec, "coefficients", str(found))
        return model
    return load_spec(path, filter, name, folders)


def specs_of(model) -> list:
    """The specs a loaded model is made of."""
    if isinstance(model, ExtensionModel):
        return model.specs()
    return [model.spec if isinstance(model, EntityChoice) else model]


def constants_of(model) -> list[tuple[str, str]]:
    """Each constant (c.name) a loaded model reads, with the filter or the formula of prepare: that names it, or ""
    where a spec's own expressions do."""
    formulas = [model.chooser_filter, model.alt_filter] if isinstance(model, EntityChoice) else []
    out: list[tuple[str, str]] = []
    for spec in specs_of(model):
        if not isinstance(spec, ChoiceModel):  # an extension's own spec (a joint model's) holds its parts' specs
            continue
        out += [(n.removeprefix(CONSTANT_PREFIX), "") for n in spec.parameter_names() if is_constant_name(n)]
        if spec.prepare is not None:
            formulas += [str(src) for src in spec.prepare.derived.values()]
    for src in filter(None, formulas):
        out += [(name, src) for name in sorted(cexpr.constants_read(cexpr.parse(src)))]
    return out


def overlay_constants(model, constants) -> None:
    """Every spec of a loaded model reads the project's constants (c.name): the project, or check, calls this before
    it compiles the model."""
    for spec in specs_of(model):
        object.__setattr__(spec, "constants", constants)


def compile_any(model, submodels: dict | None = None):
    if isinstance(model, ExtensionModel):
        return model.compile()
    if isinstance(model, EntityChoice):
        return compile_model(model.spec)
    return compile_model(model, submodels=submodels or None)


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
                overlay_coefficients(model, self.declarations.packages.values())
                overlay_constants(model, self.decl.constants)
                self._compiled[key] = (model, self.compile(model, step))
        return self._compiled[key]

    def compile(self, model: ChoiceModel | EntityChoice | ExtensionModel, step: ModelStep) -> Any:
        """The step's model compiled, or one made from it (a sample of another size)."""
        packages = self.declarations.packages.values()
        return compile_any(model, _logsum_models(model, step.target, packages, self.decl.constants))


def own_file(spec) -> Path:
    """The coefficients file that a spec names, also when it reads the one with the project's rows in its place
    (`overlay_coefficients`)."""
    return Path(getattr(spec, "_own_file", None) or spec.coefficients).resolve()


def overlay_coefficients(model: ChoiceModel | EntityChoice | ExtensionModel, packages: Collection[PackageDecl]) -> None:
    """The specs read the coefficients files whose rows the project changes (core.settings.coefficient_rows), whatever
    folder or package each of them reads the file from."""
    changed = {own: read for pkg in packages for own, read in pkg.changed_files().items()}
    if not changed:
        return
    for spec in specs_of(model):
        if spec.coefficients and (found := changed.get(own := own_file(spec))) is not None:
            object.__setattr__(spec, "coefficients", str(found.resolve()))
            object.__setattr__(spec, "_own_file", str(own))


def _logsum_models(
    model, of: str, packages: Collection[PackageDecl], constants: Constants, seen: tuple[str, ...] = ()
) -> dict:
    """The compiled models whose logsums a spec reads (logsums: name: file.yaml), each
    with its own logsum models and the project's coefficients overlay. of: the spec's own file."""
    if isinstance(model, (EntityChoice, ExtensionModel)):
        return {}
    wanted = sorted({r.name for r in model.requires() if r.ns == "logsum"})
    missing = [n for n in wanted if n not in model.logsums]
    if missing:
        raise SpecError(
            f"{model.name}: reads logsum.{missing[0]}; name its spec under logsums:, "
            f"e.g. logsums: {{{missing[0]}: {missing[0]}.yaml}}"
        )
    out: dict[str, Any] = {}

    def add(name: str, sub: ChoiceModel, path: str) -> None:
        with at_file(path):  # an error names the sub-model's own file, not that of the model that reads it
            overlay_coefficients(sub, packages)
            overlay_constants(sub, constants)
            out[name] = compile_any(sub, _logsum_models(sub, path, packages, constants, (*seen, model.name)))

    for name, path in model.logsums.items():
        if name in seen:
            raise SpecError(f"{model.name}: logsums go round in a loop through {name}")
        add(name, load_logsum_spec(model, name), path)
    if model.sample:
        add(SAMPLE_KEY, load_sample_spec(model), model.sample.spec or of)
    if model.logsum_via and seen:  # a model chosen from has its own via zone; one whose logsum is read draws it
        add(VIA_KEY, load_via_spec(model), model.logsum_via)
    return out
