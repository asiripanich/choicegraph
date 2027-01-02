"""Estimations: `estimations/<name>/estimation.yaml`, which models a survey can estimate, and what its people chose.

    # estimations/mode_2023/estimation.yaml
    description: tour and trip modes from the 2023 household survey
    survey: ../../survey_2023               # the project folder that holds the survey's tables
    models:
      tour_mode_choice:                     # what was observed is the column the model writes, tours.tour_mode
      trip_mode_choice:
        observed: trips.survey_mode         # or another column of the table that chooses
        weight: trips.survey_weight         # an expansion weight; every chooser counts once without it
      workplace_location:
        sample: 200                         # fit to a sample of the zones, not to them all: 200 draws a chooser

The survey is a project that `extends:` this one, with its own tables under `inputs:` (households, persons, tours and
trips as the models read them). Where its files hold every column the models read, that is all. Else it has a
package.yaml of its own, which lists only the steps that make a column the survey lacks (accessibility, say). Of
the `run:` it inherits it runs only the packages whose package.yaml is its own, and it does not inherit `sample:`. Its inputs/ may hold another file for every table; its skims are this project's when
its local.yaml, or `skims:`, says where they are.

`choicegraph estimate mode_2023 --bundle-only` runs those steps, then computes the utilities of each listed model on the
survey's tables as they stand and writes them beside the observed choices (core.estimation.estimation_data). Nothing is drawn for a listed
model and nothing it chose is written, so every model sees what the survey saw: trip mode choice reads the
tour mode people reported. It does not matter whether the survey's package.yaml lists the models.

Without --bundle-only the models are fitted too (core.estimation.estimate), one after the other: the bundle of a model that reads the
logsum of one fitted before is made with the new values.

`choicegraph check --estimation mode_2023` finds what would stop it from the files alone.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import polars as pl

from ..._closest_name import near
from ..._yaml import read_yaml
from ...engine import CompiledModel
from ...errors import DataError, SpecError
from ...machine.files import discard, insist
from ...spec import ChoiceModel
from ...spec_expressions import CONSTANT_PREFIX
from ...yaml_lines import at_file, key_lines, shown
from ..check import surveys
from ..check.graph import SystemGraph, describe
from ..check.missing_files import files_to_get, missing_skims
from ..check.problems import Problem
from ..choices.choice_rounds import alternatives
from ..packages.extensions import Kind, find_kind, package_roots
from ..packages.step_changes import Names
from ..packages.step_dependencies import ALL, Need, node_id, stored
from ..parallel import budget
from ..project import Project
from ..reporting.colour import bare, mark, show
from ..saved import runs
from ..settings import extends
from ..settings.covariance import FOLDER
from ..settings.parameters import Parameter, Pattern, parse
from ..settings.project_settings import ProjectDecl
from ..steps.call_model import CHOICE, open_call
from ..steps.package_files import step_names
from ..steps.step_context import StepContext
from ..steps.steps import ModelStep, StepDecl
from ..world.inputs import SAMPLE_OPTION, need_problems
from ..world.spec_tables import model_files, read_model_files
from . import estimate, estimation_data, joint_choice_data, specifications
from .specifications import Specification
from .survey_tables import Turns, ends_of, fill_kept, fill_links, in_turn, kept, matched, telling, worked_out

if TYPE_CHECKING:
    from ..settings.extends import Layer

FILE = "estimation.yaml"
KEYS = ("description", "survey", "models", "parameters", "fixed", "min_choosers", "hold_size_unit")
COLUMN_KEYS = ("observed", "weight")
MODEL_KEYS = (*COLUMN_KEYS, "sample")
MANY_ROWS = 100_000_000  # choosers x zones, over which a sample is worth naming
OUT = "estimation"  # runs/<name>/estimation/<model>/
_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")
_COLUMN = re.compile(r"^(\w+)\.(\w+)$")


@dataclass(frozen=True)
class Wanted:
    """One entry of models:, as written."""

    model: str  # the step's name, or <package>.<step>
    observed: str | None = None  # <table>.<column>
    weight: str | None = None
    sample: int | None = None  # the draws each chooser makes of a destination model's zones, None: every zone


@dataclass(frozen=True)
class Estimation:
    """One estimation file, read and checked but for the projects it is for."""

    name: str
    file: Path
    survey: Path
    models: tuple[Wanted, ...]
    description: str | None = None
    parameters: tuple[Parameter, ...] = ()  # what is fitted (core.estimation.estimate)
    fixed: dict[str, tuple[Pattern, ...]] = field(default_factory=dict)  # model -> the cells that stay
    min_choosers: int = estimate.MIN_CHOOSERS  # the choices that must ask for more of a number, and for less of it

    hold_size_unit: bool = True  # one weight of each size term is held as the unit of the others

    @property
    def label(self) -> str:
        return f"{FOLDER}/{self.name}/{FILE}"

    def at(self, *path: str) -> str:
        """The file and the line of a key, for a problem."""
        return f"{self.label}:{key_lines(self.file.read_text(encoding='utf-8')).get(path, 1)}"


def names(chain: list[Layer]) -> list[str]:
    """The estimations a project has, its own and the projects' it extends."""
    return sorted({p.parent.name for layer in chain for p in (layer.folder / FOLDER).glob(f"*/{FILE}")})


def read(chain: list[Layer], name: str) -> Estimation:
    """The estimation called `name`, from the first project of the chain that has estimations/<name>/estimation.yaml."""
    if not _NAME.fullmatch(name) or name.endswith((".yaml", ".yml")):
        raise SpecError(f"{name!r}: name a folder of {FOLDER}/ (letters, digits, '-', '_' and '.')")
    rel = Path(FOLDER) / name / FILE
    path = extends.find(chain, rel)
    if path is None:
        have = names(chain)
        raise SpecError(
            f"the project has no {rel.as_posix()}"
            + near(name, have, f"; it has {', '.join(have)}" if have else "; write it: survey: and models:")
        )
    with at_file(path):
        return _parse(read_yaml(path, kind="estimation"), name, path, rel.as_posix())


