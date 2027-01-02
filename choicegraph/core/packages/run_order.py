"""The run plan: the steps a run runs, in order, with the loops over them.

project.yaml's `run:` arranges the stages of the packages into a run: a package, or one of its
stages, or a loop over several of them. A package provides its steps, grouped into stages; the order
inside a stage is the package's business, the order of stages and loops is the project's.

    run:
      - aequilibrae.free_flow
      - loop:
          name: demand_supply
          max_iterations: 10
          until: {demand_change: 0.01}
          steps: [activitysim, aequilibrae.assign]
      - activitysim.outputs

`make_run_plan` resolves the entries, before anything runs, to one flat list of steps and loop spans
over it: the one place that says what runs after what. Whatever walks a run (running, resuming,
checkpoints, status, the graph, blocks) reads the plan and never asks which package a loop is in.

A position is an index into `steps`. A step is (package, index in the package) while a program
runs; a saved run names a step `package.label`, never an index, so that adding a step does not
shift every id (`step_id`, `saved`, `compare`).
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ..._closest_name import closest
from ...errors import SpecError

if TYPE_CHECKING:
    from .declarations import Declarations, StepDecl

Step = tuple[str, int]  # (package, index of the step in its package)
UNSTAGED = 5  # steps of a package without stages from one checkpoint to the next (RunPlan.stage_ends)
STAGE_ID = re.compile(r"^[a-z][a-z0-9_]*$")


# ===================================================================== run: entries
@dataclass(frozen=True)
class LoopDecl:
    """A `loop:` of run:: its entries run again and again until the demand they sum (od_matrices)
    stops changing, or max_iterations."""

    name: str
    max_iterations: int
    demand_change: float | None = None  # until: {demand_change: 0.01}; None runs every iteration
    keep_versions: int | None = 2  # skim versions kept; None keeps every one
    average: str = "msa"  # how od_matrices inside it are averaged between iterations
    description: str = ""


@dataclass(frozen=True)
class Ref:
    """A package, or one stage of it, named in run:."""

    package: str
    stage: str | None = None

    def __str__(self) -> str:
        return self.package if self.stage is None else f"{self.package}.{self.stage}"


@dataclass(frozen=True)
class LoopEntry:
    settings: LoopDecl
    steps: tuple[Ref, ...]


RunEntry = Ref | LoopEntry

LOOP_KEYS = {"name", "max_iterations", "average", "until", "keep_versions", "steps", "description"}


def parse_ref(text: object, where: str) -> Ref:
    if not isinstance(text, str) or not text.strip():
        raise SpecError(f"{where}: name a package or one of its stages, such as activitysim or activitysim.trips")
    package, dot, stage = text.strip().partition(".")
    if dot and not stage:
        raise SpecError(f"{where}: {text!r} names no stage after the dot")
    return Ref(package, stage or None)


def parse_run(raw: object, where: str = "run") -> list[RunEntry]:
    """The entries of project.yaml's `run:`: a package, package.stage, or a loop over several of them."""
    if not isinstance(raw, list):
        raise SpecError(f"{where}: a run is a list of packages, stages and loops, as in run: [travel]")
    entries: list[RunEntry] = []
    for i, item in enumerate(raw):
        at = f"{where}[{i}]"
        if isinstance(item, dict) and set(item) == {"loop"}:
            entries.append(_loop(item["loop"], f"{at}.loop", [e for e in entries if isinstance(e, LoopEntry)]))
        elif isinstance(item, dict):
            raise SpecError(f"{at}: an entry is a package, package.stage or loop:; found keys {sorted(item)}")
        else:
            entries.append(parse_ref(item, at))
    return entries


