"""`choicegraph run --workers N` or `--blocks B`: one run in three phases, so that its peak memory is set by the
size of a block of households and not by the size of the region.

    shared          one process, every household: every step up to and including the last step where
                    households meet inside the step (shadow prices, lot capacity). Saved as a checkpoint
                    (what `run --until` makes), in a process that ends, so its memory is given back.
    blocks          B blocks, K at a time. A block is a keyed share of the households with their persons,
                    tours and trips (a keyed split, so the choices do not depend on B). It
                    loads its share of the shared phase's save, runs every step that is left, streams its log,
                    saves its own files and exits. Inside a block each step works in chunks of rows.
    combine         the blocks' saves are put together (core.merge) by stacking files, what blocks left for the
                    whole (the trip matrices' sums, the steps that run once) is done, and the summaries and
                    tables are worked out from the columns they read, never from every table whole.

A step that adds up households (od_matrices) is run in each block for its own households and the shares are
added up in the combine phase; a python step that changes nothing in the world (it writes a file) is put off to the combine phase.
Both are allowed only when no step that runs in a block reads what they make. `make_plan` works all this out
from the declarations, before anything runs, and refuses what a block cannot do, naming the steps.
"""

from __future__ import annotations

import logging
import multiprocessing as mp
import os
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass, field
from multiprocessing.connection import Connection, wait
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .choice import EntityChoice, load_model
from .decl import OD_MATRICES, StepDecl, step_model
from .summaries import whole_region
from .extensions import find_kind, joins_blocks
from .progress import PeakWatch
from .runs import DEFAULT_NAME
from .. import _cores
from .team import BlockTeam, Job, TeamError, hand_over_specs, take_specs, threads_for

if TYPE_CHECKING:
    from .graph import SystemGraph
    from .project import Project
    from .runplan import PlanLoop

SHARED, BLOCKS, COMBINE, ONCE = 1, 2, 3, 4
PHASES = {
    SHARED: "shared",
    BLOCKS: "blocks",
    COMBINE: "combine",
    ONCE: "once a pass",
}
SAVED_RUN = "outputs.saved_run"  # the run option that makes a phase keep its world and log (core.project)


# ===================================================================== the plan
@dataclass
class Planned:
    """One step of the run order and the phase it runs in."""

    package: str
    index: int
    label: str
    phase: int
    why: str = ""
    position: int = 0  # in the run plan (core.runplan)

    def __str__(self) -> str:
        return f"{self.package}.{self.label}"


