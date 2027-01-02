"""The runs of a study on disk: `choicegraph study NAME` (core.study).

    runs/NAME/
      study.json       what the study varies, and how each of its runs ended
      report.html      the results as a page, with ranges/ and effects.csv behind it (core.study_results)
      inputs.csv       what each draw gave every input
      values.parquet   every number of every run
      result_tables/          what the dashboard worked out of the runs (core.compare_results.studies)
      changes/         the scenario file of each run, and its coefficient CSVs
      runs/
        base_000/      an ordinary run folder (core.saved.runs): the project as it is
        base_001/      the project with the first draw
        cheaper_001/   the scenario `cheaper` with the same draw
        ...

A run is named by its scenario, `base` for the project without one, and its draw, 0 where nothing is drawn. Once its
numbers are read (`numbers.parquet`), what takes room in its folder goes (`thin`), unless the study says keep: runs.
Its tables for everyone and for each segment stay (`outputs/panels.parquet`, core.result_tables.results_only_runs).
base_000 stays whole: the others start from its road times and shadow prices, and `choicegraph status` tells from it
whether the project changed since.
"""

from __future__ import annotations

from collections.abc import Container, Mapping, Sequence
from pathlib import Path

from ...errors import SpecError
from ...machine.files import delete
from ..reporting.progress import FILE as EVENTS
from ..settings.studies import BASE
from ..world.run_folder_layout import OUTPUTS, STATE
from . import runs

FILE = "study.json"
FOLDER = "runs"
CHANGES = "changes"
NUMBERS = "numbers.parquet"  # of one run
VALUES = "values.parquet"  # of all
INPUTS = "inputs.csv"
_ROOM = (runs.CONFIG, STATE, EVENTS)


def is_study(folder: str | Path) -> bool:
    return (Path(folder) / FILE).is_file()


def read(folder: str | Path) -> dict:
    """study.json; one that says nothing of runs when it can't be read, or was being deleted."""
    try:
        meta = runs.said(Path(folder) / FILE)
    except ValueError:
        meta = {}
    return {**meta, "runs": meta.get("runs") or {}}


def run_name(scenario: str, draw: int) -> str:
    return f"{scenario}_{draw:03d}"


FIRST = run_name(BASE, 0)  # the project as it is, made before the others and kept whole
AGAIN = f"{BASE}_again"  # the project as it is once more, from where the first run ended (core.study_plan)


def run_folder(folder: str | Path, name: str) -> Path:
    return Path(folder) / FOLDER / name


def run_of(folder: Path, name: str) -> Path:
    """The run of a study that a command was given as STUDY/NAME, as fares_and_fuel/base_007."""
    run = run_folder(folder, name)
    if not runs.is_run(run):
        have = len(finished(read(folder)))
        raise SpecError(
            f"the study {folder.name} has no run {name}: its runs are named by scenario and draw, "
            f"such as {folder.name}/{run_name('base', 0)} ({have} of them finished)"
        )
    return run


def finished(meta: dict) -> list[str]:
    """The names of the runs that finished."""
    return [name for name, run in meta["runs"].items() if run["status"] == "finished"]


def by_draw(meta: dict) -> dict[str, dict[int, str]]:
    """scenario -> draw -> its run, of those the study wants that finished. Draw 0 has nothing drawn: for the project it
    is base_again when there is one, which starts where the others do."""
    done, wanted = set(finished(meta)), meta.get("wanted") or []
    out: dict[str, dict[int, str]] = {}
    for scenario in (BASE, *(meta.get("scenarios") or ())):
        names = {k: run_name(scenario, k) for k in range(len(wanted))}
        if scenario == BASE and AGAIN in wanted:
            names[0] = AGAIN
        out[scenario] = {k: name for k, name in names.items() if name in done and name in wanted}
    return out


def base_of(extends: Mapping[str, Sequence[str]], scenario: str, there: Container[str]) -> str:
    """What the changes of a scenario are from: the nearest scenario that it starts from and that the study runs too, else the
    project as it is. extends: scenario -> those that it starts from, the nearest first (`starts_from` in study.json);
    there: the scenarios that have runs."""
    return next((name for name in extends.get(scenario, ()) if name in there), BASE)


def has_numbers(run: Path) -> bool:
    """Whether the numbers of a run are kept, and whole: a parquet file ends as it begins, with PAR1."""
    path = run / NUMBERS
    if not path.is_file():
        return False
    with path.open("rb") as f:
        f.seek(max(0, path.stat().st_size - 4))
        return f.read() == b"PAR1"


def summary(folder: str | Path) -> dict:
    """What `choicegraph list` shows of a study as one row, in the shape of a run.json."""
    meta = read(folder)
    return {**summed_up(meta, "study"), "scenario": ",".join(meta.get("scenarios") or []) or None}


def summed_up(meta: dict, kind: str) -> dict:
    """Several runs that are made together, as one row. meta: what their folder says of them; kind: what they are."""
    wanted = meta.get("wanted") or []
    done = [meta["runs"][name] for name in finished(meta) if name in wanted]
    whole = f"{len(done)} runs finished" if len(done) == len(wanted) else f"{len(done)} of {len(wanted)} runs"
    return {
        **meta,
        "outcome": runs.status(meta),  # in one word
        "status": f"{kind} running, {whole}" if runs.status(meta) == "running" else f"{kind}, {whole}",
        "seconds": round(sum(run["seconds"] for run in done), 1) if done else None,
        "peak_gb": max((run["peak_gb"] or 0 for run in done), default=None),
    }


def thin(folder: Path) -> None:
    """Leave of a finished run what its results are read from: run.json, run.log, steps.csv, its numbers, its summaries
    and the small files of the run itself at the top of outputs/. The tables, the matrices, the state and the copy of
    the project go."""
    for name in _ROOM:
        delete(folder / name)
    for path in (folder / OUTPUTS).glob("*/*"):
        if path.name != "summaries":
            delete(path)


class Record:
    """The study.json of a study whose runs are being made, or the batch.json of a batch (core.saved.extra_run_files)."""

    def __init__(self, folder: Path, root: Path, settings: dict, earlier: dict | None, file: str = FILE):
        """settings: what decides the runs, compared when the study carries on. earlier: the study.json there, whose
        runs are kept."""
        self.folder, self.file = folder, file
        folder.mkdir(parents=True, exist_ok=True)
        before = earlier or {}
        self.meta: dict = {
            "name": folder.name,
            "project": runs.project_ref(root, folder),
            "choicegraph": runs.version(),
            "started": before.get("started") or runs.now(),
            "status": "running",
            **runs.process(),
            **settings,
            "runs": before.get("runs") or {},
        }
        self.write()

    def write(self) -> None:
        runs.put(self.folder / self.file, self.meta)

    def set(self, name: str, digest: str, status: str, **about: object) -> None:
        """How a run is going, or how it ended."""
        self.meta["runs"][name] = {"digest": digest, "status": status, **about}
        self.write()

    def end(self, status: str) -> None:
        self.meta.update(status=status, ended=runs.now())
        for name in runs.process():
            self.meta.pop(name, None)
        self.write()
