"""A project run with several seeds: `choicegraph run PROJECT --seeds N`.

    runs/NAME/
      seeds.json     which seeds, and how each one's run ended
      seed_0/        an ordinary run folder (core.saved.runs), with its own run.json
      seed_1/
      ...

Another seed draws other random numbers, so the runs of one project differ by the noise of the draws alone. A base
and a scenario run with the same seeds pair up, seed by seed, and `choicegraph compare` gives the mean change and the
range it lies in (`interval`).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import polars as pl

from . import runs

FILE = "seeds.json"
PREFIX = "seed_"
FEWEST = 3  # with fewer seeds there is a mean change, but no range

# Student's t at 97.5%, for 1 to 30 degrees of freedom
_T = [
    12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145, 2.131,
    2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042,
]  # fmt: skip


def t_value(n: int) -> float:
    """How many standard errors either side of the mean of n values hold the true mean 95 times in 100."""
    df = n - 1
    return _T[df - 1] if df <= len(_T) else 1.96 + 2.4 / df


def interval(change: str) -> list[pl.Expr]:
    """[low, high] of a group's mean of `change`: the 95% range, empty with fewer than FEWEST values."""
    n = pl.col(change).count()
    t = n.replace_strict({k: t_value(k) for k in range(FEWEST, 1001)}, default=1.96, return_dtype=pl.Float64)
    half = t * pl.col(change).std() / n.cast(pl.Float64).sqrt()
    mean = pl.col(change).mean()
    return [pl.when(n >= FEWEST).then(mean - half), pl.when(n >= FEWEST).then(mean + half)]


def spread(changes: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """`interval` of every column of `changes`, which has a row for each seed; a NaN is a seed that has no value."""
    n = (~np.isnan(changes)).sum(axis=0)
    enough = n >= FEWEST
    some = np.where(enough, changes, 0.0)
    mean, sd = np.full(len(n), np.nan), np.full(len(n), np.nan)
    if enough.any():
        mean[enough], sd[enough] = np.nanmean(some[:, enough], axis=0), np.nanstd(some[:, enough], axis=0, ddof=1)
    half = np.array([t_value(int(k)) if k >= FEWEST else np.nan for k in n]) * sd / np.sqrt(np.maximum(n, 1))
    return mean - half, mean + half


def from_lots(numbers: np.ndarray, lots: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The range that holds the average of each number over many runs 95 times in 100, from runs of one seed: other random
    numbers, and other households like these. One more run lies in it less often, as it has luck of its own. lots: what
    each lot of households adds to each number (core.result_tables.chance_margin), of a change what it changed. Where a few lots make up a
    number their count tells how sure the range is, not that of all: 6 households that changed the same way could be chance,
    and 7 are not. A NaN has no range."""
    n = len(lots)
    apart = np.square(lots - lots.mean(axis=0))
    total = apart.sum(axis=0)
    few = np.divide(total**2, np.square(apart).sum(axis=0), out=np.full(len(total), float(n)), where=total > 0)
    t = np.array(
        [t_value(max(int(k), 2)) for k in few.tolist()]
    )  # as many lots as there would be if all moved it alike
    half = t * np.sqrt(n / (n - 1) * total)
    return numbers - half, numbers + half


def is_seeds(folder: str | Path) -> bool:
    return (Path(folder) / FILE).is_file()


def folder_of(folder: str | Path, seed: int) -> Path:
    return Path(folder) / f"{PREFIX}{seed}"


def set_of(run: str | Path) -> Path | None:
    """The folder of seeds that a run's folder is one of, or None."""
    run = Path(run)
    return run.parent if run.name.startswith(PREFIX) and is_seeds(run.parent) else None


def read(folder: str | Path) -> dict:
    return runs.said(Path(folder) / FILE)


def run_metas(folder: str | Path) -> dict[int, dict]:
    """seed -> its run.json, for every seed of the folder that has started."""
    out = {}
    for path in Path(folder).glob(f"{PREFIX}*/run.json"):
        try:
            out[int(path.parent.name[len(PREFIX) :])] = runs.said(path)
        except ValueError:
            continue
    return dict(sorted(out.items()))


def finished(folder: str | Path) -> dict[int, Path]:
    """seed -> its run folder, for the seeds whose run finished."""
    return {k: folder_of(folder, k) for k, meta in run_metas(folder).items() if meta.get("status") == "finished"}


def summary(folder: str | Path) -> dict:
    """What `choicegraph list` shows of the seeds as one row, in the shape of a run.json."""
    meta, metas = read(folder), run_metas(folder)
    done = [m for m in metas.values() if m.get("status") == "finished"]
    first = next(iter(metas.values()), {})
    count = f"{len(meta['seeds'])} seeds"
    status = f"{count} finished" if len(done) == len(meta["seeds"]) else f"{len(done)} of {count} finished"
    if runs.going(meta):
        status = f"running, {status}"
    return {
        **meta,
        "status": status,
        "outcome": runs.status(meta),  # in one word
        "seed": told(meta["seeds"]),
        "options": first.get("options") or {},
        "seconds": round(sum(m.get("seconds") or 0 for m in done), 1) if done else None,
        "peak_gb": max((m.get("peak_gb") or 0 for m in done), default=None),
    }


def told(seeds: list[int]) -> str:
    """0-4 for five seeds in a row."""
    return f"{seeds[0]}-{seeds[-1]}" if len(seeds) > 1 else str(seeds[0])


class Record:
    """The seeds.json of a folder whose runs are being made."""

    def __init__(self, folder: Path, root: Path, name: str, scenario: str | None, seeds: list[int]):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.meta: dict = {
            "name": name,
            "project": runs.project_ref(root, folder),
            "scenario": scenario,
            "started": runs.now(),
            "status": "running",
            **runs.process(),
            "seeds": seeds,
            "runs": {},
        }
        self._write()

    def _write(self) -> None:
        runs.put(self.folder / FILE, self.meta)

    def add(self, seed: int, status: str) -> None:
        """How the run of a seed ended; after the last one, how they all did."""
        self.meta["runs"][str(seed)] = status
        if len(self.meta["runs"]) == len(self.meta["seeds"]):
            self.end("finished" if set(self.meta["runs"].values()) == {"finished"} else "failed")
        else:
            self._write()

    def end(self, status: str) -> None:
        self.meta.update(status=status, ended=runs.now())
        for name in runs.process():
            self.meta.pop(name, None)
        self._write()