@dataclass
class Plan:
    graph: SystemGraph | None = None  # the described system, which every process of the run is handed
    steps: list[Planned] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    made: dict[str, str] = field(
        default_factory=dict
    )  # tables whose rows the shared phase adds, with the step that does
    loop: PlanLoop | None = None  # the loop that runs in passes (core.passes); None: none does
    shared_alone: str = (
        ""  # why the shared phase runs in one process whatever --workers says ('' : it may run on several)
    )
    # the summaries the combine phase works out from every household's rows, with why: it loads the columns they read
    # (the others each block adds up for its households, core.combine)
    whole_summaries: dict[str, str] = field(default_factory=dict)

    @property
    def summaries(self) -> int:
        """How many summaries the combine phase works out from every household's rows."""
        return len(self.whole_summaries)

    def shared_processes(self, at_once: int, blocks: int | None = None) -> int:
        """How many processes run the shared phase: `at_once` (each with its keyed share of the households) when
        households meet in it only where the processes can add them up, else one. A block reads the save of one
        process, so the processes divide the blocks: with `blocks` given, the most that do, up to `at_once` (the budget
        and --workers choose blocks as a multiple of at_once, so there it is at_once; --blocks is the user's)."""
        if at_once < 2 or self.shared_alone:
            return 1
        if blocks is None:
            return at_once
        return next(n for n in range(min(at_once, blocks), 0, -1) if blocks % n == 0)

    # ---- a run with a loop in blocks (core.passes): before the loop, each pass, then after the last pass
    def steps_in(self, phase: int, where: str) -> list[Planned]:
        """The steps of a phase `where`: "before" the loop, "in" it or "after" it (a plan with no loop: all "before")."""
        lp = self.loop
        if lp is None:
            return self.in_phase(phase) if where == "before" else []
        pick = {
            "before": lambda k: k < lp.first,
            "in": lp.holds,
            "after": lambda k: k > lp.last,
        }[where]
        return [s for s in self.steps if s.phase == phase and pick(s.position)]

    def meeting(self) -> list[str]:
        """Why households meet in the shared phase: the steps that end it (shadow pricing, capacity), no steps that only run once."""
        return sorted({s.why for s in self.in_phase(SHARED) if s.why and s.why not in (ZONES_ONLY, BEFORE_LOOP)})

    @property
    def split(self) -> Planned | None:
        """The first step that runs in a block, or None when every step has to run together."""
        return next((s for s in self.steps if s.phase != SHARED), None)

    def in_phase(self, phase: int) -> list[Planned]:
        return [s for s in self.steps if s.phase == phase]

    def lines(self) -> list[str]:
        """What `run` prints and `lint --blocks` shows: where the blocks start and what is put off."""
        out = []
        split = self.split
        shared = self.in_phase(SHARED)
        if split is None:
            out.append("every step runs together: the run is in one piece, whatever --blocks says")
        elif self.loop is not None:
            out += self._loop_lines()
        else:
            reasons = sorted({s.why for s in shared if s.why})
            out.append(
                f"shared: {len(shared)} steps"
                + (f" ({'; '.join(reasons)})" if reasons else " (only the inputs are loaded and saved)")
            )
            out.append(f"blocks: from {split} on")
            if self.shared_alone:
                out.append(f"shared runs in one process: {self.shared_alone}")
            for s in self.in_phase(COMBINE):
                out.append(f"combine: {s}" + (f" ({s.why})" if s.why else ""))
        for name, why in self.whole_summaries.items():
            out.append(f"combine: {name} reads every household's rows ({why})")
        out += self.notes
        return out

    def _loop_lines(self) -> list[str]:
        lp = self.loop
        assert lp is not None
        out = []
        before = self.steps_in(SHARED, "before")
        if before:
            reasons = sorted({s.why for s in before if s.why and s.why != BEFORE_LOOP})
            out.append(
                f"before the loop: {len(before)} steps together, once" + (f" ({'; '.join(reasons)})" if reasons else "")
            )
        out.append(f"loop {lp.name!r}, in passes of at most {lp.max_iterations}:")
        shared_steps = self.steps_in(SHARED, "in")
        out.append(
            f"  shared: {len(shared_steps)} steps"
            + (
                f" ({'; '.join(sorted({s.why for s in shared_steps if s.why}))})"
                if shared_steps
                else " (none: blocks load what came before the loop)"
            )
        )
        inside = self.steps_in(BLOCKS, "in")
        if inside:
            out.append(f"  blocks: from {inside[0]} to {inside[-1]}")
        for s in self.steps_in(ONCE, "in"):
            out.append(f"  once a pass, after the blocks: {s}")
        tail = self.steps_in(BLOCKS, "after")
        if tail:
            out.append(f"after the last pass, blocks again: from {tail[0]} on")
        for s in self.steps_in(COMBINE, "after"):
            out.append(f"combine: {s}" + (f" ({s.why})" if s.why else ""))
        return out


