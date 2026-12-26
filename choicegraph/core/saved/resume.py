"""What a checkpoint must still match for a run to carry on from it.

A checkpoint (a project saved with run_until(save=...)) is the tables as the steps before it left
them. Carrying on from it is only the same run if what those steps read is as it was: change a
spec or a coefficient CSV that a step already run used, and the saved tables are no longer what
the project would make. So a checkpoint records, for each step it holds the result of, a hash of
the files that step read, and a resume refuses a change to one, naming the file and the step.
Steps still to run are free to change: editing downstream specs and carrying on is the use of it.

A step's files are hashed as the step runs (`note`), not when the run is saved: a file edited in between is not what the
saved results are made of.

Recorded for every step that package.yaml lists by name: models/<step>.yaml. For a model step: its spec, every spec that
one names (its logsums, its sample, the models of its members) and the files they name (coefficients, a table of
probabilities or of alternatives), and the Python modules it names (prepare: python, then:). For a python step: its
module. For every step: the files its settings name, and a hash of the settings, which project.yaml's steps: may change.
Recorded apart: in state.project the settings of the whole run (seed, method, options, inputs:, skims:), and in
state.declared each package's entities.yaml. Not recorded: what is in the input data. A skim store that is not the one
the run read is warned about, and so are the skim versions a run wrote that are gone or differ (core.saved.state).

Constants (constants.yaml, c.name) are recorded by value, not by file: for each step the constants its models read
(a hash of each), and apart the constants the tables' formulas read (entities.yaml derived columns and checks),
which every step may depend on. So an edit to a constant marks only the steps that read it.

    run.json state.reads    {"<package>.<step label>": {"<file>": "<sha256>"}}  (every step the run ran)
    run.json state.settings {"<package>.<step label>": "<sha256>"}
    run.json state.project  {"<setting>": "<value>", or null when the command gave it (--seed, --option)}
    run.json state.declared {"<entities.yaml>": "<sha256>"}  (not checked on resume; read by status)
    run.json state.constants {"steps": {"<package>.<step label>": {"<name>": "<sha256>"}}, "declared": {"<name>": "<sha256>"}}
    run.json state.plan     the run plan: the step ids (package.label) in order, and each loop's first and last step

Two more are read by `compare` and `study` alone, which put two runs side by side:

    run.json state.changed    ["<package>/<coefficients file>"]: those whose rows the run's scenario changes
    run.json state.summaries  "<sha256>" of what the summaries say, and of the Python of those that are functions
"""

from __future__ import annotations

import hashlib
import warnings
from collections.abc import Collection, Iterable
from dataclasses import asdict, replace
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from ...errors import SpecError
from ...spec_tree import CONSTANT_PREFIX
from ..choices.skip import OPTION as SKIP_OPTION
from ..packages import runplan
from ..packages.decl import StepDecl
from ..settings.options import KERNELS_OPTION, MARGIN_OPTION, REASONS_OPTION, STATE_OPTION
from ..tables import expr as cexpr
from ..world.catalog import INPUTS_OPTION, SKIMS_OPTION

if TYPE_CHECKING:
    from ..choices.models import Models
    from ..packages.decl import PackageDecl
    from ..project import Project
    from ..settings.project_decl import ProjectDecl


NOT_SET, HASH = "not set", "sha256 "
CHANGED, GONE, NEW = "changed", "is gone", "is new"  # what files_changed says of a file


def sha256_of(path: Path) -> str:
    """The hash of a file, whatever its line ends: git gives the files of a project other ones on Windows."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def declared_constants(models: Models) -> dict[str, str]:
    """The constants the tables' formulas read (entities.yaml derived columns and checks), {name: hash}."""
    names: set[str] = set()
    for entity in models.declarations.entities.values():
        for src in [*entity.derived.values(), *(c.that for c in entity.checks)]:
            names |= cexpr.constants_read(cexpr.parse(src))
    have = models.decl.constants
    return {n: have.digest(n) for n in sorted(names) if n in have}


def settings_of(decl: ProjectDecl, given: Collection[str] = ()) -> dict[str, str | None]:
    """The settings that decide a whole run, as the project's files give them (project.yaml, local.yaml, the scenario).
    `given`: those that the command gave instead (--seed, --option), None here: the run keeps them. Left out is where
    this machine has the files and what a run keeps. What is long, and the Python that reads the data in, is a hash."""
    machine = {INPUTS_OPTION, SKIMS_OPTION, KERNELS_OPTION, REASONS_OPTION, STATE_OPTION, MARGIN_OPTION}
    out: dict[str, str | None] = {"method": decl.method, "seed": str(decl.seed), "data": str(decl.data)}
    out[SKIP_OPTION] = str(decl.skip_failed_households)
    out |= {k: str(v) for k, v in decl.options.items() if k not in machine}
    out |= {k: None for k in given if k not in machine}
    out |= {f"inputs: {table}": _hash(str(asdict(entry)).encode()) for table, entry in decl.inputs.items()}
    for code in filter(None, (decl.data, *(entry.python for entry in decl.inputs.values()))):
        path = decl.adapter_root(code) / code.partition(":")[0]
        if path.is_file():
            out[path.name] = f"{HASH}{sha256_of(path)}"
    out |= {"skims: times:": str(decl.scaling)} if decl.scaling is not None else {}
    return {**out, "skims:": _hash(str(decl.skims).encode())}


