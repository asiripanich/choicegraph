"""The specifications of an estimation: other ways to write its models, each fitted to the same survey and set beside the others.

    estimations/modes/
        estimation.yaml
        specifications/car_nest/
            travel/models/tour_mode.yaml     the project's spec, with what this specification changes
            travel/models/tour_mode.csv      its coefficients, where the fit starts from
            specification.yaml               not needed: what it is, and what is fitted of it

The folder is laid out as the project's `packages/` and holds only what differs, as the folder that `specs:` of a scenario
names (core.settings.scenario_specs): the survey and the project are read with it laid over them, so every step, logsum and
sample that reads the model gets it. `choicegraph estimate modes --specification car_nest` fits it.

What is fitted is what the estimation says. A line of its `parameters:` or `fixed:` for a coefficient that the specification
hasn't is left out (`there`), and one that only the specification has is fitted, each by itself (`only_here`). Where its
specification.yaml has a `parameters:` or a `fixed:` of its own, that is read in place of the estimation's: the same model can
so be tried with more or fewer of its coefficients fitted.

    description: one coefficient of time for every purpose
    parameters:
      - {rows: {tour_mode: "b_time[*]"}, group: name}
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

from ..._closest_name import near
from ..._yaml import read_yaml
from ...errors import SpecError
from ...yaml_lines import at_file
from ..project import Project
from ..settings import parameters, scenario_specs
from ..settings.fitted_values import table_of
from ..settings.parameters import Parameter, Pattern
from ..settings.project_settings import ProjectDecl
from ..settings.scenarios import Scenario
from ..steps.steps import ModelStep

if TYPE_CHECKING:
    from .estimation_file import Estimation

FOLDER = "specifications"  # in the estimation's folder, and in runs/<estimation>/ for what each fit found
FILE = "specification.yaml"
OWN = ("parameters", "fixed")  # of estimation.yaml, that a specification may have of its own
PROJECT = "project"  # what the project's own model is called beside them
NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_-]*$")


@dataclass(frozen=True)
class Specification:
    """One of them, read."""

    name: str
    folder: Path
    label: str  # the folder, as messages name it
    specs: scenario_specs.Specs
    description: str | None = None
    own: Mapping[str, object] = field(
        default_factory=dict
    )  # parameters: and fixed: that it has in place of the estimation's

    def over(self, decl: ProjectDecl) -> ProjectDecl:
        """A project, ours or the survey's, with this specification's files in place of its own."""
        one = Scenario(self.name, self.folder / FILE, f"{self.label}/{FILE}", self.description, specs=self.specs)
        return replace(decl, scenario=replace(one, layers=(one,)))


def folder_of(est: Estimation) -> Path:
    return est.file.parent / FOLDER


def names(est: Estimation) -> list[str]:
    """The specifications of an estimation, besides the project's own model."""
    there = folder_of(est)
    return sorted(p.name for p in there.iterdir() if p.is_dir() and NAME.match(p.name)) if there.is_dir() else []


def checked_name(est: Estimation, name: str) -> str:
    """A name that a new specification may have."""
    if not NAME.match(name) or name == PROJECT:
        raise SpecError(f"{name!r}: a specification is called by letters, digits, '-' and '_', and not {PROJECT}")
    if name in names(est):
        raise SpecError(f"the estimation {est.name} has a specification {name} already")
    return name


def read(est: Estimation, name: str) -> Specification:
    """The specification of an estimation that has this name."""
    have = names(est)
    if name not in have:
        said = (
            f"; it has {', '.join(have)}"
            if have
            else f"; copy the spec to change into {FOLDER}/{name}/<package>/models/"
        )
        raise SpecError(f"the estimation {est.name} has no specification {name!r}{near(name, have, said)}")
    folder = folder_of(est) / name
    label = f"{Path(est.label).parent.as_posix()}/{FOLDER}/{name}"
    specs = scenario_specs.of_folder(folder, name, label, "a specification", (FILE,))
    if not (folder / FILE).is_file():
        return Specification(name, folder, label, specs)
    where = f"{label}/{FILE}"
    with at_file(folder / FILE):
        raw = read_yaml(folder / FILE) or {}
        if not isinstance(raw, dict) or not set(raw) <= {"description", *OWN}:
            raise SpecError(f"{where}: holds the specification's description:, and parameters: and fixed: of its own")
        text = raw.get("description")
        if text is not None and not isinstance(text, str):
            raise SpecError(f"{where}: description: is text")
        own = {k: raw[k] for k in OWN if raw.get(k) is not None}
        return Specification(name, folder, label, specs, text, own)


