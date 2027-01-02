"""The roads that the car trips of a household take on the map, in a run that assigned them.

A run knows the zones and the hour of a trip, and how long the way took; it keeps no path. The step that assigned the trips finds
the ways that the drivers between two zones took, each with their share (`ways` of its ExtensionStep). The most used is where a trip
most likely went.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import polars as pl

from ..compare_results.where_users_live import LINKS, assigned
from ..packages.step_dependencies import StepReads, to_load
from ..project import Project
from ..steps.step_context import StepContext
from ..steps.steps import MatricesStep, ShippedStep
from ..world.run_folder_layout import Layout
from .network_nodes import Nodes
from .run_to_read import OpenRun

Line = list[tuple[float, float]]  # points of the map, without the two zones at the ends


@dataclass(frozen=True)
class Ride:
    """A trip as the assignment had it."""

    cls: str
    period: str
    origin: int
    destination: int


def can(run: OpenRun) -> bool:
    """Whether the run assigned the trips that a day is drawn from, and left what their ways are found by."""
    found = _steps(run)
    return found is not None and (Layout(run.folder).outputs / found[0].package / found[0].shipped.follows[1]).exists()


def _steps(run: OpenRun) -> tuple[ShippedStep, MatricesStep] | None:
    found = assigned(run.decl, LINKS)
    if found is None or found[0].shipped.ways is None or found[1].options["from"] != run.tables.trips:
        return None
    return found


class RoadsOfRun:
    """The roads of a run that `can`, opened once for all its households."""

    def __init__(self, run: OpenRun) -> None:
        found = _steps(run)
        assert found is not None, "a run that can"
        self.run, (self.step, self.matrices) = run, found
        tables = {t: None for t in self.step.options["reads"] if t in run.decl.entities}
        project = Project._load(run.folder, only=to_load(run.decl, {LINKS: None, **tables}))
        project._step_reads_made = StepReads(
            run.decl, ()
        )  # whole tables: what the steps read takes seconds to work out
        run.lend_skims(project)  # the zones are in their order
        make = self.step.shipped.ways
        assert make is not None  # _steps found it
        self._ways: Any = make(StepContext(project, self._package(self.step), self.step, project._mode))
        links = project.view(LINKS)
        self._ends = dict(links.select(run.decl.entities[LINKS].key, "to_node").iter_rows())

    def rides(self, part: Project) -> dict[int, Ride]:
        """The trips of a household that the assignment put on the roads, by their keys."""
        self.run.lend_skims(part)
        key = self.run.decl.entities[self.matrices.options["from"]].key
        skims = part.world.current_skims()
        assert skims is not None
        zones, out = np.asarray(skims.whole.zone_ids), {}
        for period in self.step.options["with"]["periods"]:
            step = StepContext(part, self._package(self.matrices), self.matrices, part._mode)
            for cls, trips in self.matrices.trips(step, period, [key]).items():
                cell = trips["cell"].to_numpy()
                ends = (zones[cell // len(zones)].tolist(), zones[cell % len(zones)].tolist())
                for trip, *ends_of in zip(trips[key].cast(pl.Int64).to_list(), *ends, strict=True):
                    out[trip] = Ride(cls, period, *ends_of)
        return out

    def split(self, ride: Ride, nodes: Nodes) -> list[tuple[Line, float]]:
        """The ways that the drivers between these zones took in this period, each with their share, the most used first, on the map of
        these nodes."""
        found = self._ways.split(ride.cls, ride.period, ride.origin, ride.destination)
        return [(self._line(way, nodes), share) for way, share in found]

    def _line(self, path: Sequence[int], nodes: Nodes) -> Line:
        """From road to road; the first and the last end are the zones, which the map has points of its own for. A node that the file
        does not have is left out."""
        found = nodes.find(np.array([self._ends[link] for link in path[:-1]], dtype=np.int64))
        found = found[found >= 0]
        return list(zip(nodes.x[found].tolist(), nodes.y[found].tolist(), strict=True))

    def _package(self, step: ShippedStep | MatricesStep) -> Any:
        return self.run.decl.packages[step.package]