def _loop(body: object, where: str, earlier: list[LoopEntry]) -> LoopEntry:
    if not isinstance(body, dict):
        raise SpecError(f"{where}: loop: must be a mapping (name, max_iterations, until, steps)")
    unknown = set(body) - LOOP_KEYS
    if unknown:
        raise SpecError(f"{where}: loop has unknown keys {sorted(unknown)}; it takes {sorted(LOOP_KEYS)}")
    name = body.get("name")
    if not isinstance(name, str) or not name:
        raise SpecError(f"{where}: a loop needs a name:")
    if any(lp.settings.name == name for lp in earlier):
        raise SpecError(f"{where}: two loops are named {name!r}")
    n = body.get("max_iterations")
    if not isinstance(n, int) or isinstance(n, bool) or n < 1:
        raise SpecError(f"{where}: loop {name}: max_iterations: must be a whole number of 1 or more")
    average = body.get("average", {"matrices": "msa"})
    if average != {"matrices": "msa"}:
        raise SpecError(f"{where}: loop {name}: average: takes {{matrices: msa}}, the only averaging for now")
    until = body.get("until") or {}
    if not isinstance(until, dict) or set(until) - {"demand_change"}:
        raise SpecError(f"{where}: loop {name}: until: takes {{demand_change: 0.01}}")
    change = until.get("demand_change")
    if change is not None and (isinstance(change, bool) or not isinstance(change, (int, float)) or change <= 0):
        raise SpecError(f"{where}: loop {name}: demand_change: must be a number above 0, such as 0.01 for 1%")
    keep = body.get("keep_versions", 2)
    if keep != "all" and (not isinstance(keep, int) or isinstance(keep, bool) or keep < 1):
        raise SpecError(f"{where}: loop {name}: keep_versions: is a whole number of 1 or more, or all")
    inner = body.get("steps")
    if not isinstance(inner, list) or not inner:
        raise SpecError(f"{where}: loop {name}: steps: lists the packages and stages it repeats")
    refs = []
    for j, item in enumerate(inner):
        if isinstance(item, dict):
            raise SpecError(f"{where}.steps[{j}]: a loop cannot hold another loop")
        refs.append(parse_ref(item, f"{where}.steps[{j}]"))
    settings = LoopDecl(
        name,
        n,
        None if change is None else float(change),
        None if keep == "all" else keep,
        "msa",
        body.get("description", ""),
    )
    return LoopEntry(settings, tuple(refs))


DEFAULT_FLOW = "default"  # the name of run: when it is a list (one flow), and of the first flow of a mapping
FLOW_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
YEAR_KEYS = ("base", "years", "each_year")  # refused: a run is one year, so these are not flows


def parse_flows(raw: object, where: str = "run") -> dict[str, list[RunEntry]]:
    """project.yaml's `run:` as named flows, in the order written. A list is one flow, named default; a mapping
    names several flows, `run: {name: [entries]}`, and the first of them is the default."""
    if raw is None:
        raise SpecError(f"{where}: names the packages to run, in order, such as run: [activitysim]")
    if isinstance(raw, list):
        return {DEFAULT_FLOW: parse_run(raw, where)}
    if not isinstance(raw, dict) or not raw:
        raise SpecError(
            f"{where}: a run is a list of packages, stages and loops, such as run: [travel], or named flows, "
            f"such as run: {{peak: [travel]}}"
        )
    flows: dict[str, list[RunEntry]] = {}
    for name, body in raw.items():
        if name in YEAR_KEYS:  # the years of the old multi-year runs: a run is one year
            raise SpecError(
                f"{where}: a run is a list of packages, stages and loops, and one year: {name}: is not a flow; "
                f"name the flow, such as run: {{peak: [...]}}"
            )
        if not isinstance(name, str) or not FLOW_NAME.fullmatch(name):
            raise SpecError(
                f"{where}: flow name {name!r} is letters, digits, '_', '-' and '.', not starting with a dot"
            )
        flows[name] = parse_run(body, f"{where}.{name}")
    return flows


def packages_of(flows: Mapping[str, Sequence[RunEntry]]) -> list[str]:
    """The project's packages: those its flows name, in the order they first do."""
    entries = [e for run in flows.values() for e in run]
    return list(dict.fromkeys(r.package for e in entries for r in (e.steps if isinstance(e, LoopEntry) else (e,))))


