"""A specification that was fitted, written to the project: as its own model, or as a scenario.

`replacing` puts it in place of the project's model: its specs go to the project's `packages/`, their CSVs with the values that
the fit found, and the values of the other models that were fitted with it go where each stands, as those of `--accept` do
(core.settings.fitted_values). The rows of `coefficients:` that were for a CSV that it replaces go, as they were for other numbers.
The model that the project had is kept as another specification, `before_<name>`, so that it can be compared and put back.

`scenario_files` leaves the project as it is: `scenarios/<name>.yaml` names a folder with the specs, whose CSVs have the
fitted values. A run of it beside one of the project shows the change of the model and nothing else; a policy is told from
its base only when both have the same model, so a scenario of a policy starts from this one, or the model goes into the
project.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import polars as pl
import yaml

from ..._yaml import compose, load_yaml, to_yaml
from ...engine import load_coefficients
from ...errors import ChoicegraphError, SpecError
from ...machine.files import insist
from ..editing import change_log
from ..project import Project
from ..settings import coefficient_rows, covariance, parameters, scenarios
from ..settings.fitted_values import NOT_THERE, Edits, check, joined, table_of
from ..settings.project_settings import ProjectDecl
from ..settings.scenarios import Scenario
from ..steps.steps import ModelStep
from . import estimate, estimation_file, specifications
from .estimation_file import Estimation
from .specifications import Specification

SAME_MODEL = (
    "a policy is told from its base only when both have the same model: start the scenarios of policies from this one too, "
    "with `extends:`, or put the model into the project"
)
NONE, UNSETTLED, CHANGED, FITTED = "none", "unsettled", "changed", "fitted"


# ---------------------------------------------------------------- what a fit is of
def about(folder: Path) -> dict[str, Any] | None:
    """What fit.json of a folder of results says, None without one."""
    file = folder / estimate.FIT
    return json.loads(file.read_text(encoding="utf-8")) if file.is_file() else None


def state(project: Project, folder: Path) -> str:
    """Whether a fit is still of the model that a project has (one with a specification laid over it, for a
    specification's). "none": nothing was fitted. "unsettled": it found no values. "changed": the model is another since. "fitted":
    it is the one that was fitted, with the values that the fit started from or with those that it found."""
    says = about(folder)
    if says is None:
        return NONE
    if not says["settled"]:
        return UNSETTLED
    if _has(project, says, folder, "after"):
        return FITTED
    try:
        check(project, says["packages"], estimate.read_cells(folder), "before", "{cell} is {now}, not {value}")
        estimate.check_the_rest(project, says, "")
    except (ChoicegraphError, KeyError):
        return CHANGED
    return FITTED


def holds(project: Project, folder: Path) -> bool:
    """Whether a project's own model is the one that was fitted, with the values that the fit found."""
    says = about(folder)
    return says is not None and says["settled"] and _has(project, says, folder, "after")


def _has(project: Project, says: Mapping[str, Any], folder: Path, column: str) -> bool:
    cells = estimate.read_cells(folder)
    try:
        now = estimate.spec_hashes(project, says["packages"])
        check(project, says["packages"], cells, column, "{cell} is {now}, not {value}")
    except (ChoicegraphError, KeyError):
        return False
    return not cells.is_empty() and all(says["began_with"].get(m, {}).get("its spec") == h for m, h in now.items())


# ---------------------------------------------------------------- the fitted values in its files
@dataclass(frozen=True)
class Fit:
    """A specification with what its fit found, still of what the specification says now."""

    est: Estimation
    spec: Specification
    folder: Path  # of its results
    about: dict[str, Any]
    cells: pl.DataFrame  # model, name, index, alt, before, after
    project: Project  # ours, with the specification laid over it

    def files(self) -> tuple[dict[str, str], pl.DataFrame]:
        """(the texts of its files with the fitted values in its CSVs, the cells that are in no CSV of its own)."""
        texts = {rel: path.read_text(encoding="utf-8") for rel, path in self.spec.specs.files.items()}
        of = {path.resolve(): rel for rel, path in self.spec.specs.files.items()}
        rest = []
        for (model,), part in self.cells.group_by(["model"], maintain_order=True):
            _, step = self.project._step(f"{self.about['packages'][model]}.{model}")
            assert isinstance(step, ModelStep)  # the steps that _step looks among
            _, path = table_of(self.project, self.project._compiled(step)[1])  # type: ignore[misc]  # it has the cells
            rel = of.get(path.resolve())
            if rel is None:
                rest.append(part)
                continue
            there = {coefficient_rows.row(*r) for r in load_coefficients(path).select("name", "index").iter_rows()}
            new = {}
            for r in part.iter_rows(named=True):
                line = coefficient_rows.row(r["name"], r["index"])
                assert line in there  # the cells were read from this file
                new[line, r["alt"] or "value"] = r["after"]
            texts[rel] = coefficient_rows.edited(texts[rel], new, [])
        return texts, pl.concat(rest) if rest else self.cells.clear()


def fit_of(root: str | Path, name: str, specification: str) -> Fit:
    """What was found of a specification. Refused when it was not fitted, did not settle, or is another since."""
    decl = ProjectDecl.load(root)
    est = estimation_file.read(decl.chain, name)
    spec = specifications.read(est, specification)
    folder = estimation_file.results(root, name, specification)
    project = Project(spec.over(decl), build=False)
    again = f"`choicegraph estimate {name} --specification {specification}`"
    match state(project, folder):
        case "none":
            raise SpecError(f"{specification} has not been fitted: run {again} first")
        case "unsettled":
            raise SpecError(f"the last fit of {specification} did not settle, so there are no values to write")
        case "changed":
            raise SpecError(
                f"{specification}, or a model that it reads, has changed since it was fitted: run {again} again"
            )
    says = about(folder)
    assert says is not None
    return Fit(est, spec, folder, says, estimate.read_cells(folder), project)


# ---------------------------------------------------------------- as a scenario
def scenario_files(fit: Fit, name: str, description: str = "") -> dict[str, str]:
    """The files of a scenario that has the fitted specification, by their paths in the folder that it is in."""
    texts, rest = fit.files()
    said = description or fit.spec.description or f"{fit.spec.name}, a specification of the estimation {fit.est.name}"
    body: dict[str, Any] = {"description": " ".join(said.split()), "specs": name}
    out = {f"{name}/{rel}": text for rel, text in texts.items()}
    for (model,), part in rest.group_by(["model"], maintain_order=True):
        rows = [(r["name"], joined(r["index"], r["alt"]) or None, r["after"]) for r in part.iter_rows(named=True)]
        schema = {"name": pl.String, "index": pl.String, "value": pl.Float64}
        out[f"{name}_{model}.csv"] = pl.DataFrame(rows, schema=schema, orient="row").write_csv()
        body.setdefault(coefficient_rows.KEY, {})[model] = f"{name}_{model}.csv"
    head = f"# the specification {fit.spec.name} of estimations/{fit.est.name}, with the values that its fit found\n"
    return {f"{name}.yaml": head + to_yaml(body), **out}


def try_out(fit: Fit) -> Path:
    """The specification as a scenario beside its results, for a run that leaves the project as it is: its file."""
    name = f"{fit.est.name}_{fit.spec.name}"
    write_files(fit.folder, scenario_files(fit, name))
    return fit.folder / f"{name}.yaml"


def keep(root: str | Path, fit: Fit, name: str, description: str = "") -> list[Path]:
    """The specification as a scenario of the project. Returns its files, its own first."""
    folder = Path(root) / scenarios.FOLDER
    not_taken(ProjectDecl.load(root), name)
    with change_log.written(root, change_log.ESTIMATED, f"kept as the scenario {name}"):
        return write_files(folder, scenario_files(fit, name, description))


def not_taken(decl: ProjectDecl, name: str) -> None:
    """Refuse a name that a new scenario can't have."""
    folder = decl.root / scenarios.FOLDER
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]*", name):
        raise SpecError(f"{name!r}: a scenario is called by letters, digits, '-' and '_'")
    if name in scenarios.names(decl.chain) or (folder / name).exists():
        raise SpecError(f"the project has a scenario {name} already: give another name")


