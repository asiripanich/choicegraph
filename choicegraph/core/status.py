"""What an edit made stale in a saved run: `choicegraph status RUN`.

A run records, for every step it ran, a hash of the files the step read (core.saved.resume, run.json
state.reads). Status hashes those files again, without loading any data, and marks a step stale when

    - one of its own files changed, appeared or is gone (its spec, any file that one names, a Python module), or the file of a
      table that it reads and that a spec names under files:; a copy with the same content in the project's own folder is
      no change,
    - its settings changed (project.yaml's steps: may change them),
    - a setting of the whole run changed (seed, method, sample, an option, inputs:, the Python that reads the data in,
      skims:) and the command had not given another (--seed, --option),
    - what is declared of a column it reads changed: the formula of a derived column, a link, a random draw, in the
      entities.yaml or the package.yaml of any package (of any column for a step whose code may read every table),
    - a constant it reads changed (constants.yaml, c.name; the run kept each step's constants by value), by itself or in
      the formula of a derived column,
    - it is new, also as one of a package that project.yaml's run: got since (unless the command named the packages), or
    - a step it depends on is stale (the columns that pass between steps, core.packages.step_dependencies, now or in the run; every
      step before it that writes something, for a step whose code may read every table).

A step in a loop that is stale makes the whole loop stale, since the iterations feed each other. A run that choicegraph
0.2.0 saved has a hash of each entities.yaml in place of what each step read of it: an edit to one marks every step that
may have read it (resume.ByFile), and what such a run kept no record of at all is said (Status.unseen).
Not hashed: the input data and the skims, so a change to them is not seen here (core.saved.fingerprint sees it, for a scenario
that takes steps by itself). A run that another version of choicegraph
made is not stale for that, and the text says so.

    stale = status("runs/base")        # a list of Stale, in run order
    for s in stale: print(s.step, s.reason)
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

from ..errors import ChoicegraphError, SpecError
from ..machine.memory import no_garbage_collection
from .choices.models import Models
from .packages.declarations import StepDecl
from .packages.run_order import RunPlan, first_change, make_run_plan, saved as saved_plan, step_id
from .packages.step_dependencies import ALL, Dependency, Touched, dependencies, node_id
from .reporting.colour import mark
from .reporting.text_format import and_
from .saved import resume, runs
from .saved.checkpoints import checkpoints_of
from .steps.step_checks import these

if TYPE_CHECKING:
    from .check.graph import SystemGraph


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
    unseen: str = ""  # what the run kept no record of, so that an edit to it is not seen

    def to_json(self) -> dict:
        out = {**asdict(self), "stale": [s.to_json() for s in self.stale]}
        del out["order"]
        return out


@no_garbage_collection()  # it keeps nearly all it makes: the models of the check and its own
def status(
    run: str | Path,
    project: str | Path | None = None,
    flow: str | None = None,
    scenario: str | Path | None = None,
    graph: "SystemGraph | None" = None,
    of_scenario: bool = False,
) -> Status:
    """Compare a saved run with the project as it is now. flow: the flow of run: to compare with (None: the flow
    the run ran, so an edit that moves a stage to another flow shows as a changed run order). scenario: the
    scenario to compare with (None: the one the run ran, if any; of a file given by its path, that file, or the run's own
    copy once it is gone). graph: what `describe` gives for the project as it is now, without a scenario, from who has it
    already; it takes the most time here, and is made again when the run is of another flow or packages, or of a scenario.
    of_scenario: it is of the project with this scenario."""
    from .check.graph import describe
    from .settings.project_settings import ProjectDecl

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
    flow = flow or kept.get("flow")  # a run from before flows ran the first one
    scenario = scenario or runs.scenario_of(folder, meta, root)
    decl = ProjectDecl.load(root, None, flow, scenario)
    named = saved.get("packages", kept["packages"])  # by the command; None: all of the project's, as they are now
    packages = list(named or decl.packages)
    models = Models(decl, decl.declarations(packages))
    if graph is None or (scenario and not of_scenario) or (graph.flow, graph.packages) != (decl.flow, packages):
        graph = describe(root, packages, flow=flow, scenario=scenario)

    declared = models.declarations.packages
    every = {node_id(name, i): step for name in packages for i, step in enumerate(declared[name].steps)}
    plan = make_run_plan(models.declarations, decl.run, packages, packages=decl.packages)
    planned = {node_id(*at) for at in plan.steps}  # a step that the run leaves out, as one of another flow, is not new
    steps = {sid: step for sid, step in every.items() if sid in planned or step_id(step) in saved["reads"]}
    own = _own_changes(saved, models, steps, {t.step: t for t in graph.touched})
    was = saved.get("plan")
    parts_at = first_change(was, saved_plan(models.declarations, plan)) if was else None
    # what a step wrote in the run too: a step that read it reads something else once an edit takes the write away
    wrote = {sid: _pairs((saved.get("writes") or {}).get(step_id(step), ())) for sid, step in every.items()}
    touched = [replace(t, writes=t.writes | wrote[t.step]) for t in graph.touched]
    # code that nobody can say what it reads of may read whatever the steps before it write
    everything = {(where, ALL) for t in touched for where, _ in t.writes}
    touched = [replace(t, reads=t.reads | t.pointed | (everything if t.any_table else set())) for t in touched]
    stale = _spread(own, steps, plan, parts_at, dependencies(models.declarations, touched))

    now = {step_id(step) for step in every.values()}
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
        _unseen(saved, models, {sid: step for sid, step in steps.items() if sid not in own}),
    )


def _unseen(saved: dict, models: Models, steps: dict[str, StepDecl]) -> str:
    """What a run of an earlier choicegraph kept no record of, for the steps in which no edit was found."""
    by_file, kept = resume.by_file(saved), resume.noted(saved)
    ran = [s for s in steps.values() if step_id(s) in kept and kept[step_id(s)].early]
    out = []
    if by_file is not None:
        if there := resume.in_package_yaml(models):
            out.append(f"what {and_(there)} declare{'s' * (len(there) == 1)} of the tables")
    elif ran:
        of = f" for {these('step', [s.label for s in ran])}" if "tables" in saved else ""  # it was carried on
        out.append(f"what the tables declare (entities.yaml, and the constants in its formulas){of}")
    more = [name for name in models.decl.packages if name not in models.declarations.packages]
    if more and "packages" not in saved:
        out.append(f"whether the project got {these('package', more)} since or the command left it out (--packages)")
    if runs := [s.label for s in ran if resume.as_kept(models, s, kept)[2]]:
        out.append(f"the models that {these('step', runs)} run{'s' * (len(runs) == 1)}")
    formulas = by_file.constants if by_file is not None else {}
    python = [s.label for s in ran if resume.unkept_constants(models, s, kept[step_id(s)], formulas)]
    if python:
        out.append(f"the constants that the Python of {these('step', python)} reads")
    return f"{and_(out)}, of which a run of an earlier choicegraph kept no record" if out else ""


def _pairs(names: Iterable[str]) -> set[tuple[str, str]]:
    """What a run says that a step wrote, as `Touched` has it."""
    return {(where, name) for where, _, name in (text.partition(".") for text in names)}


def _own_changes(
    saved: dict, models: Models, steps: dict[str, StepDecl], touched: dict[str, Touched]
) -> dict[str, str]:
    """{node id: why} of the steps that are no longer what they were when they ran. saved: what the run kept of them
    (core.saved.resume)."""
    whole = resume.settings_changed(saved.get("project"), models.decl)
    planned = (saved.get("plan") or {}).get("steps", ())  # the whole run's, also of a checkpoint
    ran, now = resume.noted(saved), resume.constants_now(models)
    by_file = resume.by_file(saved)
    edited = set() if by_file is None else by_file.edited(models)
    tables = resume.file_tables_changed(saved, steps.values())

    def why(sid: str, step: StepDecl) -> str:
        key = step_id(step)
        if key not in saved["reads"]:
            return "did not run" if key in planned else "new step"
        if whole:
            return f"changed for the whole run: {'; '.join(whole)}"
        was, made, _ = resume.as_kept(models, step, ran)
        if diff := _diff(was.reads, made.reads):
            return diff
        if hit := sorted(tables.keys() & (was.tables or {}).keys()):
            return f"coefficients changed: {tables[hit[0]].name}"
        declared, formulas = resume.declared(models, touched[sid])
        ran_with = dict(was.constants)
        if by_file is not None:
            ran_with |= {n: by_file.constants[n] for n in {**formulas, **made.constants} if n in by_file.constants}
        if changed := resume.constants_changed(ran_with, now):
            return f"constant changed: {changed}"
        if "settings" in saved and was.settings != made.settings:
            return "settings changed"
        if by_file is None:
            other = ", ".join(resume.tables_changed(was.tables, declared))
        else:
            other = by_file.changed(edited, models, step, touched[sid])
        return f"declarations changed: {other}" if other else ""

    return {sid: reason for sid, step in steps.items() if (reason := why(sid, step))}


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


def _diff(saved: dict[str, str], now: dict[str, str]) -> str:
    """Why a step's files are not those it ran with; empty when they are."""
    f, what = resume.files_changed(saved, now)
    if what != resume.CHANGED:
        return f"{'file gone' if what == resume.GONE else 'new file read'}: {Path(f).name}" if what else ""
    kind = "spec" if f.endswith((".yaml", ".yml")) else "coefficients" if f.endswith(".csv") else "code"
    return f"{kind} changed: {Path(f).name}"


def outdated(root: str | Path, run: str | None) -> str | None:
    """What to say of a saved run that is from before the project changed: it is not the model as it is now. None of one that is
    not, or of which it can't be told."""
    if run is None:
        return None
    try:
        found = status(runs.run_folder(root, run), root)
    except (ChoicegraphError, OSError, KeyError, ValueError):
        return None
    if not found.stale and not found.gone:
        return None
    why = [*dict.fromkeys(s.reason for s in found.stale if s.own)]
    which = f" ({why[0]}{f', and {len(why) - 1} more' if len(why) > 1 else ''})" if why else ""
    return f"the run {run} is from before the project changed{which}, so it does not say what the model does now: run it again first"


def format_text(s: Status) -> str:
    """What `choicegraph status` prints, with marks (core.reporting.colour)."""
    if not s.stale and not s.gone:
        checked = mark("quiet", f"({s.steps} steps; data and skims are not checked)")
        found = f"{mark('care', 'no edit found')} in" if s.unseen else f"{mark('good', 'up to date')} with"
        lines = [f"{s.run}: {found} {s.project} {checked}"]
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
    if s.unseen:
        lines.append(f"  {mark('care', 'not checked')}: {s.unseen}. Run the project again to have it checked")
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