# ===================================================================== the plan
@dataclass(frozen=True)
class PlanLoop:
    """A loop over plan positions first..last: its settings, and where it stands in the run."""

    settings: LoopDecl
    first: int
    last: int

    @property
    def name(self) -> str:
        return self.settings.name

    @property
    def max_iterations(self) -> int:
        return self.settings.max_iterations

    @property
    def demand_change(self) -> float | None:
        return self.settings.demand_change

    @property
    def keep_versions(self) -> int | None:
        return self.settings.keep_versions

    @property
    def average(self) -> str:
        return self.settings.average

    def holds(self, position: int) -> bool:
        return self.first <= position <= self.last


@dataclass
class RunPlan:
    steps: list[Step] = field(default_factory=list)
    stages: list[str] = field(default_factory=list)  # the stage of each step
    loops: list[PlanLoop] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._at: dict[Step, int] = {}
        for k, s in enumerate(self.steps):
            self._at.setdefault(s, k)

    def __len__(self) -> int:
        return len(self.steps)

    @property
    def packages(self) -> list[str]:
        """The packages that have steps in the plan, in the order they first run."""
        return list(dict.fromkeys(p for p, _ in self.steps))

    def position(self, package: str, index: int) -> int | None:
        """Where step `index` of the package stands in the plan; None when the plan does not run it."""
        return self._at.get((package, index))

    def loop_of(self, position: int) -> PlanLoop | None:
        """The loop that holds the step at this position."""
        return next((lp for lp in self.loops if lp.holds(position)), None)

    def loop_at(self, position: int) -> PlanLoop | None:
        """The loop whose first step is at this position."""
        return next((lp for lp in self.loops if lp.first == position), None)

    def loop_of_step(self, package: str, index: int) -> PlanLoop | None:
        k = self.position(package, index)
        return None if k is None else self.loop_of(k)

    def of_package(self, package: str) -> list[int]:
        return [k for k, (p, _) in enumerate(self.steps) if p == package]

    def stage_ends(self) -> set[int]:
        """The positions of the last step of each stage. A package that names no stages is one, which can be long: every
        fifth step of it counts too."""
        of = [(p, stage) for (p, _), stage in zip(self.steps, self.stages, strict=True)]
        out, since = set(), 0
        for k, here in enumerate(of):
            since += 1
            if k + 1 == len(of) or of[k + 1] != here or (here[0] == here[1] and since == UNSTAGED):
                out.add(k)
                since = 0
        return out

    def only(self, package: str) -> "RunPlan":
        """The steps of one package in the order the plan runs them, each loop cut to those of its steps."""
        keep = self.of_package(package)
        at = {k: n for n, k in enumerate(keep)}
        loops = []
        for lp in self.loops:
            inside = [at[k] for k in keep if lp.holds(k)]
            if inside:
                loops.append(PlanLoop(lp.settings, inside[0], inside[-1]))
        return RunPlan([self.steps[k] for k in keep], [self.stages[k] for k in keep], loops)

    def order(self, declarations: "Declarations") -> str:
        """The plan on one line, as check, graph and a run's first lines print it:
        `aequilibrae.free_flow → loop demand_supply [activitysim: accessibility .. trips, aequilibrae.assign]
        → activitysim.outputs`."""

        def render(lo: int, hi: int) -> list[str]:  # the steps at positions lo..hi
            out: list[str] = []
            k = lo
            while k <= hi:
                p = self.steps[k][0]
                names: list[str] = []
                while k <= hi and self.steps[k][0] == p:
                    if not names or names[-1] != self.stages[k]:
                        names.append(self.stages[k])
                    k += 1
                every = list(declarations.packages[p].stage_ids) if p in declarations.packages else []
                if names == every:
                    out.append(p)
                elif len(names) >= 3:
                    out.append(f"{p}: {names[0]} .. {names[-1]}")
                else:
                    out += [f"{p}.{n}" for n in names]
            return out

        parts: list[str] = []
        k = 0
        while k < len(self.steps):
            lp = self.loop_of(k)
            if lp is None:
                end = k
                while end + 1 < len(self.steps) and self.loop_of(end + 1) is None:
                    end += 1
                parts += render(k, end)
                k = end + 1
            else:
                parts.append(f"loop {lp.name} [{', '.join(render(lp.first, lp.last))}]")
                k = lp.last + 1
        return " → ".join(parts)


