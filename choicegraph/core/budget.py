"""The memory budget of a run: how many blocks of households, and how many at once, fit in the memory the user gave.

    memory: 16          in local.yaml, or `choicegraph run --memory 16`: GB of own memory for the run (or 16GB, or
                        80% of the machine's memory); the skims, which every process maps from the same files, are not counted

With no budget the run is given the memory available when it starts, less a margin of 10% of the machine's memory. `pick` prefers one piece when its estimate fits.
When it does not, it runs as many blocks at once as the cores (up to 8) and 85% of the budget allow, with at least
100,000 households in each block (each block pays a fixed cost to load its share and start its kernels); with no
such pick it runs one block at a time, in the fewest blocks that fit. The same rule holds for a budget asked for
and for the default. It counts all three phases of a run in blocks, not only
the blocks: a project whose shared phase alone is over the budget is told so, because more blocks cannot help it.
`--workers N` runs N blocks at once (`for_workers` picks the blocks for them) and `--blocks` overrides the count.

The estimates are straight lines through measured runs of the MTC region (`FIGURES`, the only place the
numbers live). After a run, `report` sets what each phase really took against its estimate and says the
figure to put in `FIGURES` for this project.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from .. import _cores
from ..data import DataError
from ..spec import SpecError

if TYPE_CHECKING:
    from .blocks import Plan
    from .project_decl import ProjectDecl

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
    "block": BLOCK_FIGURE,  # a block: its process, and its households (8.89 GB at 1.44 million, real 8.90)
    # the combine phase without summaries: it stacks the blocks' final tables (3.09 at the full region; real 2.92, 3.05 on a Mac)
    "combine": Figure(0.5, 0.9),
    # the combine phase of a project with summaries that blocks cannot add up (a python summary that reads a household
    # table, core.summaries.whole_region): it also loads every column they read for all households and works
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


MARGIN = 0.10  # the default budget leaves this share of the machine's memory free for the rest of the system
_default_how = ""  # how the last default budget was worked out, for the line the run prints


def available_gb() -> float | None:
    """The memory free for new work right now, GB, as the OS reports it as available (page cache that can be
    dropped counts), and within the container's limit when there is one. None when it cannot be read."""
    try:  # Linux
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                free = int(line.split()[1]) * 1024 / 1e9
                break
        else:
            free = None
    except (OSError, ValueError, IndexError):
        free = None
    if free is not None:
        for limit, used in (
            ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory.current"),
            ("/sys/fs/cgroup/memory/memory.limit_in_bytes", "/sys/fs/cgroup/memory/memory.usage_in_bytes"),
        ):
            try:
                cap = Path(limit).read_text().strip()
                if cap.isdigit() and int(cap) < 1 << 60:
                    free = min(free, (int(cap) - int(Path(used).read_text().strip())) / 1e9)
            except (OSError, ValueError):
                continue
        return max(free, 0.0)
    import subprocess

    try:  # macOS: free, file-backed (the cache that can be dropped) and purgeable pages; "inactive" holds app memory
        out = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=5, check=True).stdout
        found = re.search(r"page size of (\d+) bytes", out)
        if found is None:
            return None
        size = int(found.group(1))
        pages = 0
        for name in ("Pages free", "File-backed pages", "Pages purgeable"):
            m = re.search(rf"{name}:\s+(\d+)", out)
            pages += int(m.group(1)) if m else 0
        return pages * size / 1e9
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        return None


def default_budget_gb() -> float | None:
    """With no `memory:` and no `--memory`: the memory available now, less 10% of the machine's memory (the margin
    is for the skims' file cache, the system and anything started after). Sets `_default_how` to say how."""
    global _default_how
    total, free = machine_gb(), available_gb()
    if total is None or free is None:
        return None
    margin = MARGIN * total
    gb = max(free - margin, 0.5)
    _default_how = f"{free:.1f} GB available at start, less a 10% margin of {margin:.1f} GB on {total:.1f} GB"
    return gb


def parse_memory(value, where: str) -> float | None:
    """`memory:` of local.yaml, or `--memory`, as GB of own memory: a number above 0 (`16`), `16GB`, or a percent
    of the machine's memory (`80%`). None when not given."""
    if value is None:
        return None
    bad = SpecError(
        f"{where}: memory: is GB of memory for the run (16 or 16GB) or a percent of the machine's memory (80%), "
        f"a number above 0, not {value!r}"
    )
    percent = False
    if isinstance(value, str):
        text = value.strip().lower().replace(" ", "")
        if text.endswith("%"):
            percent, text = True, text[:-1]
        elif text.endswith("gb"):
            text = text[:-2]
        try:
            value = float(text)
        except ValueError:
            raise bad from None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
        raise bad
    if percent:
        total = machine_gb()
        if total is None:
            raise SpecError(f"{where}: memory: {value:g}% needs the machine's memory, which cannot be read; give GB")
        return total * value / 100
    return float(value)