def _parse(raw, name: str, path: Path, where: str) -> Estimation:
    if not isinstance(raw, dict) or not raw:
        raise SpecError(f"{where}: an estimation is a mapping of {', '.join(KEYS)}")
    for key in raw:
        if key not in KEYS:
            hint = near(key, KEYS, f"; an estimation holds {', '.join(KEYS)}")
            raise SpecError(f"{where}: {key}: no key {key!r}{hint}")
    description, survey, models = raw.get("description"), raw.get("survey"), raw.get("models")
    if description is not None and not isinstance(description, str):
        raise SpecError(f"{where}: description: is text")
    if not isinstance(survey, str):
        raise SpecError(
            f"{where}: survey: names the project folder that holds the survey's tables, from this file's folder, "
            f"such as ../../survey_2023"
        )
    folder = (path.parent / Path(survey).expanduser()).resolve()
    if not (folder / "project.yaml").is_file():
        raise SpecError(f"{where}: survey: {survey} is no project folder (there is no {folder / 'project.yaml'})")
    if not isinstance(models, dict) or not models:
        raise SpecError(
            f"{where}: models: lists the models to estimate, such as tour_mode_choice: {{observed: tours.tour_mode}}"
        )
    wanted = tuple(_wanted(m, body, where) for m, body in models.items())
    labels = [w.model.rpartition(".")[2] for w in wanted]
    for k, label in enumerate(labels):
        if label in labels[:k]:
            raise SpecError(
                f"{where}: models: {wanted[labels.index(label)].model} and {wanted[k].model} have one step name; keep one "
                f"of them, and estimate steps of two packages in two estimations"
            )
    entries, fixed = _fitted(raw, labels, where)
    least = raw.get("min_choosers", estimate.MIN_CHOOSERS)
    if not isinstance(least, int) or isinstance(least, bool) or least < 1:
        raise SpecError(f"{where}: min_choosers: is a whole number from 1; got {least!r}")
    unit = raw.get("hold_size_unit", True)
    if not isinstance(unit, bool):
        raise SpecError(f"{where}: hold_size_unit: is true or false; got {unit!r}")
    return Estimation(name, path, folder, wanted, description, entries, fixed, least, unit)


def _fitted(
    raw: Mapping[str, Any], labels: list[str], where: str
) -> tuple[tuple[Parameter, ...], dict[str, tuple[Pattern, ...]]]:
    """parameters: and fixed: of a file, whose models these are."""
    given = raw.get("parameters")
    entries = parse(given, f"{where}: parameters", move=estimate.NO_LIMIT) if given is not None else ()
    fixed = estimate.fixed_patterns(raw.get("fixed"), where)
    for at, model in [(e.where, m) for e in entries for m in e.rows] + [(f"{where}: fixed", m) for m in fixed]:
        if model not in labels:
            raise SpecError(
                f"{at}: {model} is not under models:" + near(model, labels, f"; they are {', '.join(labels)}")
            )
    return entries, fixed


def as_in(est: Estimation, one: Specification) -> Estimation:
    """The estimation with what a specification says is fitted in place of its own."""
    if not one.own:
        return est
    with at_file(one.folder / specifications.FILE):
        labels = [w.model.rpartition(".")[2] for w in est.models]
        entries, fixed = _fitted(one.own, labels, f"{one.label}/{specifications.FILE}")
    return replace(
        est,
        parameters=entries if "parameters" in one.own else est.parameters,
        fixed=fixed if "fixed" in one.own else est.fixed,
    )


def _wanted(model: object, body: object, where: str) -> Wanted:
    at = f"{where}: models.{model}"
    if body is None:
        return Wanted(str(model))
    if not isinstance(body, dict):
        raise SpecError(f"{at}: is a mapping of {', '.join(MODEL_KEYS)}, or nothing")
    for key, value in body.items():
        if key not in MODEL_KEYS:
            raise SpecError(f"{at}: no key {key!r}" + near(key, MODEL_KEYS, f"; it holds {', '.join(MODEL_KEYS)}"))
        if key == "sample":
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                raise SpecError(
                    f"{at}.sample: is how many zones each chooser draws, a whole number from 1; got {value!r}"
                )
        elif not isinstance(value, str) or not _COLUMN.fullmatch(value):
            raise SpecError(f"{at}.{key}: names a column as <table>.<column>, such as tours.survey_mode")
    return Wanted(str(model), body.get("observed"), body.get("weight"), body.get("sample"))


# ---------------------------------------------------------------- the survey project
@dataclass(frozen=True)
class Listed:
    """A model of the estimation, found in the survey project."""

    model: str  # the step's label
    package: str
    step: ModelStep
    index: int
    choosers: str
    observed: tuple[str, ...]  # the column that holds it, or those that say it together (start and end)
    flag: str | None = None  # the alternative that True stands for in it
    weight: str | None = None
    sample: int | None = None
    members: str | None = None  # the table of those who choose as one, each group of them a chooser
    by_values: bool = False  # the columns hold what the alternative has (start, end), not its name
    several: bool = False  # each column holds a choice of its own (Kind.seen)

    @property
    def node(self) -> str:
        return node_id(self.package, self.index)

    @property
    def where(self) -> str:
        """`tours.start, end`, for people."""
        if not self.observed:
            return f"the rows of {self.members}"
        together = f" of each of the {self.choosers}" if self.members else ""
        together = ", each a choice" if self.several and len(self.observed) > 1 else together
        return f"{self.members or self.choosers}.{', '.join(self.observed)}{together}"


@dataclass
class Survey:
    """The survey project of an estimation, read without data, and what is wrong with it."""

    estimation: Estimation
    project: ProjectDecl  # whose models they are
    decl: ProjectDecl  # the survey's
    graph: SystemGraph
    models: list[Listed] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    runs: list[str] = field(default_factory=list)  # the steps that run first, in order
    draws: list[str] = field(default_factory=list)  # those of them that choose something
    notes: list[str] = field(default_factory=list)  # what the bundles may get wrong
    missing: list[str] = field(default_factory=list)  # files of inputs: and skims: that are not there
    plan: estimate.Plan | None = None  # what is fitted, once there are no problems
    specification: Specification | None = None  # the one that is fitted, None for the project's own model
    plain: ProjectDecl | None = None  # the survey project without it

    @property
    def own(self) -> list[Layer]:
        """The survey's own projects: those of its chain above our project (none when it is our project)."""
        return surveys.own_layers(self.decl, self.project)

    def lines(self) -> list[str]:
        """What it would do, for people."""
        n = len(self.models)
        one = "" if self.specification is None else f", specification {self.specification.name}"
        out = [f"{self.estimation.name}{one}: {n} model{'s' if n > 1 else ''} on the tables of {self.decl.root}"]
        out.append(f"  runs first: {', '.join(self.runs) or 'nothing'}")
        if (sample := self.decl.options.get(SAMPLE_OPTION)) is not None:
            source = self.decl.option_sources.get(SAMPLE_OPTION)
            out.append(f"  sample: {sample} in its {source}: only these households are used")
        if self.decl.survey_part is not None and self.decl.keep_aside is not None:
            out.append(f"  keep_aside: {self.decl.keep_aside:.0%} of its households are left out, for validate to read")
        if self.draws:
            out.append(f"  drawn, not observed: what {', '.join(self.draws)} choose")
        width = max((len(m.model) for m in self.models), default=0)
        for m in self.models:
            what = m.where + (f" (true: {m.flag})" if m.flag else "")
            weighted = f", weighted by {m.choosers}.{m.weight}" if m.weight else ""
            weighted += f", a sample of {m.sample:,} zones each" if m.sample else ""
            out.append(f"  {m.model:<{width}}  observed: {what}{weighted}")
        if self.plan is not None:
            out += [
                f"  fits {len(groups)} coefficient{'s' if len(groups) > 1 else ''} of {' and '.join(models)}"
                for models, groups in self.plan.together()
            ]
            if self.plan.missing:
                out.append(f"  fits nothing of {', '.join(self.plan.missing)}: add parameters:, or use --bundle-only")
            out += [f"  note: {n}" for n in self.plan.notes]
        out += [f"  note: {n}" for n in self.notes]
        return out


