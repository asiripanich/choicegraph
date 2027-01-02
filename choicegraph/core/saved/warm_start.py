"""Where a scenario's loop starts: the base run's final road times (a warm start), or the project's own skims.

A loop runs its steps until the demand stops changing. The base run started from the project's skims and ended on
road times that fit its demand. A scenario changes a cost or a fare, not the whole city, so its own road times end
close to the base's: starting the loop there takes fewer passes than starting from the empty roads again.

`choicegraph run . --scenario NAME` starts the loop from the newest skim version that the base run kept, when that run
finished with the same seed, flow, packages, mode and options. The base run is runs/base (runs/FLOW for another flow), or
the run that --base gives. Of a scenario that starts from another one (`extends: 2050`) it is that one's run, which is
nearer: a toll in 2050 starts from the roads of 2050, and from those of today only when 2050 was not run. The version is
linked into the scenario's own run folder (copied where the disk cannot link), so the base can be run again or deleted, and
laid over the skims when the loop begins: the steps before the loop read the skims the base's read, so their choices stay the
base's. `--cold` starts from the project's skims, as the base did. The run says on its first lines which it does, and why
when it starts cold. run.json keeps it under "warm_start", and the run that --base gave under "base_run".

Shadow prices start warm the same way, a loop or not: each model with shadow prices starts from the
prices the base saved (state/shadow_prices/), for each zone whose target is the same in the scenario; a zone whose
target changed (a scenario that moves jobs) starts afresh. A model the scenario leaves alone fits in its first round and
makes the base's choices. The simulation method always starts afresh, and so does a model whose prices the base found by
another method: the run says so of each. run.json keeps the folder under "warm_prices".

With the option keep_shadow_prices the scenario takes the base's prices as they are and moves none ("kept_prices"): a
price says how short of jobs or places a zone is, so where it stays, what changes between the two runs is the scenario
alone. That is what a benefit is measured with (core.compare_results.benefits). A run that cannot have the base's prices stops.

A run that carries on from a checkpoint starts what is left to run where the checkpoint's run did, and a warning says when
it cannot: the base was run again since, or is gone. What is over at the checkpoint keeps its record.
"""

from __future__ import annotations

import shutil
import warnings
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

import polars as pl

from ...errors import SpecError
from ...machine.files import insist
from ..choices.expected_shadow_prices import by_simulation
from ..reporting.text_format import and_
from ..settings import scenarios
from ..settings.options import KEEP_PRICES_OPTION
from ..steps.steps import ModelStep
from ..tables.join_parquet import link_file
from ..world.run_folder_layout import Layout
from . import runs, seeds
from .resume import price_method

if TYPE_CHECKING:
    from ..project import Project
    from ..settings.project_settings import ProjectDecl
    from ..settings.scenarios import Scenario


@dataclass(frozen=True)
class WarmStart:
    """The base run's newest skim version, for a scenario's loop to start from."""

    base: str  # the base run, as run.json names it (runs/base)
    iteration: int  # the version's number in the base run
    digest: str
    folder: Path | None = field(default=None, compare=False)  # where the base keeps it; None: read back from run.json
    under: tuple[WarmStart, ...] = field(default=(), compare=False)  # the versions it lies over, the oldest first

    def line(self) -> str:
        return (
            f"loop: starts from the final road times of {self.base} (its skim version {self.iteration}); "
            "--cold starts from the project's skims"
        )

    def record(self) -> dict:
        """What run.json keeps of it."""
        return {"base": self.base, "iteration": self.iteration, "digest": self.digest}

    def copy_to(self, folder: Path) -> Path:
        """The version again in `folder` (under the scenario's own run folder): links to its files, which take no disk and
        stay when the base goes, or copies where the disk cannot link. What a step put beside the skims for its own next
        pass stays behind: a scenario starts from the base's times, not from what the base's steps remember. The version is
        checked against the digest the base recorded, so a base run again since then is not read half way."""
        from ...skimstore import FILES, is_store, store_digest

        assert self.folder is not None, "a run that is only read back runs no loop"
        if not is_store(self.folder) or store_digest(self.folder) != self.digest:
            raise SpecError(
                f"{self.base}: its final road times ({self.folder}) changed or went since it finished; "
                "run the base again, or this run with --cold"
            )
        if folder.exists():
            insist(lambda: shutil.rmtree(folder), folder)
        folder.parent.mkdir(parents=True, exist_ok=True)
        beside = {f.name for f in self.folder.iterdir()} - FILES
        top = str(self.folder)
        shutil.copytree(top, folder, copy_function=link_file, ignore=lambda at, _: beside if at == top else ())
        return folder


