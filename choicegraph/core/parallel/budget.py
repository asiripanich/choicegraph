"""How a run uses the machine: how many blocks of households, and how many at once, for its cores and its memory.

    memory: 16          in local.yaml, or `choicegraph run --memory 16`: GB of own memory for the run (or 16GB, or
                        80% of the machine's memory); the skims, which every process maps from the same files, are not counted

With no budget the run is given the memory available when it starts, less a margin of 10% of the machine's memory.
`pick` gives a run one number of blocks, at most `most_at_once` of its cores at once (every core up to 8, then half the
logical processors, never fewer than 8) and 85% of the budget allow, and in the
fewest blocks that fit: each block pays a fixed cost to load its share and start its kernels (`START_HOUSEHOLDS`). A run
that fits in one piece stays in one piece when it has so few households or cores that blocks save too little time
(`WORTH`), or when blocks could change what it chooses (`Plan.whole_because`). One that fits neither way runs one block at a time, in the fewest blocks that fit. The
same rule holds for a budget asked for and for the default. It counts every phase of a run in blocks, not only the
blocks: a project whose shared phase alone is over the budget is told so, because more blocks cannot help it.
`--workers N` runs N blocks at once (`for_workers` picks the blocks for them) and `--blocks` overrides the count.

The estimates are straight lines through measured runs of the MTC region (`FIGURES`, the only place the
numbers live). Skims that do not fit in memory add to every process that holds households (`keeping`). A block's is replaced by what the project's last run in blocks took (`Learnt`), where there is one. After a run, `report` sets what each phase really took against its estimate and says the
figure to put in `FIGURES` for this project.
"""

from __future__ import annotations

import contextlib
import os
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, ClassVar

import polars as pl

from ...errors import DataError, SpecError
from ...machine import cores as _cores, memory
from ...machine.system_limits import most_processes
from ...skim_read_ahead import fits
from ...skimstore import size_of
from ..packages.declarations import DEFAULT_CHUNK_MB, HOUSEHOLDS
from ..world.inputs import SAMPLE_OPTION, read_input, sample_file, table_file
from ..world.run_tables import parse_sample
from ..world.skim_catalog import skims_folder

if TYPE_CHECKING:
    from ..settings.project_settings import ProjectDecl
    from .block_plan import Plan

# ----------------------------------------------------------------------------------------- the figures
# Own memory in GB is `fixed + households x kb / 1e6` (a Figure). Fit to the full MTC region on a Mac (2.9 million
# households: one piece, 2 blocks, 16 blocks 4 at once; memory summed over every live process, project files
# blocks/brief.md) together with cloud runs at 25,000 to 100,000 households (benchmarks/memory/blocks.py).
PROCESS_GB = 0.45  # a process that holds nothing yet: Python, Polars, Numba, the kernels of the project
HUB_GB = 0.2  # the process that starts the blocks and waits (blocks run beside it)


@dataclass(frozen=True)
class Figure:
    fixed_gb: float
    kb_per_household: float
    # a second line, when the figure is the lower of two: a household costs `kb_per_household` until a process's
    # steps fill their chunks (near 180,000 households), then `after_kb` from a bigger fixed cost
    after_fixed_gb: float | None = None
    after_kb: float | None = None

    def gb(self, households: float) -> float:
        first = self.fixed_gb + households * self.kb_per_household / 1e6
        if self.after_fixed_gb is None or self.after_kb is None:
            return first
        return min(first, self.after_fixed_gb + households * self.after_kb / 1e6)

    def more(self, gb: float) -> Figure:
        """This figure with `gb` more, whatever the households."""
        after = None if self.after_fixed_gb is None else self.after_fixed_gb + gb
        return replace(self, fixed_gb=self.fixed_gb + gb, after_fixed_gb=after)


# A block and a run in one piece (one block of everyone) share one figure. It errs high, never low.
BLOCK_FIGURE = Figure(PROCESS_GB, 12.0, 1.7, 5.0)

