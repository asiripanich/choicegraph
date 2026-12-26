"""What an edit made stale in a saved run: `choicegraph status RUN`.

A run records, for every step it ran, a hash of the files the step read (core.saved.resume, run.json
state.reads). Status hashes those files again, without loading any data, and marks a step stale when

    - one of its own files changed, appeared or is gone (its spec, any file that one names, a Python module); a copy
      with the same content in the project's own folder is no change,
    - its settings changed (project.yaml's steps: may change them),
    - a setting of the whole run changed (seed, method, sample, an option, inputs:, the Python that reads the data in,
      skims:) and the command had not given another (--seed, --option),
    - its package's entities.yaml changed,
    - a constant it reads changed (constants.yaml, c.name; the run kept each step's constants by value),
    - it is new, or
    - a step it depends on is stale (the columns that pass between steps, core.packages.depends).

A step in a loop that is stale makes the whole loop stale, since the iterations feed each other.
Not hashed: the input data and the skims, so a change to them is not seen. A run that another version of choicegraph
made is not stale for that, and the text says so.

    stale = status("runs/base")        # a list of Stale, in run order
    for s in stale: print(s.step, s.reason)
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..errors import SpecError
from ..machine.memory import no_garbage_collection
from .choices.models import Models
from .packages.decl import StepDecl
from .packages.depends import Dependency, node_id
from .packages.runplan import RunPlan, first_change, make_run_plan, saved as saved_plan, step_id
from .reporting.colour import mark
from .saved import resume, runs
from .saved.checkpoints import checkpoints_of


@dataclass
class Stale:
    package: str
    step: str  # the step's label
    reason: str  # "spec changed: x.yaml", "after <step>", ...
    own: bool  # its own files changed, not only something it depends on

    def to_json(self) -> dict:
        return {"step": f"{self.package}.{self.step}", "reason": self.reason, "own": self.own}


@dataclass
class Status:
    run: str
    project: str
    steps: int  # steps the run ran or the project has now
    stale: list[Stale]
    gone: list[str]  # steps the run ran that the project no longer has
    order: list[tuple[str, str]] = field(default_factory=list)  # (package, label) of every step now, in run order
    made_with: str = ""  # the version of choicegraph that made the run
    checkpoint: str = ""  # of a run that did not finish: the checkpoint of it that is compared, its latest

    def to_json(self) -> dict:
        out = {**asdict(self), "stale": [s.to_json() for s in self.stale]}
        del out["order"]
        return out


@no_garbage_collection()  # it keeps nearly all it makes: the models of the lint and its own
def status(
    run: str | Path, project: str | Path | None = None, flow: str | None = None, scenario: str | Path | None = None
) -> Status:
    """Compare a saved run with the project as it is now. flow: the flow of run: to compare with (None: the flow
    the run ran, so an edit that moves a stage to another flow shows as a changed run order). scenario: the
    scenario to compare with (None: the one the run ran, if any; of a file given by its path, that file, or the run's own
    copy once it is gone)."""
    from .lint.graph import describe
    from .settings.project_decl import ProjectDecl

    folder = Path(run)
    meta = runs.read(folder)
    kept = meta  # the run.json that says what ran
    saved = meta.get("state") or {}
    from_checkpoint = ""
    if "reads" not in saved:  # it is written as a run ends well, and with each checkpoint on the way
        made = checkpoints_of(folder)
        if not made:
            state = {"failed": "failed", "running": "is still going"}.get(runs.status(meta) or "", "was stopped")
            raise SpecError(
                f"{folder}: this run {state} and has no checkpoint, so it kept no record of what its steps read. "
                "Run the project again (--checkpoint all keeps a checkpoint after each step)"
            )
        from_checkpoint = made[-1][0].name
        kept = runs.read(made[-1][0])
        saved = kept["state"]
    root = Path(project) if project else runs.project_of(folder, meta)
    packages = list(kept["packages"])
    flow = flow or kept.get("flow")  # a run from before flows ran the first one
    scenario = scenario or runs.scenario_of(folder, meta, root)
    decl = ProjectDecl.load(root, None, flow, scenario)
    models = Models(decl, decl.declarations(packages))
    graph = describe(root, packages, flow=flow, scenario=scenario)

    declared = models.declarations.packages
    steps = {node_id(name, i): step for name in packages for i, step in enumerate(declared[name].steps)}
    own = _own_changes(saved, models, steps)
    plan = make_run_plan(models.declarations, decl.run, packages, packages=decl.packages)
    was = saved.get("plan")
    parts_at = first_change(was, saved_plan(models.declarations, plan)) if was else None
    stale = _spread(own, steps, plan, parts_at, graph.depends)

    now = {step_id(step) for step in steps.values()}
    where = {node_id(*at): k for k, at in enumerate(plan.steps)}
    order = sorted(steps, key=lambda sid: where.get(sid, len(where)))  # the plan's steps, then any the run leaves out
    return Status(
        str(folder),
        str(root),
        len(steps),
        [Stale(steps[sid].package, steps[sid].label, *stale[sid]) for sid in order if sid in stale],
        sorted(key for key in saved["reads"] if key not in now),
        [(steps[sid].package, steps[sid].label) for sid in order],
        str(meta.get("choicegraph") or ""),
        from_checkpoint,
    )


def _own_changes(saved: dict, models: Models, steps: dict[str, StepDecl]) -> dict[str, str]:
    """{node id: why} of the steps that are no longer what they were when they ran. saved: what the run kept of them
    (core.saved.resume)."""
    root = models.decl.root.resolve()
    whole = resume.settings_changed(saved.get("project"), models.decl)
    edited = [root / f for f, digest in (saved.get("declared") or {}).items() if _digest(root / f) != digest]
    planned = (saved.get("plan") or {}).get("steps", ())  # the whole run's, also of a checkpoint
    kept = saved.get("constants") or {}  # the constants each step read, by value (a run from before this has none)
    of_tables = resume.constants_changed(kept.get("declared") or {}, resume.declared_constants(models)) if kept else ""

    def why(step: StepDecl) -> str:
        key = step_id(step)
        if key not in saved["reads"]:
            return "did not run" if key in planned else "new step"
        if whole:
            return f"changed for the whole run: {'; '.join(whole)}"
        roots = [r.resolve() for r in models.declarations.packages[step.package].roots]
        for path in edited:
            if any(path.resolve().is_relative_to(r) for r in roots):
                return f"declarations changed: {path.name}"
        if of_tables:  # a formula of a table reads it, so any step may
            return f"constant changed: {of_tables}"
        made = resume.made_of(models, step)
        if diff := _diff(saved["reads"][key], made.reads):
            return diff
        if changed := resume.constants_changed(kept.get("steps", {}).get(key, {}), made.constants):
            return f"constant changed: {changed}"
        settings = (saved.get("settings") or {}).get(key, made.settings)
        return "settings changed" if settings != made.settings else ""

    return {sid: reason for sid, step in steps.items() if (reason := why(step))}


def _spread(
    own: dict[str, str], steps: dict[str, StepDecl], plan: RunPlan, parts_at: int | None, depends: list[Dependency]
) -> dict[str, tuple[str, bool]]:
    """{node id: (why, whether for a change of its own)} of every stale step: those of `own`, those from where the run
    order parts from the saved one (`parts_at`), and all that these make stale."""
    stale = {sid: (why, True) for sid, why in own.items()}
    order = [node_id(*at) for at in plan.steps]
    if parts_at is not None and parts_at < len(order):
        first, *rest = order[parts_at:]
        stale.setdefault(first, ("run order changed here", True))
        for sid in rest:  # what they read now comes from other steps, or the loop around them is another
            stale.setdefault(sid, (f"after {steps[first].label}, where the run order changed", False))
    loops = [order[lp.first : lp.last + 1] for lp in plan.loops]
    known = -1
    while known != len(stale):  # until nothing is added
        known = len(stale)
        for loop in loops:
            hit = next((sid for sid in loop if sid in stale), None)
            if hit is not None:
                for sid in loop:
                    stale.setdefault(sid, (f"in the loop with {steps[hit].label}", False))
        for d in depends:
            if d.src in stale and d.dst in steps:
                stale.setdefault(d.dst, (f"after {steps[d.src].label}", False))
    return stale


def _digest(path: Path) -> str | None:
    return resume.sha256_of(path) if path.exists() else None


def _diff(saved: dict[str, str], now: dict[str, str]) -> str:
    """Why a step's files are not those it ran with; empty when they are."""
    f, what = resume.files_changed(saved, now)
    if what != resume.CHANGED:
        return f"{'file gone' if what == resume.GONE else 'new file read'}: {Path(f).name}" if what else ""
    kind = "spec" if f.endswith((".yaml", ".yml")) else "coefficients" if f.endswith(".csv") else "code"
    return f"{kind} changed: {Path(f).name}"