@dataclass(frozen=True)
class Warm:
    """Where a run starts from what its base run ended on."""

    times: WarmStart | None = None  # the road times its first loop starts from; None: the project's skims
    prices: Path | None = None  # the folder of the shadow prices its models start from; None: they start afresh
    lines: tuple[str, ...] = field(default=(), compare=False)  # what the run says of it on its first lines
    kept: bool = False  # the prices stay as they are there, whatever the scenario does (keep_shadow_prices)
    base: str | None = None  # the run that --base gave, as run.json names it (runs.in_project); None: the default

    @classmethod
    def recorded(cls, meta: dict) -> Warm:
        """Where the run started that this run.json is of."""
        times, prices = meta.get("warm_start"), meta.get("warm_prices")
        folder, kept = Path(prices) if prices else None, bool(meta.get("kept_prices"))
        return cls(WarmStart(**times) if times else None, folder, kept=kept, base=meta.get("base_run"))

    def record(self) -> dict:
        """What run.json keeps of it."""
        return {
            "warm_start": None if self.times is None else self.times.record(),
            "warm_prices": None if self.prices is None else str(self.prices),
            "kept_prices": self.kept,
            "base_run": self.base,
        }


COLD = Warm()  # a run with no scenario, or with no base run to start from


def bases(decl: ProjectDecl, below: Sequence[str] | None = None) -> list[str]:
    """The names of the runs that a scenario's run may be compared with and warm started from, the nearest first: the runs
    of the scenarios that it starts from, and last its flow's run without a scenario (base, or the flow's name for a flow
    that is not the default). below: the names of those scenarios, when a run's record has them (`scenario_extends`)."""
    if below is None:
        below = decl.scenario.below if decl.scenario is not None else ()
    return [runs.usual_name(decl, name) for name in (*below, None)]


def base_run(decl: ProjectDecl) -> Path:
    """The folder of the run that a scenario's run is compared with when nobody says which: the nearest of `bases` that there
    is, or the project's own when none of them is."""
    folders = [runs.run_folder(decl.root, name) for name in bases(decl)]
    return next((f for f in folders if any((f / marker).exists() for marker in runs.MARKERS)), folders[-1])


def _with_seed(folder: Path, seed: int) -> Path:
    """The run in the folder, or the one with this seed when it was run with several (run --seeds)."""
    return seeds.folder_of(folder, seed) if seeds.is_seeds(folder) else folder


def _folders(decl: ProjectDecl, given: str | Path | None) -> list[Path]:
    """The runs with the seed of this one that a scenario's run may start from, the nearest first. given: the only one."""
    folders = [Path(decl.root) / given] if given else [runs.run_folder(decl.root, name) for name in bases(decl)]
    return [_with_seed(folder, decl.seed) for folder in folders]


def parents(
    project: Project, mode: str, base: str | Path | None, into: Path | None, beside: Path | None = None
) -> list[Base]:
    """The runs that a scenario's run may take something from, the nearest first, each with why it can't. base: the only
    one, of --base; into: the folder that the run is saved to; beside: the only one, of the project as it is but started from
    where another run ended (the `again` of a study or a batch)."""
    if beside is not None:
        return [_base(project, beside, mode, into, any_scenario=True)]
    return [_base(project, folder, mode, into) for folder in _folders(project.decl, base)]


