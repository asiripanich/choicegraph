"""Where the parts of a saved run are, inside its folder.

A run's folder holds `run.json`, `steps.csv`, `console.txt` and `graph.html` at the top, and two folders
by who reads them:

    results/    files you open in other tools, always kept:
                summaries/*.csv, tables/*.parquet, matrices/*.omx, assignment/links.parquet,
                loop.parquet, demand.parquet (the loops' record), skipped_households.parquet
    state/      files only choicegraph reads back (explain, Project.load, cg.model, resume):
                world/, log/, extra/, chains/, timetables.npz, skims/iter_NN/ (the loop's last road
                times), shadow_prices/ (a later run starts from them), checkpoints/NNN_package_step/

Deleting `state/` keeps every result. A checkpoint, and each part of a run on workers, is a small saved
run with the inner layout it always had: world/, log/, state/ (extra, chains), shadow_prices/ at its own top
(`flat`); a run holds its checkpoints in state/checkpoints.
"""

from __future__ import annotations

from pathlib import Path

RESULTS = "results"
STATE = "state"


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
        return self.state / "skims"

    @property
    def checkpoints(self) -> Path:
        return self.state / "checkpoints"

    @property
    def results(self) -> Path:
        return self.root if self.flat else self.root / RESULTS

    @property
    def record(self) -> Path:
        """Where the loops' record (loop.parquet, demand.parquet) goes: results, or a checkpoint's log."""
        return self.log if self.flat else self.results

    @property
    def summaries(self) -> Path:
        return self.results / "summaries"

    @property
    def tables(self) -> Path:
        return self.results / "tables"

    @property
    def matrices(self) -> Path:
        return self.results / "matrices"

    @property
    def assignment(self) -> Path:
        return self.results / "assignment"
