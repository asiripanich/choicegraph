"""Where the parts of a saved run are, inside its folder.

A run's folder holds `run.json`, `steps.csv`, `run.log` (core.runlog) and `graph.html` at the top, and two
folders by who reads them:

    outputs/    files you open in other tools, always kept, one folder for each package that writes some:
                outputs/<package>/final_*.parquet, *.omx, summaries/*.csv (flat: no tables/ or matrices/),
                and the run's own files at the top: loop.parquet (only when the run has a loop) and
                skipped_households.parquet (only when households were skipped)
    state/      files only choicegraph reads back (explain, Project.load, cg.model, resume):
                world/, log/ (with demand.parquet, the loops' final matrices), extra/, chains/,
                timetables.npz, skims/iter_NN/ (the loop's last road times), shadow_prices/ (a later run
                starts from them), checkpoints/NNN_package_step/

Deleting `state/` keeps every output. A checkpoint, and each part of a run in blocks, is a small saved
run with the inner layout it always had: world/, log/, state/ (extra, chains), shadow_prices/ at its own top
(`flat`); a run holds its checkpoints in state/checkpoints.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

OUTPUTS = "outputs"
STATE = "state"
SKIMS = "state/skims"  # the versions a loop writes
TABLE_SUFFIXES = (".parquet", ".csv")


class Layout:
    """The folders of one saved run or checkpoint (`flat`: a checkpoint's inner layout)."""

    def __init__(self, root: str | Path, flat: bool = False):
        self.root = Path(root)
        self.flat = flat

    @classmethod
    def of(cls, root: str | Path) -> "Layout":
        """The layout a folder on disk has: a checkpoint keeps its log at its top, a run in state/."""
        return cls(root, flat=(Path(root) / "log").is_dir())

    @property
    def state(self) -> Path:
        return self.root / STATE

    @property
    def world(self) -> Path:
        return self.root / "world" if self.flat else self.state / "world"

    @property
    def log(self) -> Path:
        return self.root / "log" if self.flat else self.state / "log"

    @property
    def shadow(self) -> Path:
        return self.root / "shadow_prices" if self.flat else self.state / "shadow_prices"

    @property
    def skims(self) -> Path:
        return self.root / SKIMS

    @property
    def checkpoints(self) -> Path:
        return self.state / "checkpoints"

    @property
    def outputs(self) -> Path:
        """The run's own outputs (skipped_households.parquet, loop.parquet); a checkpoint keeps them at its top."""
        return self.root if self.flat else self.root / OUTPUTS

    @property
    def skipped(self) -> Path:
        """The households the run left out, when there are any (core.skip)."""
        return self.outputs / "skipped_households.parquet"

    @property
    def steps(self) -> Path:
        """The time and memory of each step (core.progress)."""
        return self.root / "steps.csv"

    @property
    def record(self) -> Path:
        """Where loop.parquet goes: outputs, or a checkpoint's log."""
        return self.log if self.flat else self.outputs

    def of_package(self, package: str) -> Path:
        """Where a package's steps write what you open: final_*.parquet and *.omx flat, and summaries/."""
        return self.root / OUTPUTS / package

    def summaries(self, package: str) -> Path:
        return self.of_package(package) / "summaries"

    def tables(self) -> Iterator[Path]:
        """The tables the packages wrote (parquet or csv files), not their matrices or summaries."""
        folder = self.root / OUTPUTS
        for found in sorted(folder.glob("*/*.*")) if folder.exists() else ():
            if found.suffix in TABLE_SUFFIXES:
                yield found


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