def write_files(folder: Path, texts: Mapping[str, str]) -> list[Path]:
    for rel, text in texts.items():
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text(text, encoding="utf-8")
    return [folder / rel for rel in texts]


# ---------------------------------------------------------------- as the project's own model
@dataclass
class Replacing:
    """What putting a specification in place of the project's model writes, with nothing written yet."""

    texts: dict[Path, bytes | None]  # every file, None for one that goes
    lines: list[str]  # what is done, a line each
    after: list[str]  # what to do then: estimations to fit again, calibrations, scenarios that no longer fit
    name: str  # of the specification
    kept: str  # what the model that the project has is called as a specification
    right: Callable[[], None]  # raises when the project does not read as it should with them
    root: Path
    copies: list[tuple[Path, Path]] = field(default_factory=list)  # folders of results that the kept one gets

    def copy_results(self) -> None:
        for was, now in self.copies:
            shutil.rmtree(now, ignore_errors=True)
            shutil.copytree(was, now)

    def write(self) -> list[str]:
        """Do it, or change nothing. Returns what was done and what to do then, a line each."""
        gone = {p: p.read_bytes() for p, text in self.texts.items() if text is None and p.is_file()}
        edits = Edits(ProjectDecl.load(self.root), {p: text for p, text in self.texts.items() if text is not None})

        def right() -> None:
            for path in gone:
                insist(path.unlink, path.parent)
            try:
                self.right()
            except BaseException:
                for path, data in gone.items():
                    path.write_bytes(data)
                raise

        with change_log.written(self.root, change_log.ESTIMATED, self.name):
            edits.write(right)
        self.copy_results()
        return [*self.lines, *self.after]