def find(
    project: Project,
    mode: str,
    *,
    cold: bool = False,
    base: str | Path | None = None,
    into: Path | None = None,
    ran: dict | None = None,
) -> Warm:
    """Where a run of the project in this mode starts; a run with no scenario says nothing of it.
    cold: --cold; base: the folder of the run --base gives; into: the folder the run is saved to; ran: run.json of the
    checkpoint it carries on from: the run --base gave to that one is this one's too, what started cold in it does so
    again, and what is over at the checkpoint is as that run has it.

    A model takes the base's price of a zone only where the zone's target is the same in the scenario
    (core.choices.shadow_targets): a scenario that moves jobs starts those zones afresh."""
    decl = project.decl
    if decl.scenario is None:
        return COLD
    was = COLD if ran is None else Warm.recorded(ran)
    given = was.base if base is None else runs.in_project(base, decl.root)
    start = _start(project, _folders(decl, given), mode, into, was, cold)
    folder, meta, why = start.folder, start.meta, start.why
    named = runs.in_project(folder, decl.root)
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
        times, line = (None, f"loop: starts from the project's skims{off}") if off else _times(decl, start)
        lines.append(line)
        if was.times is not None and (again or times != was.times):
            moved.append(line)
    saved = Layout.of(folder).shadow
    kept = saved.is_dir() and any(saved.glob("*.parquet"))
    keep = _keeps(project)
    # what takes its steps from the base has the base's prices also where no model is left that would read them
    if (kept or keep or was.prices is not None) and _prices_ahead(project, whole=keep and ran is None):
        off = afresh(was.prices) or ("" if kept else f": {named} kept none")
        prices = None if off else saved
        if keep and off:
            raise SpecError(f"{KEEP_PRICES_OPTION}: there are no shadow prices of the base run to keep{off}")
        if keep and (closed := closed_zones(saved)):
            raise SpecError(
                f"{KEEP_PRICES_OPTION}: {named} found the shadow prices of {', '.join(closed)} with method: simulation, which closes "
                "full zones and leaves no price to keep. Give them another method in project.yaml, such as expected "
                "(steps: MODEL: {shadow_pricing: {method: expected}}), and run the base again"
            )
        methods = {} if off else _methods(project, whole=keep and ran is None)
        theirs = {model: _method_of(saved / f"{model}.parquet") for model in methods}
        if keep and (other := [model for model in methods if theirs[model] not in (None, methods[model])]):
            how = ", ".join(f"{model} by {theirs[model]} there and by {methods[model]} here" for model in other)
            raise SpecError(
                f"{KEEP_PRICES_OPTION}: {named} found shadow prices by another method, whose prices mean something else: {how}. "
                "Keep those of a run with the same method"
            )
        line = f"those of {named}, kept as they are" if keep else _said(named, methods, theirs)
        line = f"start afresh{off}" if off else line
        lines.append(f"shadow prices: {line}")
        if was.prices is not None and (again or prices is None):
            moved.append(lines[-1])
    if moved and not cold:
        warnings.warn(
            f"the run this one carries on from started from what {named} ended on, which was run again since "
            "or cannot be read, so this one may choose otherwise than if that run had gone on:\n  "
            + "\n  ".join(moved),
            stacklevel=4,  # who called resume
        )
    return Warm(times, prices, tuple(lines), keep and prices is not None, given)


def closed_zones(prices: Path) -> list[str]:
    """The models of this folder of shadow prices whose full zones were closed (method: simulation), so that they have none."""
    return [file.stem for file in sorted(prices.glob("*.parquet")) if by_simulation(pl.read_parquet(file))]


def _keeps(project: Project) -> bool:
    """Whether the option keep_shadow_prices is on."""
    asked = project.options.get(KEEP_PRICES_OPTION)
    if asked not in (None, True, False, "true", "false"):
        raise SpecError(f"{KEEP_PRICES_OPTION}: true or false, not {asked!r}")
    return asked in (True, "true")