LINUX = {  # and Windows, whose runs took 4.4 GB where Linux took 4.3 (docs/performance.md)
    "one piece": BLOCK_FIGURE,  # 0.75 GB at 25k, 1.05 at 50k, 16.1 at the 2.9 million households (real 14.5 to 16.1)
    # the shared phase up to a step where households meet (location choice with shadow prices), hub included: 6.26 GB at the
    # full region (real 5.67 and 6.20); its price array is capped by the chunk, so most of it is fixed
    "shared meeting": Figure(0.8, 1.9),  # one process
    # the same on several processes: the hub and N of these, each at households / N. A process took 0.73 GB with 1,250
    # households, 0.80 with 25,000 and 0.84 with 125,000 (4 processes, Linux)
    "shared process": Figure(1.0, 1.8),
    "shared inputs": Figure(0.55, 0.6),  # the shared phase that only loads the inputs and the zones' steps
    # a step that runs together after tours are made (a mode choice of every tour of the region), hub included: 1.20 GB at
    # 500,000 households, 4.40 at the full region. It loads every table, and works in chunks of rows
    "together": Figure(0.6, 1.35),
    "block": BLOCK_FIGURE,  # a block: its process, and its households (8.89 GB at 1.44 million, real 8.90)
    # the combine phase without summaries: it stacks the blocks' final tables (real 0.42 GB at 100,000 households, 0.85 and
    # 1.31 at 500,000, 2.92 and 3.05 at the full region on a Mac)
    "combine": Figure(0.5, 1.7),
    # the combine phase of a project with summaries that blocks cannot add up (a python summary that reads a household
    # table, core.tables.summaries.whole_region): it also loads every column they read for all households and works
    # the summaries out in the one process, 1.1 KB per household for the columns and about as much again for their
    # intermediate columns. Cloud runs of the MTC starter's 24 summaries: 0.66 GB at 100,000 households, 2.05 at
    # 500,000 and 9.64 at 2,875,192 (24 blocks): a line a little above all three (0.79, 2.15 and 10.2). It does not depend on the blocks.
    "combine with summaries": Figure(0.45, 3.4),
    # a loop's once-steps (the road assignment): a process that holds the zones' matrices, the network and the skims
    # it writes, and the tables its steps read, for no household table; set by the network, not the households
    "loop once-steps": Figure(1.4, 1.0),  # 1.41 GB at 5k, 1.48 GB at 50k; not measured at the full region
}
# macOS keeps the large blocks of memory that a process frees, for it to use again, and counts them as its own. The full region
# there with 28 blocks, 7 at once: 2.08 GB a block of 103,000 households, and 1.93 a process of the shared phase, of 411,000
MACOS = {
    "one piece": Figure(PROCESS_GB, 16.0, 1.9, 5.0),
    "block": Figure(PROCESS_GB, 16.0, 1.9, 5.0),
    "shared process": Figure(1.15, 2.0),
}


def figures(platform: str) -> dict[str, Figure]:
    return LINUX | MACOS if platform == "darwin" else LINUX


FIGURES = figures(sys.platform)

# When the skim matrices do not fit in memory, a step reads each one once and keeps the values of its trips
# (`choicegraph.large_skims`): up to chunk_mb beside the chunk, in every process that holds households. A process took this
# much more, in times chunk_mb (512 MB), on SANDAG: on Linux 1.1 a block and 1.6 in the shared phase (40,000 households
# each), on macOS 1.5 and 1.9 (160,000 each), which also counts what was freed and is kept. Steps that run together are
# left as they are: their figure is more than twice what they took.
KEPT = 1.6
KEPT_MACOS = 2.0
HOLD_HOUSEHOLDS = ("one piece", "block", "shared process", "shared meeting")
_kept = 0.0  # what `keeping` has added to those figures, GB


def kept_skims_gb(decl: ProjectDecl, options: dict, platform: str = sys.platform) -> float:
    """What a process of this run holds of the skims beside its figure: nothing when they fit in memory, as the run
    itself judges it (`choicegraph.skim_read_ahead.fits`). Skim stores that are not made yet are not counted."""
    folder = skims_folder(decl.root, {**decl.options, **options})
    if fits(sum(size_of(folder / store) for store, _, _ in decl.skims)):
        return 0.0
    mb = decl.chunk_mb or DEFAULT_CHUNK_MB
    return (KEPT_MACOS if platform == "darwin" else KEPT) * mb * 2**20 / 1e9