def replacing(root: str | Path, fit: Fit) -> Replacing:
    """What makes a fitted specification the project's own model."""
    decl = ProjectDecl.load(root)
    project = Project(decl, build=False)
    own, est, name = decl.config.resolve(), fit.est, fit.spec.name
    if holds(project, fit.folder):
        raise SpecError(f"the project has {name} as its model already, with the values that its fit found")
    if not est.file.resolve().is_relative_to(own):
        raise SpecError(f"the estimation {est.name} is of a project that this one extends: write it to that one")
    texts, rest = fit.files()
    edits = Edits(decl)
    was, there = _present(project, fit.spec), _one_of(root, project, fit)
    kept = there or _free(est, f"before_{name}")
    folder = specifications.folder_of(est) / kept
    if there is None:
        edits.texts |= {folder / rel: text.encode("utf-8") for rel, text in was.items()}
        edits.lines.append(f"{edits.shown(folder)}/: the model that the project had, kept as {kept}")
    else:
        edits.lines.append(f"{edits.shown(folder)}/ is the model that the project had")
    if len(rest):
        steps = {m: project._step(f"{at}.{m}") for m, at in fit.about["packages"].items()}
        edits.cells(project, rest, steps)  # type: ignore[arg-type]
    for rel, text in texts.items():
        path = own / "packages" / rel
        edits.texts[path] = text.encode("utf-8")
        edits.lines.append(f"{edits.shown(path)}: {'replaced' if path.is_file() else 'written'}")
    _let_rows_go(edits, project, fit.spec)
    _say_what_is_new(edits, project, fit)
    held = estimate.scenario(decl.root, est.name)
    gone: list[Path] = []
    if held.there:  # values of the model that goes: they are in its results still
        edits.let_go(held)
        gone = held.made()
        edits.lines.append(f"{edits.shown(held.path)} taken away: it has values of the model that the project had")
    out: dict[Path, bytes | None] = {**edits.texts, **dict.fromkeys(gone)}
    errors, to = fit.folder / covariance.FILE, est.file.parent / covariance.FILE
    if errors.is_file():
        out[to] = errors.read_bytes()
        edits.lines.append(f"{edits.shown(to)}: how the values move together, for a study to draw them")
    elif to.is_file():
        out[to] = None

    def right() -> None:
        now = Project(ProjectDecl.load(root), build=False)
        check(now, fit.about["packages"], fit.cells, "after", f"{name}: {NOT_THERE}")
        for package, file in _csvs(fit.spec):
            if file in now.declarations.packages[package].changed:
                raise SpecError(f"{name}: `coefficients:` still changes {file.name}; nothing was changed")

    copies = []
    if there is None and state(project, old := estimation_file.results(root, est.name)) == FITTED:
        copies = [(old, estimation_file.results(root, est.name, kept))]
    after = _after(decl, fit)
    return Replacing(out, edits.lines, after, name, kept, right, Path(root), copies)


