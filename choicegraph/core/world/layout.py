"""Where the parts of a saved run are, inside its folder.

A run's folder holds `run.json`, `steps.csv`, `run.log` (core.reporting.runlog), `graph.html` and `config/` (what it was
made from, core.saved.runs) at the top, and two folders by who reads them:

    outputs/    files you open in other tools, always kept, one folder for each package that writes some:
                outputs/<package>/final_*.parquet, *.omx, summaries/*.csv (flat: no tables/ or matrices/),
                and the run's own files at the top: loop.parquet (only when the run has a loop) and
                skipped_households.parquet (only when households were skipped)
    state/      files only choicegraph reads back (explain, Project.load, cg.model, resume):
                world/, log/ (with demand.parquet, the loops' final matrices), extra/, chains/,
                timetables.npz, skims/iter_NN/ (the loop's last road times), shadow_prices/ (a later run
                starts from them), checkpoints/NNN_package_step/

Deleting `state/` keeps every output. A checkpoint, and each part of a run in blocks, is a small saved
run with the inner layout it always had: world/, log/, state/ (extra, chains, matrices, skims), shadow_prices/ at its own
top (`flat`), and outputs/ with what the steps before it wrote; a run holds its checkpoints in state/checkpoints.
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
        """The layout a folder on disk has: a checkpoint keeps its choice log at its top, a run in state/. (A `log/` with no
        choice log in it is no part of either: a run may be saved to a folder with files of the user's own.)"""
        return cls(root, flat=(Path(root) / "log" / "models.json").is_file())

    def parts(self) -> list[Path]:
        """Every file and folder that a run leaves at the top, and those of outputs/ that are no package's."""
        own = ["loop.parquet", "skipped_households.parquet"]
        names = ["run.json", "steps.csv", "run.log", "graph.html", "config", STATE, OUTPUTS]
        names += [f"{OUTPUTS}/{name}" for name in own]
        names += ["world", "log", "shadow_prices", "checkpoint.json", *own] if self.flat else []
        return [self.root / name for name in names]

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
        """The households the run left out, when there are any (core.choices.skip)."""
        return self.outputs / "skipped_households.parquet"

    @property
    def steps(self) -> Path:
        """The time and memory of each step (core.reporting.progress)."""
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


def shared_saves(base: Path, processes: int) -> list[Path]:
    """Where the shared phase of a run in blocks saves: shared/ from one process, shared/<rank>/ from each of several (each a
    keyed share of the households). base: the run's folder, or that of a pass of a loop (core.parallel.passes)."""
    where = base / "shared"
    return [where] if processes == 1 else [where / str(r) for r in range(processes)]


def block_saves(base: Path, blocks: int) -> list[Path]:
    """Where each block saves, by block."""
    return [base / "blocks" / str(r) / "save" for r in range(blocks)]
