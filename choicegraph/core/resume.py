"""What a checkpoint must still match for a run to carry on from it.

A checkpoint (a project saved with run_until(save=...)) is the tables as the steps before it left
them. Carrying on from it is only the same run if what those steps read is as it was: change a
spec or a coefficient CSV that a step already run used, and the saved tables are no longer what
the project would make. So a checkpoint records, for each step it holds the result of, a hash of
the files that step read, and a resume refuses a change to one, naming the file and the step.
Steps still to run are free to change: editing downstream specs and carrying on is the use of it.

Recorded for every step that package.yaml lists by name: models/<step>.yaml. For a model step: its spec, the coefficient CSV of it and of every model it reads (logsums:,
sample:), and the Python modules it names (prepare: python, then:). For a python step: its module.
Recorded apart, in state.declared: each package's entities.yaml. Not recorded: the input data; changed
skims are warned about when the state is read (core.state).

Constants (constants.yaml, c.name) are recorded by value, not by file: for each step the constants its models read
(a hash of each), and apart the constants the tables' formulas read (entities.yaml derived columns and checks),
which every step may depend on. So an edit to a constant marks only the steps that read it.

    run.json state.reads    {"<package>:<step label>": {"<file>": "<sha256>"}}  (every step the run ran)
    run.json state.declared {"<entities.yaml>": "<sha256>"}  (not checked on resume; read by status)
    run.json state.constants {"steps": {"<package>:<step label>": {"<name>": "<sha256>"}}, "declared": {"<name>": "<sha256>"}}
    run.json state.plan     the run plan: the step ids (package:label) in order, and each loop's first and last step
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import TYPE_CHECKING

from ..spec import CONSTANT_PREFIX, ChoiceModel, SpecError, is_constant_name
from . import expr as cexpr
from .choice import EntityChoice
from . import runplan
from .decl import StepDecl

if TYPE_CHECKING:
    from .project import Project


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def reads_of(project: Project, step: StepDecl) -> list[Path]:
    """The files a step read to be what it is, as absolute paths."""
    pkg = project.declarations.packages[step.package]
    files: dict[Path, None] = {}

    def add(path) -> None:
        if path:
            files[Path(path).resolve()] = None

    def module(dotted: str | None) -> None:
        mod = (dotted or "").rpartition(".")[0]
        found = pkg.find(f"{mod}.py") if mod else None
        add(found)

    if step.kind == "model":
        add(step.target)
        model, compiled = project.compiled(step)
        spec = model.spec if isinstance(model, EntityChoice) else model
        specs = model.specs() if hasattr(model, "specs") else [spec]
        for s in specs:
            add(getattr(s, "coefficients", None))
            for path in (getattr(s, "logsums", None) or {}).values():
                add(path)
            sample, prepare = getattr(s, "sample", None), getattr(s, "prepare", None)
            if sample is not None:
                add(sample.spec)
            if prepare is not None:
                module(prepare.python)
        for sub in getattr(compiled, "submodels", {}).values():
            add(sub.spec.coefficients)
        scenario = getattr(project.decl, "scenario", None)
        if scenario is not None and step.label in scenario.coefficients:  # the rows the scenario changes
            add(scenario.coefficients[step.label])
    elif step.kind == "python":
        module(step.target)
    module(step.options.get("then"))
    if step.folder:  # listed by name: its settings are in its own file
        add(step.file)
    return list(files)


def constants_of(project: Project, step: StepDecl) -> dict[str, str]:
    """The constants a model step reads, {name: a hash of its value}: those of its specs and of the models it
    reads (logsums:, sample:), and of its formulas (prepare:, filters)."""
    if step.kind != "model":
        return {}
    model, compiled = project.compiled(step)
    names: set[str] = set()
    formulas: list[str] = (
        [f for f in (model.chooser_filter, model.alt_filter) if f] if isinstance(model, EntityChoice) else []
    )
    specs = model.specs() if hasattr(model, "specs") else [model.spec if isinstance(model, EntityChoice) else model]
    for spec in [*specs, *(c.spec for c in getattr(compiled, "submodels", {}).values())]:
        if not isinstance(spec, ChoiceModel):  # an extension's own spec (a joint model's) holds its parts' specs
            continue
        names |= {n[len(CONSTANT_PREFIX) :] for n in spec.parameter_names() if is_constant_name(n)}
        if spec.prepare is not None:
            formulas += [str(src) for src in spec.prepare.derived.values()]
    for src in formulas:
        if src:
            names |= cexpr.constants_read(cexpr.parse(src))
    have = project.decl.constants
    return {n: have.digest(n) for n in sorted(names) if n in have}


def declared_constants(project: Project) -> dict[str, str]:
    """The constants the tables' formulas read (entities.yaml derived columns and checks), {name: hash}."""
    names: set[str] = set()
    for entity in project.declarations.entities.values():
        for src in [*entity.derived.values(), *(c.that for c in entity.checks)]:
            names |= cexpr.constants_read(cexpr.parse(src))
    have = project.decl.constants
    return {n: have.digest(n) for n in sorted(names) if n in have}


