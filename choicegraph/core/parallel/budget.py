"""The memory budget of a run: how many blocks of households, and how many at once, fit in the memory the user gave.

    memory: 16          in local.yaml, or `choicegraph run --memory 16`: GB of own memory for the run (or 16GB, or
                        80% of the machine's memory); the skims, which every process maps from the same files, are not counted

With no budget the run is given the memory available when it starts, less a margin of 10% of the machine's memory. `pick` prefers one piece when its estimate fits.
When it does not, it runs as many blocks at once as the cores (up to 8) and 85% of the budget allow, with at least
100,000 households in each block (each block pays a fixed cost to load its share and start its kernels); with no
such pick it runs one block at a time, in the fewest blocks that fit. The same rule holds for a budget asked for
and for the default. It counts every phase of a run in blocks, not only
the blocks: a project whose shared phase alone is over the budget is told so, because more blocks cannot help it.
`--workers N` runs N blocks at once (`for_workers` picks the blocks for them) and `--blocks` overrides the count.

The estimates are straight lines through measured runs of the MTC region (`FIGURES`, the only place the
numbers live). After a run, `report` sets what each phase really took against its estimate and says the
figure to put in `FIGURES` for this project.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, ClassVar

import polars as pl

from ...errors import DataError, SpecError
from ...machine import cores as _cores, memory
from ...machine.limits import most_processes
from ..packages.decl import HOUSEHOLDS
from ..world.inputs import SAMPLE_OPTION, read_input, sample_file, table_file
from ..world.store import parse_sample

if TYPE_CHECKING:
    from ..settings.project_decl import ProjectDecl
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


# the shared phase on several processes (`--workers N`): the hub and N processes, each at households / N. Measured on 4 processes:
# the full region on a Mac (2,875,192 households, 16 blocks) 9.21 GB summed, 2.25 GB a process; on 4 vCPU 100,000
# households 0.91, 1.63 and 3.04 GB for 1, 2 and 4 processes (0.7 GB a process added) and 50,000 households 0.68,
# 1.11 and 1.90 GB. A process costs more at the full region than a line through the small runs says, so this errs high there.
SHARED_PROCESS = Figure(1.0, 1.8)

# A block and a run in one piece (one block of everyone) share one figure. It errs high, never low.
BLOCK_FIGURE = Figure(PROCESS_GB, 12.0, 1.7, 5.0)

FIGURES = {
    "one piece": BLOCK_FIGURE,  # 0.75 GB at 25k, 1.05 at 50k, 16.1 at the 2.9 million households (real 14.5 to 16.1)
    # the shared phase up to a step where households meet (location choice with shadow prices), hub included: 6.26 GB at the
    # full region (real 5.67 and 6.20); its price array is capped by the chunk, so most of it is fixed
    "shared meeting": Figure(0.8, 1.9),  # one process; on several, each is `SHARED_PROCESS` at its share
    "shared inputs": Figure(0.55, 0.6),  # the shared phase that only loads the inputs and the zones' steps
    # a step that runs together after tours are made (a mode choice of every tour of the region), hub included: 1.20 GB at
    # 500,000 households, 4.40 at the full region. It loads every table, and works in chunks of rows
    "together": Figure(0.6, 1.35),
    "block": BLOCK_FIGURE,  # a block: its process, and its households (8.89 GB at 1.44 million, real 8.90)
    # the combine phase without summaries: it stacks the blocks' final tables (3.09 at the full region; real 2.92, 3.05 on a Mac)
    "combine": Figure(0.5, 0.9),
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
SPARE = 0.85  # blocks run at once keep 15% of the budget spare: their figure is fit across two machines
MAX_AT_ONCE = 8
MIN_AT_ONCE_HOUSEHOLDS = 100_000  # blocks run at once are not made smaller than this: each pays its fixed cost
MIN_BLOCK_HOUSEHOLDS = 1_000  # no block is made smaller: the fixed cost of a block is not worth it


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
        """What `run` and `lint --blocks` print before anything runs."""
        head = f"memory: {self.budget.gb:.1f} GB ({self.budget.how}); {self.households:,} households"
        if self.blocks is None:
            out = [head + f"; one piece, about {self.one_piece_gb:.1f} GB"]
        else:
            out = [
                head
                + f"; one piece would take about {self.one_piece_gb:.1f} GB"
                + (", so the run" if self.one_piece_gb > self.budget.gb else "; the run")
                + f" is in {self.blocks} blocks of about {self.block_households:,.0f} households, "
                f"{self.at_once} at once",
                self.ESTIMATE + ", ".join(f"{k} {v:.1f} GB" for k, v in self.phases.items()),
            ]
        out += [f"  {n}" for n in self.notes]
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
) -> Pick:
    """The blocks and how many at once for `households` in the budget, from the estimates.

    plan: the plan of a run in blocks (core.parallel.block_plan.make_plan); None, or a plan that cannot split, or one
    that refuses, means one piece. blocks / at_once: what the user fixed. A fixed `blocks` is used as it is and
    `at_once` is picked beside it (1 when no budget was asked for)."""
    cores, budget_gb = min(cores or _cores.available(), most_processes()), budget.gb
    whole = one_piece_gb(households, loop=plan is not None and plan.loop is not None)
    out = Pick(households, budget, None, 1, {}, whole)
    can_split = plan is not None and plan.split is not None and not plan.problems
    if not can_split:
        if plan is not None and plan.problems and whole > budget_gb:
            out.notes.append(
                "blocks cannot run this project: " + "; ".join(p.removeprefix("--blocks: ") for p in plan.problems)
            )
        return out
    assert plan is not None
    parts = [part for where in ("before", "in", "after") for part in plan.parts(where)]
    shared_gb = _shared_gb(plan, households, plan.shared_processes(at_once or 1, blocks))
    combine_gb = FIGURES["combine with summaries" if plan.summaries else "combine"].gb(households)
    once = FIGURES["loop once-steps"].gb(households) if plan.loop is not None else None
    if blocks is None and whole <= budget_gb:
        return out
    user_blocks = blocks is not None
    alike = [part for part in parts if part.together]
    together_gb = max((_together_gb(households, part.processes(at_once or 1)) for part in alike), default=0.0)

    def shared_fits(n: int) -> bool:
        """Whether the shared phase, on the processes that n blocks at once give it, takes no more than the budget, or
        than one process does."""
        gb = _shared_gb(plan, households, plan.shared_processes(n, blocks))
        return gb <= max(budget_gb, _shared_gb(plan, households))

    if blocks is None:
        counts = [at_once] if at_once else [n for n in range(min(cores, MAX_AT_ONCE), 1, -1) if shared_fits(n)]
        best = _several_at_once(households, budget_gb, counts)
        if best is not None:
            blocks, at_once = best
        else:
            most = max(1, households // MIN_BLOCK_HOUSEHOLDS)
            blocks = next((b for b in range(1, most + 1) if blocks_gb(households, b, 1) <= budget_gb), most)
        if max(shared_gb, together_gb, combine_gb, once or 0.0, blocks_gb(households, blocks, at_once or 1)) >= whole:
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
    out.block_households = households / blocks
    room = max(budget_gb, blocks_gb(households, blocks, k))
    for n in sorted({part.own for part in parts if part.own is not None}):
        out.own[n] = next((j for j in range(min(k, n), 1, -1) if blocks_gb(households, n, j) <= room), 1)
    of_blocks = max([blocks_gb(households, blocks, k), *(blocks_gb(households, n, j) for n, j in out.own.items())])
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


def _together_gb(households: float, processes: int) -> float:
    """Steps that run together after tours are made, on one process, or on several with a share of the households each."""
    each = FIGURES["together"].gb(households / processes)
    return each if processes == 1 else HUB_GB + processes * each


def cores_at_once() -> int:
    """How many blocks `--workers auto` runs at once when one piece fits the budget: the cores, up to MAX_AT_ONCE."""
    return max(1, min(_cores.available(), MAX_AT_ONCE))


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


def _several_at_once(households: float, budget_gb: float, counts: Iterable[int]) -> tuple[int, int] | None:
    """(blocks, at once) for the first of `counts`, how many blocks at once, that keeps each
    block at MIN_AT_ONCE_HOUSEHOLDS or more households and the hub and those blocks within SPARE of the budget:
    the fewest blocks that fit for that many. None when no such pick exists (then one block at a time)."""
    for k in counts:
        if k < 2:
            continue
        blocks = k
        while households / blocks >= MIN_AT_ONCE_HOUSEHOLDS:
            if blocks_gb(households, blocks, k) <= SPARE * budget_gb:
                return blocks, k
            blocks += 1
    return None


def _shared_gb(plan: Plan, households: float, processes: int = 1) -> float:
    """The shared phase's estimate: as large as one piece when it makes tours or trips, else by what it does. On several
    processes the hub and each process at its share of the households."""
    if plan.made:
        return one_piece_gb(households)
    if processes > 1:
        return HUB_GB + processes * SHARED_PROCESS.gb(households / processes)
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
            kb = (block_peaks_gb[worst] - PROCESS_GB) * 1e6 / n
            line = (
                f"  the busiest block took {block_peaks_gb[worst]:.2f} GB for {n:,} households (estimate "
                f"{FIGURES['block'].gb(n):.2f})"
            )
            if kb > 0:  # a small block can hold less than the figure for an empty process
                line += f": about {kb:.1f} KB per household beyond {PROCESS_GB} GB a process"
            out.append(line)
    return out