def _csvs(spec: Specification) -> list[tuple[str, Path]]:
    """(package, path in it) of each CSV of a specification."""
    each = (rel.partition("/") for rel in spec.specs.files if rel.endswith(".csv"))
    return [(package, Path(rel)) for package, _, rel in each]


def _free(est: Estimation, name: str) -> str:
    have, k, out = specifications.names(est), 2, name
    while out in have:
        out, k = f"{name}_{k}", k + 1
    return out


def _one_of(root: str | Path, project: Project, fit: Fit) -> str | None:
    """The specification that the project has as its model already, every value of it, None when it has none of them."""
    for name in specifications.names(fit.est):
        if name == fit.spec.name or not holds(project, estimation_file.results(root, fit.est.name, name)):
            continue
        try:
            mine = fit_of(root, fit.est.name, name)
            texts, rest = mine.files()
            now = {
                rel: project.declarations.packages[rel.partition("/")[0]].find(rel.partition("/")[2]) for rel in texts
            }
            same = all(p is not None and p.read_text(encoding="utf-8") == texts[rel] for rel, p in now.items())
        except ChoicegraphError:
            continue
        if same and rest.is_empty() and set(texts) >= set(fit.spec.specs.files):
            return name
    return None


def _present(project: Project, spec: Specification) -> dict[str, str]:
    """The project's own files that a specification stands for, with the values it uses, as another specification has them."""
    models = [
        f"{package}.{step.label}"
        for package, pkg in project.declarations.packages.items()
        for step in pkg.models
        if f"{package}/{pkg.relative(step.target).as_posix()}" in spec.specs.files
    ]
    texts = specifications.copied(project, models)
    for rel in spec.specs.files:  # a spec that a step reads beside its own: a sample's, a logsum's
        package, _, file = rel.partition("/")
        found = project.declarations.packages[package].find(file)
        if rel not in texts and found is not None and rel.endswith(".yaml"):
            texts[rel] = found.read_text(encoding="utf-8")
    said = {"description": f"The project's model before {spec.name} took its place"}
    head = to_yaml(said)
    return {specifications.FILE: head, **texts}


