"""Start the roads of a loop's pass where the last pass left them.

An equilibrium is a mean of loads: a share of every trip on the paths that were cheapest in the first iteration, a share on
those of the second, and so on. The trips that a loop loads are their mean over its passes, so most of a pass's trips are the
last pass's, and its volumes can start as

    the last volumes, shrunk to the part of every trip that is still there
    + the trips that are new, spread over the paths of the last pass's greatest loads

These are volumes that the trips can make, near the new equilibrium, and AequilibraE goes on from there.

AequilibraE 2.0 has no setting for it. assignment() gives AequilibraE's own class with two changes: it notes what each
iteration loads, and its first load is the start. cheapest() gives one that loads the new trips. Both reach into what
AequilibraE does not promise to keep, so pyproject.toml holds it to the versions that this was tested with.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, NamedTuple

import numpy as np

LOADS = 6  # each costs a path search, as an iteration does: with fewer the start is worse, and more save no iterations
KEPT = 14  # loads kept of an assignment, for who uses each road (volumes_by_user.py): with 6 the volumes are 3.8% off, with these 1.9%
PATHS = "paths.npz"  # the file that holds them, in the outputs of the run


class Load(NamedTuple):
    share: float  # of the trips
    time: np.ndarray  # the links' times that its paths were cheapest at


class Start(NamedTuple):
    volumes: list[np.ndarray]  # by class, vehicles on each link
    loads: list[Load]  # what the volumes are a mean of
    turning: np.ndarray  # by class, the minutes that these vehicles spend at turns


def still_there(was: np.ndarray, now: np.ndarray) -> float:
    """The part of the trips of before that are still made between every two zones, 0 to 1."""
    some = was > 0
    return float(np.min(now[some] / was[some], initial=1.0))


def spread(part: float, loads: list[Load]) -> list[Load]:
    """The loads to put the new trips on, each with its share of the volumes that this makes when `part` of the trips
    stays where it is."""
    whole = sum(load.share for load in loads)
    return [Load(part * load.share + (1 - part) * load.share / whole, load.time) for load in loads]


def greatest(shares: np.ndarray, times: list[np.ndarray], n: int = LOADS) -> list[Load]:
    order = np.argsort(-shares, kind="stable")[:n]
    return [Load(float(shares[i]), times[i]) for i in order if shares[i] > 0]


def save_paths(folder: Path, links: np.ndarray, loads: dict[str, list[Load]]) -> None:
    """Keep each period's loads in the run's folder: the times that they were made at, and how much of the trips each holds."""
    arrays = {"links": links}
    for period, some in loads.items():
        if some:
            arrays[f"time {period}"] = np.stack([load.time for load in some])
            arrays[f"share {period}"] = np.array([load.share for load in some])
    np.savez(folder / PATHS, **arrays)  # type: ignore[arg-type]  # numpy types the keyword names as flags


def assignment(start: Start | None) -> Any:
    """AequilibraE's TrafficAssignment, which starts from `start` and leaves the greatest loads in `assignment.loads()`."""
    from aequilibrae.traffic.linear_approximation import LinearApproximation

    class Iterations(LinearApproximation):
        def _prepare_assignment(self):
            super()._prepare_assignment()
            self._times = [load.time for load in start.loads] if start else []
            self._now = np.array([load.share for load in start.loads] if start else [1.0])
            self._aims = [np.zeros(1), np.zeros(1)]  # what the last two steps headed for, as shares of the loads
            # AequilibraE adds the minutes at turns up path by path, so it doesn't know those of the start
            self._unknown = start.turning.copy() if start else np.zeros(len(self.traffic_classes))
            if start:
                for inputs, volumes in zip(self.inputs.values(), start.volumes, strict=True):  # in the classes' order
                    inputs.driver = _First(inputs, volumes)

        def _refresh_congested_costs(self):
            super()._refresh_congested_costs()  # the times that the next iteration's paths are cheapest at
            if self.iter == 0 and start:
                return  # the times of the empty roads, which nothing is loaded at
            if self.iter > 1:
                self._unknown *= 1 - self.stepsize  # as a step leaves of the start's volumes
                n = len(self._times)
                parts = [np.eye(n)[-1], *(np.pad(aim, (0, n - len(aim))) for aim in self._aims)]
                aim = np.asarray(sum(beta * part for beta, part in zip(self.betas, parts, strict=True)))
                now = np.pad(self._now, (0, n - len(self._now)))
                self._now, self._aims = (1 - self.stepsize) * now + self.stepsize * aim, [aim, self._aims[0]]
            self._times.append(self.congested_time.astype(np.float32))
            self.fw_total_turn_cost += sum(c.pce * m for c, m in zip(self.traffic_classes, self._unknown, strict=True))

        def turning(self) -> list[float]:
            """By class, the minutes that its vehicles spend at turns."""
            known = (c.results.total_turn_penalty for c in self.traffic_classes)
            return [float(k + m) for k, m in zip(known, self._unknown, strict=True)]

        def loads(self) -> list[Load]:
            return greatest(self._now, self._times, KEPT)

    return _with(Iterations)