def survey(root: str | Path, name: str, specification: str | None = None) -> Survey:
    """Read the estimation `name` of the project at `root` and its survey project, and check them without data.
    specification: one of its specifications, which both are read with (core.estimation.specifications)."""
    here = ProjectDecl.load(root)
    est = read(here.chain, name)
    one = specifications.read(est, specification) if specification else None
    if one is not None:
        here, est = one.over(here), as_in(est, one)
    base = Path(root).resolve()
    decl = ProjectDecl.load(est.survey)
    wrong: list[Problem] = []
    if base not in (layer.folder.resolve() for layer in decl.chain):
        wrong.append(
            Problem(
                f"{est.at('survey')}: {est.survey} does not extend this project, so its models may not be this "
                f"project's; give its project.yaml extends: with the way to {base}"
            )
        )
    decl, plain = surveys.as_survey(decl, surveys.own_layers(decl, here)), None
    if one is not None:
        decl, plain = one.over(decl), decl
    packages: dict[str, tuple[str, ...]] = {}
    where: dict[str, tuple[str, str]] = {}  # model as written -> (package, step)
    names = {p: step_names(p, package_roots(decl.folders, p)) for p in decl.packages}
    listed = {p: {*n.listed, *(ours.listed if (ours := _names(here, p)) else ())} for p, n in names.items()}
    for w in est.models:
        package, _, label = w.model.rpartition(".")
        have = [p for p in names if package in ("", p)]
        owners = [p for p in have if label in listed[p]] or [p for p in have if names[p].ready(label)]
        if len(owners) != 1:
            wrong.append(
                Problem(
                    f"{est.at('models', w.model)}: "
                    + (
                        f"packages {' and '.join(owners)} both have a step {label!r}; write <package>.{label}"
                        if owners
                        else f"no package of the survey project has a model {w.model!r}"
                        + near(label, [s for p in have for s in listed[p]])
                    )
                )
            )
        else:
            packages[owners[0]] = (*packages.get(owners[0], ()), label)
            where[w.model] = owners[0], label
    decl, plain = replace(decl, estimated=packages), None if plain is None else replace(plain, estimated=packages)
    models = {package: _models_of(decl, package) for package in packages}
    wrong += [
        Problem(f"{est.at('models', w)}: {label} is no model but a step that computes")
        for w, (package, label) in where.items()
        if (its := models[package]) is not None and label not in its
    ]
    graph = describe(decl.root, decl=decl)
    decl = replace(decl, inputs=surveys.inputs_used(decl, surveys.own_layers(decl, here), graph))
    plain = None if plain is None else replace(plain, inputs=decl.inputs)
    found = Survey(est, here, decl, graph, problems=wrong, specification=one, plain=plain)
    if not wrong:
        found.problems = _spoilers(found) or _lacking(found)
    found.missing = [*map(str, files_to_get(decl, decl.inputs, decl.options)), *missing_skims(decl, decl.options)[1]]
    if not found.problems:
        _check(found, where)
    found.problems = [_placed(p, decl) for p in found.problems]
    return found


def _placed(problem: Problem, decl: ProjectDecl) -> Problem:
    """The problem with the file of an `inputs:` entry it names: two projects have a project.yaml here."""
    said = re.match(r"(.*?)project\.yaml: inputs(?:\.(\w+))?:", problem)
    if said is None or said.group(1).endswith("/"):
        return problem
    origin = decl.origins.get(f"inputs.{said.group(2)}")
    folder = next((layer.folder for layer in decl.chain if layer.label == origin), decl.root)
    return problem.of(f"{said.group(1)}{shown(folder / 'project.yaml')}{problem[said.end(1) + len('project.yaml') :]}")


def _spoilers(found: Survey) -> list[Problem]:
    """The steps that would run and overwrite what the survey holds."""
    files = {table: surveys.columns(found.decl, table) for table in found.decl.inputs}
    spoil: dict[str, list[tuple[str, str]]] = {}  # package -> its steps that do, and what they write
    for t in (t for t in found.graph.touched if t.in_plan):
        why = next((why for w in sorted(t.writes) if (why := _overwrites(*w, files))), None)
        if why is not None:
            spoil.setdefault(t.package, []).append((found.graph.nodes[t.step].label, why))
    return [_spoils(found, package, those) for package, those in spoil.items()]