def make_plan(project: Project, graph: SystemGraph) -> Plan:
    """The phase of every step of a project, from its declarations alone (no data is loaded)."""
    from .reasons import partitioned_entities

    plan = Plan(graph)
    decl = project.declarations
    partitioned = partitioned_entities(decl)
    for name, pkg in decl.packages.items():
        for s in pkg.summaries.values():
            why = whole_region(s, decl, partitioned)
            if why is not None:
                plan.whole_summaries[f"{name}.summaries.{s.name}"] = why
    run = project.plan
    order = [(decl.packages[p], i) for p, i in run.steps]
    touched = {t.step: t for t in graph.touched}
    if "households" not in decl.entities:
        plan.problems.append("--blocks: the project has no households table to divide into blocks")
        return plan
    for name, e in decl.entities.items():  # a column of a whole table that adds up households
        if name in partitioned:
            continue
        for d in e.derived:
            split = sorted(r.partition(":")[2] for r in project.world.derived_reads(name, d) if r.startswith("rows:"))
            split = [t for t in split if t in partitioned]
            if split:
                plan.problems.append(
                    f"--blocks: {name}.{d} works out from {', '.join(split)}, which blocks divide between them, so "
                    "each block would add up only its own households"
                )
    reasons: dict[int, str] = {}
    for k, (pkg, i) in enumerate(order):
        step = pkg.steps[i]
        why = _meets(project, step, partitioned)
        if why:
            reasons[k] = why
    last = max(reasons, default=-1)
    lead = _leading(run, order, touched, partitioned)  # steps before any that touches a household table
    if lead > last + 1:
        for k in range(last + 1, lead):
            reasons[k] = ZONES_ONLY
        last = lead - 1
    # a loop that reaches past the shared phase runs in passes (core.passes): what comes before it runs once, in
    # one process, and the shared phase of each pass is the loop's steps up to the last where households meet
    reaching = [lp for lp in run.loops if lp.last > last]
    if len(reaching) > 1:
        names = " and ".join(repr(lp.name) for lp in reaching)
        plan.problems.append(
            f"--blocks: the loops {names} both run after the shared phase, and blocks can run one loop; run the project "
            f"without --blocks"
        )
    elif reaching:
        plan.loop = reaching[0]
        for k in range(last + 1, plan.loop.first):
            reasons[k] = BEFORE_LOOP
        last = max(last, plan.loop.first - 1)
    for k, (pkg, i) in enumerate(order):
        step = pkg.steps[i]
        plan.steps.append(
            Planned(pkg.name, i, step.label, SHARED if k <= last else BLOCKS, reasons.get(k, ""), position=k)
        )
    # steps in blocks: what a block cannot do
    where = {id(pkg.steps[i]): s for (pkg, i), s in zip(order, plan.steps)}
    writes_od: dict[str, Planned] = {}  # od_matrices NAME -> the step that sums it
    for k, ((pkg, i), planned) in enumerate(zip(order, plan.steps)):
        step = pkg.steps[i]
        if (joins := joins_blocks(step)) and planned.phase == SHARED:
            plan.problems.append(
                f"--blocks: {planned} writes each household's rows, but households meet in {plan.steps[last]} after it, "
                "so it would run once on every household together and leave nothing for the blocks; put it last"
            )
        if planned.phase == SHARED:
            continue
        loop = run.loop_of(k)
        if loop is not None and loop is not plan.loop:
            plan.problems.append(
                f"--blocks: {planned} is in the loop {loop.name!r}, which runs after the shared phase and cannot run in "
                f"blocks beside the loop {plan.loop.name!r}; run the project without --blocks"
                if plan.loop is not None
                else f"--blocks: {planned} is in the loop {loop.name!r}; run the project without --blocks"
            )
            continue
        if step.kind == OD_MATRICES:
            writes_od[step.target] = planned
            planned.why = f"{OD_WHY} in the combine phase"
            if loop is not None:
                planned.why = f"{OD_WHY} once a pass"
        elif joins:
            planned.why = "each block writes its own households' files and the combine phase puts them together"
        elif step.kind == "python":
            c = project.contract(step)
            reads_split = sorted(t for t in c.reads if t in partitioned)
            whole = [t for t in c.written() if t not in partitioned] + sorted(c.measures)
            if c.skims and loop is None:
                plan.problems.append(
                    f"--blocks: {planned} writes skims, which a block cannot do; run the project without --blocks"
                )
            elif c.skims and (c.written() or c.measures or c.log):
                plan.problems.append(
                    f"--blocks: {planned} writes skims and also {', '.join(c.written() + sorted(c.measures))}, "
                    "which one process cannot do for the blocks; run the project without --blocks"
                )
            elif c.skims and reads_split:
                plan.problems.append(
                    f"--blocks: {planned} writes skims and reads {', '.join(reads_split)}, which blocks divide between "
                    "them, so it would see one block's households only"
                )
            elif c.skims:
                planned.phase, planned.why = ONCE, "runs once a pass, after the blocks, on the whole region's matrices"
            elif not (c.written() or c.measures or c.log):
                if reads_split:
                    plan.problems.append(
                        f"--blocks: {planned} changes nothing in the world and reads {', '.join(reads_split)}, "
                        "which blocks divide between them, so it would see one block's households only." + SUMMARY_HINT
                    )
                elif loop is not None:
                    planned.phase, planned.why = ONCE, "runs once a pass, after the blocks"
                else:
                    planned.phase, planned.why = COMBINE, "runs once, after every block"
            elif whole and reads_split:
                plan.problems.append(
                    f"--blocks: {planned} reads {', '.join(reads_split)} (which blocks divide between them) and "
                    f"writes {', '.join(whole)} (which every block holds whole), so each block would write its own "
                    "households' answer." + SUMMARY_HINT
                )
    if plan.loop is not None:
        _check_loop_order(plan)
    plan.shared_alone = _shared_alone(project, plan, order, partitioned)
    _check_reads(plan, order, touched, where, writes_od)
    made = plan.made = _rows_made(plan, order, touched, partitioned)
    if made and last >= 0:
        last_step = plan.steps[last]
        if reasons.get(last) == BEFORE_LOOP:
            plan.notes.append(
                f"{', '.join(sorted(made))} rows are made before the loop, in one process, so blocks will not bound "
                f"the peak for this project"
            )
        else:
            plan.notes.append(
                f"the shared phase makes {', '.join(sorted(made))} rows ({made[sorted(made)[0]]}) and {last_step} meets "
                f"households after them ({reasons[last]}), so blocks will not bound the peak for this project"
            )
    return plan


MEETS_SUMMED = ("shadow pricing",)  # where households meet, the reasons a team of processes can add up


