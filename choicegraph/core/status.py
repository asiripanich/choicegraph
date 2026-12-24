"""What an edit made stale in a saved run: `choicegraph status RUN`.

A run records, for every step it ran, a hash of the files the step read (core.resume, run.json
state.reads). Status hashes those files again, without loading any data, and marks a step stale when

    - one of its own files changed, appeared or is gone (its spec, any file that one names, a Python module); a copy
      with the same content in the project's own folder is no change,
    - its settings changed (project.yaml's steps: may change them),
    - a setting of the whole run changed (seed, method, sample, an option, inputs:, the Python that reads the data in,
      skims:) and the command had not given another (--seed, --option),
    - its package's entities.yaml changed,
    - a constant it reads changed (constants.yaml, c.name; the run kept each step's constants by value),
    - it is new, or
    - a step it depends on is stale (the columns that pass between steps, core.depends).

A step in a loop that is stale makes the whole loop stale, since the iterations feed each other.
Not hashed: the input data and the skims, so a change to them is not seen. A run that another version of choicegraph
made is not stale for that, and the text says so.

    stale = status("runs/base")        # a list of Stale, in run order
    for s in stale: print(s.step, s.reason)
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..errors import SpecError
from . import resume, runs
from .depends import node_id
from .runplan import first_change, make_run_plan, saved as saved_plan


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

    def to_json(self) -> dict:
        out = {**asdict(self), "stale": [s.to_json() for s in self.stale]}
        del out["order"]
        return out


class _Light:
    """What StepDecl.files needs of a Project, with no data loaded."""

    def __init__(self, decl, packages):
        self.decl = decl
        self.declarations = decl.declarations(packages)
        self._models: dict = {}

    def _compiled(self, step):
        from .project import Project

        return Project._compiled(self, step)

    def _note(self, step):
        """It runs no step, so it keeps no note of one."""


def status(
    run: str | Path, project: str | Path | None = None, flow: str | None = None, scenario: str | None = None
) -> Status:
    """Compare a saved run with the project as it is now. flow: the flow of run: to compare with (None: the flow
    the run ran, so an edit that moves a stage to another flow shows as a changed run order). scenario: the
    scenario to compare with (None: the one the run ran, if any)."""
    from .graph import describe
    from .project_decl import ProjectDecl

    folder = Path(run)
    meta = runs.read(folder)
    saved = meta.get("state") or {}
    if "reads" not in saved:
        raise SpecError(
            f"{folder}: this run did not record what its steps read (it is from before choicegraph status). "
            "Run it again to get a record"
        )
    root = Path(project) if project else runs.project_of(folder, meta)
    packages = list(meta["packages"])
    flow = flow or meta.get("flow")  # a run from before flows ran the first one
    scenario = scenario or meta.get("scenario")
    decl = ProjectDecl.load(root, None, flow, scenario)
    light: Any = _Light(decl, packages)  # stands in for a Project: a step's files need no more
    g = describe(root, packages, flow=flow, scenario=scenario)

    reads: dict[str, dict[str, str]] = saved["reads"]
    whole = resume.settings_changed(saved.get("project"), decl)
    settings = saved.get("settings") or {}
    kept = saved.get("constants") or {}  # the constants each step read, by value (a run from before this has none)
    moved = resume.constants_changed(kept.get("declared") or {}, resume.declared_constants(light)) if kept else ""
    now: dict[str, tuple[str, int, str]] = {}  # "pkg:label" -> (package, index, label)
    own: dict[str, str] = {}  # node id -> reason
    for name in packages:
        pkg = light.declarations.packages[name]
        changed_decl = [
            f
            for f, digest in (saved.get("declared") or {}).items()
            if _digest_of(root, f) != digest and _belongs(root, f, pkg)
        ]
        for i, step in enumerate(pkg.steps):
            key = f"{name}.{step.label}"
            now[key] = (name, i, step.label)
            sid = node_id(name, i)
            if key not in reads:
                own[sid] = "new step"
                continue
            if whole:
                own[sid] = f"changed for the whole run: {'; '.join(whole)}"
                continue
            if changed_decl:
                own[sid] = f"declarations changed: {_name(changed_decl[0])}"
                continue
            if moved:  # a formula of a table reads it, so any step may
                own[sid] = f"constant changed: {moved}"
                continue
            made = resume.made_of(light, step)
            diff = _diff(reads[key], made.reads)
            if not diff and key in kept.get("steps", {}):
                moved_now = resume.constants_changed(kept["steps"][key], made.constants)
                diff = f"constant changed: {moved_now}" if moved_now else ""
            if not diff and settings.get(key, made.settings) != made.settings:
                diff = "settings changed"
            if diff:
                own[sid] = diff
    gone = sorted(k for k in reads if k not in now)

    label = {node_id(n, i): lab for n, i, lab in now.values()}
    stale: dict[str, tuple[str, bool]] = {s: (why, True) for s, why in own.items()}
    # a stale step in a loop makes the loop stale, then dependents of stale steps, until nothing is added
    plan = make_run_plan(light.declarations, decl.run, packages, packages=decl.packages)
    loops = [[node_id(name, i) for name, i in plan.steps[lp.first : lp.last + 1]] for lp in plan.loops]
    # a run order that parts from the saved one makes every step from there on stale: what they read now comes
    # from other steps, or the loop around them is another
    was = saved.get("plan")
    at = first_change(was, saved_plan(light.declarations, plan)) if was else None
    if at is not None and at < len(plan.steps):
        first = node_id(*plan.steps[at])
        for k, (name, i) in enumerate(plan.steps[at:], at):
            sid = node_id(name, i)
            if sid in label and sid not in stale:
                stale[sid] = (
                    ("run order changed here" if k == at else f"after {label[first]}, where the run order changed"),
                    k == at,
                )
    changed = True
    while changed:
        changed = False
        for ids in loops:
            hit = next((s for s in ids if s in stale), None)
            if hit is None:
                continue
            for s in ids:
                if s not in stale:
                    stale[s] = (f"in the loop with {label[hit]}", False)
                    changed = True
        for d in g.depends:
            if d.src in stale and d.dst not in stale and d.dst in label:
                stale[d.dst] = (f"after {label[d.src]}", False)
                changed = True
    where = {step: k for k, step in enumerate(plan.steps)}  # run order: the plan's steps, then any the run leaves out
    ordered = sorted(now.values(), key=lambda v: where.get((v[0], v[1]), len(where)))
    out = [Stale(name, lab, *stale[sid]) for name, i, lab in ordered if (sid := node_id(name, i)) in stale]
    order = [(n, lab) for n, _, lab in ordered]
    return Status(str(folder), str(root), len(now), out, gone, order, str(meta.get("choicegraph") or ""))


def _name(shown: str) -> str:
    return Path(shown).name


def _belongs(root: Path, shown: str, pkg) -> bool:
    path = Path(shown) if Path(shown).is_absolute() else root.resolve() / shown
    return any(path.resolve().is_relative_to(r.resolve()) for r in pkg.roots)


def _digest_of(root: Path, shown: str) -> str | None:
    path = Path(shown) if Path(shown).is_absolute() else root.resolve() / shown
    return resume._digest(path) if path.exists() else None


def _diff(saved: dict[str, str], now: dict[str, str]) -> str:
    """Why a step's files are not those it ran with; empty when they are."""
    f, what = resume.files_changed(saved, now)
    if what != resume.CHANGED:
        return f"{'file gone' if what == resume.GONE else 'new file read'}: {_name(f)}" if what else ""
    kind = "spec" if f.endswith((".yaml", ".yml")) else "coefficients" if f.endswith(".csv") else "code"
    return f"{kind} changed: {_name(f)}"