def make_run_plan(
    declarations: "Declarations",
    run: Sequence[RunEntry] | None,
    loaded: Sequence[str] | None = None,
    *,
    packages: Sequence[str] = (),
) -> RunPlan:
    """The plan of project.yaml's run: entries over the packages of `declarations` (those of `loaded`, when
    given, else all): each entry's stages in the package's own order, and each loop as a span over its
    entries' steps.

    run None: every loaded package that has steps, whole, in the order of `packages` (or of `declarations`).

    A stage runs once in a run, so a stage or a bare package named twice is an error. Beside named stages of
    its package a bare package name means the rest: every stage no other entry names, in package order."""
    have = set(declarations.packages) if loaded is None else set(loaded) & set(declarations.packages)
    declared = list(packages) or list(declarations.packages)
    if run is None:
        run = [Ref(p) for p in declared if p in have and declarations.packages[p].steps]
    refs = [r for e in run for r in (e.steps if isinstance(e, LoopEntry) else (e,))]
    for r in refs:
        _check_ref(declarations, r, have, declared)
    named: dict[str, set[str]] = {}  # package -> stages some entry names
    bare: set[str] = set()
    for r in refs:
        if r.package not in have:
            continue
        if r.stage is None:
            if r.package in bare:
                raise SpecError(f"run: {r.package} is named twice; a package runs once")
            bare.add(r.package)
        else:
            if r.stage in named.setdefault(r.package, set()):
                raise SpecError(f"run: {r.package}.{r.stage} is named twice; a stage runs once")
            named[r.package].add(r.stage)
    for p, stages in named.items():
        if p in bare and stages.issuperset(declarations.packages[p].stage_ids):
            raise SpecError(
                f"run: {p} stands for the rest of its stages, and every stage of {p} is named elsewhere in run:; "
                f"delete the bare {p}"
            )

    plan = RunPlan()

    def add(ref: Ref) -> tuple[int, int] | None:
        pkg = declarations.packages[ref.package]
        stages = [ref.stage] if ref.stage else [s for s in pkg.stage_ids if s not in named.get(ref.package, ())]
        first = len(plan.steps)
        for stage in stages:
            for i in pkg.stage_ids[stage]:
                plan.steps.append((ref.package, i))
                plan.stages.append(stage)
        return (first, len(plan.steps) - 1) if len(plan.steps) > first else None

    for entry in run:
        if isinstance(entry, Ref):
            if entry.package in have:
                add(entry)
            continue
        present = [r for r in entry.steps if r.package in have]
        if len(present) != len(entry.steps):
            if present:
                gone = sorted({r.package for r in entry.steps if r.package not in have})
                raise SpecError(
                    f"run: loop {entry.settings.name} repeats {', '.join(gone)}, which is not loaded; "
                    f"load every package of a loop, or none"
                )
            continue
        spans = [s for r in present if (s := add(r)) is not None]
        if not spans:
            raise SpecError(f"run: loop {entry.settings.name}: its entries have no steps")
        plan.loops.append(PlanLoop(entry.settings, spans[0][0], spans[-1][1]))
    plan.__post_init__()
    return plan


def _check_ref(declarations: "Declarations", ref: Ref, have: set[str], declared: Sequence[str]) -> None:
    """A run: entry names a package of the project, and a stage it has."""
    if ref.package not in declarations.packages:
        if ref.package in have or ref.package in declared:
            return  # declared but not loaded: a project run on some of its packages
        raise SpecError(
            f"run: {ref} names package {ref.package!r}, which the project does not have"
            + closest(ref.package, declared, f"; the project's packages: {', '.join(declared)}")
        )
    pkg = declarations.packages[ref.package]
    if ref.stage is not None and ref.stage not in pkg.stage_ids:
        near = difflib.get_close_matches(ref.stage, list(pkg.stage_ids), n=3)
        raise SpecError(
            f"run: {ref}: package {ref.package} has no stage {ref.stage!r}; its stages: "
            f"{', '.join(pkg.stage_ids)}" + (f" (closest: {', '.join(near)})" if near else "")
        )