def _shared_alone(project: Project, plan: Plan, order, partitioned: frozenset[str]) -> str:
    """Why the shared phase cannot run on several processes ('' when it can). Each process holds a keyed share of the households
    and they add up zone counts where households meet; what a process cannot do for the others it refuses here."""
    # in a loop, what runs before it runs once in one process, and the shared phase of each pass is the loop's steps in it
    steps = plan.steps_in(SHARED, "in") if plan.loop is not None else plan.in_phase(SHARED)
    together = [(order[s.position], s) for s in steps]
    if not any(s.why in MEETS_SUMMED for _, s in together):
        return "no step in it has households meet where processes could add them up"
    for (pkg, i), planned in together:
        step = pkg.steps[i]
        if planned.why and planned.why not in (*MEETS_SUMMED, ZONES_ONLY, BEFORE_LOOP):
            return f"{planned} has households meet ({planned.why}), which processes do not add up yet"
        if step.kind != "python":
            continue
        c = project.contract(step)
        reads_split = sorted(t for t in c.reads if t in partitioned)
        whole = [t for t in c.written() if t not in partitioned] + sorted(c.measures)
        if c.skims:
            return f"{planned} writes skims"
        if not (c.written() or c.measures or c.log):
            if reads_split:
                return f"{planned} changes nothing in the world and reads {', '.join(reads_split)}, which each process holds a share of"
        elif whole and reads_split:
            return (
                f"{planned} reads {', '.join(reads_split)} (a share in each process) and writes {', '.join(whole)} "
                "(which every process holds whole)"
            )
    return ""


def _check_loop_order(plan: Plan) -> None:
    """In a pass the blocks come first and the steps that run once come after them: a step in blocks, or one that
    adds up what the blocks made, may not follow a step that runs once."""
    lp = plan.loop
    assert lp is not None
    once = [s for s in plan.steps if lp.holds(s.position) and s.phase == ONCE]
    if not once:
        return
    first = once[0]
    for s in plan.steps:
        if lp.holds(s.position) and s.phase == BLOCKS and s.position > first.position:
            plan.problems.append(
                f"--blocks: {s} runs in blocks but comes after {first}, which runs once a pass on the whole "
                f"region; blocks run first, so put {s} before {first} in loop {lp.name!r}"
            )
            return


OD_WHY = "its trips are added up over the blocks"  # what an od_matrices step's reason starts with
# the refusal's way out for a python step that reads a divided table and changes nothing or writes a whole table
SUMMARY_HINT = (
    " A summary in the package's models/summaries.yaml with `python:` runs once on every household, "
    "in the combine phase (docs/models/summaries.md)."
)
ZONES_ONLY = "no household table: runs once"
BEFORE_LOOP = "before the loop: runs once"


def _leading(run, order, touched, partitioned: frozenset[str]) -> int:
    """How many steps at the start of the run touch no table that blocks divide (accessibility reads and writes
    zones): they run once, in the shared phase, instead of again in every block."""
    n = 0
    for k, (pkg, i) in enumerate(order):
        t = touched.get(f"s:{pkg.name}:{i}")
        if t is None or any(w[0] in partitioned or w[0] in ("log", "od_matrices") for w in (*t.reads, *t.writes)):
            break
        if pkg.steps[i].kind == OD_MATRICES or run.loop_of(k) is not None:
            break
        n += 1
    return n


def _meets(project: Project, step: StepDecl, partitioned: frozenset[str]) -> str:
    """Why households meet inside this step ('' when they do not): the kind says so, or the model has capacity."""
    if step.kind != "model":
        return ""
    model = load_model(step.target, *step_model(step.options))
    name = step.options.get("kind")
    if name:
        kind = find_kind(name)
        said = kind.meets(model, step.options) if kind.meets else None
        if said:
            return said
    if isinstance(model, EntityChoice) and model.chooser in partitioned:
        if model.shadow_pricing is not None:
            return "capacity"
    elif not name and "shadow_pricing" in (step.options.get("with") or {}):
        return "shadow pricing"  # the expected method adds up every chooser's demand (summed across a team)
    return ""