def format_text(s: Status) -> str:
    """What `choicegraph status` prints, with marks (core.reporting.colour)."""
    if not s.stale and not s.gone:
        checked = mark("quiet", f"({s.steps} steps; data and skims are not checked)")
        lines = [f"{s.run}: {mark('good', 'up to date')} with {s.project} {checked}"]
    else:
        lines = [f"{s.run}: {mark('care', f'{len(s.stale)} of {s.steps} steps stale')} against {s.project}"]
    if s.checkpoint:
        lines.append(f"  the run did not finish; this is its latest checkpoint, {s.checkpoint}")
    width = max((len(f"{x.step}") for x in s.stale), default=0)
    reasons = {x.reason for x in s.stale}
    if len(s.stale) == s.steps and len(reasons) == 1:
        lines.append(f"  {mark('strong', 'every step')}  {reasons.pop()}")
    else:
        # a step that was edited itself, then those that only read what it makes
        lines += [f"  {mark('strong' if x.own else 'quiet', f'{x.step:<{width}}  {x.reason}')}" for x in s.stale]
    lines += [f"  {g}  {mark('care', 'no longer in the project')}" for g in s.gone]
    if s.made_with and s.made_with != runs.version():
        lines.append(f"  made with choicegraph {s.made_with}; this is {runs.version()}, whose results may differ")
    return "\n".join(lines)


def checkpoint_before_stale(run: str | Path, st: Status) -> Path | None:
    """The latest checkpoint of a run that holds only steps that are not stale, or None when no
    checkpoint is early enough. `st` is status(run) with something stale."""
    first = st.order.index((st.stale[0].package, st.stale[0].step))
    best = None
    for folder, meta in checkpoints_of(Path(run)):
        at = (meta["package"], meta["step"])
        if at in st.order and st.order.index(at) < first:
            best = folder
    return best
