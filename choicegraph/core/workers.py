"""`choicegraph run --workers N`: one run on N processes, each with its share of the households.

The parent starts the workers (core.team), answers their calls to the team, and when they have
finished puts their saved parts together (core.merge) and works out the summaries and tables from
the whole. A worker is a normal run of the project on its households, so what it does is what
a run on one process does; see core.team for where workers meet.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import runs
from .layout import Layout
from .team import Job, Team, run_team, threads_for, worker_folder


@dataclass
class Outcome:
    """What a run on workers did, as the run of one process says it."""

    workers: int
    rows: int  # choice rows
    peak_gb: float | None  # the most any worker held, with the skims it maps
    skipped: dict  # households and share
    slowest: str
    folder: Path | None  # the saved run, when --out gave one


def run(
    root: str | Path,
    packages: list[str] | None,
    workers: int,
    *,
    mode: str = "micro",
    run_id: str = "base",
    out: str | Path | None = None,
    name: str | None = None,
    options: dict | None = None,
    quiet: bool = False,
    flow: str | None = None,
) -> Outcome:
    """Run the project on `workers` processes. With out, the saved run goes there (named `name`) exactly as a run on
    one process saves it (tables of households in one file each, the choice log in a file for each worker)."""
    scratch = None if out else tempfile.mkdtemp(prefix="choicegraph-workers-")
    folder = Path(out) if out else Path(scratch)  # type: ignore[arg-type]
    job = Job(
        project=str(Path(root).resolve()),
        packages=packages,
        run_id=run_id,
        mode=mode,
        flow=flow,
        options=options or {},
        folder=str(folder),
        run_dir=str(folder),
        save=out is not None,
        quiet=quiet,
    )
    try:
        results = run_team(workers, job, _work, env=threads_for(workers))
        if out:
            _finish(Path(out), job, results, name or run_id)
        skipped = sum(r["skipped"]["households"] for r in results)
        share = sum(r["skipped"]["share"] for r in results)
        peaks = [r["peak"] for r in results if r["peak"] is not None]
        return Outcome(
            workers,
            sum(r["rows"] for r in results),
            max(peaks) / 1e9 if peaks else None,
            {"households": skipped, "share": share},
            results[0]["slowest"],
            Path(out) if out else None,
        )
    finally:
        if scratch:
            shutil.rmtree(scratch, ignore_errors=True)


# --------------------------------------------------------------------------- in a worker
def _work(rank: int, size: int, job: Job, team: Team) -> dict:
    from .progress import logger, memory
    from .project import Project, ProjectDecl

    if "NUMBA_NUM_THREADS" not in os.environ:  # the cores shared out; a step on worker 0 alone has OpenMP's
        import numba

        numba.set_num_threads(max(1, min(numba.get_num_threads(), (os.cpu_count() or 1) // size)))
    where = worker_folder(job.folder, rank)
    run_dir = Path(job.run_dir) if rank == 0 else where / "run"
    handler = None
    if rank == 0 and not job.quiet:  # one worker says its steps: they are every worker's steps
        handler = logging.StreamHandler(sys.stdout)
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    project = Project(
        ProjectDecl.load(job.project, flow=job.flow),
        job.packages,
        run_id=job.run_id,
        run_dir=run_dir,
        team=team,
        **job.options,
    )
    project.log.stream_to(Layout(where / "save", flat=True).log)  # choices go to disk as they are logged
    project.simulate(mode=job.mode)
    if job.save:
        project.save(where / "save", final=False)
    if handler is not None:
        logger.removeHandler(handler)
    return {
        "rows": project.log.count(),
        "peak": memory().peak,
        "skipped": project.skip.summary(),
        "slowest": project.progress.slowest(),
        "outputs": project.outputs,
    }


# --------------------------------------------------------------------------- in the parent
def _finish(out: Path, job: Job, results: list[dict], name: str) -> None:
    """The parts the workers saved, put together in out; then the summaries and the tables, from the whole."""
    from .merge import merge, merge_skipped, merge_steps
    from .project import Project, ProjectDecl
    from .reasons import partitioned_entities

    decl = ProjectDecl.load(job.project, flow=job.flow)
    declarations = decl.declarations(job.packages)
    parts = [worker_folder(out, r) / "save" for r in range(len(results))]
    meta = merge(parts, out, declarations, partitioned_entities(declarations))
    merge_skipped(parts, out)
    merge_steps(parts, out)
    outputs = results[0]["outputs"]
    meta["skipped"] = {
        "households": sum(r["skipped"]["households"] for r in results),
        "share": sum(r["skipped"]["share"] for r in results),
    }
    meta["project"] = runs.project_ref(decl.root, out)  # part 0's was written for its own folder
    if not (out / runs.CONFIG).exists():
        runs.write_config(decl, out)
    meta["name"] = name
    meta["status"] = "checkpoint"  # the caller marks it finished once the run is whole
    meta["saved_run"] = True  # until the project is loaded to work out its summaries
    (out / "run.json").write_text(json.dumps(meta, indent=1, default=str))
    shutil.rmtree(out / "workers", ignore_errors=True)
    project = Project.load(out)
    project.outputs = outputs
    project.write_results(out)
    del project
    meta["saved_run"] = outputs.saved_run
    (out / "run.json").write_text(json.dumps(meta, indent=1, default=str))
    if not outputs.saved_run:  # as a run on one process leaves it: the small tables only
        here = Layout(out)
        shutil.rmtree(here.world, ignore_errors=True)
        for kind in ("choices", "reasons"):
            shutil.rmtree(here.log / kind, ignore_errors=True)
        (here.log / "models.json").unlink(missing_ok=True)


def describe(outcome: Outcome) -> Any:
    """The last line of a run: what `choicegraph run` prints."""
    peak = "" if outcome.peak_gb is None else f", {outcome.peak_gb:.2f} GB peak in the busiest worker"
    return f"{outcome.rows:,} choice rows on {outcome.workers} workers{peak}"
