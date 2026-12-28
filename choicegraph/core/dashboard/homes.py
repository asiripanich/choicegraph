"""Where the people live who use one road, or one transit line, of a saved run.

    zone    income  purpose    amount   sampled
    1204    1       work         57.5       1.0
    1204    3       work        102.3       1.8

A run keeps how much is on a road and not whose trips these are, as that would be a table for each road. So the step that assigned
the trips says how often a trip between every two zones uses it (`follow` of its ExtensionStep), and the run's own trips say who
makes them and where they live. That takes seconds, so the answer is kept in the run's folder, state/homes/<hash>.parquet. Deleting it
loses nothing.

`amount` adds up to what the run has on the road, less what no one of the run drives there (trucks, traffic from outside). `sampled` is
about how many of the run's trips that is.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import polars as pl

from ...errors import ChoicegraphError, SpecError
from ...machine.files import insist
from ...machine.spawn import python
from ..packages.decl import HOUSEHOLDS, Declarations
from ..packages.depends import to_load
from ..panels.day_tables import Tables
from ..project import Project
from ..saved.results import Results
from ..steps.step_context import StepContext
from ..steps.steps import MatricesStep, ShippedStep
from ..tables.matrices import OdMatrices, added_up
from ..world.layout import Layout
from ..world.links import link_path

ZONE, AMOUNT, SAMPLED = "zone", "amount", "sampled"
LINKS, SEGMENTS = "links", "transit_segments"
FOLDER = "homes"  # in the run's state/
WHY = "error: "
NO_HOME = "nothing says in which zone its households live"


@dataclass(frozen=True)
class Used:
    """A part of the network, and what is counted there."""

    table: str  # LINKS or SEGMENTS
    measure: str  # volume; load or boardings
    ids: tuple[int, ...]


def why_not(decl: Declarations, table: str) -> str:
    """Why nothing can say where the users of these live, in a run of this project; "" where it can."""
    found = _steps(decl, table)
    if found is None:
        return f"no step says which trips use its {'roads' if table == LINKS else 'lines'}"
    return "" if _home(decl, found[1].options["from"]) else NO_HOME


def can(run: Results, table: str) -> bool:
    """Whether the run has what `users` reads: the tables of its households, and what its assignment left."""
    decl = run.declarations if run.meta.get("saved_run") else None
    return decl is not None and not why_not(decl, table) and _left(run.folder, decl, table) is not None


def _left(folder: Path, decl: Declarations, table: str) -> Path | None:
    """What the assignment left in a run's folder to follow its trips by; None where it left nothing."""
    found = _steps(decl, table)
    file = found and Layout(folder).outputs / found[0].package / found[0].shipped.follows[1]
    return file if file and file.exists() else None


def users(run: Results, used: Used, period: str, given_up: Callable[[], bool] = lambda: False) -> pl.DataFrame | None:
    """The homes of those who use it in a period (see the module), a row for each zone and combination of the groups that by: of the
    project's matrices name. None once `given_up` says that nobody waits for it any more."""
    folder, decl = run.folder, run.declarations
    file = decl and _left(folder, decl, used.table)
    if decl is None or not file:
        raise SpecError(
            f"{folder.name}: {decl and why_not(decl, used.table) or 'it kept nothing to follow its trips by'}"
        )
    asked = [used.table, used.measure, used.ids, period]
    made = file.stat().st_mtime_ns  # a run that is carried on assigns its trips again
    key = hashlib.sha256(json.dumps([*asked, made]).encode()).hexdigest()[:24]
    kept = Layout(folder).state / FOLDER / f"{key}.parquet"
    if kept.exists():
        return pl.read_parquet(kept)
    kept.parent.mkdir(parents=True, exist_ok=True)
    new = kept.with_name(f"{key}-{secrets.token_hex(4)}.part")  # two pages may ask for it at once
    # in a process of its own: it takes a gigabyte for a moment, and AequilibraE works in the main thread of a process only
    argv = python("-m", "choicegraph.core.dashboard.homes", str(folder), str(new))
    with tempfile.TemporaryFile("w+", encoding="utf-8") as asks, tempfile.TemporaryFile("w+", encoding="utf-8") as out:
        json.dump(asked, asks)
        asks.seek(0)
        child = subprocess.Popen(argv, stdin=asks, stdout=out, stderr=subprocess.STDOUT)
        try:
            while child.poll() is None:
                if given_up():
                    return None
                time.sleep(0.05)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
            if child.returncode:
                new.unlink(missing_ok=True)
        if child.returncode:
            out.seek(0)
            why = out.read().strip().splitlines() or [f"it ended with code {child.returncode}"]
            raise SpecError(why[-1].removeprefix(WHY))
    insist(lambda: os.replace(new, kept), kept.parent)
    return pl.read_parquet(kept)