@contextlib.contextmanager
def keeping(gb: float) -> Iterator[None]:
    """Estimate, while inside, with `gb` of kept skims in every process that holds households (`kept_skims_gb`). It goes
    outside `learnt`: what a run took has them in it."""
    global _kept
    was, kept = {name: FIGURES[name] for name in HOLD_HOUSEHOLDS if name in FIGURES}, _kept
    FIGURES.update({name: figure.more(gb) for name, figure in was.items()})
    _kept = kept + gb
    try:
        yield
    finally:
        FIGURES.update(was)
        _kept = kept


@dataclass(frozen=True)
class Learnt(Figure):
    """The memory of a block as the project's last run in blocks took it: its busiest block, `seen_gb` for
    `seen_households`, and LEARNT_SPARE more. It holds for blocks up to twice that size; larger ones go by `figure`. A
    smaller block is taken to hold as much, and no more than the figure says unless the project is heavier than it."""

    figure: Figure = field(default_factory=lambda: BLOCK_FIGURE)
    seen_gb: float = 0.0
    seen_households: float = 1.0
    run: str = ""

    def gb(self, households: float) -> float:
        if households > 2 * self.seen_households:
            return self.figure.gb(households)
        took = LEARNT_SPARE * self.seen_gb * max(1.0, households / self.seen_households)
        heavier = LEARNT_SPARE * self.seen_gb > self.figure.gb(self.seen_households)
        return took if heavier else min(took, self.figure.gb(households))


@contextlib.contextmanager
def learnt(block: tuple[str, float, int] | None) -> Iterator[None]:
    """Estimate blocks by what `block` took, (the run's name, GB, households), while inside; None: by FIGURES."""
    was = FIGURES["block"]
    if block is not None:
        name, gb, households = block
        FIGURES["block"] = Learnt(
            was.fixed_gb, was.kb_per_household, figure=was, seen_gb=gb, seen_households=households, run=name
        )
    try:
        yield
    finally:
        FIGURES["block"] = was


SPARE = 0.85  # blocks run at once keep 15% of the budget spare: another project's blocks can be larger than the figure
LEARNT_SPARE = 1.15  # a block is given this much of what the last run's busiest block took
AT_ONCE_ON_ANY = 8  # this many blocks may run at once, however many cores there are (never more than the cores)
# where more than AT_ONCE_ON_ANY may run at once, of the numbers within this of the fastest the fewest is taken
NEAR = 0.05
TUNED_ENV = "CHOICEGRAPH_MAX_WORKERS"  # a run's share of the tuned ceiling, among runs made at once (core.several_runs)
MIN_BLOCK_HOUSEHOLDS = 1_000  # no block is made smaller: the fixed cost of a block is not worth it
START_HOUSEHOLDS = 10_000  # what starting a block costs, 6 to 9 s: its steps do this many households in that time
SERIAL = 0.625  # the share of the work that one process does on one core, whatever its threads
# a run that fits in one piece goes in blocks when they are this many times as fast: they take two to four times the memory.
# The MTC starter, seconds of the whole command in one piece and in blocks, as many at once as the cores. 4 cores: 18 and 23
# with 5,000 households, 29 and 29 with 25,000, 43 and 34 with 50,000, 71 and 45 with 100,000, 294 and 143 with 500,000.
# 2 cores: 32 and 32 with 25,000, 49 and 45 with 50,000, 86 and 72 with 100,000
WORTH = 1.3


# ----------------------------------------------------------------------------------------- the budget
MARGIN = 0.10  # the default budget leaves this share of the machine's memory free for the rest of the system


@dataclass(frozen=True)
class Budget:
    """The own memory a run may use."""

    gb: float
    how: str  # where the number comes from, for the line the run prints
    asked: bool  # by --memory or memory:, not worked out from what is available