def _check_reads(plan: Plan, order, touched, where, writes_od: dict[str, Planned]) -> None:
    """A step that runs after the split must not read what the shared phase made out of reach or what the combine phase makes:
    the matrices of an od_matrices step (summed in the combine phase), the matrices or choices of a step in the shared phase."""
    made_in_1: dict[tuple[str, str], Planned] = {}
    for (pkg, i), planned in zip(order, plan.steps):
        t = touched.get(f"s:{pkg.name}:{i}")
        if t is None:
            continue
        if planned.phase == SHARED:
            for w in t.writes:
                if w[0] in ("od_matrices", "log"):
                    made_in_1[w] = planned
            continue
        for w in sorted(t.reads):
            if w[0] == "od_matrices" and w in made_in_1 and planned.phase != SHARED:
                plan.problems.append(
                    f"--blocks: {planned} reads od_matrices.{w[1]}, which {made_in_1[w]} makes in the shared phase; its "
                    "matrices are not kept for a block or for the combine phase"
                )
            if w[0] == "log" and w in made_in_1:
                plan.problems.append(
                    f"--blocks: {planned} reads the choices of {w[1]}, which {made_in_1[w]} made in the shared phase; a "
                    "block's log holds only what the block chose"
                )
            if (
                w[0] == "od_matrices"
                and w[1] in writes_od
                and planned.phase == BLOCKS
                and planned is not writes_od[w[1]]
            ):
                plan.problems.append(
                    f"--blocks: {planned} reads od_matrices.{w[1]}, which {writes_od[w[1]]} adds up over the blocks "
                    f"in the combine phase, so {planned} would see one block's trips"
                )


def _rows_made(plan: Plan, order, touched, partitioned: frozenset[str]) -> dict[str, str]:
    """The tables other than households and persons whose rows the shared phase adds, with the step that does."""
    made: dict[str, str] = {}
    for (pkg, i), planned in zip(order, plan.steps):
        if planned.phase != SHARED:
            continue
        t = touched.get(f"s:{pkg.name}:{i}")
        for w in sorted(t.writes if t else ()):
            if w[1] == "*" and w[0] in partitioned and w[0] not in ("households", "persons"):
                made.setdefault(w[0], f"{planned}")
    return made


# ===================================================================== the run
@dataclass
class Outcome:
    """What a run in blocks did, as the last line of `run` says it."""

    blocks: int
    at_once: int
    rows: int  # choice rows
    phase_peaks_gb: dict  # the shared phase, the blocks phase, the combine phase: own memory at its peak, summed over the processes alive together (hub included)
    skipped: dict  # households and share
    slowest: str
    folder: Path | None
    seconds: dict = field(default_factory=dict)  # per phase
    households: int = 0  # the run's households, as the shared phase loaded them
    block_peaks_gb: list = field(default_factory=list)  # each block's peak, by block
    block_households: list = field(default_factory=list)  # each block's households, by block
    passes: list = field(default_factory=list)  # a loop in blocks: each pass's seconds and peak by phase (core.passes)
    loop_passes: int = 0  # a loop in blocks: how many passes it ran
    shared_procs: int = 1  # the processes the shared phase ran on, each with a keyed share of the households


