"""The plan of a run in blocks: the phase every step runs in (core.packages.phases), worked out from the declarations
before anything runs.

`make_plan` loads no data and starts no process. It finds the last step where households meet, says which steps run
together, in the blocks, once a pass of a loop or after the blocks, and refuses what a block cannot do, naming the steps
(`Plan.problems`). The run (core.parallel.blocks, core.parallel.passes, core.parallel.combine), the budget and `lint
--blocks` only read the plan.

A step that adds up households (od_matrices) is run in each block for its own households and the shares are
added up in the combine phase; a python step that changes nothing in the world (it writes a file) is put off to the combine phase.
Both are allowed only when no step that runs in a block reads what they make.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from ...yaml_lines import shown
from ..packages.contract import LOG
from ..packages.depends import ALL, node_id, stored
from ..packages.phases import BLOCKS, COMBINE, ONCE, SHARED
from ..steps.own_block import one_number
from ..tables.matrices import OD_MATRICES
from ..tables.summaries import whole_region
from ..world.links import partitioned_entities

if TYPE_CHECKING:
    from ..lint.graph import SystemGraph
    from ..packages.runplan import PlanLoop
    from ..project import Project


@dataclass
class Planned:
    """One step of the run order and the phase it runs in."""

    package: str
    index: int
    label: str
    phase: int
    why: str = ""
    position: int = 0  # in the run plan (core.packages.runplan)
    summed: bool = False  # households meet in it, and several processes can add up what they meet over

    def __str__(self) -> str:
        return f"{self.package}.{self.label}"


@dataclass
class Plan:
    graph: SystemGraph  # the described system, which every process of the run is handed
    steps: list[Planned] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    made: dict[str, str] = field(
        default_factory=dict
    )  # tables whose rows the shared phase adds, with the step that does
    loop: PlanLoop | None = None  # the loop that runs in passes (core.parallel.passes); None: none does
    shared_alone: str = (
        ""  # why the shared phase runs in one process whatever --workers says ('' : it may run on several)
    )
    # the summaries the combine phase works out from every household's rows, with why: it loads the columns they read
    # (the others each block adds up for its households, core.parallel.combine)
    whole_summaries: dict[str, str] = field(default_factory=dict)
    # where the project's own Python works out one number from all the rows of a table of which each block, or each process
    # of the shared phase (True), holds a part
    own_numbers: list[tuple[str, bool]] = field(default_factory=list)

    def own_note(self, shared: bool, mark: str = "") -> str:
        """What to say of own_numbers, '' for none. shared: also of those that only several processes of the shared phase
        divide, with `mark` behind each."""
        said = [f"{text}{mark if of_shared else ''}" for text, of_shared in self.own_numbers if shared or not of_shared]
        if not said:
            return ""
        return (
            f"in a run in blocks, this code gets the number of its block's rows, not of all rows: {'; '.join(said)}. Work "
            "it out in the `python:` function of the input, which gets the whole table, or run with `--blocks 1` "
            "(docs/models/write-your-own-step.md, Blocks and chunks)"
        )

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

    # ---- a run with a loop in blocks (core.parallel.passes): before the loop, each pass, then after the last pass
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
            split = sorted(partitioned.intersection(table for table, _ in stored(decl, {(name, d)})))
            if split:
                plan.problems.append(
                    f"--blocks: {name}.{d} works out from {', '.join(split)}, which blocks divide between them, so "
                    "each block would add up only its own households"
                )
    meets = {k: m for k, (pkg, i) in enumerate(order) if (m := pkg.steps[i].meets(decl, partitioned)).why}
    summed = {k for k, m in meets.items() if m.summed}
    reasons = {k: m.why for k, m in meets.items()}
    last = max(reasons, default=-1)
    lead = _leading(run, order, touched, partitioned)  # steps before any that touches a household table
    if lead > last + 1:
        for k in range(last + 1, lead):
            reasons[k] = ZONES_ONLY
        last = lead - 1
    # a loop that reaches past the shared phase runs in passes (core.parallel.passes): what comes before it runs once,
    # in one process, and the shared phase of each pass is the loop's steps up to the last where households meet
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
            Planned(pkg.name, i, step.label, SHARED if k <= last else BLOCKS, reasons.get(k, ""), k, k in summed)
        )
    # steps in blocks: what a block cannot do
    where = {id(pkg.steps[i]): s for (pkg, i), s in zip(order, plan.steps)}
    writes_od: dict[str, Planned] = {}  # od_matrices NAME -> the step that sums it
    for k, ((pkg, i), planned) in enumerate(zip(order, plan.steps)):
        step = pkg.steps[i]
        if step.joins() and planned.phase == SHARED:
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
        says = step.in_blocks(project, partitioned, loop is not None)
        if says.refused:
            plan.problems.append(f"--blocks: {planned} {says.refused}")
        planned.phase, planned.why = says.phase, says.why
        for table, name in t.writes if (t := touched.get(node_id(pkg.name, i))) else ():
            if table == OD_MATRICES:
                writes_od[name] = planned
    if plan.loop is not None:
        _check_loop_order(plan)
    plan.shared_alone = _shared_alone(project, plan, order, partitioned)
    _check_reads(plan, order, touched, where, writes_od)
    plan.own_numbers = _own_numbers(project, plan, order, partitioned)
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


def _shared_alone(project: Project, plan: Plan, order, partitioned: frozenset[str]) -> str:
    """Why the shared phase cannot run on several processes ('' when it can). Each process holds a keyed share of the households
    and they add up zone counts where households meet; what a process cannot do for the others it refuses here."""
    # in a loop, what runs before it runs once in one process, and the shared phase of each pass is the loop's steps in it
    steps = plan.steps_in(SHARED, "in") if plan.loop is not None else plan.in_phase(SHARED)
    together = [(order[s.position], s) for s in steps]
    if not any(s.summed for _, s in together):
        return "no step in it has households meet where processes could add them up"
    for (pkg, i), planned in together:
        step = pkg.steps[i]
        if planned.why and not planned.summed and planned.why not in (ZONES_ONLY, BEFORE_LOOP):
            return f"{planned} has households meet ({planned.why}), which processes do not add up yet"
        why = step.alone(project, partitioned)
        if why:
            return f"{planned} {why}"
    return ""


def _own_numbers(project: Project, plan: Plan, order, partitioned: frozenset[str]) -> list[tuple[str, bool]]:
    """Plan.own_numbers, of the files of the project and of those it extends: an extension's code is not the user's."""
    folders, lp = project.decl.folders, plan.loop
    code: list[tuple[str, Path | None, str, str, bool]] = []  # whose, its file, the function, its second argument
    if project.decl.data and lp is None:  # before a loop in passes, one process loads the tables
        file, _, function = project.decl.data.partition(":")
        code.append(("data:", next((f / file for f in folders if (f / file).exists()), None), function, "", True))
    for (pkg, i), s in zip(order, plan.steps):
        if s.phase == BLOCKS or (s.phase == SHARED and (lp is None or lp.holds(s.position))):
            for name, second in pkg.steps[i].functions():
                module, _, function = name.rpartition(".")
                code.append((str(s), pkg.find(f"{module}.py"), function, second, s.phase == SHARED))
    return [
        (f"{shown(path)}:{line} ({whose}) {what}", shared)
        for whose, path, function, second, shared in code
        if path is not None and any(path.is_relative_to(f) for f in folders) and not (shared and plan.shared_alone)
        for line, what in one_number(path, function, partitioned | {LOG}, second)
    ]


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


ZONES_ONLY = "no household table: runs once"
BEFORE_LOOP = "before the loop: runs once"


def _leading(run, order, touched, partitioned: frozenset[str]) -> int:
    """How many steps at the start of the run touch no table that blocks divide (accessibility reads and writes
    zones): they run once, in the shared phase, instead of again in every block."""
    n = 0
    for k, (pkg, i) in enumerate(order):
        t = touched.get(node_id(pkg.name, i))
        if t is None or any(w[0] in partitioned or w[0] in ("log", "od_matrices") for w in (*t.reads, *t.writes)):
            break
        if run.loop_of(k) is not None:
            break
        n += 1
    return n


def _check_reads(plan: Plan, order, touched, where, writes_od: dict[str, Planned]) -> None:
    """A step that runs after the split must not read what the shared phase made out of reach or what the combine phase makes:
    the matrices of an od_matrices step (summed in the combine phase), the matrices or choices of a step in the shared phase."""
    made_in_1: dict[tuple[str, str], Planned] = {}
    a_blocks_own = ""  # the last model that chose in the blocks
    for (pkg, i), planned in zip(order, plan.steps):
        t = touched.get(node_id(pkg.name, i))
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
            if w == ("log", ALL) and planned.phase == BLOCKS and not pkg.steps[i].joins():  # which looks in the saves
                chosen = [name for where, name in made_in_1 if where == "log" and name != ALL]
                if chosen:
                    way_out = f'. Name the model it needs: step.log.choices("{a_blocks_own}")' if a_blocks_own else ""
                    plan.problems.append(
                        f"--blocks: {planned} reads the choice log, and a block's holds only what the block chose: not the "
                        f"choices of {', '.join(sorted(chosen))}, made in the shared phase{way_out}"
                    )
            if w[0] == "log" and w in made_in_1 and planned.phase == BLOCKS:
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
        a_blocks_own = next((name for where, name in sorted(t.writes) if where == "log" and name != ALL), a_blocks_own)


def _rows_made(plan: Plan, order, touched, partitioned: frozenset[str]) -> dict[str, str]:
    """The tables other than households and persons whose rows the shared phase adds, with the step that does."""
    made: dict[str, str] = {}
    for (pkg, i), planned in zip(order, plan.steps):
        if planned.phase != SHARED:
            continue
        t = touched.get(node_id(pkg.name, i))
        for w in sorted(t.writes if t else ()):
            if w[1] == "*" and w[0] in partitioned and w[0] not in ("households", "persons"):
                made.setdefault(w[0], f"{planned}")
    return made