def settle(asked_gb: float | None, decl: ProjectDecl) -> Budget | None:
    """The budget of a run: what --memory asks for (`asked_gb`), else `memory:` of the project, else the memory available
    now less 10% of the machine's (the margin is for the skims' file cache, the system and anything started after).
    None when neither asks and the machine's memory cannot be read."""
    gb = asked_gb if asked_gb is not None else decl.memory_gb
    if gb is not None:
        return Budget(gb, "asked for", asked=True)
    total, free = memory.machine_gb(), memory.available_gb()
    if total is None or free is None:
        return None
    margin = MARGIN * total
    how = f"{free:.1f} GB available at start, less a 10% margin of {margin:.1f} GB on {total:.1f} GB"
    return Budget(max(free - margin, 0.5), how, asked=False)


# ----------------------------------------------------------------------------------------- counting
def count_households(decl: ProjectDecl, options: dict) -> int | None:
    """How many households a run will have, from the households file of inputs: and `sample:`, without
    loading it. None when the project does not say (an adapter or a data function makes the table)."""
    options = {**decl.options, **options}  # project.yaml's options (through extends:), then --option on top
    entry = decl.inputs.get(HOUSEHOLDS)
    if entry is None or entry.file is None or entry.python is not None:
        return None
    try:
        path = table_file(entry, decl.root, options)
        if not path.exists():
            return None
        if path.suffix == ".parquet":
            rows = int(pl.scan_parquet(path).select(pl.len()).collect().item())
        else:
            rows = int(pl.scan_csv(path, comment_prefix=entry.comment).select(pl.len()).collect().item())
        ids = sample_file(options, decl.root)
        if ids is not None:
            return min(rows, read_input(ids).height)
        wanted = parse_sample(options.get(SAMPLE_OPTION), "sample")
        if isinstance(wanted, tuple):
            rows = len(wanted)
        elif isinstance(wanted, int):
            rows = min(rows, wanted)
        elif isinstance(wanted, float):
            rows = min(rows, max(1, round(wanted * rows)))
    except (DataError, SpecError, OSError, pl.exceptions.PolarsError):
        return None
    return rows


# ----------------------------------------------------------------------------------------- the pick
@dataclass
class Pick:
    """What a run does with its memory: one piece, or `blocks` blocks `at_once` at a time."""

    ESTIMATE: ClassVar[str] = "  estimated peak by phase: "  # starts the one of `lines` that is a detail

    households: int
    budget: Budget
    blocks: int | None  # None: one piece
    at_once: int = 1
    phases: dict[str, float] = field(default_factory=dict)  # estimated own memory of each phase at its peak, GB
    one_piece_gb: float = 0.0
    block_households: float = 0.0
    own: dict[int, int] = field(
        default_factory=dict
    )  # for steps that ask for their own number of blocks: how many at once
    why: str = ""  # why this many, for the line the run prints
    kept_gb: float = 0.0  # of the skims, in each process (`keeping`)
    notes: list[str] = field(default_factory=list)

    @property
    def peak_gb(self) -> float:
        return self.one_piece_gb if self.blocks is None else max(self.phases.values())

    @property
    def setting(self) -> str:
        """The phase that sets the estimated peak."""
        if self.blocks is None:
            return "the run in one piece"
        return max(self.phases, key=lambda k: self.phases[k])

    @property
    def fits(self) -> bool:
        return self.peak_gb <= self.budget.gb

    def lines(self) -> list[str]:
        """What `run` and `check --blocks` print before anything runs."""
        head = f"memory: {self.budget.gb:.1f} GB ({self.budget.how}); {self.households:,} households"
        if self.blocks is None:
            out = [head + f"; one piece, about {self.one_piece_gb:.1f} GB" + (f": {self.why}" if self.why else "")]
        else:
            out = [
                head
                + f"; one piece would take about {self.one_piece_gb:.1f} GB"
                + (", so the run" if self.one_piece_gb > self.budget.gb else "; the run")
                + f" is in {self.blocks} blocks of about {self.block_households:,.0f} households, "
                f"{self.at_once} at once" + (f", {self.why}" if self.why else ""),
                self.ESTIMATE + ", ".join(f"{k} {v:.1f} GB" for k, v in self.phases.items()),
            ]
        out += [f"  {n}" for n in self.notes]
        if self.kept_gb:
            out.append(
                f"  the skims do not fit in memory, so each process also keeps the values of its trips: "
                f"{self.kept_gb:.1f} GB a process, counted above"
            )
        if not self.fits:
            out.append(f"  the estimate ({self.peak_gb:.1f} GB, set by {self.setting}) is over the budget")
        return out