def cheapest(times: list[np.ndarray], groups: bool = False, through: str = "") -> Any:
    """AequilibraE's TrafficAssignment, which puts all trips on the paths that are cheapest at each of `times` in turn, and
    leaves each class's vehicles on each link in `assignment.volumes`, by time and class (with groups, a column for each matrix
    of the class; with through, the name of a set of links that every class selects, instead the class's trips on them between every two
    zones, as a sparse matrix). It prepares the classes once, which takes longer than a path search."""
    from aequilibrae.traffic.linear_approximation import LinearApproximation

    class Loads(LinearApproximation):
        def execute(self):
            self._prepare_assignment()
            classes = list(zip(self.inputs.values(), self.traffic_classes, strict=True))
            self.volumes, self.turning = [], []
            for time in times:
                self.volumes.append([self._load(inputs, c, time) for inputs, c in classes])
                self.turning.append([float(c.results.total_turn_penalty) for _, c in classes])

        def _load(self, inputs, c, time: np.ndarray) -> np.ndarray:  # as each iteration does
            inputs.update_costs(time, c.fixed_cost)
            if through:
                c.results.output.reset()  # else its trips add up from one time to the next
            inputs.driver.run(c.results.output)
            c.results.state.update_totals()
            if through:
                return sum(m.tocsr() for m in c.results.select_link_od.matrices[through].values())  # type: ignore[return-value]
            return c.results.link_loads.copy() if groups else c.results.total_link_loads.copy()

    return _with(Loads)


def _with(iterations) -> Any:
    """AequilibraE's TrafficAssignment with these for its iterations: its execute() makes some, and runs what it finds here."""
    from aequilibrae.traffic import TrafficAssignment

    class Assignment(TrafficAssignment):
        @property
        def assignment(self):
            return self._iterations

        @assignment.setter
        def assignment(self, made):
            self._iterations = None if made is None else iterations(self, made.algorithm)

    return Assignment


class _First:
    """Stands in for the path search of a class's first iteration, and gives the start's volumes for what it found."""

    def __init__(self, inputs, volumes: np.ndarray):
        self._inputs, self._search, self._volumes = inputs, inputs.driver, volumes

    def run(self, out) -> None:
        self._inputs.driver = self._search  # from the next iteration on
        links = self._inputs.mapping
        # AequilibraE makes one link of links in a row, which all carry the same vehicles
        volumes = self._volumes[links.expansion_links[links.expansion_offsets[:-1]]]
        out.reset()
        loads = dict(out.loading.link_loads.__array_interface__)  # AequilibraE shows them read-only
        loads["data"] = (loads["data"][0], False)
        np.asarray(SimpleNamespace(__array_interface__=loads))[:, 0] = volumes