def _hash(content: bytes) -> str:
    return f"{HASH}{hashlib.sha256(content).hexdigest()}"


def settings_changed(saved: dict[str, str | None] | None, decl: ProjectDecl) -> list[str]:
    """What the project's files say otherwise now for a whole run, in words, as `seed 0, now 7`. saved: None for a run
    from before these were kept."""
    if saved is None:
        return []
    now = settings_of(decl)
    out = []
    for k in {**saved, **now}:
        was = saved.get(k, NOT_SET)
        if was is not None and was != now.get(k, NOT_SET):  # None: the command gave it
            hashed = HASH in f"{was}{now.get(k)}"
            out.append(k if hashed else f"{k} {was}, now {now.get(k, NOT_SET)}")
    return out


def constants_changed(saved: dict[str, str], now: dict[str, str]) -> str:
    """`c.name` of the first constant whose value is not the one a step ran with, or a constant it read that the
    project no longer has; empty when none."""
    for name, digest in saved.items():
        if now.get(name) != digest:
            return f"{CONSTANT_PREFIX}{name}"
    return ""


def files_changed(saved: dict[str, str], now: dict[str, str]) -> tuple[str, str]:
    """The first file, as it is named now, that is not what a step ran with, and what happened to it: CHANGED, GONE or
    NEW; two empty strings when the files are the same. A file that is read from another folder now, as after
    `choicegraph copy`, is compared with the one of its name that the step no longer reads."""
    new = [f for f in now if f not in saved]
    for f, digest in saved.items():
        at = f
        if f not in now:
            moved = [g for g in new if Path(g).name == Path(f).name]
            if not moved:
                return f, GONE
            at = min(moved, key=lambda g: now[g] != digest)  # the one with the same content first
            new.remove(at)
        if now[at] != digest:
            return at, CHANGED
    return (new[0], NEW) if new else ("", "")


class Made(NamedTuple):
    """What a step is made of, by hash."""

    reads: dict[str, str]  # its files
    settings: str
    constants: dict[str, str]


def made_of(models: Models, step: StepDecl) -> Made:
    """What the step is made of as its files are now."""
    reads = {shown_as(models, p): sha256_of(p) for p in step.files(models) if p.exists()}
    return Made(reads, step.settings(), step.constants(models))


def note(project: Project, step: StepDecl) -> None:
    """Keep what the step is made of when it first runs, for every save after it (`record`)."""
    key = f"{step.package}.{step.label}"
    if key in project._made:
        return
    made = made_of(project._models, step)
    for before in project._made.values():  # a package keeps the Python file it read first (PackageDecl.module)
        made.reads.update({f: was for f, was in before.reads.items() if f in made.reads and f.endswith(".py")})
    project._made[key] = made


def noted(saved: dict) -> dict[str, Made]:
    """What `note` kept of the steps of a saved run."""
    settings, constants = saved.get("settings", {}), saved.get("constants", {}).get("steps", {})
    return {k: Made(files, settings.get(k, ""), constants.get(k, {})) for k, files in saved.get("reads", {}).items()}


def declared_files(models: Models) -> dict[str, str]:
    """Each package's entities.yaml files, {file: hash}."""
    files = [Path(f) for pkg in models.declarations.packages.values() for f in pkg.entity_files()]
    return {shown_as(models, f.resolve()): sha256_of(f) for f in files}


def _steps_run(project: Project) -> list[str]:
    """Every step the project has run before its stop, as "<package>.<label>".
    A project that is not stopped (a finished run) has run every step of the packages it ran."""
    packages = project.declarations.packages
    if project._upto is None:
        steps = [(name, i) for name, i in project.plan.steps if name in project._ran]
    else:
        steps = project.plan.steps[: project._upto[0]]
    return [f"{name}.{packages[name].steps[i].label}" for name, i in steps]


def record(project: Project) -> dict:
    """What a checkpoint keeps of the files its steps read (see the module's note)."""
    if project._upto is None and not any(name in project._ran for name in project.plan.packages):
        return {}  # nothing has run
    made = {key: project._made[key] for key in _steps_run(project) if key in project._made}
    return {
        "reads": {key: m.reads for key, m in made.items()},
        "settings": {key: m.settings for key, m in made.items()},
        "project": project.settings,
        "declared": project._declared,
        "constants": {
            "steps": {key: m.constants for key, m in made.items()},
            "declared": declared_constants(project._models),
        },
        "plan": runplan.saved(project.declarations, project.plan),
        "changed": _changed_by_scenario(project),
        "summaries": summaries_digest(project.declarations.packages.values()),
    }