def _lacking(found: Survey) -> list[Problem]:
    """The problems of the graph, those of columns that the survey's files lack with the steps of our project that make
    them."""
    lacking, others = found.graph.lacking, list(found.graph.problems)
    if not lacking:
        return others
    ours = describe(found.project.root, decl=found.project)
    makers = {pair: t for t in reversed(ours.touched) for pair in t.writes}
    listed = {(p, label) for p, labels in (found.decl.estimated or {}).items() for label in labels}
    out: list[Problem] = []
    steps: dict[str, dict[str, list[str]]] = {}  # package -> its steps, each with the columns that are missing
    mine = Project(found.project, build=False)
    declared = mine.declarations
    for need, text in lacking:
        maker = makers.get((need.entity, need.column))
        link = declared.links.get(f"{need.entity}.{need.column}")
        if (
            maker is not None and found.own and link is not None and link.many
        ):  # no file holds it (survey_tables.fill_links)
            held = ends_of(declared, link, sorted({table for table, _ in maker.writes}))
            if held is not None and held[0] in found.decl.inputs:
                continue
            if held is not None:
                out.append(
                    Problem(
                        f"{found.estimation.survey / 'project.yaml'}: inputs: the models read {link.id}, which the survey "
                        f"holds as rows of {held[0]}, each with its {held[1]} and {held[2]}; give that table a file"
                    )
                )
                continue
        if maker is not None and found.own and _follows(mine, maker, need, found, ours):
            found.graph.needs = [n for n in found.graph.needs if n != need]  # survey_tables.py fills it
            continue
        label = ours.nodes[maker.step].label if maker is not None and maker.step in ours.nodes else None
        if maker is None or label is None or not found.own or (maker.package, label) in listed:
            must = f"; {label} makes it in a run, and the survey must hold it" if label else ""
            out += [Problem(text + must).located()] if text else []
            continue
        if _draws(found.project, maker):
            entities = shown(surveys.package_file(found.own, maker.package).with_name("entities.yaml"))
            what = f"{entities}: the models read {need.entity}.{need.column}, which this file must declare"
            out.append(Problem(f"{text or what}; {label} chooses it in a run, and the survey must hold it").located())
        elif need.name not in steps.setdefault(maker.package, {}).setdefault(label, []):
            steps[maker.package][label].append(need.name)
        undeclared = re.compile(rf"\b{re.escape(need.column)}'?, which {re.escape(need.entity)} does not declare")
        others = [p for p in others if not undeclared.search(p)]  # said by the step that makes it
    for package, makes in steps.items():
        file = surveys.package_file(found.own, package)
        what = "; ".join(f"{label} makes {_some(columns)}" for label, columns in makes.items())
        out.append(
            Problem(
                f"{shown(file)}: the models read what the survey lacks: {what}; "
                + ("list" if file.is_file() else "write this file, with")
                + f" {'that step' if len(makes) == 1 else 'those steps'} under steps:, or have the survey's inputs hold "
                f"the columns, declared in the entities.yaml beside it"
            )
        )
    return [*out, *others]


def _follows(ours: Project, maker: Any, need: Need, found: Survey, run: SystemGraph) -> bool:
    """Whether a column that the survey lacks follows from those that say which alternative a row is
    (survey_tables.fill_kept), or is one that the kind of the step that makes it works out (Kind.fills), for its own model and
    those after it. run: the graph of our project."""
    steps = ours.declarations.packages[maker.package].steps
    step = next(s for i, s in enumerate(steps) if node_id(maker.package, i) == maker.step)
    model = ours._compiled(step)[0] if isinstance(step, ModelStep) else None
    if isinstance(step, ModelStep) and need.name in worked_out(ours, step):
        return _only_later(need, maker, found.graph, run)
    if not in_turn(model) or model.choosers != need.entity or need.entity not in found.decl.inputs:
        return False
    told, have = telling(ours, model), surveys.columns(found.decl, need.entity)
    return need.column in kept(ours, model) and need.column not in told and (have is None or set(told) <= have)


def _only_later(need: Need, maker: Any, survey: SystemGraph, run: SystemGraph) -> bool:
    """Whether none but models of the estimation read the column, each the one that makes it in our run or a later one."""
    name = lambda graph, step: (graph.nodes[step].package, graph.nodes[step].label)
    turns = [name(run, t.step) for t in run.touched]
    later = turns[turns.index(name(run, maker.step)) :]
    models = {t.step for t in survey.touched if not t.in_plan}
    return all(step in models and name(survey, step) in later for step in need.readers)


def _some(names: list[str], most: int = 5) -> str:
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def _models_of(decl: ProjectDecl, package: str) -> set[str] | None:
    """The steps of a package that are models, None where it does not read: describe() says what is wrong with it."""
    try:
        return {s.label for s in decl.load_package(package).steps if isinstance(s, ModelStep)}
    except (SpecError, OSError):
        return None


def _chooses(step: StepDecl) -> bool:
    """Whether what a step makes is a choice, which a survey observes, and not something it works out."""
    return isinstance(step, ModelStep) and ("kind" not in step.options or find_kind(step.options["kind"]).chooses)


def _draws(decl: ProjectDecl, maker: Any) -> bool:
    steps = decl.load_package(maker.package).steps
    return any(_chooses(s) for i, s in enumerate(steps) if node_id(maker.package, i) == maker.step)


def _names(decl: ProjectDecl, package: str) -> Names | None:
    return step_names(package, package_roots(decl.folders, package)) if package in decl.packages else None


def _check(found: Survey, where: dict[str, tuple[str, str]]) -> None:
    """What only an estimation asks of its survey project: each model can be computed alone, its observed column is
    there, and no step that runs overwrites what the survey observed."""
    est, decl, graph = found.estimation, found.decl, found.graph
    project = Project(decl, build=False, graph=graph)
    turns = Turns(Project(found.project, build=False), project)
    for w in est.models:
        package, label = where[w.model]
        try:
            m = _listed(project, w, package, label)
            if m.members is not None:
                turns.before(package, label)
                found.models.append(m)
                found.problems += _clashes(found, w, m, project._compiled(m.step)[1], project)
                continue
            call = open_call(project, f"{package}.{label}", w.sample, None, survey=True)
            spec = call.spec
            if spec.sequence is not None:
                turns.before(package, label)
        except (SpecError, DataError) as exc:
            found.problems.append(Problem(f"{est.at('models', w.model)}: {exc}"))
        else:
            found.models.append(m)
            found.problems += _clashes(found, w, m, call.compiled, project)
            if spec.shadow_pricing is not None or getattr(call.entity, "shadow_pricing", None) is not None:
                found.notes.append(
                    f"{label}: its shadow prices are left out, so the fit takes each alternative to have room for all "
                    f"who want it"
                )
            if spec.alternatives_table is not None and not m.by_values:
                found.notes.append(
                    f"{label}: its alternatives are the rows of its grid, so {m.where} is a row's "
                    f"number, 0 to {spec.alternatives_table.height - 1}, and not its {spec.alternatives_table.columns[1]}"
                )
            own = getattr(project._compiled(m.step)[0], "sample", None)
            if own is not None and not own.correction:
                found.notes.append(
                    f"{label}: its sample: has correction: false, so a run counts what the sample model likes a second "
                    f"time, which the fit does not: a run with the fitted values will not give the survey's zones"
                )
            if spec.prepare is not None and spec.prepare.python:
                found.notes.append(
                    f"{label} takes {', '.join(spec.prepare.adds)} from {spec.prepare.python}, a function that reads the "
                    f"survey's tables whole: the hours that later models choose are empty for it, as in a run, but what "
                    f"else they make is there"
                )
    running = [t for t in graph.touched if t.in_plan]
    steps = {node_id(p, i): project.declarations.packages[p].steps[i] for p, i in project.plan.steps}
    for t in running:
        found.runs.append(steps[t.step].label)
        if _chooses(steps[t.step]):
            found.draws.append(steps[t.step].label)
    made = {pair for t in running for pair in t.writes}
    for m in found.models:
        found.problems += _columns_there(found, m, made, project)
    notes, wrong = _own_values(found, project)
    found.notes += notes
    found.problems += wrong
    if found.problems:
        return
    # what a listed model writes in a run and another one reads: undeclared, no survey file can fill it
    writes = {w: m.model for m in found.models for w in graph.nodes[m.node].writes}
    for m in found.models:
        touched = next(t for t in graph.touched if t.step == m.node)
        for table, column in sorted(stored(project.declarations, touched.reads)):
            by = writes.get(f"{table}.{column}")
            if by in (None, m.model) or (table, column) in made or _declared(project, table, column):
                continue
            found.problems.append(
                Problem(
                    f"{est.at('models')}: {m.model} reads {table}.{column}, which {by} makes in a run and the survey "
                    f"must hold; declare it under {table} in the survey project's packages/{m.package}/entities.yaml"
                )
            )
    if not found.problems:
        try:
            found.plan = estimate.plan(found, project)
        except SpecError as exc:
            found.problems.append(Problem(str(exc)))
        else:
            found.notes += estimate.read_early(found.plan, found, project, [steps[t.step] for t in running])