def step_id(step: "StepDecl") -> str:
    """How a saved run names a step, as every message does: package.label."""
    return f"{step.package}.{step.label}"


def package_of(sid: str) -> str:
    """The package of a step, from its saved id."""
    return sid.partition(".")[0]


def label_in(sid: str) -> str:
    """The step's label in its package, from its saved id; "" for what is no step's id."""
    return sid.partition(".")[2]


def name_in_list(sid: str) -> str:
    """The name that package.yaml lists a step by, from its saved id or its label: od_matrices.trips is listed as trips."""
    return sid.rpartition(".")[2]


def ids(declarations: "Declarations", plan: RunPlan) -> list[str]:
    """The plan's steps as saved ids."""
    return [step_id(declarations.packages[p].steps[i]) for p, i in plan.steps]


def _loop_record(lp: PlanLoop, named: list[str]) -> dict:
    s = lp.settings
    return {
        "first": named[lp.first],
        "last": named[lp.last],
        "max_iterations": s.max_iterations,
        "demand_change": s.demand_change,
        "keep_versions": s.keep_versions,
    }


def saved(declarations: "Declarations", plan: RunPlan) -> dict:
    """The plan as run.json records it: the step ids in order with each one's stage, and each loop by name
    with the ids of its first and last step and its settings."""
    named = ids(declarations, plan)
    return {
        "steps": named,
        "stages": list(plan.stages),
        "loops": {lp.name: _loop_record(lp, named) for lp in plan.loops},
    }


def compare(was: dict, now: dict, upto: int) -> str | None:
    """None when the first `upto` steps and the loops over them are the same in the saved plan and the live
    one, else which step differs."""
    old, new = was["steps"][:upto], now["steps"][:upto]
    for k, (a, b) in enumerate(zip(old, new)):
        if a != b:
            return f"step {k + 1} was {a} and is {b}"
    if len(new) < len(old):
        return f"the run now has {len(new)} steps before it, not {len(old)} ({old[len(new)]} is gone)"
    for n, rec in was["loops"].items():
        if rec["first"] in old and rec["last"] in old and now["loops"].get(n) != rec:
            return f"loop {n} changed"
    for n, rec in now["loops"].items():
        if rec["first"] in new and was["loops"].get(n) != rec:
            return f"loop {n} now goes over steps that already ran"
    return None


def first_change(was: dict, now: dict) -> int | None:
    """The first position of the live plan where it is not the saved plan: another step there, or a loop that
    starts there, or did, with other settings or another end. None when the live plan starts with the whole saved
    plan (steps added after it are new steps, which status reports on its own)."""
    old, new = was["steps"], now["steps"]
    both = min(len(old), len(new))
    found = [k for k in range(both) if old[k] != new[k]][:1]
    for n in {**was["loops"], **now["loops"]}:
        rec, live = was["loops"].get(n), now["loops"].get(n)
        if rec != live:
            starts = [loop["first"] for loop in (rec, live) if loop is not None]
            found += [new.index(at) if at in new else both for at in starts]
    return min(found, default=None)


def check_labels(package: str, steps: Sequence["StepDecl"]) -> None:
    """A saved run names a step by its label, so a package may not use one label twice."""
    where: dict[str, int] = {}
    for i, s in enumerate(steps):
        if s.label in where:
            raise SpecError(
                f"package {package}: steps {where[s.label] + 1} and {i + 1} are both called {s.label!r}; "
                f"a saved run names a step by its label, so each needs its own (a model its own spec file, "
                f"a python step its own function)"
            )
        where[s.label] = i
