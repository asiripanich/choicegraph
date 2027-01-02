"""A batch of runs on disk: the few runs that choicegraph makes by itself, beside a base run, to answer a question
(core.extra_runs).

    runs/NAME/
      batch.json       what is asked, of which base run, how each run ended, and what the question found (`about`)
      changes/         the scenario file of each run, and its coefficient CSVs
      runs/
        base_again/    the project as it is once more, from where its base run ended: only where a run starts warm
        fuel_dearer/   an ordinary run folder (core.saved.runs) of a scenario that choicegraph wrote
        ...

A run is thinned once it was read, as a study's are (core.saved.study_runs), but its tables stay with what each lot of
households adds to them (core.result_tables.results_only_runs `write_with_lots`). So the Results screen and `measure` can say how far chance
alone could move each change. A saved run of the project that changed the same is used in place of a new one, where it is.
"""

from __future__ import annotations

from pathlib import Path

from ...errors import SpecError
from ..world.run_folder_layout import Layout
from . import runs, study_runs
from .study_runs import AGAIN, CHANGES, run_folder

FILE = runs.BATCH
START = "start"  # what the runs of a batch stand beside, by this name on a board

__all__ = ["AGAIN", "CHANGES", "FILE", "START", "folders", "is_batch", "read", "run_folder", "summary"]


def is_batch(folder: str | Path) -> bool:
    return (Path(folder) / FILE).is_file()


def read(folder: str | Path) -> dict:
    """batch.json; one that says nothing of runs when it can't be read, or was being deleted."""
    try:
        meta = runs.said(Path(folder) / FILE)
    except ValueError:
        meta = {}
    return {**meta, "runs": meta.get("runs") or {}, "about": meta.get("about") or {}}


def folders(folder: str | Path, meta: dict | None = None) -> dict[str, Path]:
    """name -> the folder of each run that finished and is still there, START first. meta: its batch.json."""
    folder = Path(folder)
    meta = meta or read(folder)
    if "base" not in meta:
        raise SpecError(f"{folder / FILE} cannot be read")
    base = runs.absolute(meta["base"]["folder"], folder)
    out = {START: base}
    for name, run in meta["runs"].items():
        at = runs.absolute(run["taken"], folder) if "taken" in run else run_folder(folder, name)
        if run["status"] == "finished" and still(at, run):
            out[START if name == AGAIN else name] = at
    return out


def still(folder: Path, run: dict) -> bool:
    """Whether a run that the batch knows is as the batch left it, or as it took it."""
    if not runs.is_run(folder):
        return False
    if "taken" in run:
        return runs.read(folder).get("key") == run["key"]
    return (Layout(folder).outputs / runs.PANELS).is_file() or bool(run.get("whole"))


def summary(folder: str | Path) -> dict:
    """What `choicegraph list` shows of a batch as one row, in the shape of a run.json."""
    meta = read(folder)
    taken = {"seconds": 0.0, "peak_gb": None}  # a run that was made before is said to have taken no time here
    meta["runs"] = {name: {**taken, **run} for name, run in meta["runs"].items()}
    out = study_runs.summed_up(meta, meta.get("kind") or "batch")
    try:  # its runs have the options of the run that they are made beside
        out["options"] = runs.read(runs.absolute(meta["base"]["folder"], folder)).get("options") or {}
    except (SpecError, OSError, ValueError, KeyError):
        pass  # that run is gone: its options are not known
    return {**out, "scenario": None}