def _worked_out(folder: Path, used: Used, period: str) -> pl.DataFrame:
    decl = Project._load(folder, only={}).declarations
    found = _steps(decl, used.table)
    if found is None or not (home := _home(decl, found[1].options["from"])):
        raise SpecError(f"{folder.name}: {why_not(decl, used.table)}")
    step, matrices = found
    by = _groups(decl, matrices.options["from"])
    paths = list(dict.fromkeys([home, *by.values()]))
    whole = [name for r in step.options["reads"] if (name := r.partition(".")[0]) in decl.entities]
    needs = {**matrices.needs(decl, paths), **{t: set(decl.entities[t].columns) for t in whole}}
    project = Project._load(folder, only=to_load(decl, needs))
    package = project.declarations.packages[step.package]
    each = matrices.trips(StepContext(project, package, matrices, project._mode), period, paths)
    skims = project.world.current_skims()
    assert skims is not None  # the matrices are in the order of its zones
    zones = np.asarray(skims.whole.zone_ids)
    demand = OdMatrices(matrices.target, zones)
    for cls, trips in each.items():
        demand.sparse[cls, period] = added_up(trips["cell"].to_numpy(), trips["trips"].to_numpy(), len(zones))
    follow = step.shipped.follow
    assert follow is not None  # _steps found it
    uses = follow(StepContext(project, package, step, project._mode), used.measure, list(used.ids), period, demand)
    names = [pl.col(path).cast(pl.String).alias(name) for name, path in by.items()]
    parts = []
    for cls, (often, times) in uses.items():
        trips = each[cls]
        its = pl.Series(often.ravel()[trips["cell"].to_numpy()])
        parts.append(
            trips.select(
                pl.col(home).alias(ZONE), *names, (pl.col("trips") * its * times).alias(AMOUNT), its.alias(SAMPLED)
            ).filter(pl.col(AMOUNT) > 0)
        )
    if not parts:
        empty = {ZONE: pl.Int64, **dict.fromkeys(by, pl.String), AMOUNT: pl.Float64, SAMPLED: pl.Float64}
        return pl.DataFrame(schema=empty)
    return pl.concat(parts).group_by(ZONE, *by).agg(pl.col(AMOUNT, SAMPLED).sum()).sort(ZONE, *by)


def _steps(decl: Declarations, table: str) -> tuple[ShippedStep, MatricesStep] | None:
    """The last step that assigned trips to the rows of this table and can follow them, and the step that summed these trips."""
    steps = [s for package in decl.packages.values() for s in package.steps]
    for step in reversed(steps):
        if isinstance(step, ShippedStep) and step.shipped.follow is not None and step.shipped.follows[0] == table:
            name = step.options["with"].get("matrices")
            for summed in steps:
                if isinstance(summed, MatricesStep) and summed.target == name:
                    return step, summed
    return None


def _home(decl: Declarations, table: str) -> str:
    """The path of links from a trip to the zone where its household lives; "" where there is none."""
    up, home = link_path(decl, table, HOUSEHOLDS), Tables.of(decl).home
    return ".".join([*(link.name for link in up), *home]) if up is not None and home else ""


def _groups(decl: Declarations, table: str) -> dict[str, str]:
    """The groups that the matrices summed from this table are split by: name -> column or path."""
    steps = [s for package in decl.packages.values() for s in package.steps if isinstance(s, MatricesStep)]
    return {name: path for s in steps if s.options["from"] == table for name, path in s.options["by"].items()}


if __name__ == "__main__":  # the process that `users` starts
    try:
        table, measure, ids, when = json.load(sys.stdin)
        _worked_out(Path(sys.argv[1]), Used(table, measure, tuple(ids)), when).write_parquet(sys.argv[2])
    except (ChoicegraphError, OSError) as exc:
        sys.exit(WHY + " ".join(str(exc).split()))