def _clashes(found: Survey, w: Wanted, m: Listed, compiled: Any, project: Project) -> list[Problem]:
    """A problem for each coefficient with the name of a column that the bundle has of its own."""
    key = project.declarations.entities[m.choosers].key
    parts = [compiled] if isinstance(compiled, CompiledModel) else compiled.models()
    return [
        Problem(
            f"{found.estimation.at('models', w.model)}: {m.model}: a bundle has a column {name} of its own; give the "
            f"coefficient {name} another name in the spec and its coefficients file"
        )
        for name in dict.fromkeys(n for part in parts for n in estimation_data.clashes(part.spec, key))
    ]


def _own_values(found: Survey, project: Project) -> tuple[list[str], list[Problem]]:
    """(notes, problems) of the model values that the survey project has of its own: the fit is made with them, and
    what it gives goes to our project, which does not have them."""
    notes: list[str] = []
    wrong: list[Problem] = []
    folders = [layer.folder.resolve() for layer in found.own]
    reads: dict[str, list[str]] = {}  # a constant that differs -> the models that read it
    files: dict[tuple[str, Path | None], str] = {}  # (package, coefficients file) -> the first model that reads it
    for m in found.models:
        package = project.declarations.packages[m.package]
        csv = estimate._file_of(package, m.step)
        if csv is not None:
            files.setdefault((m.package, csv), m.model)
        mine = [p for f in (package.relative(m.step.target), csv) if f is not None and (p := package.find(f))]
        mine = [p for p in mine if any(p.resolve().is_relative_to(f) for f in folders)]
        if mine:
            notes.append(
                f"{m.model} is fitted with the survey project's own {' and '.join(p.name for p in mine)}, not your "
                f"project's"
            )
        for name in _constants(project._compiled(m.step)[1]):
            if found.decl.constants.values.get(name) != found.project.constants.values.get(name):
                reads.setdefault(name, []).append(m.model)
    for name, models in reads.items():
        theirs, ours = (d.constants.values.get(name) for d in (found.decl, found.project))
        said = f" ({theirs}, not {ours})" if not isinstance(theirs, dict) and not isinstance(ours, dict) else ""
        notes.append(
            f"the survey project has its own c.{name}{said}, which {', '.join(models)} read: the values fitted go with it, "
            f"and not with your project's"
        )
    for named in found.decl.changed_rows:
        if Path(named.by).parent.resolve() not in folders:
            continue
        packages = {p: found.project.load_package(p) for p in found.project.packages}
        of = [
            files.get((p, estimate._file_of(pkg, s)))
            for p, pkg in packages.items()
            for s in pkg.models
            if s.label == named.model
        ]
        if fitted := next((m for m in of if m), None):
            wrong.append(
                Problem(
                    f"{named.at}: coefficients.{named.model}: the fit of {fitted} would start from the survey project's own values, "
                    f"which --accept cannot give your project; move them to your project.yaml, or take them out"
                )
            )
    return notes, wrong


def _constants(compiled: Any) -> list[str]:
    """The constants a model reads, itself and in its logsums."""
    if not isinstance(compiled, CompiledModel):  # a joint model, of several
        return list(dict.fromkeys(n for part in compiled.models() for n in _constants(part)))
    mine = [name.removeprefix(CONSTANT_PREFIX) for name in compiled.constants["name"].unique(maintain_order=True)]
    return list(dict.fromkeys([*mine, *(n for sub in compiled.submodels.values() for n in _constants(sub))]))


def _spoils(found: Survey, package: str, steps: list[tuple[str, str]]) -> Problem:
    """The problem of a package's steps that write what the survey holds."""
    labels = [s for s, _ in steps]
    file = (
        surveys.package_file(found.own, package)
        if found.own
        else found.decl.root / "packages" / package / "package.yaml"
    )
    if not file.is_file():
        return Problem(
            f"{shown(file)}: the survey project has no such file and names {package} under run:, so it runs every step of "
            f"the project it extends. That would overwrite what the survey holds, by {_some(labels)}. Write "
            f"the file, with only the steps that make what the survey lacks"
        )
    if len(steps) > 3:
        return Problem(
            f"{shown(file)}: the survey project runs {_some(labels)}, which would overwrite what the survey holds "
            f"({labels[0]} {steps[0][1]}); keep only the steps that make what the survey lacks"
        )
    said = ", and ".join(f"{label}, which {why}" for label, why in steps)
    return Problem(
        f"{shown(file)}: the survey project runs {said}; take {'it' if len(steps) == 1 else 'them'} out of this file"
    )


