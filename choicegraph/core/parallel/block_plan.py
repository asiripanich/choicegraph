"""The plan of a run in blocks: the phase every step runs in (core.packages.block_phases), worked out from the declarations
before anything runs.

`make_plan` loads no data and starts no process. It finds the steps where households meet, says which steps run
together, in the blocks, once a pass of a loop or after the blocks, and refuses what a block cannot do, naming the steps
(`Plan.problems`). The run (core.parallel.blocks, core.parallel.loop_passes, core.parallel.combine_phase), the budget and `check
--blocks` only read the plan.

    shared      the first steps, up to the last where households meet before any step makes tours or trips
    parts       the steps after them, each next to those that are divided alike (`Part`): in the run's number of blocks,
                in a number of their own (blocks: 4 in a step's settings), or together, every household at once, where
                households meet in a step or it asks for that (blocks: 1). A part starts from what the one before saved
    combine     what is left for the whole region

A step that adds up households (od_matrices) is run in each block for its own households and the shares are
added up in the combine phase; a python step that changes nothing in the world (it writes a file) is put off to the combine phase.
Both are allowed only when no step that runs in a block reads what they make.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

from ...yaml_lines import shown
from ..packages.block_phases import BLOCKS, COMBINE, ONCE, SHARED, TOGETHER
from ..packages.declarations import HOUSEHOLDS, Declarations, StepDecl
from ..packages.reads_and_writes import LOG
from ..packages.step_dependencies import ALL, Touched, node_id, stored
from ..steps.steps import MatricesStep
from ..steps.whole_table_values import one_number
from ..tables.matrices import OD_MATRICES
from ..tables.summaries import whole_region
from ..world.links import partitioned_entities

if TYPE_CHECKING:
    from ..check.graph import SystemGraph
    from ..packages.run_order import PlanLoop, RunPlan
    from ..project import Project


@dataclass
class Planned:
    """One step of the run order and the phase it runs in."""

    package: str
    index: int
    label: str
    phase: int
    why: str = ""
    position: int = 0  # in the run plan (core.packages.run_order)
    summed: bool = False  # households meet in it, and several processes can add up what they meet over
    blocks: int | None = None  # the number of blocks its settings ask for; None: the run's

    def __str__(self) -> str:
        return f"{self.package}.{self.label}"


@dataclass(frozen=True)
class Part:
    """Steps after the shared phase, one after another, whose households are divided alike."""

    steps: list[Planned]
    stop: int  # the position in the run plan where the next part begins
    together: bool = False  # every household at once
    own: int | None = None  # the number of blocks its steps ask for; None: the run's
    alone: str = ""  # of a part that runs together: why one process runs it whatever --workers says

    def processes(self, at_once: int) -> int:
        """How many processes run a part that runs together: several where they can add up what households meet over."""
        return 1 if self.alone else max(1, at_once)

    @property
    def name(self) -> str:
        """What the lines of a run call it."""
        return "together" if self.together else "blocks" if self.own is None else f"{self.own} blocks"

    @property
    def note(self) -> str:
        """The steps of a part that is no other one's rest, behind its name."""
        some = ", ".join(map(str, self.steps[:2])) + (", ..." if len(self.steps) > 2 else "")
        return f" ({some})" if self.together or self.own is not None else ""


