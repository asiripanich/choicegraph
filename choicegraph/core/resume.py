"""What a checkpoint must still match for a run to carry on from it.

A checkpoint (a project saved with run_until(save=...)) is the tables as the steps before it left
them. Carrying on from it is only the same run if what those steps read is as it was: change a
spec or a coefficient CSV that a step already run used, and the saved tables are no longer what
the project would make. So a checkpoint records, for each step it holds the result of, a hash of
the files that step read, and a resume refuses a change to one, naming the file and the step.
Steps still to run are free to change: editing downstream specs and carrying on is the use of it.

Recorded for a model step: its spec, the coefficient CSV of it and of every model it reads (logsums:,
sample:), and the Python modules it names (prepare: python, then:). For a python step: its module.
Recorded apart, in state.declared: each package's entities.yaml. Not recorded: the input data; changed
skims are warned about when the state is read (core.state).

    run.json state.reads    {"<package>:<step label>": {"<file>": "<sha256>"}}  (every step the run ran)
    run.json state.declared {"<entities.yaml>": "<sha256>"}  (not checked on resume; read by status)
    run.json state.steps    the run order up to the stop and the labels of the steps run in its package
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import TYPE_CHECKING

from ..spec import SpecError
from .choice import EntityChoice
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
    elif step.kind == "python":
        module(step.target)
    module(step.options.get("then"))
    return list(files)


def _steps_run(project: Project) -> list[tuple[str, StepDecl]]:
    """(package, step) for every step the project has run before its stop, each once.
    A project that is not stopped (a finished run) has run every step of the packages it ran."""
    state = project._upto
    order = project.run_order()
    if state is None:
        return [
            (name, step) for name in order if name in project._ran for step in project.declarations.packages[name].steps
        ]
    k, at, _ = state
    seen: dict[tuple[str, str], tuple[str, StepDecl]] = {}
    for j, name in enumerate(order[: k + 1]):
        steps = project.declarations.packages[name].steps
        for step in steps[: at if j == k else len(steps)]:
            seen.setdefault((name, step.label), (name, step))
    return list(seen.values())


def record(project: Project) -> dict:
    """What a checkpoint keeps of the files its steps read (see the module's note)."""
    order = project.run_order()
    state = project._upto
    reads = {}
    for name, step in _steps_run(project):
        reads[f"{name}:{step.label}"] = {_shown(project, p): _digest(p) for p in reads_of(project, step) if p.exists()}
    declared = {}
    for name in order:
        path = project.declarations.packages[name].find("entities.yaml")
        if path:
            declared[_shown(project, Path(path).resolve())] = _digest(Path(path))
    if state is None:  # a finished run: every step of the packages it ran
        ran = [n for n in order if n in project._ran]
        if not ran:
            return {}
        labels = [s.label for s in project.declarations.packages[ran[-1]].steps]
        return {
            "reads": reads,
            "declared": declared,
            "steps": {"order": order[: order.index(ran[-1]) + 1], "package": labels},
        }
    k, at, _ = state
    labels = [s.label for s in project.declarations.packages[order[k]].steps[:at]]
    return {"reads": reads, "declared": declared, "steps": {"order": order[: k + 1], "package": labels}}


def _shown(project: Project, path: Path) -> str:
    """A file as the messages and the record name it: relative to the project folder when it is in it."""
    try:
        return str(path.relative_to(project.decl.config.resolve()))
    except ValueError:
        return str(path)


def check(project: Project, saved: dict, folder: Path) -> None:
    """Refuse to carry on when what a saved step read has changed, or the steps before the stop
    are not those the checkpoint holds. Raises SpecError naming each file and step."""
    if not saved or "steps" not in saved:  # a checkpoint from before these were recorded
        return
    order = list(saved["steps"]["order"])
    now = project.run_order()
    if now[: len(order)] != order:
        raise SpecError(
            f"cannot resume {folder}: the run order changed; it was {order} and is {now[: len(order)]}. "
            "Run from the start, or put the run order back"
        )
    pkg = project.declarations.packages[order[-1]]
    first = [s.label for s in pkg.steps[: len(saved["steps"]["package"])]]
    if first != saved["steps"]["package"]:
        raise SpecError(
            f"cannot resume {folder}: the steps of {pkg.name} before the checkpoint were "
            f"{saved['steps']['package']} and are {first}. Run from an earlier checkpoint, or put them back"
        )
    problems: dict[str, list[tuple[str, str]]] = {}
    for step_key, files in saved["reads"].items():
        for shown, digest in files.items():
            path = Path(shown) if Path(shown).is_absolute() else project.decl.config.resolve() / shown
            if not path.exists():
                problems.setdefault(shown, []).append((step_key, "is gone"))
            elif _digest(path) != digest:
                problems.setdefault(shown, []).append((step_key, "changed"))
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