def _listed(project: Project, w: Wanted, package: str, label: str) -> Listed:
    """The model of one entry, with the column it is observed in and its weight."""
    pkg, step = project._step(f"{package}.{label}")
    assert isinstance(step, ModelStep)  # the steps Project.step looks among
    model = project._compiled(step)[0]
    choosers = getattr(model, "chooser", None) or model.choosers
    kind = find_kind(step.options["kind"]) if "kind" in step.options else None
    members = None
    if kind is not None and kind.together is not None:
        assert kind.group is not None  # the two go together
        members, choosers = choosers, kind.group(model, project.declarations)
        if w.sample is not None:
            raise SpecError(f"{label}: sample: is for a model that chooses a zone")
    writes, flag = step.options.get("as") or step.options.get("link"), None
    if isinstance(writes, dict):  # as: {free_parking_at_work: free} makes a yes or no
        writes, flag = next(iter(writes.items()))
        flag = str(flag)
    if kind is not None and kind.seen is not None:
        return _several(project, w, package, step, kind)
    rounds = _told_by(project, model)
    if w.observed is None and writes is None and not rounds and members is None:
        raise SpecError(
            f"{label} makes no column of its own, so say which one holds what was observed: "
            f"observed: {choosers}.<column>"
        )
    columns = {"observed": None if writes is None else str(writes), "weight": None}
    for key in COLUMN_KEYS:
        text = getattr(w, key)
        if text is None:
            continue
        table, _, column = text.partition(".")
        of = members if members is not None and key == "observed" else choosers
        if of == members and writes is None:
            raise SpecError(
                f"observed: {text}: {label} chooses rows of {members}, and the survey's rows of it say who was"
            )
        if table != of:
            raise SpecError(
                f"{key}: {text}: {label} is a choice of {choosers}, so name a column of {of}"
                if members is None
                else f"{key}: {text}: the {members} of each of the {choosers} choose together in {label}, so name a column "
                f"of {of}"
            )
        columns[key] = column
    named = columns["observed"]
    if w.observed is not None and named in rounds and len(rounds) > 1:
        raise SpecError(
            f"observed: {w.observed}: {label} chooses {', '.join(rounds)} together, so {named} alone does not say which "
            f"alternative it was; leave observed: out, and they are read from the survey"
        )
    observed = tuple(rounds) if w.observed is None and rounds else () if named is None else (named,)
    at, by_values = pkg.steps.index(step), bool(rounds) and observed == tuple(rounds)
    return Listed(label, package, step, at, choosers, observed, flag, columns["weight"], w.sample, members, by_values)


def _several(project: Project, w: Wanted, package: str, step: ModelStep, kind: Kind) -> Listed:
    """The model of a step that chooses several times for each row, in a column of the survey for each."""
    model, choosers = project._compiled(step)[0], project._compiled(step)[0].choosers
    assert kind.seen_in is not None  # the two go together
    columns = kind.seen_in(model, step.own_options(project.declarations))
    has = tuple(c for c in columns if _declared(project, choosers, c))
    if w.observed is not None:
        raise SpecError(
            f"observed: {w.observed}: {step.label} makes a choice for each of {', '.join(columns)}, so it reads those "
            f"that the survey has; leave observed: out"
        )
    if w.sample is not None:
        raise SpecError(f"{step.label}: sample: is for a model that chooses a zone")
    if not has:
        raise SpecError(
            f"{step.label} makes a choice for each of {', '.join(columns)}: declare those that the survey holds under "
            f"{choosers} in the survey project's packages/{package}/entities.yaml"
        )
    weight = None
    if w.weight is not None:
        table, _, weight = w.weight.partition(".")
        if table != choosers:
            raise SpecError(
                f"weight: {w.weight}: {step.label} is a choice of {choosers}, so name a column of {choosers}"
            )
    at = project.declarations.packages[package].steps.index(step)
    return Listed(step.label, package, step, at, choosers, has, weight=weight, several=True)


def _told_by(project: Project, model: Any) -> list[str]:
    """The columns that say together what a model in rounds chose, none for another model."""
    if in_turn(model):
        return telling(project, model)
    return kept(project, model) if isinstance(model, ChoiceModel) and model.sequence is not None else []


def _declared(project: Project, table: str, column: str) -> bool:
    e = project.declarations.entities.get(table)
    return (
        e is None or column in e.columns or column in e.derived or project.declarations.link(table, column) is not None
    )


def _columns_there(found: Survey, m: Listed, made: set[tuple[str, str]], project: Project) -> list[Problem]:
    """The problems of the observed and the weight column of one model: not declared, or not in the survey's file."""
    out: list[Problem] = []
    decl, est = found.decl, found.estimation
    if m.members is not None and not m.observed and m.members not in decl.inputs and not decl.data:
        out.append(
            Problem(
                f"{est.at('models', m.model)}: {m.model} chooses the rows of {m.members}, which the survey must hold; "
                f"give that table a file under inputs: in {est.survey / 'project.yaml'}"
            )
        )
    mine = m.members or m.choosers
    for key, table, column in (*(("observed", mine, c) for c in m.observed), ("weight", m.choosers, m.weight)):
        if column is None or (table, column) in made:
            continue
        e = project.declarations.entities[table]
        by_data = bool(decl.data) and table not in decl.inputs  # a data: function makes what check cannot see
        link = project.declarations.link(table, column)
        at = est.at("models", m.model, key) if key in _keys(est, m) else est.at("models", m.model)
        if not _declared(project, table, column):
            out.append(
                Problem(
                    f"{at}: {key}: {table} has no column {column!r}{near(column, [*e.columns, *e.derived])}; "
                    f"declare it under {table} in the survey project's packages/{m.package}/entities.yaml"
                )
            )
        elif column not in e.derived:
            need = [Need(table, column, link is not None, m.model)]
            out += [
                Problem(f"{at}: {key}: {text}")
                for text in need_problems(need, decl.inputs, project.declarations, decl.root, decl.options, by_data)
            ]
    return out


def _keys(est: Estimation, m: Listed) -> set[str]:
    w = next(w for w in est.models if w.model.rpartition(".")[2] == m.model)
    return {k for k in COLUMN_KEYS if getattr(w, k) is not None}


def _overwrites(table: str, column: str, files: dict[str, set[str] | None]) -> str | None:
    """What a running step does to the survey's own data by writing this column, None when nothing."""
    if table == "skims":
        return "writes skims: a survey's few trips are not the traffic the roads carry"
    if table not in files:
        return None
    if column == ALL:
        return f"makes rows of {table}, whose rows are the survey's"
    have = files[table] or set()
    if column in have or f"{column}_id" in have:
        return f"writes {table}.{column}, which the survey's own file fills"
    return None