def _started(meta: dict) -> datetime:
    return datetime.fromisoformat(meta["started"])


def _loop_ahead(project: Project) -> bool:
    """Whether the run's first loop, the one that starts warm, is still to run."""
    loops = project.plan.loops
    return bool(loops) and loops[0].first >= _steps_over(project)


def _models_ahead(project: Project, whole: bool) -> list[ModelStep]:
    """The steps still to run whose specs have a shadow_pricing: block. whole: or that were among the steps before."""
    ahead = project.plan.steps[0 if whole else _steps_over(project) :]
    steps = [project.declarations.packages[p].steps[i] for p, i in ahead]
    return [s for s in steps if isinstance(s, ModelStep) and getattr(s.load(), "shadow_pricing", None) is not None]


def _prices_ahead(project: Project, whole: bool = False) -> bool:
    """Whether a model with shadow prices is still to run. whole: or was among the steps before."""
    return bool(_models_ahead(project, whole))


def _methods(project: Project, whole: bool) -> dict[str, str]:
    """The method of each of these models that finds prices for zones, by its name."""
    return {s.load().name: method for s in _models_ahead(project, whole) if (method := price_method(s))}


def _method_of(prices: Path) -> str | None:
    """The method that found these saved prices; None where there are none."""
    return str(pl.read_parquet(prices, columns=["method"])["method"][0]) if prices.is_file() else None


def _said(named: str, methods: dict[str, str], theirs: dict[str, str | None]) -> str:
    """Which models start from the prices of the base run (theirs: the method of each there) and which don't, and why."""
    why = {}
    for model, method in methods.items():
        was = theirs[model]
        if was is None:
            why[model] = f"{named} kept none of it"
        elif was != method:
            why[model] = f"{named} found them by {was}, and this run does by {method}"
        elif method == "simulation":
            why[model] = "simulation always does"
    if not why:
        return f"start from those of {named}; --cold starts afresh"
    by: dict[str, list[str]] = {}
    for model, reason in why.items():
        by.setdefault(reason, []).append(model)
    afresh = "; ".join(f"{and_(models)} {'start' if models[1:] else 'starts'} afresh ({r})" for r, models in by.items())
    return afresh if len(why) == len(methods) else f"start from those of {named} (--cold starts afresh); but {afresh}"


def _steps_over(project: Project) -> int:
    """How many steps of the plan have run: those before the checkpoint that the project carries on from."""
    return 0 if project._upto is None else project._upto[0]


def _times(decl: ProjectDecl, start: Base) -> tuple[WarmStart | None, str]:
    """The road times that the base run ended on, and the line that says so, or why there are none."""
    folder, meta = start.folder, start.meta
    named = runs.in_project(folder, decl.root)
    versions = (meta.get("state") or {}).get("skim_versions") or []
    own = next((layer.label for layer in reversed(start.over) if layer.skims is not None), None)
    if own is not None:
        why = f"{own} names its own skims, so the road times of {named} are not its roads'"
    elif not versions and runs.pruned(meta):
        why = f"choicegraph prune took the road times of {named}; run it again to start from them"
    elif not versions and not meta.get("saved_run", True):
        why = (
            f"{named} was run with save: {{state: false}}, so it kept no road times; run it again with "
            "--option save.state=true to start from them"
        )
    elif not versions:
        why = f"{named} kept no road times"
    else:

        def of(v: dict) -> WarmStart:
            return WarmStart(named, int(v["iteration"]), str(v["digest"]), runs.absolute(v["folder"], folder))

        newest = max(versions, key=lambda v: int(v["iteration"]))
        below = [v for v in versions if v["iteration"] in newest.get("over", ())]
        warm = replace(of(newest), under=tuple(of(v) for v in sorted(below, key=lambda v: int(v["iteration"]))))
        return warm, warm.line()
    return None, f"loop: starts from the project's skims: {why}"