def format_text(s: Status) -> str:
    if not s.stale and not s.gone:
        lines = [f"{s.run}: up to date with {s.project} ({s.steps} steps; data and skims are not checked)"]
    else:
        lines = [f"{s.run}: {len(s.stale)} of {s.steps} steps stale against {s.project}"]
    width = max((len(f"{x.step}") for x in s.stale), default=0)
    reasons = {x.reason for x in s.stale}
    if len(s.stale) == s.steps and len(reasons) == 1:
        lines.append(f"  every step  {reasons.pop()}")
    else:
        lines += [f"  {x.step:<{width}}  {x.reason}" for x in s.stale]
    lines += [f"  {g}  no longer in the project" for g in s.gone]
    if s.made_with and s.made_with != runs.version():
        lines.append(f"  made with choicegraph {s.made_with}; this is {runs.version()}, whose results may differ")
    return "\n".join(lines)


def checkpoint_before_stale(run: str | Path, st: Status) -> Path | None:
    """The latest checkpoint of a run that holds only steps that are not stale, or None when no
    checkpoint is early enough. `st` is status(run) with something stale."""
    from .checkpoints import checkpoints_of

    first = st.order.index((st.stale[0].package, st.stale[0].step))
    best = None
    for folder, meta in checkpoints_of(Path(run)):
        at = (meta["package"], meta["step"])
        if at in st.order and st.order.index(at) < first:
            best = folder
    return best