def one_piece_gb(households: float, loop: bool = False) -> float:
    """A run in one piece; with a loop, the process holds what the loop's once-steps hold too."""
    gb = FIGURES["one piece"].gb(households)
    return gb + FIGURES["loop once-steps"].gb(households) - PROCESS_GB if loop else gb


def block_gb(households: float, blocks: int) -> float:
    return FIGURES["block"].gb(households / blocks)


def blocks_gb(households: float, blocks: int, at_once: int) -> float:
    """The blocks phase: the hub and `at_once` blocks alive together."""
    return HUB_GB + at_once * block_gb(households, blocks)


def pick(
    households: int,
    budget: Budget,
    *,
    plan: Plan | None,
    cores: int | None = None,
    blocks: int | None = None,
    at_once: int | None = None,
    tuned: tuple[int | None, int | None] = (None, None),
) -> Pick:
    """The blocks and how many at once for `households` in the budget, from the estimates.

    plan: the plan of a run in blocks (core.parallel.block_plan.make_plan); None, or a plan that cannot split, or one
    that refuses, means one piece. cores: how many blocks may run at once, None for every core. blocks / at_once: what
    the user fixed. A fixed `blocks` is used as it is and `at_once` is picked beside it (1 when no budget was asked for).
    tuned: `max_workers:` of local.yaml and the cores it was found on (`ceiling`)."""
    of_run = cores or _cores.available()  # what the blocks at once share out as threads
    cores, budget_gb = min(of_run, most_processes()), budget.gb
    whole = one_piece_gb(households, loop=plan is not None and plan.loop is not None)
    out = Pick(households, budget, None, 1, {}, whole, kept_gb=_kept)
    highest, stale = ceiling(*tuned)
    if stale:
        out.notes.append(stale)
    can_split = plan is not None and plan.split is not None and not plan.problems
    if not can_split:
        if plan is not None and plan.problems:
            wrong = "; ".join(p.removeprefix("--blocks: ") for p in plan.problems)
            out.notes.append(f"blocks cannot run this project, so it runs on fewer cores: {wrong}")
        elif plan is not None:
            out.why = "households meet in every step"
        return out
    assert plan is not None
    parts = [part for where in ("before", "in", "after") for part in plan.parts(where)]
    shared_gb = _shared_gb(plan, households, plan.shared_processes(at_once or 1, blocks))
    combine_gb = FIGURES["combine with summaries" if plan.summaries else "combine"].gb(households)
    once = FIGURES["loop once-steps"].gb(households) if plan.loop is not None else None
    fits = whole <= budget_gb
    if blocks is None and fits and (why := why_whole(households, of_run, highest) or plan.whole_because):
        out.why = why
        return out
    user_blocks = blocks is not None
    by_itself = highest is None and not user_blocks and at_once is None  # nothing says how many
    alike = [part for part in parts if part.together]
    together_gb = max((_together_gb(households, part.processes(at_once or 1)) for part in alike), default=0.0)

    def shared_fits(n: int) -> bool:
        """Whether the phases that hold every household, on the processes that n blocks at once give them, take no more than
        the budget, or than one process does."""
        gb = _shared_gb(plan, households, plan.shared_processes(n, blocks))
        apart = all(_together_gb(households, part.processes(n)) <= max(budget_gb, together_gb) for part in alike)
        return apart and gb <= max(budget_gb, _shared_gb(plan, households))

    if blocks is None:
        most_here = min(highest or most_at_once(of_run), cores)
        counts = [at_once] if at_once else [n for n in range(most_here, 1, -1) if shared_fits(n)]
        best = _several_at_once(households, budget_gb, counts, of_run)
        if fits:  # blocks are for the time they save
            if plan.made:
                out.why = f"{', '.join(sorted(plan.made))} rows are made before the blocks, so blocks would save little"
            elif best is None:
                out.why = "two blocks at once do not fit"
            elif not _worth(households, *best, of_run):
                out.why = "the blocks that fit would save little time"
            if out.why:
                return out
            assert best is not None
            blocks, at_once = best
            out.why = f"to use the {cores} cores"
        elif best is not None:
            blocks, at_once = best
        else:
            most = max(1, households // MIN_BLOCK_HOUSEHOLDS)
            blocks = next((b for b in range(1, most + 1) if blocks_gb(households, b, 1) <= budget_gb), most)
        if (
            not fits
            and max(shared_gb, together_gb, combine_gb, once or 0.0, blocks_gb(households, blocks, at_once or 1))
            >= whole
        ):
            out.notes.append(
                "blocks would not lower the peak of this project (a phase that holds every household is as large as one piece)"
            )
            return out
    blocks = max(1, blocks)
    k = max(1, min(at_once or 1, blocks))
    if at_once is None and user_blocks and budget.asked:
        k = min(cores, blocks)
        while k > 1 and not (blocks_gb(households, blocks, k) <= budget_gb and shared_fits(k)):
            k -= 1
    procs = plan.shared_processes(k)
    if (
        not user_blocks and procs > 1 and blocks % procs
    ):  # a block reads one shared-phase process's save: blocks a multiple
        out.notes.append(
            f"blocks rounded up from {blocks} to {-(-blocks // procs) * procs}: the shared phase runs on {procs} processes"
        )
        blocks = -(-blocks // procs) * procs
    shared_gb = _shared_gb(plan, households, plan.shared_processes(k, blocks))
    out.blocks, out.at_once = blocks, k
    if isinstance(of := FIGURES["block"], Learnt):
        out.notes.append(
            f"the memory of a block is from the run {of.run}: {of.seen_gb:.2f} GB for {of.seen_households:,.0f} households"
        )
    out.block_households = households / blocks
    room = max(budget_gb, blocks_gb(households, blocks, k))
    for n in sorted({part.own for part in parts if part.own is not None}):
        out.own[n] = next((j for j in range(min(k, n), 1, -1) if blocks_gb(households, n, j) <= room), 1)
    of_blocks = max([blocks_gb(households, blocks, k), *(blocks_gb(households, n, j) for n, j in out.own.items())])
    if by_itself and of_run > 2 * AT_ONCE_ON_ANY and 1 < k < of_run:
        out.notes.append(
            f"{k} of {of_run} cores' worth at once; `choicegraph tune` finds out whether more is faster here"
        )
    out.phases = {"shared": shared_gb, "blocks": of_blocks}
    if alike:
        together_gb = max(_together_gb(households, part.processes(k)) for part in alike)
        out.phases["together"] = together_gb
    if once is not None:  # a loop: the process that runs its once-steps each pass, beside the blocks phase in time
        out.phases["loop once-steps"] = once
    out.phases["combine"] = combine_gb
    if shared_gb > budget_gb:
        out.notes.append(
            f"the shared phase alone takes about {shared_gb:.1f} GB ({'; '.join(plan.meeting()) or 'only the inputs'}), over the "
            "budget: more blocks cannot lower it"
        )
    if together_gb > budget_gb:
        steps = ", ".join(str(s) for part in alike for s in part.steps)
        out.notes.append(
            f"the steps that run together take about {together_gb:.1f} GB ({steps}), over the budget: more blocks cannot "
            "lower it"
        )
    if of_blocks > budget_gb >= blocks_gb(households, blocks, k):
        few = min(out.own)
        out.notes.append(
            f"steps that ask for {few} blocks take about {blocks_gb(households, few, out.own[few]):.1f} GB, over the budget: "
            "give them more blocks"
        )
    if combine_gb > budget_gb:
        reads = (
            f"the final tables and the columns the {plan.summaries} summaries read"
            if plan.summaries
            else "the final tables"
        )
        out.notes.append(
            f"the combine phase alone takes about {combine_gb:.1f} GB ({reads}), over the budget: more blocks cannot lower it"
        )
    return out


def why_whole(households: float, cores: int, highest: int | None = None) -> str:
    """Why a run that fits the budget in one piece is no faster in blocks, whatever its steps; "" when it is."""
    if cores < 2:
        return "only one block would run at a time"
    if any(
        _worth(households, k, k, cores)
        for k in range(2, min(highest or most_at_once(cores), cores, most_processes()) + 1)
    ):
        return ""
    return f"with so few, blocks on {cores} cores would save little time"


def _together_gb(households: float, processes: int) -> float:
    """Steps that run together after tours are made, on one process, or on several with a share of the households each."""
    each = FIGURES["together"].gb(households / processes)
    return each if processes == 1 else HUB_GB + processes * each


def most_at_once(cores: int) -> int:
    """The most blocks that run at once by themselves on `cores` (logical processors, as the system counts them): every
    one up to AT_ONCE_ON_ANY, then half of them, never fewer than AT_ONCE_ON_ANY. Half, because many machines report two
    for each real core, and two threads a block get most of what a block per processor would."""
    return max(1, min(cores, max(AT_ONCE_ON_ANY, cores // 2)))


def cores_at_once(tuned: tuple[int | None, int | None] = (None, None)) -> int:
    """How many blocks run at once where memory sets no limit: the tuned ceiling, else `most_at_once` of this run's cores."""
    cores = _cores.available()
    return max(1, min(ceiling(*tuned)[0] or most_at_once(cores), cores, most_processes()))


def ceiling(max_workers: int | None, tuned_cores: int | None) -> tuple[int | None, str]:
    """The most blocks at once that `choicegraph tune` found (`max_workers:` of local.yaml), or a run's share of it
    among runs made at once; None when there is none, or when it was found on a machine with another number of cores,
    which the second of the two says."""
    share = os.environ.get(TUNED_ENV, "")
    if share.isdigit() and int(share) >= 1:
        return int(share), ""
    if max_workers is not None and tuned_cores is not None and tuned_cores != _cores.machine():
        return None, (
            f"max_workers: {max_workers} in local.yaml was found on {tuned_cores} cores and this machine has "
            f"{_cores.machine()}, so it is not used: run `choicegraph tune` again"
        )
    return max_workers, ""


def for_workers(
    households: float | None, budget: Budget | None, workers: int, blocks: int | None = None, *, shared: bool = False
) -> tuple[int, int, list[str]]:
    """(blocks, at once, notes) for `--workers N`: N blocks at once, in blocks even when one piece would fit.

    B is the smallest B >= N for which the hub and N blocks of households / B fit the budget (B = N when that fits; a
    multiple of N when the shared phase runs on N processes, `shared`, since a block reads the save of one of them);
    when no B does, N is lowered to the most that fits, and a note says so. `blocks` (--blocks) fixes B. Without a
    household count or a budget the blocks are N."""
    notes: list[str] = []
    if blocks is not None:
        return blocks, min(workers, blocks), notes
    if households is None or budget is None:
        return workers, workers, notes
    most = max(1, int(households // MIN_BLOCK_HOUSEHOLDS))
    for n in range(workers, 0, -1):
        step = n if shared else 1
        b = next((b for b in range(n, max(n, most) + 1, step) if blocks_gb(households, b, n) <= budget.gb), None)
        if b is not None:
            if n < workers:
                notes.append(
                    f"--workers {workers}: {workers} blocks at once would not fit {budget.gb:.1f} GB, so {n} run at once"
                )
            return b, n, notes
    notes.append(
        f"--workers {workers}: one block at a time is over the budget too ({budget.gb:.1f} GB); the run uses "
        f"the smallest blocks"
    )
    return max(1, most), 1, notes


def _several_at_once(households: float, budget_gb: float, counts: Iterable[int], cores: int) -> tuple[int, int] | None:
    """(blocks, at once) for one of `counts`, how many blocks at once: each in the fewest blocks for which the hub and
    those at once stay within SPARE of the budget. The fewest at once that is within NEAR of the fastest. None when no
    count fits (then one block at a time)."""
    fit = []
    for k in counts:
        if k > 1 and (blocks := fewest_blocks(households, budget_gb, k)):
            fit.append((blocks, k))
    if not fit:
        return None
    fastest = max(_speed(households, *at, cores) for at in fit)
    near = (1 - (NEAR if _many(cores) else 0.0)) * fastest
    return min((at for at in fit if _speed(households, *at, cores) >= near), key=lambda at: at[1])


def fewest_blocks(households: float, budget_gb: float, at_once: int) -> int | None:
    """The fewest blocks for which the hub and `at_once` of them stay within SPARE of the budget; None when none does."""
    most = int(households // MIN_BLOCK_HOUSEHOLDS)
    fits = (b for b in range(at_once, most + 1) if blocks_gb(households, b, at_once) <= SPARE * budget_gb)
    return next(fits, None)


def _many(cores: int) -> bool:
    """Whether more blocks than AT_ONCE_ON_ANY may run at once on `cores`."""
    return most_at_once(cores) > AT_ONCE_ON_ANY


def _thread_share(threads: int) -> float:
    """The time of a piece of work on `threads` threads, as a share of its time on one."""
    return SERIAL + (1 - SERIAL) / threads


def _speed(households: float, blocks: int, at_once: int, cores: int) -> float:
    """How many times as fast as one process on one core: each block has START_HOUSEHOLDS on top of its own to do. Where
    more than AT_ONCE_ON_ANY may run at once, a block also has its share of the `cores` as threads, so that a process more
    is weighed against a thread more for the others. With fewer cores that is left out: `at_once` is nearly the cores."""
    threads = max(1, cores // at_once) if _many(cores) else 1
    return at_once / (_thread_share(threads) * (1 + START_HOUSEHOLDS * blocks / households))


def _worth(households: float, blocks: int, at_once: int, cores: int) -> bool:
    """Whether blocks are WORTH times as fast as one piece, which has a thread for every core."""
    return _speed(households, blocks, at_once, cores) >= WORTH / _thread_share(cores)


def _shared_gb(plan: Plan, households: float, processes: int = 1) -> float:
    """The shared phase's estimate: as large as one piece when it makes tours or trips, else by what it does. On several
    processes the hub and each process at its share of the households."""
    if plan.made:
        return one_piece_gb(households)
    if processes > 1:
        return HUB_GB + processes * FIGURES["shared process"].gb(households / processes)
    return FIGURES["shared meeting" if plan.meeting() else "shared inputs"].gb(households)


# ----------------------------------------------------------------------------------------- after the run
def report(
    picked: Pick | None, peaks_gb: dict[str, float | None], block_peaks_gb: list, block_households: list
) -> list[str]:
    """After a run in blocks: each phase's real peak against its estimate, which phase set the peak, and the
    figure for a block of this project (what to put in `FIGURES`, or to give a bigger or smaller budget)."""
    est = picked.phases if picked else {}
    real = {k: v for k, v in peaks_gb.items() if v is not None}
    if not real:
        return []
    out = [
        "peak memory by phase (real, estimated): "
        + ", ".join(f"{k} {v:.2f} GB ({est[k]:.2f})" if k in est else f"{k} {v:.2f} GB" for k, v in real.items())
    ]
    top = max(real, key=lambda k: real[k])
    out.append(f"  the peak, {real[top]:.2f} GB, was set by {top}")
    block_peaks_gb = [p or 0.0 for p in block_peaks_gb]
    if block_peaks_gb and block_households:
        worst = max(range(len(block_peaks_gb)), key=lambda i: block_peaks_gb[i])
        n = block_households[worst]
        if n:
            kept = picked.kept_gb if picked else 0.0
            kb = (block_peaks_gb[worst] - PROCESS_GB - kept) * 1e6 / n
            line = (
                f"  the busiest block took {block_peaks_gb[worst]:.2f} GB for {n:,} households (estimate "
                f"{FIGURES['block'].gb(n) + kept:.2f})"
            )
            if kb > 0:  # a small block can hold less than the figure for an empty process
                beyond = f"{PROCESS_GB} GB a process" + (f" and {kept:.1f} GB of kept skims" if kept else "")
                line += f": about {kb:.1f} KB per household beyond {beyond}"
            out.append(line)
    return out