# ---------------------------------------------------------------- what is fitted of one
def there(
    lots: list[list[Parameter]],
    fixed: list[tuple[str, Pattern, str]],
    now: Mapping[str, parameters.Cells],
    others: Callable[[], list[Mapping[str, parameters.Cells]]],
) -> tuple[list[list[Parameter]], list[tuple[str, Pattern, str]]]:
    """The entries of `parameters:` (those of each file) and of `fixed:` (a model, a pattern, where it stands) without what
    names no cell of the model and one of another way that the estimation writes it. A pattern that picks nothing in any
    of them stays: it is a mistake, which is said later. others: the cells of those other ways, by model."""
    known: list[Mapping[str, parameters.Cells]] | None = None

    def stays(model: str, pattern: Pattern) -> bool:
        nonlocal known
        if picked(now.get(model), pattern):
            return True
        if known is None:
            known = others()
        return not any(picked(cells.get(model), pattern) for cells in known)

    kept = []
    for lot in lots:
        each = [replace(e, rows={m: tuple(p for p in ps if stays(m, p)) for m, ps in e.rows.items()}) for e in lot]
        each = [replace(e, rows={m: ps for m, ps in e.rows.items() if ps}) for e in each]
        kept.append([e for e in each if e.rows])
    return kept, [(m, p, where) for m, p, where in fixed if stays(m, p)]


def only_here(
    lots: list[list[Parameter]],
    fixed: list[tuple[str, Pattern, str]],
    now: Mapping[str, parameters.Cells],
    before: Mapping[str, parameters.Cells],
) -> dict[str, list[str]]:
    """The cells, by model, that a specification has and the project's model hasn't, and that no entry names. before: the
    cells of the project's model."""
    out = {}
    for m, cells in now.items():
        if m not in before:
            continue
        had = {(c.name, c.index, c.alt) for c in before[m].all}
        patterns = [p for lot in lots for e in lot for p in e.rows.get(m, ())] + [p for of, p, _ in fixed if of == m]
        named = {c for p in patterns for c in picked(cells, p)}
        new = [c for c in cells.all if (c.name, c.index, c.alt) not in had and c not in named]
        if new := [c for c in new if abs(c.value) < parameters.UNAVAILABLE]:
            out[m] = [c.written for c in new]
    return out


def each_by_itself(cells: Mapping[str, list[str]]) -> list[Parameter]:
    """An entry of `parameters:` for each model that fits these cells of it, each by itself."""
    where, no_limit = "the coefficients that only this specification has", (float("-inf"), float("inf"))
    return [
        Parameter({m: exact}, parameters.GROUP, *no_limit, None, False, None, where)
        for m, names in cells.items()
        for exact in [tuple(Pattern(f"^{re.escape(n)}$", regex=True) for n in names)]
    ]


def picked(cells: parameters.Cells | None, pattern: Pattern) -> list[parameters.Cell]:
    """The cells that a pattern picks, none where it picks nothing."""
    if cells is None:
        return []
    try:
        return cells.pick(pattern, "")
    except SpecError:
        return []


def _some(names: list[str], most: int = 4) -> str:
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


# ---------------------------------------------------------------- a new one
def copied(project: Project, models: Collection[str]) -> dict[str, str]:
    """The files that a new specification starts from, by their paths in its folder: the spec of each of these models, and
    its coefficients with the values that the project uses, those that
    `coefficients:` gives included."""
    out: dict[str, str] = {}
    for model in models:
        package, step = project._step(model)
        assert isinstance(step, ModelStep)  # the steps that _step looks among
        spec = package.relative(step.target)
        out[f"{package.name}/{spec.as_posix()}"] = Path(step.target).read_text(encoding="utf-8")
        found = table_of(project, project._compiled(step)[1])
        if found is not None:
            file = package.relative(found[1])
            text = (package.changed.get(file) or found[1]).read_text(encoding="utf-8-sig")
            if file in package.changed:  # its first line says that `coefficients:` changed it
                text = text.partition("\n")[2]
            out[f"{package.name}/{file.as_posix()}"] = text
    return out


def _it_has(names: list[str]) -> str:
    return f"; it has {', '.join(names)}"


def _listed(name: str, listed: list[str], est: Estimation) -> str:
    hit = [m for m in listed if name in (m, m.rpartition(".")[2])]
    if not hit:
        raise SpecError(f"the estimation {est.name} has no model {name}{near(name, listed, _it_has(listed))}")
    return hit[0]


def started(
    root: str | Path, est: Estimation, name: str, like: str | None = None, models: Collection[str] = ()
) -> dict[Path, str]:
    """The files of a new specification that starts as the project's own model is now, or as the one called `like` is, with
    nothing written yet."""
    folder = folder_of(est) / checked_name(est, name)
    if like:
        files = {**read(est, like).specs.files}
        if (more := folder_of(est) / like / FILE).is_file():
            files[FILE] = more
        texts = {rel: path.read_text(encoding="utf-8") for rel, path in files.items()}
    else:
        listed = [w.model for w in est.models]
        wanted = [_listed(name, listed, est) for name in models] or listed[:1]
        texts = copied(Project(ProjectDecl.load(root), build=False), wanted)
    return {folder / rel: text for rel, text in texts.items()}


def new(root: str | Path, est: Estimation, name: str, like: str | None = None, models: Collection[str] = ()) -> Path:
    """Write the files that `started` gives. Returns their folder."""
    for path, text in started(root, est, name, like, models).items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return folder_of(est) / name
