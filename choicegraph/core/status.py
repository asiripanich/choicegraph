"""What an edit made stale in a saved run: `choicegraph status RUN`.

A run records, for every step it ran, a hash of the files the step read (core.resume, run.json
state.reads). Status hashes those files again, without loading any data, and marks a step stale when

    - one of its own files changed, appeared or is gone (spec, coefficient CSV, Python module),
    - what it was told changed: a setting under with:, its filter: (the run kept each step's by value),
    - its package's entities.yaml changed,
    - a constant it reads changed (constants.yaml, c.name; the run kept each step's constants by value),
    - it is new, or
    - a step it depends on is stale (the columns that pass between steps, core.depends).

A step in a loop that is stale makes the whole loop stale, since the iterations feed each other.
Not hashed: the input data and the skims, so a change to them is not seen.

    stale = status("runs/base")        # a list of Stale, in run order
    for s in stale: print(s.step, s.reason)
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..spec import SpecError
from . import resume, runs
from .runplan import first_change, make_run_plan, saved as saved_plan


@dataclass
class Stale:
    package: str
    step: str  # the step's label
    reason: str  # "spec changed: x.yaml", "after <step>", ...
    own: bool  # its own files changed, not only something it depends on

    def to_json(self) -> dict:
        return asdict(self)


@dataclass
class Status:
    run: str
    project: str
    steps: int  # steps the run ran or the project has now
    stale: list[Stale]
    gone: list[str]  # steps the run ran that the project no longer has
    order: list[tuple[str, str]] = field(default_factory=list)  # (package, label) of every step now, in run order

    def to_json(self) -> dict:
        out = {**asdict(self), "stale": [s.to_json() for s in self.stale]}
        del out["order"]
        return out


class _Light:
    """What resume.reads_of needs of a Project, with no data loaded."""

    def __init__(self, decl, packages):
        self.decl = decl
        self.declarations = decl.declarations(packages)
        self._models: dict = {}

    def compiled(self, step):
        from .project import Project

        return Project.compiled(self, step)


def _read_meta(folder: Path) -> dict:
    try:
        return json.loads((folder / "run.json").read_text())
    except OSError:
        raise SpecError(f"{folder} is not a saved run (it has no run.json)") from None


def status(
    run: str | Path, project: str | Path | None = None, flow: str | None = None, scenario: str | None = None
) -> Status:
    """Compare a saved run with the project as it is now. flow: the flow of run: to compare with (None: the flow
    the run ran, so an edit that moves a stage to another flow shows as a changed run order). scenario: the
    scenario to compare with (None: the one the run ran, if any)."""
    from .graph import describe
    from .project_decl import ProjectDecl

    folder = Path(run)
    meta = _read_meta(folder)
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
    light: Any = _Light(decl, packages)  # stands in for a Project: reads_of needs no more
    g = describe(root, packages, flow=flow, scenario=scenario)

    reads: dict[str, dict[str, str]] = saved["reads"]
    told = saved.get("settings") or {}  # what each step was told, by value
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
            key = f"{name}:{step.label}"
            now[key] = (name, i, step.label)
            sid = f"s:{name}:{i}"
            if key not in reads:
                own[sid] = "new step"
                continue
            if changed_decl:
                own[sid] = f"declarations changed: {_name(changed_decl[0])}"
                continue
            if moved:  # a formula of a table reads it, so any step may
                own[sid] = f"constant changed: {moved}"
                continue
            have = {resume._shown(light, p): resume._digest(p) for p in resume.reads_of(light, step) if p.exists()}
            diff = _diff(_by_place(reads[key], root, pkg), _by_place(have, root, pkg))
            if not diff and key in told:
                setting = resume.settings_changed(told[key], resume.settings_of(step))
                diff = f"setting changed: {setting}" if setting else ""
            if not diff and key in kept.get("steps", {}):
                moved_now = resume.constants_changed(kept["steps"][key], resume.constants_of(light, step))
                diff = f"constant changed: {moved_now}" if moved_now else ""
            if diff:
                own[sid] = diff
    gone = sorted(k.replace(":", ".") for k in reads if k not in now)

    label = {f"s:{n}:{i}": lab for n, i, lab in now.values()}
    stale: dict[str, tuple[str, bool]] = {s: (why, True) for s, why in own.items()}
    # a stale step in a loop makes the loop stale, then dependents of stale steps, until nothing is added
    plan = make_run_plan(light.declarations, decl.run, packages, packages=decl.packages)
    loops = [[f"s:{name}:{i}" for name, i in plan.steps[lp.first : lp.last + 1]] for lp in plan.loops]
    # a run order that parts from the saved one makes every step from there on stale: what they read now comes
    # from other steps, or the loop around them is another
    was = saved.get("plan")
    at = first_change(was, saved_plan(light.declarations, plan)) if was else None
    if at is not None and at < len(plan.steps):
        first = f"s:{plan.steps[at][0]}:{plan.steps[at][1]}"
        for k, (name, i) in enumerate(plan.steps[at:], at):
            sid = f"s:{name}:{i}"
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
    out = [Stale(name, lab, *stale[sid]) for name, i, lab in ordered if (sid := f"s:{name}:{i}") in stale]
    return Status(str(folder), str(root), len(now), out, gone, [(n, lab) for n, _, lab in ordered])


def _name(shown: str) -> str:
    return Path(shown).name


def _belongs(root: Path, shown: str, pkg) -> bool:
    path = Path(shown) if Path(shown).is_absolute() else root.resolve() / shown
    return any(path.resolve().is_relative_to(r.resolve()) for r in pkg.roots)


def _digest_of(root: Path, shown: str) -> str | None:
    path = Path(shown) if Path(shown).is_absolute() else root.resolve() / shown
    return resume._digest(path) if path.exists() else None


def _by_place(files: dict[str, str], root: Path, pkg) -> dict[str, str]:
    """{file: hash} with each file named by its place in the package (resume.in_package)."""
    return {resume.in_package(f, root, pkg): digest for f, digest in files.items()}


def _diff(saved: dict[str, str], now: dict[str, str]) -> str:
    """Why a step's files are not those it ran with; empty when they are."""
    for f, digest in saved.items():
        if f not in now:
            return f"file gone: {_name(f)}"
        if now[f] != digest:
            kind = "spec" if f.endswith((".yaml", ".yml")) else "coefficients" if f.endswith(".csv") else "code"
            return f"{kind} changed: {_name(f)}"
    for f in now:
        if f not in saved:
            return f"new file read: {_name(f)}"
    return ""


def format_text(s: Status) -> str:
    if not s.stale and not s.gone:
        return f"{s.run}: up to date with {s.project} ({s.steps} steps; data and skims are not checked)"
    lines = [f"{s.run}: {len(s.stale)} of {s.steps} steps stale against {s.project}"]
    width = max((len(f"{x.step}") for x in s.stale), default=0)
    for x in s.stale:
        lines.append(f"  {x.step:<{width}}  {x.reason}")
    for g in s.gone:
        lines.append(f"  {g}  no longer in the project")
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