@dataclass
class Plan:
    graph: SystemGraph  # the described system, which every process of the run is handed
    steps: list[Planned] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    made: dict[str, str] = field(
        default_factory=dict
    )  # tables whose rows the shared phase adds, with the step that does
    loop: PlanLoop | None = None  # the loop that runs in passes (core.parallel.loop_passes); None: none does
    shared_alone: str = (
        ""  # why the shared phase runs in one process whatever --workers says ('' : it may run on several)
    )
    alone: dict[int, str] = field(default_factory=dict)  # Part.alone of the part that begins at a position
    # the summaries the combine phase works out from every household's rows, with why: it loads the columns they read
    # (the others each block adds up for its households, core.parallel.combine_phase)
    whole_summaries: dict[str, str] = field(default_factory=dict)
    # where the project's own Python works out one number from all the rows of a table of which each block, or each process
    # of the shared phase (True), holds a part
    own_numbers: list[tuple[str, bool]] = field(default_factory=list)
    # why a run that nobody asked to divide stays in one piece where that fits the memory: blocks could change what it does
    whole_because: str = ""
    # the position of the first step that leaves something for the end of the run (trips to add up, a file in parts), or that
    # is in a loop: a run in blocks makes its checkpoints, and carries on from one, up to it (core.parallel.block_checkpoints)
    left_from: int = 0

    def places(self) -> list[int]:
        """The positions of the steps that a run in blocks can make a checkpoint before: not the first."""
        return list(range(1, min(self.left_from + 1, len(self.steps))))

    def own_note(self, shared: bool, mark: str = "") -> str:
        """What to say of own_numbers, '' for none. shared: also of those that only several processes of the shared phase
        divide, with `mark` behind each."""
        said = [f"{text}{mark if of_shared else ''}" for text, of_shared in self.own_numbers if shared or not of_shared]
        if not said:
            return ""
        return (
            f"in a run in blocks, this code gets the number of its block's rows, not of all rows: {'; '.join(said)}. Give "
            "the step `blocks: 1`, so that it runs on every household together, or work it out in the `python:` function of "
            "the input, which gets the whole table (docs/models/write-your-own-step.md, Blocks and chunks)"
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

    # ---- a run with a loop in blocks (core.parallel.loop_passes): before the loop, each pass, then after the last pass
    def steps_in(self, phase: int, where: str) -> list[Planned]:
        """The steps of a phase `where`: "before" the loop, "in" it or "after" it (a plan with no loop: all "before")."""
        return [s for s in self.steps if s.phase == phase and self._is(where, s.position)]

    def _is(self, where: str, position: int) -> bool:
        lp = self.loop
        if lp is None:
            return where == "before"
        return {"before": position < lp.first, "in": lp.holds(position), "after": position > lp.last}[where]

    def parts(self, where: str = "before") -> list[Part]:
        """The steps after the shared phase of the run ("before" the loop: a plan with no loop), of a pass of the loop ("in"
        it) or after the loop, in parts. What a pass does once after its blocks, and what the combine phase does, is in none."""
        alike = lambda one, other: one.phase == other.phase and (one.phase == TOGETHER or one.blocks == other.blocks)
        found: list[list[Planned]] = []
        for s in self.steps:
            if s.phase not in (BLOCKS, TOGETHER) or not self._is(where, s.position):
                continue
            if found and alike(found[-1][0], s):
                found[-1].append(s)
            else:
                found.append([s])
        end = len(self.steps)
        if where == "in" and self.loop is not None:
            end = min([s.position for s in self.steps_in(ONCE, "in")], default=self.loop.last + 1)
        stops = [*(steps[0].position for steps in found[1:]), end]
        out = []
        for (first, *rest), stop in zip(found, stops):
            together = first.phase == TOGETHER
            own = None if together else first.blocks
            out.append(Part([first, *rest], stop, together, own, self.alone.get(first.position, "")))
        if not out and self.loop is None and where == "before":
            out.append(Part([], end))  # every step runs once: the blocks still add up their summaries
        return out

    def ran_in(self, position: int) -> str:
        """Where the step at a position is, as `parts` and `steps_in` say it."""
        return next(where for where in ("before", "in", "after") if self._is(where, position))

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
        """What `run` prints and `check --blocks` shows: where the blocks start and what is put off."""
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
            if self.shared_alone:
                out.append(f"shared runs in one process: {self.shared_alone}")
            out += _part_lines(self.parts(), last=True)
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
        out += [f"  {line}" for line in _part_lines(self.parts("in"))]
        for s in self.steps_in(ONCE, "in"):
            out.append(f"  once a pass, after the blocks: {s}")
        out += [f"after the last pass, {line}" for line in _part_lines(self.parts("after"), last=True)]
        for s in self.steps_in(COMBINE, "after"):
            out.append(f"combine: {s}" + (f" ({s.why})" if s.why else ""))
        return out


def _part_lines(parts: list[Part], last: bool = False) -> list[str]:
    """A line for each part. last: the run ends with them."""
    out = []
    for part in parts:
        if not part.steps:
            continue
        first, end, why = part.steps[0], part.steps[-1], sorted({s.why for s in part.steps if s.why})
        if part is parts[-1] and last and not part.together:
            which = f"from {first} on"
        else:
            which = str(first) if first is end else f"from {first} to {end}"
        out.append(f"{part.name}: {which}" + (f" ({'; '.join(why)})" if part.together else ""))
        if part.together and part.processes(2) == 1 and any(s.summed for s in part.steps):
            out.append(f"together runs in one process: {part.alone}")
    return out


def make_plan(project: Project, graph: SystemGraph) -> Plan:
    """The phase of every step of a project, from its declarations alone (no data is loaded)."""
    plan = _plan(project, graph)
    if plan.problems or (plan.in_phase(TOGETHER) and not plan.in_phase(BLOCKS)):
        whole = _plan(project, graph, apart=False)
        if not plan.problems:  # nothing is left for blocks
            return whole
        if not whole.problems:
            plan = replace(whole, notes=[*whole.notes, plan.problems[0].replace("--blocks:", "in blocks,", 1)])
    return replace(plan, whole_because=_whole_because(project, plan))


def _whole_because(project: Project, plan: Plan) -> str:
    """Plan.whole_because."""
    if plan.own_numbers:
        text, _ = plan.own_numbers[0]
        return f"blocks would change a number that the project's own code works out from every row: {text}"
    if not plan.shared_alone and plan.loop is None:
        return ""  # its processes check the rows below as they load them (core.world.input_checks), and stop the run
    decl = project.declarations
    divided = partitioned_entities(decl)
    filled = {pair for t in plan.graph.touched for pair in t.writes}  # by a step, so not from the input
    for table in sorted(divided.intersection(project.decl.inputs) - {HOUSEHOLDS}):
        links = [link.name for link in decl.one_links(table) if link.target in divided]
        given = [name for name in links if (table, name) not in filled]
        if len(given) > 1:
            return f"a row of {table} can belong to two households, by {' and '.join(given)}, and a row is in one block"
    return ""


def _plan(project: Project, graph: SystemGraph, apart: bool = True) -> Plan:
    """The plan. apart: a step where households meet after tours or trips are made runs in a part of its own, between
    blocks; False has the shared phase go on to the last such step, for a project where a step on the way cannot run in
    blocks."""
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
    asked = {k: n for k, (pkg, i) in enumerate(order) if (n := pkg.steps[i].blocks) is not None}
    meets = {k: m for k, (pkg, i) in enumerate(order) if (m := pkg.steps[i].meets(decl, partitioned)).why}
    summed = {k for k, m in meets.items() if m.summed}
    # the steps that every household runs together, with why
    alike = {k: ASKED for k, n in asked.items() if n == 1} | {k: m.why for k, m in meets.items()}
    # the shared phase ends before a step that asks for blocks, and with the last step that runs together before there are
    # tours or trips: from then on it would hold most of what a run holds
    until = min([k for k, n in asked.items() if n > 1], default=len(order))
    if apart:
        until = min(until, _first_rows(order, touched, partitioned) + 1)
    last = max((k for k in alike if k < until), default=-1)
    reasons = {k: why for k, why in alike.items() if k <= last}
    lead = _leading(run, order, touched, partitioned)  # steps before any that touches a household table
    if lead > last + 1:
        for k in range(last + 1, lead):
            reasons[k] = ZONES_ONLY
        last = lead - 1
    # a loop that reaches past the shared phase runs in passes (core.parallel.loop_passes): what comes before it runs once,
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
        phase = SHARED if k <= last else TOGETHER if k in alike else BLOCKS
        why = reasons.get(k, "") if phase != TOGETHER else alike[k]
        plan.steps.append(Planned(pkg.name, i, step.label, phase, why, k, k in summed, asked.get(k)))
    # steps in blocks: what a block cannot do
    writes_od: dict[str, Planned] = {}  # od_matrices NAME -> the step that sums it
    for k, ((pkg, i), planned) in enumerate(zip(order, plan.steps)):
        step = pkg.steps[i]
        if step.joins() and planned.phase == SHARED:
            plan.problems.append(
                f"--blocks: {planned} writes each household's rows, but households meet in {plan.steps[last]} after it, "
                "so it would run once on every household together and leave nothing for the blocks; put it last"
            )
        if (n := planned.blocks) is not None and (wrong := _wrong_blocks(planned, n, step, k in meets, reasons.get(k))):
            plan.problems.append(f"--blocks: {planned} {wrong}")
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
        writes = t.writes if (t := touched.get(node_id(pkg.name, i))) else ()
        if loop is not None and any(table == "skims" for table, _ in writes):
            wrong = says.refused  # what it writes is for the next pass, which a process that runs once a pass sees to
        else:
            wrong = step.in_order(project, partitioned)
        if planned.phase == TOGETHER and wrong:
            plan.problems.append(f"--blocks: {planned} {wrong}")
        elif planned.phase == BLOCKS and says.refused:
            said = says.refused
            if not wrong and not planned.blocks:
                said = f"{said.removesuffix('.')}. With blocks: 1 in its settings it runs on every household together"
            plan.problems.append(f"--blocks: {planned} {said}")
        if planned.phase == BLOCKS or says.phase != BLOCKS:
            planned.phase, planned.why = says.phase, says.why
        for table, name in writes:
            if table == OD_MATRICES:
                writes_od[name] = planned
    if plan.loop is not None:
        _check_loop_order(plan)
    _run_before_a_change(plan, decl, touched)
    # in a loop, what runs before it runs once in one process, and the shared phase of each pass is the loop's steps in it
    together = plan.steps_in(SHARED, "in") if plan.loop is not None else plan.in_phase(SHARED)
    plan.shared_alone = _alone(project, together, order, partitioned)
    for part in (part for where in ("before", "in", "after") for part in plan.parts(where) if part.together):
        plan.alone[part.steps[0].position] = _alone(project, part.steps, order, partitioned)
    _check_reads(plan, order, touched, writes_od)
    plan.own_numbers = _own_numbers(project, plan, order, partitioned)
    plan.left_from = next(
        (s.position for (pkg, i), s in zip(order, plan.steps) if _leaves(plan, run, pkg.steps[i], s)), len(order)
    )
    before_loop = reasons.get(last) == BEFORE_LOOP
    made = plan.made = _rows_made(plan, order, touched, partitioned, last if before_loop else last - 1)
    if made:
        last_step = plan.steps[last]
        if before_loop:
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


def _wrong_blocks(planned: Planned, n: int, step: StepDecl, meets: bool, shared: str | None) -> str:
    """What is wrong with the blocks: a step asks for, '' when nothing is. shared: why it runs once with the shared phase."""
    if n == 1:
        if step.joins():
            return "writes each household's rows, which every block does for its own: leave out its blocks: 1"
        if isinstance(step, MatricesStep):
            return "adds up trips, which blocks do together: leave out its blocks: 1"
        return ""
    if meets:
        return (
            f"asks for blocks: {n}, and households meet in it ({planned.why}), so it runs on every household together"
        )
    if shared is not None:
        return f"asks for blocks: {n}, and it runs once, with the steps before the blocks ({shared})"
    return ""


def _leaves(plan: Plan, run: RunPlan, step: StepDecl, planned: Planned) -> bool:
    """Whether a step leaves something for the end of the run, or is in a loop (Plan.left_from)."""
    waits = planned.phase in (COMBINE, ONCE) or step.joins() or isinstance(step, MatricesStep)
    return waits or run.loop_of(planned.position) is not None


def _first_rows(order, touched, partitioned: frozenset[str]) -> int:
    """The position of the first step that adds rows to a table of households other than households and persons (tours),
    or how many steps there are."""
    for k, (pkg, i) in enumerate(order):
        t = touched.get(node_id(pkg.name, i))
        if any(name == ALL and _of_days(table, partitioned) for table, name in (t.writes if t else ())):
            return k
    return len(order)


def _of_days(table: str, partitioned: frozenset[str]) -> bool:
    """Whether a table's rows are what households do (tours, trips), and not the households themselves."""
    return table in partitioned and table not in (HOUSEHOLDS, "persons")


def _alone(project: Project, steps: list[Planned], order, partitioned: frozenset[str]) -> str:
    """Why steps that run together cannot run on several processes ('' when they can). Each process holds a keyed share of the
    households and they add up zone counts where households meet; what a process cannot do for the others it refuses here."""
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
    whole = {s.position: part.alone for w in ("before", "in", "after") for part in plan.parts(w) for s in part.steps}
    alone_at = lambda position: whole.get(position, plan.shared_alone)
    code: list[tuple[str, Path | None, str, str, bool]] = []  # whose, its file, the function, its second argument
    if project.decl.data and lp is None:  # before a loop in passes, one process loads the tables
        file, _, function = project.decl.data.partition(":")
        code.append(("data:", next((f / file for f in folders if (f / file).exists()), None), function, "", True))
    for (pkg, i), s in zip(order, plan.steps):
        several = s.phase == SHARED and (lp is None or lp.holds(s.position)) or s.phase == TOGETHER
        if s.phase == BLOCKS or (several and not alone_at(s.position)):
            for name, second in pkg.steps[i].functions():
                module, _, function = name.rpartition(".")
                code.append((str(s), pkg.find(f"{module}.py"), function, second, s.phase != BLOCKS))
    return [
        (f"{shown(path)}:{line} ({whose}) {what}", shared)
        for whose, path, function, second, shared in code
        if path is not None
        and any(path.is_relative_to(f) for f in folders)
        and not (shared and whose == "data:" and plan.shared_alone)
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
        if lp.holds(s.position) and s.phase in (BLOCKS, TOGETHER) and s.position > first.position:
            how = "in blocks" if s.phase == BLOCKS else "on every household together"
            plan.problems.append(
                f"--blocks: {s} runs {how} but comes after {first}, which runs once a pass on the whole "
                f"region; blocks run first, so put {s} before {first} in loop {lp.name!r}"
            )
            return


def _run_before_a_change(plan: Plan, decl: Declarations, touched: dict[str, Touched]) -> None:
    """A step that waits for the combine phase finds the world as the run ends. One that reads what a later step changes runs
    where it stands instead, on every household together."""
    changed: dict[tuple[str, str], Planned] = {}  # what the steps after this one write -> the next that does
    for s in reversed(plan.steps):
        t = touched.get(node_id(s.package, s.index))
        if t is None:
            continue
        if s.phase != COMBINE:
            changed.update(dict.fromkeys(((table, name) for table, name in t.writes if table != LOG), s))
            continue
        reads = stored(decl, t.reads)
        hit = [
            pair
            for pair in sorted(changed)
            if any(pair[0] == table and ALL in (name, pair[1]) or pair == (table, name) for table, name in reads)
        ]
        if not hit:
            continue
        (table, name), by = hit[0], changed[hit[0]]
        what = table if name == ALL else f"{table}.{name}"
        if any(table == OD_MATRICES for table, _ in reads):
            plan.problems.append(
                f"--blocks: {s} runs after every block, as it reads matrices that the blocks add up, and {by} changes {what} "
                f"before that; put {by} after {s} with `writes: []`, or run the project without --blocks"
            )
        else:
            s.phase, s.why = TOGETHER, f"reads {what} before {by} changes it"


ASKED = "blocks: 1"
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


def _check_reads(plan: Plan, order, touched, writes_od: dict[str, Planned]) -> None:
    """A step that runs after the split must not read what is made out of its reach: the matrices of an od_matrices step,
    which are summed in the combine phase, or not kept for a block when the shared phase makes them."""
    made: dict[str, Planned] = {}  # od_matrices NAME -> the step of the shared phase that sums it
    for (pkg, i), planned in zip(order, plan.steps):
        t = touched.get(node_id(pkg.name, i))
        if t is None:
            continue
        if planned.phase == SHARED:
            made.update({name: planned for table, name in t.writes if table == OD_MATRICES})
            continue
        for name in sorted(name for table, name in t.reads if table == OD_MATRICES):
            if name in made:
                plan.problems.append(
                    f"--blocks: {planned} reads od_matrices.{name}, which {made[name]} makes in the shared phase; its "
                    "matrices are not kept for a block or for the combine phase"
                )
            if planned.phase in (BLOCKS, TOGETHER) and planned is not writes_od.get(name, planned):
                plan.problems.append(
                    f"--blocks: {planned} reads od_matrices.{name}, which {writes_od[name]} adds up over the blocks "
                    f"in the combine phase, so {planned} would see one block's trips"
                )


def _rows_made(plan: Plan, order, touched, partitioned: frozenset[str], upto: int) -> dict[str, str]:
    """The tables of what households do (tours, trips) whose rows the shared phase adds, with the step that does, for the
    steps after it to hold: those of its steps up to position `upto`."""
    made: dict[str, str] = {}
    for (pkg, i), planned in zip(order, plan.steps):
        if planned.phase != SHARED or planned.position > upto:
            continue
        t = touched.get(node_id(pkg.name, i))
        for w in sorted(t.writes if t else ()):
            if w[1] == ALL and _of_days(w[0], partitioned):
                made.setdefault(w[0], f"{planned}")
    return made
