"""The memory budget of a run: how many blocks of households, and how many at once, fit in the memory the user gave.

    memory: 16          in project.yaml, or `choicegraph run --memory 16`: GB of own memory for the run (the
                        skims, which every process maps from the same files, are not counted)

With no budget the run is given half of the machine's memory. `pick` prefers one piece when its estimate fits,
then the fewest blocks that fit (each block pays a fixed cost to load its share and start its kernels), then
raises how many run at once while that many blocks fit. It counts all three parts of a run in blocks, not only
the blocks: a project whose part 1 alone is over the budget is told so, because more blocks cannot help it.
`--blocks` and `--at-once` override what is picked.

The estimates are straight lines through measured runs of the MTC region (`FIGURES`, the only place the
numbers live). After a run, `report` sets what each part really took against its estimate and says the
figure to put in `FIGURES` for this project.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from ..data import DataError
from ..spec import SpecError

if TYPE_CHECKING:
    from .blocks import Plan
    from .project import ProjectDecl

# ----------------------------------------------------------------------------------------- the figures
# Own memory in GB is `fixed + households x kb / 1e6`. Measured on the MTC region at 50,000 and 100,000
# households (cloud, 4 vCPU, memory summed over every live process, main after the step fixes;
# benchmarks/memory/blocks.py, project files blocks/b1-results/).
PROCESS_GB = 0.45  # a process that holds nothing yet: Python, Polars, Numba, the kernels of the project
HUB_GB = 0.2  # the process that starts the blocks and waits (blocks run beside it)
BLOCK_KB = 5.6  # one household in a block, at the step that rises most (stop_frequency, trip_scheduling)


@dataclass(frozen=True)
class Figure:
    fixed_gb: float
    kb_per_household: float

    def gb(self, households: float) -> float:
        return self.fixed_gb + households * self.kb_per_household / 1e6


FIGURES = {
    "one piece": Figure(0.65, 5.4),  # 0.92 GB at 50k, 1.18 GB at 100k; 16 GB estimated for the 2.9 million households
    # part 1 up to a step where households meet (location choice with shadow prices): measured at the full region
    # on a Mac, 5.6 GB; its price array is capped by the chunk, so most of it is fixed, not per household
    "part 1 meeting": Figure(0.4, 1.8),
    "part 1 inputs": Figure(0.55, 0.6),  # part 1 that only loads the inputs and the zones' steps
    "block": Figure(PROCESS_GB, BLOCK_KB),  # a block: its process, and its households
    "part 3": Figure(0.55, 1.5),  # the parts put together: the tables and columns the summaries read
}
MIN_BLOCK_HOUSEHOLDS = 1_000  # no block is made smaller: the fixed cost of a block is not worth it


# ----------------------------------------------------------------------------------------- the machine
def machine_gb() -> float | None:
    """The memory this process may use, GB: the machine's, or the container's limit when that is lower."""
    try:
        total = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 1e9
    except (ValueError, OSError, AttributeError):
        return None
    for limit in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            text = Path(limit).read_text().strip()
        except OSError:
            continue
        if text.isdigit():
            total = min(total, int(text) / 1e9)
    return total


def default_budget_gb() -> float | None:
    """Half of the machine's memory: the other half is for the skims, the page cache, the other scenarios running
    on the machine and the rest of the system."""
    total = machine_gb()
    return None if total is None else total / 2


def parse_memory(value, where: str) -> float | None:
    """`memory:` of project.yaml, or `--memory`: GB of own memory (a number above 0), or None."""
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            raise SpecError(
                f"{where}: memory: is GB of memory for the run, a number such as 16, not {value!r}"
            ) from None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
        raise SpecError(f"{where}: memory: is GB of memory for the run, a number above 0 such as 16, not {value!r}")
    return float(value)


# ----------------------------------------------------------------------------------------- counting
def count_households(decl: ProjectDecl, options: dict) -> int | None:
    """How many households a run will have, from the households file of inputs: and its `sample:`, without
    loading it. None when the project does not say (an adapter or a data function makes the table)."""
    import polars as pl

    from .inputs import fill, input_file
    from .store import parse_sample

    entry = decl.inputs.get("households")
    if entry is None or entry.file is None or entry.python is not None:
        return None
    try:
        path = input_file(decl.root / fill(entry.file, options, "inputs.households"))
        if not path.exists():
            return None
        if path.suffix == ".parquet":
            rows = int(pl.scan_parquet(path).select(pl.len()).collect().item())
        else:
            rows = int(pl.scan_csv(path, comment_prefix=entry.comment).select(pl.len()).collect().item())
        if entry.has_sample:
            wanted = parse_sample(fill(entry.sample, options, "inputs.households.sample"), "sample of households")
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

    households: int
    budget_gb: float
    given: bool  # the budget was asked for (--memory, memory:), not the default half of the machine
    blocks: int | None  # None: one piece
    at_once: int = 1
    parts: dict[str, float] = field(default_factory=dict)  # estimated own memory of each part at its peak, GB
    one_piece_gb: float = 0.0
    block_households: float = 0.0
    notes: list[str] = field(default_factory=list)

    @property
    def peak_gb(self) -> float:
        return self.one_piece_gb if self.blocks is None else max(self.parts.values())

    @property
    def setting(self) -> str:
        """The part that sets the estimated peak."""
        if self.blocks is None:
            return "the run in one piece"
        return max(self.parts, key=lambda k: self.parts[k])

    @property
    def fits(self) -> bool:
        return self.peak_gb <= self.budget_gb

    def lines(self) -> list[str]:
        """What `run` and `lint --blocks` print before anything runs."""
        where = "asked for" if self.given else "half of this machine's memory"
        head = f"memory: {self.budget_gb:.1f} GB ({where}); {self.households:,} households"
        if self.blocks is None:
            out = [head + f"; one piece, about {self.one_piece_gb:.1f} GB"]
        else:
            out = [
                head + f"; one piece would take about {self.one_piece_gb:.1f} GB, so the run is in {self.blocks} "
                f"blocks of about {self.block_households:,.0f} households, {self.at_once} at once",
                "  estimated peak by part: " + ", ".join(f"{k} {v:.1f} GB" for k, v in self.parts.items()),
            ]
        out += [f"  {n}" for n in self.notes]
        if not self.fits:
            out.append(f"  the estimate ({self.peak_gb:.1f} GB, set by {self.setting}) is over the budget")
        return out


def one_piece_gb(households: float) -> float:
    return FIGURES["one piece"].gb(households)


def block_gb(households: float, blocks: int) -> float:
    return FIGURES["block"].gb(households / blocks)


def stage2_gb(households: float, blocks: int, at_once: int) -> float:
    """Part 2: the hub and `at_once` blocks alive together."""
    return HUB_GB + at_once * block_gb(households, blocks)


def pick(
    households: int,
    budget_gb: float,
    *,
    plan: Plan | None,
    cores: int | None = None,
    given: bool = False,
    blocks: int | None = None,
    at_once: int | None = None,
) -> Pick:
    """The blocks and how many at once for `households` in `budget_gb` of own memory, from the estimates.

    plan: the plan of a run in blocks (core.blocks.make_plan); None, or a plan that cannot split, or one that
    refuses, means one piece. blocks / at_once: what the user fixed. A fixed `blocks` is used as it is and
    `at_once` is picked beside it (1 when no budget was asked for)."""
    cores = cores or os.cpu_count() or 1
    whole = one_piece_gb(households)
    out = Pick(households, budget_gb, given, None, 1, {}, whole)
    can_split = plan is not None and plan.split is not None and not plan.problems
    if not can_split:
        if plan is not None and plan.problems and whole > budget_gb:
            out.notes.append(
                "blocks cannot run this project: " + "; ".join(p.removeprefix("--blocks: ") for p in plan.problems)
            )
        return out
    assert plan is not None
    part1 = _part1(plan, households)
    part3 = FIGURES["part 3"].gb(households)
    if blocks is None and whole <= budget_gb:
        return out
    if blocks is None:
        most = max(1, households // MIN_BLOCK_HOUSEHOLDS)
        blocks = next((b for b in range(1, most + 1) if stage2_gb(households, b, 1) <= budget_gb), most)
        if max(part1, part3, stage2_gb(households, blocks, 1)) >= whole:
            out.notes.append(
                "blocks would not lower the peak of this project (part 1 or part 3 is as large as one piece)"
            )
            return out
    blocks = max(1, blocks)
    k = max(1, min(at_once or 1, blocks))
    if at_once is None and given:
        while k < min(cores, blocks) and stage2_gb(households, blocks, k + 1) <= budget_gb:
            k += 1
    out.blocks, out.at_once = blocks, k
    out.block_households = households / blocks
    out.parts = {"part 1": part1, "part 2": stage2_gb(households, blocks, k), "part 3": part3}
    if part1 > budget_gb:
        out.notes.append(
            f"part 1 alone takes about {part1:.1f} GB ({'; '.join(plan.meeting()) or 'only the inputs'}), over the "
            "budget: more blocks cannot lower it"
        )
    return out


def _part1(plan: Plan, households: float) -> float:
    """Part 1's estimate: as large as one piece when it makes tours or trips, else by what it does."""
    if plan.made:
        return one_piece_gb(households)
    return FIGURES["part 1 meeting" if plan.meeting() else "part 1 inputs"].gb(households)


# ----------------------------------------------------------------------------------------- after the run
def report(
    picked: Pick | None, peaks_gb: dict[str, float | None], block_peaks_gb: list, block_households: list
) -> list[str]:
    """After a run in blocks: each part's real peak against its estimate, which part set the peak, and the
    figure for a block of this project (what to put in `FIGURES`, or to give a bigger or smaller budget)."""
    est = picked.parts if picked else {}
    real = {k: v for k, v in peaks_gb.items() if v is not None}
    if not real:
        return []
    out = [
        "peak memory by part (real, estimated): "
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
            out.append(
                f"  the busiest block took {block_peaks_gb[worst]:.2f} GB for {n:,} households: about {kb:.1f} KB "
                f"per household beyond {PROCESS_GB} GB a process (the estimate uses {BLOCK_KB})"
            )
    return out