@dataclass(frozen=True)
class Base:
    """A run that a scenario's run may start from."""

    folder: Path
    meta: dict = field(default_factory=dict)  # its run.json; empty when there is no such run, or nobody asks (--cold)
    why: str = ""  # why the scenario's run cannot start from it, '' when it can
    over: tuple[Scenario, ...] = ()  # the files of the scenario that say what is not as that run had it


def _start(project: Project, folders: list[Path], mode: str, into: Path | None, was: Warm, cold: bool) -> Base:
    """The run that a scenario's run starts from: the first of these folders whose run it can start from; if there is none,
    the first that has a run, with why not. A run that carries on from another keeps to the one that this started from (was)."""
    root = project.decl.root
    kept = [f for f in folders if _started_from(was, f, root)]
    if cold:
        return Base(next((f for f in folders if runs.is_run(f)), folders[-1]))
    found = [_base(project, folder, mode, into) for folder in kept or folders]
    return next((b for b in found if not b.why), next((b for b in found if b.meta), found[-1]))


def _started_from(was: Warm, folder: Path, root: Path) -> bool:
    """Whether a run that started so (`Warm.recorded`) took its road times, or its shadow prices, from the run in this folder."""
    named = runs.in_project(folder, root)
    return was.prices == Layout.of(folder).shadow or was.times is not None and was.times.base == named


def _base(project: Project, folder: Path, mode: str, into: Path | None, any_scenario: bool = False) -> Base:
    """The run in this folder as the one a scenario's run starts from: it must have finished, of the project as it is or of a
    scenario that this one starts from, with the same seed, flow, packages, mode and options (but those that the files
    between the two set). any_scenario: also one of a scenario that this one does not start from."""
    decl, scenario = project.decl, project.decl.scenario
    assert scenario is not None  # only a scenario has a base run
    named = runs.in_project(folder, decl.root)
    if into is not None and Path(into).resolve() == folder.resolve():
        return Base(folder, why=f"this run is saved over the base run, {named}")
    if not runs.is_run(folder):
        return Base(folder, why=f"there is no base run at {named} to start from")
    meta = runs.read(folder)
    if meta.get("status") != "finished":
        return Base(folder, meta, f"{named} is {runs.status(meta) or 'unreadable'}, not finished")
    over = scenario.layers
    if meta.get("scenario") and not any_scenario:
        ran = meta.get("scenario_file") or meta["scenario"]
        below = [layer.name for layer in over[:-1]]
        if ran not in below:
            return Base(folder, meta, f"{named} ran {scenarios.shown(ran)}, which {scenario.label} does not start from")
        over = over[below.index(ran) + 1 :]
    # a base run may have found the prices that this one keeps
    own = {KEEP_PRICES_OPTION, *(name for layer in over for name in layer.options)}
    theirs = {k: v for k, v in (meta.get("options") or {}).items() if k not in own}
    ours = {k: v for k, v in project.options.items() if k not in own}
    state = meta.get("state") or {}
    for what, was, now in [
        ("seed", meta.get("seed"), decl.seed),
        ("flow", meta.get("flow"), decl.flow),
        ("packages", meta.get("packages"), project.packages),
        ("mode", state.get("mode", "micro"), mode),
    ]:
        if was != now:
            return Base(folder, meta, f"{named} ran with {what} {was}, this run with {now}")
    theirs, ours = _plain(theirs), _plain(ours)
    differ = sorted(k for k in {*theirs, *ours} if theirs.get(k) != ours.get(k))
    if differ:
        was_, now_ = (", ".join(f"{k}={o.get(k)}" for k in differ) for o in (theirs, ours))
        return Base(folder, meta, f"{named} ran with {was_}, this run with {now_}")
    return Base(folder, meta, over=over)


def _plain(options: dict) -> dict:
    """Options as run.json writes them (a value json cannot hold is written as its text)."""
    return {
        k: v if isinstance(v, (str, int, float, bool, type(None), list, dict)) else str(v) for k, v in options.items()
    }