def run(
    root: str | Path,
    packages: list[str] | None,
    plan: Plan,
    blocks: int,
    at_once: int,
    *,
    mode: str = "micro",
    run_id: str = DEFAULT_NAME,
    out: str | Path | None = None,
    name: str | None = None,
    options: dict | None = None,
    quiet: bool = False,
    flow: str | None = None,
    heartbeat: float | None = None,
    scenario: str | None = None,
    warm=None,
    warm_prices: Path | None = None,
) -> Outcome:
    """Run the project in `blocks` blocks, `at_once` of them at a time, by `plan` (which must have a split).
    With out, the saved run goes there as a run in one process saves it."""
    split = plan.split
    assert split is not None, "a plan with no split runs in one piece"
    scratch = None if out else tempfile.mkdtemp(prefix="choicegraph-blocks-")
    folder = Path(out) if out else Path(scratch)  # type: ignore[arg-type]
    job = Job(
        project=str(Path(root).resolve()),
        packages=packages,
        run_id=run_id,
        mode=mode,
        flow=flow,
        scenario=scenario,
        options={**(options or {}), SAVED_RUN: True},
        folder=str(folder),
        run_dir=str(folder / "shared" / "run"),
        save=True,
        quiet=quiet,
        extra={
            "split": [split.package, split.index],
            "options": options or {},
            "graph": plan.graph,
            "name": name or run_id,
            "heartbeat": heartbeat,  # seconds between the lines a long step says it is running; None: progress.HEARTBEAT
            "log_kept": out is not None,  # the blocks' steps-b<n>.log stay in `out`
            "warm": warm,  # a scenario's loop starts from the base run's final road times (core.warm.WarmStart)
            "warm_prices": warm_prices,  # and its shadow prices from the base run's (core.warm.base_prices)
        },
    )
    say = (lambda *_: None) if quiet else (lambda m: print(m, flush=True))
    t0 = time.perf_counter()
    seconds: dict = {}
    peaks: dict = {}
    specs = hand_over_specs(job)  # every block starts with what this process parsed and compiled
    try:
        if plan.loop is not None:  # the loop runs in passes
            from .passes import run_passes

            return run_passes(folder, job, plan, blocks, at_once, out is not None, say)
        # ---- the shared phase
        from .team import run_alone, run_team

        procs = plan.shared_processes(at_once, blocks)
        job.extra["shared_procs"] = procs
        if procs == 1:
            say("-> shared" + (f" (in one process: {plan.shared_alone})" if at_once > 1 and plan.shared_alone else ""))
        else:
            say(f"-> shared, on {procs} processes")
        with PeakWatch() as watch:
            if procs == 1:
                first = run_alone(job, _shared)
            else:
                first = _together(run_team(procs, job, _shared, env=threads_for(procs)))
        seconds["shared"] = round(time.perf_counter() - t0, 1)
        peaks["shared"] = watch.peak  # the hub and the process that runs the shared phase
        say(f"shared done in {seconds['shared']} s ({first['steps']} steps)")
        job.extra.update(skip_total=first["skip_total"], skipped=first["skipped"]["households"])
        # ---- the blocks phase
        t1 = time.perf_counter()
        say("-> blocks")
        with PeakWatch() as watch:
            results = run_blocks(blocks, at_once, job, say)
        seconds["blocks"] = round(time.perf_counter() - t1, 1)
        peaks["blocks"] = watch.peak  # the hub and the blocks alive together, summed
        # ---- the combine phase
        t2 = time.perf_counter()
        say("-> combine")
        from .combine import finish

        with PeakWatch() as watch:
            finish(folder, job, plan, first, results, out is not None)
        seconds["combine"] = round(time.perf_counter() - t2, 1)
        peaks["combine"] = watch.peak
        skipped = first["skipped"]["households"] + sum(r["skipped"]["households"] for r in results)
        share = skipped / first["skip_total"] if first["skip_total"] else 0.0
        return Outcome(
            blocks,
            at_once,
            first["rows"] + sum(r["rows"] for r in results),
            {k: (None if v is None else v / 1e9) for k, v in peaks.items()},
            {"households": skipped, "share": share},
            results[0]["slowest"],
            Path(out) if out else None,
            seconds,
            first["households"],
            [None if r["peak"] is None else r["peak"] / 1e9 for r in results],
            [r["households"] for r in results],
            shared_procs=procs,
        )
    finally:
        if specs is not None:
            specs.unlink(missing_ok=True)
        if scratch:
            shutil.rmtree(scratch, ignore_errors=True)


def describe(outcome: Outcome) -> str:
    """The last line of a run: what `choicegraph run` prints."""
    text = f"{outcome.rows:,} choice rows in {outcome.blocks} blocks, {outcome.at_once} at once"
    if outcome.loop_passes:
        text += f", {outcome.loop_passes} pass{'es' if outcome.loop_passes != 1 else ''} of the loop"
    return text


def _households(project) -> int:
    rows = project.world._rows.get("households")
    return 0 if rows is None else rows.height


# --------------------------------------------------------------------------- the shared phase, in a child process
def _shared(rank: int, size: int, job: Job, team) -> dict:
    from .progress import logger, memory
    from .project import Project
    from .project_decl import ProjectDecl

    cut_threads(size)
    where = shared_folders(job.folder, size)[rank]
    handler = None
    if rank == 0 and not job.quiet:  # one process says its steps: they are every process's steps
        handler = logging.StreamHandler(sys.stdout)
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    project = Project(
        ProjectDecl.load(job.project, flow=job.flow, scenario=job.scenario),
        job.packages,
        run_id=job.run_id,
        run_dir=Path(job.run_dir or job.folder) if size == 1 else where / "run",
        team=team,
        graph=job.extra.get("graph"),  # described once, by the command: a process need not do it again
        **job.options,
    )
    project.progress.where = shared_label(rank, size)
    project.warm_prices = job.extra.get("warm_prices")
    project.log.stream_to(where / "log")
    if size > 1 and project.skip._total is None:  # a project with no inputs: every process still adds its share up
        project.skip.share_total(team)
    skip_total = project.skip.total()  # the whole region's weight, before any household is skipped
    loop_first = job.extra.get("loop_first")
    if loop_first is None:
        package, index = job.extra["split"]
        project.run_until_at(project.declarations.packages[package], index, mode=job.mode, save=where)
    else:  # the steps before the loop run once, whatever they are; each pass starts from what they left
        project.run_range(0, loop_first, job.mode)
        project._upto = (loop_first, False)
        project.save(where)
    if handler is not None:
        logger.removeHandler(handler)
    return {
        "rows": project.log.count(),
        "peak": memory().peak,
        "households": _households(project),
        "skipped": project.skip.summary(),
        "skip_total": skip_total,
        "skipped_ids": sorted(project.skip._skipped),
        "steps": len(project.progress.rows),
        "versions": project.world.skim_catalog.version_records(),
    }