# ---------------------------------------------------------------- the bundles
@dataclass
class Done:
    """What an estimation wrote."""

    folder: Path  # runs/<name>/estimation/
    written: list[estimation_data.Written]
    lots: list[estimate.Lot] = field(default_factory=list)  # what came of each fit, in order
    scenario: Path | None = None  # the scenario of the new values; of a specification, beside its results


def results(root: str | Path, name: str, specification: str | None = None) -> Path:
    """The folder of what a fit found: runs/<estimation>/estimation/, or runs/<estimation>/specifications/<its name>/."""
    folder = runs.run_folder(root, name)
    return folder / OUT if specification is None else folder / specifications.FOLDER / specification


def write_bundles(found: Survey, root: str | Path, say: Callable[[str], None] = show) -> tuple[Path, list[Any]]:
    """Write each model's bundle and fit nothing: (their folder, what each holds)."""
    done = run(found, root, say, fit=False)
    return done.folder, done.written


def run(found: Survey, root: str | Path, say: Callable[[str], None] = show, fit: bool = True) -> Done:
    """Run the steps the survey project needs, then write each model's bundle to runs/<name>/estimation/<model>/ of the
    project at `root` and fit it, a lot of models after the other. The folder is replaced once everything is there."""
    est, decl = found.estimation, found.decl
    folder = runs.run_folder(root, est.name)
    if any((folder / marker).exists() for marker in runs.MARKERS):
        raise SpecError(f"{folder} is a saved run; give the estimation another name, or remove that run")
    out = results(root, est.name, None if found.specification is None else found.specification.name)
    partial = out.with_name(f"{out.name}.partial")
    discard(partial)
    partial.mkdir(parents=True)
    done = Done(out, [])
    try:
        project = Project(decl, run_id=est.name, run_dir=partial / "state", graph=found.graph)
        ours = Project(found.project, build=False)
        _alternatives_files(ours, project)
        fill_links(ours, project)
        fill_kept(ours, project)
        turns = Turns(ours, project, {(m.package, m.model): m.observed for m in found.models})
        began = estimate.fingerprints(ours, {m.model: m.package for m in found.models} if fit else {})
        read = {(m.package, m.index) for m in found.models}
        for k, at in enumerate(project.plan.steps):
            if at not in read:
                project._walk(project.plan, k, k + 1, project._mode, loops=False)
        if fit:
            _fit_in_order(found, turns, partial, done, say)
        else:
            done.written = [_write(found, turns, m, partial, [], say) for m in found.models]
        (partial / "report.md").write_text(_report(found, done.written), encoding="utf-8")
        if fit:
            done.scenario = estimate.finish(found, root, partial, done.lots, began)
        discard(partial / "state")
        discard(out)
        insist(lambda: partial.rename(out), partial)
        if fit and found.specification is not None and all(lot.converged for lot in done.lots):
            from . import save_to_project  # it reads what this writes

            done.scenario = save_to_project.try_out(save_to_project.fit_of(root, est.name, found.specification.name))
    finally:
        discard(partial)
        for empty in dict.fromkeys((out.parent, folder)):
            if not any(empty.iterdir()):
                empty.rmdir()
    return done


def now_and_then(say: Callable[[str], None], every: float = 5.0) -> Callable[[str], None]:
    """Says a line only when `every` seconds have gone by since the last one, or since now: of a quick fit nothing."""
    last = time.monotonic()

    def maybe(text: str) -> None:
        nonlocal last
        if time.monotonic() - last >= every:
            say(text)
            last = time.monotonic()

    return maybe


def _fit_in_order(found: Survey, turns: Turns, folder: Path, done: Done, say: Callable[[str], None]) -> None:
    """Write the bundles of a lot of models and fit them, then those of the next, with what was fitted before in the
    logsums they read. A lot that reads a model whose fit failed is not fitted."""
    plan, est, project = found.plan, found.estimation, turns.survey
    assert plan is not None
    listed = {m.model: m for m in found.models}
    limit = budget.settle(None, found.project)
    budget_gb = None if limit is None else limit.gb
    lots = plan.together()
    fitted = {m for models, _ in lots for m in models}
    failed: set[str] = set()
    moved: set[str] = set()  # those whose new values the project has
    for i, (models, groups) in enumerate(lots):
        needs = list(dict.fromkeys(n for m in models for n in plan.needs(m)))
        if bad := [n for n in needs if n in failed]:
            why = f"it reads the logsum of {', '.join(bad)}, whose fit did not give new values"
            lot = estimate.skipped(models, groups, why)
        else:
            after = [n for n in needs if n in moved]
            done.written += [_write(found, turns, listed[m], folder, after, say) for m in models]
            bundles = {m: estimation_data.Bundle(folder / m) for m in models}
            steps = now_and_then(lambda text: say(mark("quiet", f"  fit: {text}")))
            lot = estimate.fit_lot(
                bundles, plan.home, groups, est.min_choosers, steps, budget_gb, hold_unit=est.hold_size_unit
            )
            lot.after = after
        for line in lot.lines():
            say(line)
        done.lots.append(lot)
        if not lot.converged:
            failed |= set(models)
        elif lot.told and any(set(plan.needs(m)) & set(models) for later, _ in lots[i + 1 :] for m in later):
            rows = estimate.new_rows(lot, folder / "state" / "fitted")
            project._change_coefficients(rows, f"fitted by {found.estimation.name}")
            moved |= set(models)
    for m in found.models:
        if m.model not in fitted:  # fixed: holds all it has
            done.written.append(_write(found, turns, m, folder, [n for n in plan.needs(m.model) if n in moved], say))