def _let_rows_go(edits: Edits, project: Project, spec: Specification) -> None:
    """Take the entries of `coefficients:` that are for the CSVs of a specification out of project.yaml, and drop those of
    the projects that this one extends with `null`."""
    decl, mine = edits.decl, set(_csvs(spec))
    top = decl.config.resolve() / "project.yaml"
    touched: dict[tuple[bool, str], set[tuple[str, Path]]] = {}  # (whether it is ours, the model) -> what it changes
    for name, pkg in project.declarations.packages.items():
        for given in coefficient_rows.each_row(decl.changed_rows, decl.with_named(pkg)):
            ours = Path(given.named.by).resolve() == top
            touched.setdefault((ours, given.named.model), set()).add((name, given.file))
    gone = {at for at, files in touched.items() if files & mine}
    for ours, model in sorted(gone):
        if others := sorted(f.name for _, f in touched[ours, model] - mine):
            raise SpecError(
                f"{coefficient_rows.KEY}.{model} {'in project.yaml' if ours else 'of a project that this one extends'} "
                f"changes {', '.join(others)} too, beside the coefficients that {spec.name} replaces: put those rows under "
                f"the model that the file is of, then write {spec.name} to the project"
            )
    if not gone:
        return
    null = {model for ours, model in gone if not ours}
    text = coefficient_rows.let_go(edits.text(top).decode("utf-8"), {model for _, model in gone}, null)
    edits.texts[top] = text.encode("utf-8")
    edits.lines.append(
        f"project.yaml: {coefficient_rows.KEY}: no longer changes {', '.join(sorted({m for _, m in gone}))}: the values "
        f"were for the model that goes"
    )


def _say_what_is_new(edits: Edits, project: Project, fit: Fit) -> None:
    """Name the coefficients that only the specification has where the estimation says what to fit: the project's model has
    them from now on."""
    est, packages = fit.est, fit.about["packages"]
    for model, all_new in fit.about["only_here"].items():
        written = _not_named(fit, model, all_new)
        if not written:
            continue
        file = est.file
        if not any(fit.about["home"].get(m) == model for e in est.parameters for m in e.rows):  # beside its spec
            package, step = project._step(f"{packages[model]}.{model}")
            spec = package.relative(step.target)
            beside = spec.with_name(spec.stem + estimate.SIDECAR)
            file = edits.decl.config.resolve() / "packages" / package.name / beside
            if not file.is_file() and (found := package.find(beside)) is not None:
                edits.texts[file] = found.read_bytes()
        entry = {"rows": {model: [_alone(w) for w in written]}, "group": "each"}
        text = edits.text(file).decode("utf-8")
        edits.texts[file] = _with_entry(text, entry, edits.shown(file)).encode("utf-8")
        edits.lines.append(f"{edits.shown(file)}: fits {estimate._few(written)} of {model} too")


def _not_named(fit: Fit, model: str, written: list[str]) -> list[str]:
    """Those of some cells of a model that no entry of the estimation's file names."""
    package, step = fit.project._step(f"{fit.about['packages'][model]}.{model}")
    assert isinstance(step, ModelStep)
    found = table_of(fit.project, fit.project._compiled(step)[1])
    assert found is not None  # it has the cells
    cells = parameters.Cells(model, found[0])
    homes = {m for m, home in fit.about["home"].items() if home == model}
    patterns = [p for e in fit.est.parameters for m, ps in e.rows.items() if m in homes for p in ps]
    named = {c.written for p in patterns for c in specifications.picked(cells, p)}
    return [w for w in written if w not in named]


def _alone(written: str) -> str | dict[str, str]:
    """The row pattern of one cell alone."""
    if set("?|") & set(written):
        return {"re": f"^{re.escape(written)}$"}
    return written.replace("*", "[*]")


def _with_entry(text: str, entry: dict, where: str) -> str:
    """The text of an estimation with one more entry at the end of `parameters:`, every other line as it is."""
    have = load_yaml(text) or {}
    if entry in (have.get("parameters") or []):
        return text
    root = compose(text)
    pairs = root.value if isinstance(root, yaml.MappingNode) else []
    at = next((v for k, v in pairs if k.value == "parameters"), None)
    lines = text.splitlines()
    said = yaml.safe_dump(entry, default_flow_style=True, sort_keys=False, width=1000, allow_unicode=True).strip()
    if isinstance(at, yaml.SequenceNode) and not at.flow_style:
        last = at.value[-1].end_mark
        end = last.line + (1 if last.column else 0)
        lines.insert(end, f"{' ' * at.start_mark.column}- {said}")
    elif at is None:
        lines += ["parameters:", f"  - {said}"]
    out = "\n".join(lines) + "\n"
    if load_yaml(out) != {**have, "parameters": [*(have.get("parameters") or []), entry]}:
        raise SpecError(
            f"{where}: add `- {said}` under parameters: yourself, then write the specification to the project"
        )
    return out