# ----------------------------------------------------------------------------------------- counting
def count_households(decl: ProjectDecl, options: dict) -> int | None:
    """How many households a run will have, from the households file of inputs: and `sample:`, without
    loading it. None when the project does not say (an adapter or a data function makes the table)."""
    import polars as pl

    from .decl import HOUSEHOLDS
    from .inputs import read_input, sample_file, table_file
    from .options import SAMPLE_OPTION
    from .store import parse_sample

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
    budget_gb: float
    given: bool  # the budget was asked for (--memory, memory:), not the default from the available memory
    blocks: int | None  # None: one piece
    at_once: int = 1
    phases: dict[str, float] = field(default_factory=dict)  # estimated own memory of each phase at its peak, GB
    one_piece_gb: float = 0.0
    block_households: float = 0.0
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
        return self.peak_gb <= self.budget_gb

    def lines(self) -> list[str]:
        """What `run` and `lint --blocks` print before anything runs."""
        where = "asked for" if self.given else (_default_how or "available memory less 10%")
        head = f"memory: {self.budget_gb:.1f} GB ({where}); {self.households:,} households"
        if self.blocks is None:
            out = [head + f"; one piece, about {self.one_piece_gb:.1f} GB"]
        else:
            out = [
                head
                + f"; one piece would take about {self.one_piece_gb:.1f} GB"
                + (", so the run" if self.one_piece_gb > self.budget_gb else "; the run")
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
    cores = cores or _cores.available()
    whole = one_piece_gb(households, loop=plan is not None and plan.loop is not None)
    out = Pick(households, budget_gb, given, None, 1, {}, whole)
    can_split = plan is not None and plan.split is not None and not plan.problems
    if not can_split:
        if plan is not None and plan.problems and whole > budget_gb:
            out.notes.append(
                "blocks cannot run this project: " + "; ".join(p.removeprefix("--blocks: ") for p in plan.problems)
            )
        return out
    assert plan is not None
    shared_gb = _shared_gb(plan, households, plan.shared_processes(at_once or 1, blocks))
    combine_gb = FIGURES["combine with summaries" if plan.summaries else "combine"].gb(households)
    once = FIGURES["loop once-steps"].gb(households) if plan.loop is not None else None
    if blocks is None and whole <= budget_gb:
        return out
    user_blocks = blocks is not None
    if blocks is None:
        best = _several_at_once(households, budget_gb, min(cores, MAX_AT_ONCE), at_once)
        if best is not None:
            blocks, at_once = best
        else:
            most = max(1, households // MIN_BLOCK_HOUSEHOLDS)
            blocks = next((b for b in range(1, most + 1) if blocks_gb(households, b, 1) <= budget_gb), most)
        if max(shared_gb, combine_gb, once or 0.0, blocks_gb(households, blocks, at_once or 1)) >= whole:
            out.notes.append(
                "blocks would not lower the peak of this project (the shared phase or the combine phase is as large as one piece)"
            )
            return out
    blocks = max(1, blocks)
    k = max(1, min(at_once or 1, blocks))
    if at_once is None and user_blocks and given:
        while k < min(cores, blocks) and blocks_gb(households, blocks, k + 1) <= budget_gb:
            k += 1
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
    out.phases = {"shared": shared_gb, "blocks": blocks_gb(households, blocks, k)}
    if once is not None:  # a loop: the process that runs its once-steps each pass, beside the blocks phase in time
        out.phases["loop once-steps"] = once
    out.phases["combine"] = combine_gb
    if shared_gb > budget_gb:
        out.notes.append(
            f"the shared phase alone takes about {shared_gb:.1f} GB ({'; '.join(plan.meeting()) or 'only the inputs'}), over the "
            "budget: more blocks cannot lower it"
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


def cores_at_once() -> int:
    """How many blocks `--workers auto` runs at once when one piece fits the budget: the cores, up to MAX_AT_ONCE."""
    return max(1, min(_cores.available(), MAX_AT_ONCE))


def for_workers(
    households: float | None, budget_gb: float | None, workers: int, blocks: int | None = None, *, shared: bool = False
) -> tuple[int, int, list[str]]:
    """(blocks, at once, notes) for `--workers N`: N blocks at once, in blocks even when one piece would fit.

    B is the smallest B >= N for which the hub and N blocks of households / B fit the budget (B = N when that fits; a
    multiple of N when the shared phase runs on N processes, `shared`, since a block reads the save of one of them);
    when no B does, N is lowered to the most that fits, and a note says so. `blocks` (--blocks) fixes B. Without a
    household count or a budget the blocks are N."""
    notes: list[str] = []
    if blocks is not None:
        return blocks, min(workers, blocks), notes
    if households is None or budget_gb is None:
        return workers, workers, notes
    most = max(1, int(households // MIN_BLOCK_HOUSEHOLDS))
    for n in range(workers, 0, -1):
        step = n if shared else 1
        b = next((b for b in range(n, max(n, most) + 1, step) if blocks_gb(households, b, n) <= budget_gb), None)
        if b is not None:
            if n < workers:
                notes.append(
                    f"--workers {workers}: {workers} blocks at once would not fit {budget_gb:.1f} GB, so {n} run at once"
                )
            return b, n, notes
    notes.append(
        f"--workers {workers}: one block at a time is over the budget too ({budget_gb:.1f} GB); the run uses "
        f"the smallest blocks"
    )
    return max(1, most), 1, notes


def _several_at_once(households: float, budget_gb: float, cores: int, at_once: int | None) -> tuple[int, int] | None:
    """(blocks, at once) for the most blocks at once, from `cores` (up to MAX_AT_ONCE) down to 2, that keep each
    block at MIN_AT_ONCE_HOUSEHOLDS or more households and the hub and those blocks within SPARE of the budget:
    the fewest blocks that fit for that many. None when no such pick exists (then one block at a time)."""
    for k in [at_once] if at_once else range(cores, 1, -1):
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