def _write(
    found: Survey, turns: Turns, m: Listed, folder: Path, after: list[str], say: Callable[[str], None]
) -> estimation_data.Written:
    """Write the bundle of one model, on the tables as its turn finds them. after: the models whose new values its
    logsums have."""
    t0 = time.perf_counter()
    project, name = turns.survey, f"{m.package}.{m.model}"
    root = found.project.root
    says = {
        "choicegraph": runs.version(),
        "written_at": runs.now(),
        "estimation": found.estimation.name,
        "project": str(root.resolve()),
        "git": runs.git_state(root),
        "survey": str(found.decl.root.resolve()),
        "step": f"{m.package}.{m.model}",
        "observed": m.where,
        "weight": f"{m.choosers}.{m.weight}" if m.weight else None,
        "logsums_with_fitted": after,
    }
    model, compiled = project._compiled(m.step)
    seen = _seen(project, m) if m.several else None
    observed = _observed(project, m, seen)  # before `at` empties the hours it chooses
    held = _held(project, model) if in_turn(model) else None
    with turns.at(m.package, m.step, model):
        if m.members is not None:
            say(f"{mark('strong', m.model)}: writing the bundle")
            step = StepContext(project, project.declarations.packages[m.package], m.step, "micro")
            took = _members_took(project, m)
            return _said(
                joint_choice_data.write(folder / m.model, step, model, compiled, took, observed, m.choosers, says),
                m,
                t0,
                say,
            )
        call = open_call(project, name, m.sample, None, survey=True)
        if m.sample is not None and m.sample >= (zones := len(call.alternatives)):  # draws would miss some of them
            say(
                f"{mark('strong', m.model)}: sample: {m.sample:,} is not under its {zones:,} zones, so every zone is used"
            )
            call = open_call(project, name, None, None, survey=True)
        own = getattr(project._compiled(m.step)[0], "sample", None)  # whether the model has one to draw from
        if m.sample is None and own and (rows := call.choosers.height * len(call.alternatives)) > MANY_ROWS:
            say(
                f"{mark('strong', m.model)}: {call.choosers.height:,} choosers over {len(call.alternatives):,} zones are "
                f"{rows / 1e6:,.0f} million rows to write and to read at each step of the fit; sample: 200 under it "
                f"fits it to a sample"
            )
        call.seen, call.rounds_seen = seen, held
        say(f"{mark('strong', m.model)}: writing the bundle")
        written = estimation_data.write(folder / m.model, call, observed, m.flag, says)
    return _said(written, m, t0, say)


def _said(
    written: estimation_data.Written, m: Listed, t0: float, say: Callable[[str], None]
) -> estimation_data.Written:
    """What was written, by the step's name, once it is told."""
    written = replace(written, model=m.model)
    for line in written.lines():
        say(line)
    say(mark("quiet", f"  {time.perf_counter() - t0:.1f} s"))
    return written


def _alternatives_files(ours: Project, survey: Project) -> None:
    """Fill the tables that specs of our project name under files: (the start and end hours of tours) and no step of
    the survey does: a model reads such a table without naming its file when an earlier step of a run does."""
    named = model_files(ours._specs())
    read_model_files(survey.world, {t: f for t, f in named.items() if t not in survey.world._rows}, whole=False)


def _members_took(project: Project, m: Listed) -> pl.DataFrame | None:
    """key and observed of everyone who chooses as one with others, None when the rows of their table say it."""
    if not m.observed:
        return None
    assert m.members is not None
    df, (column,) = project.view(m.members, columns=frozenset(m.observed)), m.observed
    if column not in df.columns:
        raise DataError(f"{m.model}: the survey's {m.members} have no {column}")
    return df.select(
        pl.col(project.declarations.entities[m.members].key).alias("key"), pl.col(column).alias("observed")
    )


def _seen(project: Project, m: Listed) -> pl.DataFrame:
    """What the survey says of each choice of a kind that makes several for a row, numbered."""
    kind = find_kind(m.step.options["kind"])
    assert kind.seen is not None
    step = StepContext(project, project.declarations.packages[m.package], m.step, "micro")
    seen = kind.seen(step, project._compiled(m.step)[0])
    return seen.rename({"key": project.declarations.entities[m.choosers].key}).with_row_index(CHOICE)


def _held(project: Project, model: ChoiceModel) -> pl.DataFrame:
    """The key and the kept columns of the rows of a model in rounds, as the survey has them."""
    columns = kept(project, model)
    key = project.declarations.entities[model.choosers].key
    return project.view(model.choosers, columns=frozenset(columns)).select(key, *columns)


def _observed(project: Project, m: Listed, seen: pl.DataFrame | None = None) -> pl.DataFrame:
    """key, observed and weight of every row of the choosers, and `at`, the place of the alternative they chose, when
    columns say it by what it has. No observed where their members say it. seen: the choices of a model that makes
    several for a row, each of which then has a row here."""
    observed = m.observed if m.members is None and seen is None else ()
    columns = frozenset(c for c in (*observed, m.weight) if c is not None)
    e = project.declarations.entities[m.choosers]
    df = project.view(m.choosers, derived={c for c in columns if c in e.derived}, columns=columns)
    if missing := columns - set(df.columns):
        raise DataError(f"{m.model}: the survey's {m.choosers} have no {', '.join(sorted(missing))}")
    given = pl.lit(1.0) if m.weight is None else pl.col(m.weight)
    out = df.select(
        pl.col(e.key).alias("key"),
        *([_observed_text(observed).alias("observed")] if observed else []),
        given.cast(pl.Float64, strict=False).alias("weight"),
        given.alias("given"),
    )
    model = project._compiled(m.step)[0]
    if m.by_values:
        ctx = StepContext(project, project.declarations.packages[m.package], m.step, "micro")
        table, _ = alternatives(ctx, model)
        out = out.with_columns(at=matched(df, list(m.observed), table, m.model))
    odd = out.filter(pl.col("weight").is_null() & pl.col("given").is_not_null())["given"]
    if len(odd):
        raise DataError(
            f"{m.model}: weight: {m.choosers}.{m.weight} is not a number in {len(odd):,} rows, such as {odd[0]!r}; name "
            f"a column of numbers, or empty those cells to leave their rows out"
        )
    out = out.drop("given")
    if seen is None:
        return out
    each = seen.select(pl.col(CHOICE).alias("choice"), pl.col(e.key).alias("key"), "observed")
    return each.join(out, on="key", how="left", maintain_order="left").drop("key").rename({"choice": "key"})


def _observed_text(columns: tuple[str, ...]) -> pl.Expr:
    """What was observed: the one column, or `start 5, end 30`, empty when one of them is."""
    if len(columns) == 1:
        return pl.col(columns[0])
    return pl.concat_str([pl.format(f"{c} {{}}", pl.col(c)) for c in columns], separator=", ")


def _report(found: Survey, done: list[estimation_data.Written]) -> str:
    est = found.estimation
    lines = [f"# Bundles of {est.name}", ""]
    if est.description:
        lines += [est.description, ""]
    lines += ["```text", *found.lines(), "", *(bare(line) for w in done for line in w.lines()), "```", ""]
    lines += [
        "Each folder beside this file is one model's bundle; `left_out.parquet` in it names every chooser left out and why.",
        "",
    ]
    return "\n".join(lines)
