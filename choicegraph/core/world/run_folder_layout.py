"""Where the parts of a saved run are, inside its folder.

A run's folder holds `run.json`, `steps.csv`, `run.log` (core.reporting.run_log), `progress.jsonl`
(core.reporting.progress) and `config/` (what it was made from, core.saved.runs) at the top, and two folders by who
reads them:

    outputs/    files you open in other tools, always kept, one folder for each package that writes some:
                outputs/<package>/final_*.parquet, *.omx, summaries/*.csv, targets/*.csv (flat: no tables/ or matrices/),
                and the run's own files at the top: loop.parquet (only when the run has a loop) and
                skipped_households.parquet (only when households were skipped)
    state/      files only choicegraph reads back (explain, Project.load, cg.model, resume):
                world/, log/ (with demand.parquet, the loops' final matrices), extra/, chains/,
                timetables.npz, skims/iter_NN/ (the loop's last road times), shadow_prices/ (a later run
                starts from them), checkpoints/NNN_package_step/

Deleting `state/` keeps every output, and a finished run with `save: {state: false}` has only the shadow prices in it
(core.saved.run_state `drop`). A checkpoint, and each part of a run in blocks, is a small saved
run with the inner layout it always had: world/, log/, state/ (extra, chains, matrices, skims), shadow_prices/ at its own
top (`flat`), and outputs/ with what the steps before it wrote; a run holds its checkpoints in state/checkpoints. The
checkpoint of a run in blocks has world/, log/ and state/ in saves/<phase>/<process>/, a small saved run for each process
that had a share of the households, and what they share at its top (core.parallel.block_checkpoints).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

OUTPUTS = "outputs"
STATE = "state"
SKIMS = "state/skims"  # the versions a loop writes
SAVES = "saves"  # of a checkpoint of a run in blocks: what each process of each phase saved
WORKING = (
    "carried",
    "places",
    "blocks",
    "shared",
    "parts",
    "passes",
    "tail",
)  # what the phases of a run in blocks save, until they are put together
TABLE_SUFFIXES = (".parquet", ".csv")


class Layout:
    """The folders of one saved run or checkpoint (`flat`: a checkpoint's inner layout)."""

    def __init__(self, root: str | Path, flat: bool = False):
        self.root = Path(root)
        self.flat = flat

    @classmethod
    def of(cls, root: str | Path) -> "Layout":
        """The layout a folder on disk has: a checkpoint keeps its log, or the saves of its blocks, at its top, a run in
        state/."""
        return cls(root, flat=any((Path(root) / name).is_dir() for name in ("log", SAVES)))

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
        """The households the run left out, when there are any (core.choices.skip_households)."""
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

    def targets(self, package: str) -> Path:
        """Where each summary that has a target is written beside it (core.tables.targets)."""
        return self.of_package(package) / "targets"

    def tables(self) -> Iterator[Path]:
        """The tables the packages wrote (parquet or csv files), not their matrices or summaries."""
        folder = self.root / OUTPUTS
        for found in sorted(folder.glob("*/*.*")) if folder.exists() else ():
            if found.suffix in TABLE_SUFFIXES:
                yield found


def shared_saves(base: Path, processes: int) -> list[Path]:
    """Where the shared phase of a run in blocks saves: shared/ from one process, shared/<rank>/ from each of several (each a
    keyed share of the households). base: the run's folder, or that of a pass of a loop (core.parallel.loop_passes)."""
    where = base / "shared"
    return [where] if processes == 1 else [where / str(r) for r in range(processes)]


def phases_of(checkpoint: Path) -> list[list[Path]]:
    """What a checkpoint of a run in blocks is made of: the saves of each phase so far, of which the last hold the
    households as the checkpoint has them. None for a checkpoint that one process saved."""
    numbered = lambda folder: sorted(folder.iterdir(), key=lambda p: int(p.name))
    where = checkpoint / SAVES
    return [numbered(phase) for phase in numbered(where)] if where.is_dir() else []


def block_saves(base: Path, blocks: int) -> list[Path]:
    """Where each block saves, by block."""
    return [base / "blocks" / str(r) / "save" for r in range(blocks)]
