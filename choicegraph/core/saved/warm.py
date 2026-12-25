"""Where a scenario's loop starts: the base run's final road times (a warm start), or the project's own skims.

A loop runs its steps until the demand stops changing. The base run started from the project's skims and ended on
road times that fit its demand. A scenario changes a cost or a fare, not the whole city, so its own road times end
close to the base's: starting the loop there takes fewer passes than starting from the empty roads again.

`choicegraph run . --scenario NAME` starts the loop from the newest skim version that the base run (runs/base, or
runs/FLOW for another flow) kept when that run finished with the same seed, flow, packages, mode and options. The
version is copied into the scenario's own run folder, so the base can be run again or deleted, and laid over the skims
when the loop begins: the steps before the loop read the skims the base's read, so their choices stay the base's.
`--cold` starts from the project's skims, as the base did. The run says on its first lines which it does, and why
when it starts cold, and run.json keeps it under "warm_start".

Shadow prices start warm the same way, a loop or not: each model with shadow prices starts from the
prices the base saved (state/shadow_prices/), for each zone whose target is the same in the scenario; a zone whose
target changed (a scenario that moves jobs) starts afresh. A model the scenario leaves alone fits in its first round and
makes the base's choices. The simulation method always starts afresh. run.json keeps the folder under "warm_prices".

A run that carries on from a checkpoint starts what is left to run where the checkpoint's run did, and a warning says when
it cannot: the base was run again since, or is gone. What is over at the checkpoint keeps its record.
"""

from __future__ import annotations

import shutil
import warnings
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from ...errors import SpecError
from ..packages.runplan import DEFAULT_FLOW
from ..steps.steps import ModelStep
from ..world.layout import Layout
from . import runs, seeds

if TYPE_CHECKING:
    from ..project import Project
    from ..settings.project_decl import ProjectDecl


@dataclass(frozen=True)
class WarmStart:
    """The base run's newest skim version, for a scenario's loop to start from."""

    base: str  # the base run, as run.json names it (runs/base)
    iteration: int  # the version's number in the base run
    digest: str
    folder: Path | None = field(default=None, compare=False)  # where the base keeps it; None: read back from run.json

    def line(self) -> str:
        return (
            f"loop: starts from the final road times of {self.base} (its skim version {self.iteration}); "
            "--cold starts from the project's skims"
        )

    def record(self) -> dict:
        """What run.json keeps of it."""
        return {"base": self.base, "iteration": self.iteration, "digest": self.digest}

    def copy_to(self, folder: Path) -> Path:
        """A copy of the version in `folder` (under the scenario's own run folder), checked against the digest the
        base recorded, so a base run again since then is not read half way."""
        from ...skimstore import store_digest

        assert self.folder is not None, "a run that is only read back runs no loop"
        if not (self.folder / "manifest.json").exists() or store_digest(self.folder) != self.digest:
            raise SpecError(
                f"{self.base}: its final road times ({self.folder}) changed or went since it finished; "
                "run the base again, or this run with --cold"
            )
        if folder.exists():
            shutil.rmtree(folder)
        folder.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(self.folder, folder)
        return folder


@dataclass(frozen=True)
class Warm:
    """Where a run starts from what its base run ended on."""

    times: WarmStart | None = None  # the road times its first loop starts from; None: the project's skims
    prices: Path | None = None  # the folder of the shadow prices its models start from; None: they start afresh
    lines: tuple[str, ...] = field(default=(), compare=False)  # what the run says of it on its first lines

    @classmethod
    def recorded(cls, meta: dict) -> Warm:
        """Where the run started that this run.json is of."""
        times, prices = meta.get("warm_start"), meta.get("warm_prices")
        return cls(WarmStart(**times) if times else None, Path(prices) if prices else None)

    def record(self) -> dict:
        """What run.json keeps of it."""
        return {
            "warm_start": None if self.times is None else self.times.record(),
            "warm_prices": None if self.prices is None else str(self.prices),
        }


COLD = Warm()  # a run with no scenario, or with no base run to start from


def base_name(decl) -> str:
    """The name of the run a scenario's run is compared with and warm started from: its flow's run without the
    scenario (base, or the flow's name for a flow that is not the default)."""
    first = next(iter(decl.flows), DEFAULT_FLOW)
    return runs.DEFAULT_NAME if decl.flow == first else decl.flow


def base_run(decl) -> Path:
    """The folder of that run: the one with this seed when the base was run with several (run --seeds)."""
    folder = runs.run_folder(decl.root, base_name(decl))
    return seeds.folder_of(folder, decl.seed) if seeds.is_seeds(folder) else folder