def cut_threads(size: int) -> None:
    """The cores shared out among `size` processes alive together (Numba's threads; Polars' and BLAS's are cut by the
    environment the processes start with, team.threads_for)."""
    if size > 1 and _cores.share_numba_threads():
        import numba

        numba.set_num_threads(max(1, min(numba.get_num_threads(), _cores.available() // size)))


def _together(firsts: list[dict]) -> dict:
    """What the shared phase on several processes returns, as one process would: counts add up, the rest is every
    process's own."""
    skipped = sum(f["skipped"]["households"] for f in firsts)
    total = firsts[0].get("skip_total", 0)  # a pass's shared phase has the run's total from the hub
    return {
        **firsts[0],
        "rows": sum(f["rows"] for f in firsts),
        "peak": None if any(f["peak"] is None for f in firsts) else sum(f["peak"] for f in firsts),
        "households": sum(f["households"] for f in firsts),
        "skipped": {"households": skipped, "share": skipped / total if total else 0.0},
        "skipped_ids": sorted({i for f in firsts for i in f["skipped_ids"]}),
    }


# --------------------------------------------------------------------------- the blocks phase, a process for each block
def run_blocks(blocks: int, at_once: int, job: Job, say, label: str = "") -> list[dict]:
    """The blocks, `at_once` alive at a time (a spawned process each, so its memory goes back when it ends).
    The first to fail stops the others and its error is raised here. Returns what each block returned, by block."""
    ctx = mp.get_context("spawn")
    skipped = ctx.Value("q", int(job.extra.get("skipped", 0)))
    env = threads_for(at_once)
    before = {k: os.environ.get(k) for k in env}
    waiting = list(range(blocks))
    alive: dict[int, tuple[Any, Connection, float]] = {}
    results: dict[int, dict] = {}
    try:
        os.environ.update(env)
        while waiting or alive:
            while waiting and len(alive) < at_once:
                rank = waiting.pop(0)
                mine, theirs = ctx.Pipe()
                p = ctx.Process(
                    target=_block_main, args=(rank, blocks, at_once, theirs, skipped, job), name=f"block-{rank}"
                )
                p.start()
                theirs.close()
                where = (
                    f"   (full table: steps-{block_label(rank, blocks).strip()}.log)"
                    if job.extra.get("log_kept")
                    else ""
                )
                say(f"{label}block {rank + 1} of {blocks} started{where}")
                alive[rank] = (p, mine, time.perf_counter())
            ready = wait([c for _, c, _ in alive.values()] + [p.sentinel for p, _, _ in alive.values()])
            for rank in sorted(alive):
                proc, conn, began = alive[rank]
                if conn in ready:
                    try:
                        op, _, value = conn.recv()
                    except EOFError:
                        op, value = "died", None
                elif proc.sentinel in ready and not conn.poll():
                    op, value = "died", None
                else:
                    continue
                if op == "done":
                    results[rank] = value
                    del alive[rank]
                    proc.join(timeout=30)
                    peak = value["peak"]
                    job.extra["block_seconds"] = (
                        time.perf_counter() - began
                    )  # blocks that start now can say how long is left
                    say(
                        f"{label}block {rank + 1} of {blocks} done in {time.perf_counter() - began:.1f} s"
                        + ("" if peak is None else f", {peak / 1e9:.2f} GB peak")
                    )
                elif op == "failed":
                    _stop_blocks(alive, rank)
                    raise value
                else:
                    _stop_blocks(alive, rank)
                    raise TeamError(f"block {rank + 1} died (exit code {proc.exitcode}); it may have run out of memory")
    finally:
        for p, c, _ in alive.values():
            if p.is_alive():
                p.terminate()
        for p, c, _ in alive.values():
            p.join(timeout=10)
            c.close()
        for k, v in before.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    return [results[r] for r in range(blocks)]


def _stop_blocks(alive: dict, failed: int) -> None:
    for rank, (p, _, _) in alive.items():
        if rank != failed and p.is_alive():
            p.terminate()


def block_label(rank: int, blocks: int) -> str:
    """What starts each console line of block `rank`: b1, b2, ... padded so the columns of all blocks line up."""
    return f"b{rank + 1}".ljust(len(str(blocks)) + 1)


def shared_label(rank: int, size: int) -> str:
    """Which process of the shared phase wrote a line of progress.jsonl: shared, or shared-1, shared-2, ... on several."""
    return "shared" if size == 1 else f"shared-{rank + 1}"


def block_folder(base: str | Path, rank: int) -> Path:
    return Path(base) / "blocks" / str(rank)


def shared_folders(base: str | Path, processes: int, name: str = "shared") -> list[Path]:
    """The saves of the shared phase: `name`/ for one process, `name`/<rank>/ for each of several (each a keyed share of the
    households, saved as a checkpoint). A loop's pass saves its shared phase as passes/<k>/shared_steps."""
    where = Path(base) / name
    return [where] if processes == 1 else [where / str(r) for r in range(processes)]


def block_source(source: str | list[str], rank: int, blocks: int) -> Path:
    """The save of the shared phase that block `rank` of `blocks` loads its households from: `source` is one folder, or the
    folders of the processes of the shared phase (which divide the blocks, so block b is inside process b // (blocks / N))."""
    if isinstance(source, list):
        return Path(source[rank // (blocks // len(source))])
    return Path(source)


def shared_of_block(job: Job, rank: int, blocks: int) -> Path:
    """The save of the shared phase that block `rank` of `blocks` loads its households from. The shared phase ran on `processes`
    processes, which divide the blocks: the keyed split is nested (block b of B is inside process
    b // (B / N) of N), so a block reads the one save that holds its households."""
    return block_source(
        [str(p) for p in shared_folders(job.folder, int(job.extra.get("shared_procs", 1)))], rank, blocks
    )


def _block_main(rank: int, blocks: int, at_once: int, conn: Connection, skipped, job: Job) -> None:
    import pickle
    import traceback

    try:
        take_specs(job)
        result = _block(rank, blocks, at_once, skipped, job)
        conn.send(("done", "", result))
    except BaseException as exc:  # noqa: BLE001 - reported to the hub, which raises it
        try:
            pickle.loads(pickle.dumps(exc))
            reported: BaseException = exc
        except Exception:
            reported = TeamError(f"{type(exc).__name__}: {exc}")
        try:
            conn.send(("failed", traceback.format_exc(), reported))
        except (OSError, BrokenPipeError):
            pass
    finally:
        conn.close()


def _block(rank: int, blocks: int, at_once: int, skipped, job: Job) -> dict:
    from .progress import Compact, console, console_handler, logger, memory
    from .project import Project

    if _cores.share_numba_threads():  # the cores shared out among the blocks alive together
        import numba

        numba.set_num_threads(max(1, min(numba.get_num_threads(), _cores.available() // at_once)))
    where = block_folder(job.folder, rank) / "save"
    handlers: list[tuple[logging.Logger, logging.Handler]] = []
    # the table of the steps (rows, peak, engine) goes to the block's steps-b<n>.log; the console gets a short line a step
    if not job.quiet:
        Path(job.folder).mkdir(parents=True, exist_ok=True)  # a pass of a loop has no folder until its blocks save
        handlers.append(
            (logger, logging.FileHandler(Path(job.folder) / f"steps-{block_label(rank, blocks).strip()}.log"))
        )
        handlers.append((console, console_handler()))
    for log, handler in handlers:
        log.addHandler(handler)
        log.setLevel(logging.INFO)
        log.propagate = False
    team = BlockTeam(rank, blocks, where, skipped)
    inside = job.extra.get("block")  # a pass of a loop in blocks (core.passes): which save to carry on from, how far
    if inside is None:
        project = Project.resume(shared_of_block(job, rank, blocks), where, team=team)
    else:
        source = inside["source"]
        project = Project.resume(
            block_folder(source, rank) / "save" if inside["per_block"] else block_source(source, rank, blocks),
            where,
            team=team,
            keep_log=inside["per_block"],  # the steps after a loop read the choices the pass's blocks made
            skims=inside["versions"],
        )
    if job.extra.get("graph") is not None:
        project.graph = job.extra["graph"]
    project.skip._total = float(job.extra["skip_total"])
    project.progress.where = block_label(rank, blocks).strip()
    if not job.quiet:
        project.progress.compact = Compact(
            block_label(rank, blocks), job.extra.get("block_seconds"), job.extra.get("heartbeat")
        )
    if inside is None:
        project.finish()
    else:
        from .passes import enter_pass

        stop = enter_pass(project, inside, block=True)
        project.run_range(project._upto[0] if project._upto else 0, stop, job.mode)
        project._upto = (stop, False)
    from .combine import write_sums

    write_sums(project, where)  # the summaries the combine phase adds up, from this block's households
    project.save(where, final=False)
    for log, handler in handlers:
        log.removeHandler(handler)
        handler.close()
    return {
        "rows": project.log.count(),
        "peak": memory().peak,
        "households": _households(project),
        "skipped": project.skip.summary(),
        "skipped_ids": sorted(project.skip._skipped),
        "slowest": project.progress.slowest(),
        "steps": len(project.progress.rows),
    }
