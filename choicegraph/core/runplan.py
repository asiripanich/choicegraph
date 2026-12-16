"""The run plan: the steps a run runs, in order, with the loops over them.

`run:` in project.yaml names packages; a package lists steps and, for now, the loops over some of
them. The plan flattens that, before anything runs, into one list of steps and loop spans over it:
the one place that says what runs after what. Whatever walks a run (running, resuming, checkpoints,
status, the graph, blocks) reads the plan and never asks which package a loop is in.

A position is an index into `steps`. A step is (package, index in the package) while a program
runs; a saved run names a step `package:label`, never an index, so that adding a step does not
shift every id (`step_id`, `saved`, `compare`).
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ..spec import SpecError

if TYPE_CHECKING:
    from .decl import Declarations, LoopDecl, StepDecl

Step = tuple[str, int]  # (package, index of the step in its package)


@dataclass(frozen=True)
class PlanLoop:
    """A loop over plan positions first..last: its settings, and where it stands in the run."""

    settings: "LoopDecl"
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
    loops: list[PlanLoop] = field(default_factory=list)
    spans: list[tuple[str, int, int]] = field(
        default_factory=list
    )  # (package, first, end) in run order, empty ones too

    def __post_init__(self) -> None:
        self._at: dict[Step, int] = {}
        for k, s in enumerate(self.steps):
            self._at.setdefault(s, k)

    def __len__(self) -> int:
        return len(self.steps)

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

    def groups(self) -> Iterator[tuple[str, int, int]]:
        """(package, first position, end position) of each package of the run, in order. A package with no
        steps has first == end."""
        return iter(self.spans)

    def of_package(self, package: str) -> list[int]:
        return [k for k, (p, _) in enumerate(self.steps) if p == package]


def make_run_plan(declarations: "Declarations", run: Sequence[str], loaded: Sequence[str] | None = None) -> RunPlan:
    """The plan of the packages in `run` order that are loaded (those of `loaded`, else every package of
    `declarations`): each package's steps in its order, and its loops as spans over them."""
    have = set(declarations.packages) if loaded is None else set(loaded) & set(declarations.packages)
    plan = RunPlan()
    for name in run:
        if name not in have:
            continue
        pkg = declarations.packages[name]
        base = len(plan.steps)
        plan.steps += [(name, i) for i in range(len(pkg.steps))]
        plan.spans.append((name, base, len(plan.steps)))
        plan.loops += [PlanLoop(lp, base + lp.first, base + lp.last) for lp in pkg.loops]
    plan.__post_init__()
    return plan


def step_id(step: "StepDecl") -> str:
    """How a saved run names a step: package:label."""
    return f"{step.package}:{step.label}"


def ids(declarations: "Declarations", plan: RunPlan) -> list[str]:
    """The plan's steps as saved ids."""
    return [step_id(declarations.packages[p].steps[i]) for p, i in plan.steps]


def saved(declarations: "Declarations", plan: RunPlan) -> dict:
    """The plan as run.json records it: the step ids in order, and each loop as its name and the ids of its
    first and last step."""
    named = ids(declarations, plan)
    return {"steps": named, "loops": {lp.name: [named[lp.first], named[lp.last]] for lp in plan.loops}}


def compare(was: dict, now: dict, upto: int) -> str | None:
    """None when the first `upto` steps and the loops over them are the same in the saved plan and the live
    one, else which step differs."""
    old, new = was["steps"][:upto], now["steps"][:upto]
    for k, (a, b) in enumerate(zip(old, new)):
        if a != b:
            return f"step {k + 1} was {a.replace(':', '.')} and is {b.replace(':', '.')}"
    if len(new) < len(old):
        return f"the run now has {len(new)} steps before it, not {len(old)} ({old[len(new)].replace(':', '.')} is gone)"
    seen = {n for n, (first, last) in was["loops"].items() if first in old and last in old}
    for n in sorted(seen):
        if now["loops"].get(n) != was["loops"][n]:
            return f"loop {n} changed"
    return None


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