def find(project: Project, mode: str, *, cold: bool = False, into: Path | None = None, ran: dict | None = None) -> Warm:
    """Where a run of the project in this mode starts; a run with no scenario says nothing of it.
    cold: --cold; into: the folder the run is saved to; ran: run.json of the checkpoint it carries on from. What started
    cold in that run does so again, and what is over at the checkpoint is as that run has it.

    A model takes the base's price of a zone only where the zone's target is the same in the scenario
    (core.choices.shadow_targets): a scenario that moves jobs starts those zones afresh."""
    decl = project.decl
    if decl.scenario is None:
        return COLD
    folder, was = base_run(decl), COLD if ran is None else Warm.recorded(ran)
    meta, why = ({}, "") if cold else _base(project, folder, mode, into)
    again = ran is not None and "started" in meta and _started(meta) > _started(ran)

    def afresh(then: object) -> str:
        """Why the loop, or the prices, starts afresh; '' when it does not. then: where it started in the run before."""
        if cold:
            return " (--cold)"
        if ran is not None and then is None:
            return " (as the run it carries on from did)"
        return f": {why}" if why else ""

    times, prices, lines, moved = was.times, was.prices, [], []
    if _loop_ahead(project):
        off = afresh(was.times)
        times, line = (None, f"loop: starts from the project's skims{off}") if off else _times(decl, folder, meta)
        lines.append(line)
        if was.times is not None and (again or times != was.times):
            moved.append(line)
    saved = Layout.of(folder).shadow
    kept = saved.is_dir() and any(saved.glob("*.parquet"))
    if (kept or was.prices is not None) and _prices_ahead(project):
        off = afresh(was.prices) or ("" if kept else f": {_shown(folder)} kept none")
        prices = None if off else saved
        line = f"start afresh{off}" if off else f"start from those of {_shown(folder)}; --cold starts afresh"
        lines.append(f"shadow prices: {line}")
        if was.prices is not None and (again or prices is None):
            moved.append(lines[-1])
    if moved and not cold:
        warnings.warn(
            f"the run this one carries on from started from what {_shown(folder)} ended on, which was run again since "
            "or cannot be read, so this one may choose otherwise than if that run had gone on:\n  "
            + "\n  ".join(moved),
            stacklevel=4,  # who called resume
        )
    return Warm(times, prices, tuple(lines))


def _started(meta: dict) -> datetime:
    return datetime.fromisoformat(meta["started"])


def _loop_ahead(project: Project) -> bool:
    """Whether the run's first loop, the one that starts warm, is still to run."""
    loops = project.plan.loops
    return bool(loops) and loops[0].first >= _steps_over(project)


def _prices_ahead(project: Project) -> bool:
    """Whether a model with shadow prices is still to run."""
    steps = [project.declarations.packages[p].steps[i] for p, i in project.plan.steps[_steps_over(project) :]]
    return any(isinstance(s, ModelStep) and getattr(s.load(), "shadow_pricing", None) is not None for s in steps)


def _steps_over(project: Project) -> int:
    """How many steps of the plan have run: those before the checkpoint that the project carries on from."""
    return 0 if project._upto is None else project._upto[0]


def _times(decl: ProjectDecl, folder: Path, meta: dict) -> tuple[WarmStart | None, str]:
    """The road times that the base run in `folder` ended on, and the line that says so, or why there are none."""
    versions = (meta.get("state") or {}).get("skim_versions") or []
    if decl.scenario is not None and decl.scenario.skims is not None:
        why = f"{decl.scenario.label} names its own skims, so the base's road times are not its roads'"
    elif not versions:
        why = f"{_shown(folder)} kept no road times"
    else:
        newest = max(versions, key=lambda v: int(v["iteration"]))
        at = runs.absolute(newest["folder"], folder)
        warm = WarmStart(_shown(folder), int(newest["iteration"]), str(newest["digest"]), at)
        return warm, warm.line()
    return None, f"loop: starts from the project's skims: {why}"


def _base(project: Project, folder: Path, mode: str, into: Path | None) -> tuple[dict, str]:
    """The base run's run.json, and why a scenario cannot start from it ('' when it can): it must have finished
    with the scenario's seed, flow, packages, mode and options (but those the scenario sets)."""
    decl, scenario = project.decl, project.decl.scenario
    assert scenario is not None  # only a scenario has a base run
    if into is not None and Path(into).resolve() == folder.resolve():
        return {}, f"this run is saved over the base run, {_shown(folder)}"
    if not runs.is_run(folder):
        return {}, f"there is no base run at {_shown(folder)} to start from"
    meta = runs.read(folder)
    if meta.get("status") != "finished":
        return meta, f"{_shown(folder)} is {meta.get('status', 'not finished')}, not finished"
    if meta.get("scenario"):
        return meta, f"{_shown(folder)} ran scenarios/{meta['scenario']}.yaml, not the base"
    theirs = {k: v for k, v in (meta.get("options") or {}).items() if k not in scenario.options}
    ours = {k: v for k, v in project.options.items() if k not in scenario.options}
    state = meta.get("state") or {}
    for what, was, now in [
        ("seed", meta.get("seed"), decl.seed),
        ("flow", meta.get("flow"), decl.flow),
        ("packages", meta.get("packages"), project.packages),
        ("mode", state.get("mode", "micro"), mode),
    ]:
        if was != now:
            return meta, f"{_shown(folder)} ran with {what} {was}, this run with {now}"
    theirs, ours = _plain(theirs), _plain(ours)
    differ = sorted(k for k in {*theirs, *ours} if theirs.get(k) != ours.get(k))
    if differ:
        was_, now_ = (", ".join(f"{k}={o.get(k)}" for k in differ) for o in (theirs, ours))
        return meta, f"{_shown(folder)} ran with {was_}, this run with {now_}"
    return meta, ""


def _plain(options: dict) -> dict:
    """Options as run.json writes them (a value json cannot hold is written as its text)."""
    return {
        k: v if isinstance(v, (str, int, float, bool, type(None), list, dict)) else str(v) for k, v in options.items()
    }


def _shown(folder: Path) -> str:
    """runs/NAME for a run under its project, else the folder."""
    folder = Path(folder)
    home = folder.parent if folder.name.startswith(seeds.PREFIX) else folder
    return folder.relative_to(home.parent.parent).as_posix() if home.parent.name == runs.RUNS else str(folder)