def constants_changed(saved: dict[str, str], now: dict[str, str]) -> str:
    """`c.name` of the first constant whose value is not the one a step ran with, or a constant it read that the
    project no longer has; empty when none."""
    for name, digest in saved.items():
        if now.get(name) != digest:
            return f"{CONSTANT_PREFIX}{name}"
    return ""


def _steps_run(project: Project) -> list[tuple[str, StepDecl]]:
    """(package, step) for every step the project has run before its stop, each once.
    A project that is not stopped (a finished run) has run every step of the packages it ran."""
    state = project._upto
    plan = project.plan
    packages = project.declarations.packages
    if state is None:
        return [(name, packages[name].steps[i]) for name, i in plan.steps if name in project._ran]
    seen: dict[tuple[str, str], tuple[str, StepDecl]] = {}
    for name, i in plan.steps[: state[0]]:
        step = packages[name].steps[i]
        seen.setdefault((name, step.label), (name, step))
    return list(seen.values())


def record(project: Project) -> dict:
    """What a checkpoint keeps of the files its steps read (see the module's note)."""
    reads, read_constants = {}, {}
    for name, step in _steps_run(project):
        reads[f"{name}:{step.label}"] = {_shown(project, p): _digest(p) for p in reads_of(project, step) if p.exists()}
        read_constants[f"{name}:{step.label}"] = constants_of(project, step)
    declared = {}
    for name in project.declarations.packages:
        for path in project.declarations.packages[name].entity_files():
            declared[_shown(project, Path(path).resolve())] = _digest(Path(path))
    if project._upto is None and not any(name in project._ran for name in project.plan.packages):
        return {}  # nothing has run
    return {
        "reads": reads,
        "declared": declared,
        "constants": {"steps": read_constants, "declared": declared_constants(project)},
        "plan": runplan.saved(project.declarations, project.plan),
    }


def _shown(project: Project, path: Path) -> str:
    """A file as the messages and the record name it: relative to the project folder when it is in it. A coefficients
    file with rows changed by project.yaml's coefficients: is named as the package file it stands for, which it is in a
    saved run's config/."""
    for pkg in project.declarations.packages.values():
        for rel, file in pkg.changed.items():
            if file == path:
                return f"packages/{pkg.name}/{rel.as_posix()}"
    try:
        return str(path.relative_to(project.decl.config.resolve()))
    except ValueError:
        return str(path)


def check(project: Project, saved: dict, folder: Path) -> None:
    """Refuse to carry on when what a saved step read has changed, or the steps before the stop
    are not those the checkpoint holds. Raises SpecError naming each file and step."""
    if not saved or "plan" not in saved:
        raise SpecError(f"cannot resume {folder}: it was saved before runs recorded their plan; run it again")
    upto = project._upto[0] if project._upto is not None else len(project.plan)
    why = runplan.compare(saved["plan"], runplan.saved(project.declarations, project.plan), upto)
    if why:
        raise SpecError(
            f"cannot resume {folder}: the steps before the checkpoint changed: {why}. "
            "Run from the start, or put the steps back"
        )
    problems: dict[str, list[tuple[str, str]]] = {}
    changed_rows = {_shown(project, f): f for p in project.declarations.packages.values() for f in p.changed.values()}
    for step_key, files in saved["reads"].items():
        for shown, digest in files.items():
            path = changed_rows.get(shown) or (
                Path(shown) if Path(shown).is_absolute() else project.decl.config.resolve() / shown
            )
            if not path.exists():
                problems.setdefault(shown, []).append((step_key, "is gone"))
            elif _digest(path) != digest:
                problems.setdefault(shown, []).append((step_key, "changed"))
    for step_key, was in (saved.get("constants") or {}).get("steps", {}).items() if not problems else ():
        # (only when the files are as they were: a changed file may no longer compile)
        package, _, label = step_key.partition(":")
        pkg = project.declarations.packages.get(package)
        step = next((s for s in pkg.steps if s.label == label), None) if pkg is not None else None
        changed = "" if step is None else constants_changed(was, constants_of(project, step))
        if changed:
            problems.setdefault(f"constants.yaml {changed}", []).append((step_key, "changed"))
    if problems:
        lines = []
        for shown, hits in problems.items():
            what = hits[0][1]
            steps = ", ".join(k.replace(":", ".") for k, _ in hits[:3])
            more = f" and {len(hits) - 3} more" if len(hits) > 3 else ""
            lines.append(f"{shown} {what}, read by {steps}{more}")
        raise SpecError(
            f"cannot resume {folder}: what steps the checkpoint already ran read has changed:\n  "
            + "\n  ".join(lines)
            + "\nRun from an earlier checkpoint, or put the file back. Files only later steps read may change."
        )