def _changed_by_scenario(project: Project) -> list[str]:
    """The coefficients files whose rows the scenario changes, one of another model too when it changes its logsum."""
    decl = project.decl
    if decl.scenario is None or not decl.scenario.coefficients:
        return []
    out = []
    for name, pkg in project.declarations.packages.items():
        own = replace(decl, scenario=None).load_package(name).changed
        out += [f"{name}/{rel.as_posix()}" for rel, file in pkg.changed.items() if own.get(rel) != file]
    return out


def summaries_digest(packages: Iterable[PackageDecl]) -> str:
    """What the packages' summaries say, and the Python files of those that are functions: `choicegraph status` tells what
    changes a choice, and a summary changes none."""
    said = hashlib.sha256()
    for pkg in packages:
        for summary in pkg.summaries.values():
            said.update(repr(summary).encode())
            if summary.function is not None:
                file = pkg.find(f"{summary.function.rpartition('.')[0]}.py")
                said.update(b"" if file is None else file.read_bytes())
    return said.hexdigest()[:12]


def shown_as(models: Models, path: Path) -> str:
    """A file as the messages and the record name it: relative to the project folder when it is in it. A coefficients
    file with rows changed by project.yaml's coefficients: is named as the package file it stands for, which it is in a
    saved run's config/."""
    for pkg in models.declarations.packages.values():
        for rel, file in pkg.changed.items():
            if file == path:
                return f"packages/{pkg.name}/{rel.as_posix()}"
    try:
        return path.relative_to(models.decl.config.resolve()).as_posix()
    except ValueError:
        return str(path)


def check(project: Project, saved: dict, folder: Path) -> None:
    """Refuse to carry on when what a saved step read has changed, or the steps before the stop
    are not those the checkpoint holds. Raises SpecError naming each file and step; other skims are a warning."""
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
    models = project._models
    changed_rows = {shown_as(models, f): f for p in project.declarations.packages.values() for f in p.changed.values()}
    for step_key, files in saved["reads"].items():
        for shown, digest in files.items():
            path = changed_rows.get(shown) or (
                Path(shown) if Path(shown).is_absolute() else project.decl.config.resolve() / shown
            )
            if not path.exists():
                problems.setdefault(shown, []).append((step_key, GONE))
            elif sha256_of(path) != digest:
                problems.setdefault(shown, []).append((step_key, CHANGED))
    constants = (saved.get("constants") or {}).get("steps", {})
    for step_key, files in saved["reads"].items() if not problems else ():
        # (only when the files are as they were: a changed file may no longer compile)
        package, _, label = step_key.partition(".")
        pkg = project.declarations.packages.get(package)
        step = next((s for s in pkg.steps if s.label == label), None) if pkg is not None else None
        if step is None:
            continue
        # the files are as they were, but the step may read others now: the project's own copy, or changed rows
        now = made_of(models, step)
        shown, what = files_changed(files, now.reads)
        if what:
            problems.setdefault(shown, []).append((step_key, what))
        changed = constants_changed(constants.get(step_key, {}), now.constants)
        if changed:
            problems.setdefault(f"constants.yaml {changed}", []).append((step_key, CHANGED))
        if not what and saved.get("settings", {}).get(step_key, now.settings) != now.settings:
            problems.setdefault(f"steps: {step.label} (its settings)", []).append((step_key, CHANGED))
    scenario = project.decl.scenario.ref if project.decl.scenario else None
    now_decl = type(project.decl).load(project.decl.root, project.decl.config, project.decl.flow, scenario)
    settings = settings_changed(saved.get("project"), now_decl)  # (project.decl has the checkpoint's own seed)
    if problems or settings:
        lines = [f"for the whole run: {told}" for told in settings]
        for shown, hits in problems.items():
            what = hits[0][1]
            steps = ", ".join(k for k, _ in hits[:3])
            more = f" and {len(hits) - 3} more" if len(hits) > 3 else ""
            lines.append(f"{shown} {what}, read by {steps}{more}")
        raise SpecError(
            f"cannot resume {folder}: what steps the checkpoint already ran read has changed:\n  "
            + "\n  ".join(lines)
            + "\nRun from an earlier checkpoint, or put it back. Files only later steps read may change."
        )
    if saved.get("skims") not in (None, project.world.skim_catalog.digest()):
        warnings.warn(
            f"{folder}: the skim store is not the one that the steps before the checkpoint read (it was changed or made "
            "again), so the steps after it may read other skims",
            stacklevel=4,  # who called resume
        )