# ---------------------------------------------------------------- and what it means for the rest
def _after(decl: ProjectDecl, fit: Fit) -> list[str]:
    """What else hangs on the model that changes, a line for each kind."""
    out = []
    if again := reads_it(decl, fit):
        shown = "; ".join(f"{name} ({', '.join(models)})" for name, models in again.items())
        out.append(f"fit again, as they read a logsum of the new model: {shown}")
    if moved := calibrated(decl, fit):
        out.append(
            f"calibrate again, as {'it moves' if len(moved) == 1 else 'they move'} its coefficients: {', '.join(moved)}"
        )
    out += [f"scenario {name} no longer fits the model: {why}" for name, why in broken(decl, fit).items()]
    return out


def reads_it(decl: ProjectDecl, fit: Fit) -> dict[str, list[str]]:
    """The models of each estimation that read a logsum made with the coefficients that change, besides those that were
    fitted with them."""
    files = {(package, file) for package, file in _csvs(fit.spec)}
    done = {m for lot in fit.about["fits"] for m in lot["models"]}
    out: dict[str, list[str]] = {}
    for name in estimation_file.names(decl.chain):
        try:
            est = estimation_file.read(decl.chain, name)
        except ChoicegraphError:
            continue
        for w in est.models:
            try:
                package, step = fit.project._step(w.model)
            except ChoicegraphError:
                continue
            assert isinstance(step, ModelStep)
            inside = {
                (package.name, f)
                for f, _ in estimate._inside_logsums(fit.project._compiled(step)[1], package, fit.project)
            }
            if inside & files and not (name == fit.est.name and step.label in done):
                out.setdefault(name, []).append(step.label)
    return out


def calibrated(decl: ProjectDecl, fit: Fit) -> list[str]:
    """The calibrations that move a coefficient of the models that change."""
    from ..settings import calibration

    changed = {m for m, _ in _models(fit)}
    out = []
    for name in calibration.names(decl.chain):
        try:
            entries = calibration.read(decl.chain, name).parameters
        except ChoicegraphError:
            continue
        if any(m.rpartition(".")[2] in changed for e in entries for m in e.rows):
            out.append(name)
    return out


def _models(fit: Fit) -> list[tuple[str, str]]:
    """(model, package) of the models whose spec or coefficients the specification brings."""
    out = []
    for name, pkg in fit.project.declarations.packages.items():
        mine = {Path(rel.partition("/")[2]) for rel in fit.spec.specs.files if rel.startswith(f"{name}/")}
        for step in pkg.models if mine else ():
            if pkg.relative(step.target) in mine or estimate._file_of(pkg, step) in mine:
                out.append((step.label, name))
    return out


def broken(decl: ProjectDecl, fit: Fit) -> dict[str, str]:
    """The scenarios that would not load over the new model, and why: they change a coefficient that it hasn't."""
    below = fit.spec.over(decl).scenario
    assert below is not None
    out = {}
    for name in scenarios.names(decl.chain):
        if name == estimate.scenario(decl.root, fit.est.name).path.stem:
            continue  # it goes, with the model that it is of
        try:
            one = ProjectDecl.load(decl.root, scenario=name)
            for package in one.packages:
                one.load_package(package)
        except (ChoicegraphError, OSError):
            continue  # it doesn't load now either
        try:
            _over(one, below)
        except (ChoicegraphError, OSError) as exc:
            out[name] = str(exc)
    return out


def _over(decl: ProjectDecl, below: Scenario) -> None:
    from dataclasses import replace

    assert decl.scenario is not None
    both = replace(decl, scenario=replace(decl.scenario, layers=(*below.layers, *decl.scenario.layers)))
    for package in both.packages:
        both.load_package(package)
