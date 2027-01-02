"""What did what: how much of a scenario's change each of its parts did (`choicegraph compare SCENARIO --parts`).

The parts are what the scenario's file changes (core.settings.scenario_parts), and the runs that tell them apart, with what each run counts for in
the share of a part, are those of core.compare_results.effect_of_each_change. They are a batch of runs beside the scenario's base run (core.extra_runs), in
runs/<scenario>-parts: `only_X` has one part alone, `without_X` all the others. The scenario's own run is the one with all of them, and
is taken as it is where it is there.

    split = Split.of(project, "pricing")
    split.standing()                  what is there of its runs already
    with split.made() as (board, base):    its runs, those that are missing made first
        compared(board, base, split)       a column for all parts together, and one for the share of each

A change of what the parts are called makes no run again: a run is known by what it changes.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any

from ..errors import SpecError
from . import compare_printout
from .compare_many import Compared, named, not_reached, region
from .compare_results import effect_of_each_change
from .compare_results.effect_of_each_change import Those, Weights
from .compare_results.results_screen import Board, View
from .compare_results.rows import BASE_SIDE
from .extra_runs import Asked, Batch, base_of, standing
from .reporting.text_format import and_
from .result_tables import results_only_runs
from .saved import extra_run_files, runs
from .settings import segments
from .settings.project_settings import ProjectDecl
from .settings.scenario_parts import TOGETHER, WHOLE, Parts
from .start_run import NotRun

KIND = "split"  # of the batch
SUFFIX = "-parts"  # of its name, after the scenario's
ONLY, WITHOUT = "only", "without"
ALONE, LAST = "alone", "last"  # a part by itself, and as the last of all: columns beside those of the shares
ONE_BY_ONE = f"{ALONE}:"  # every part by itself, added up
CONVENTION = (
    "a share is what a part changes on average, whichever order the parts come in: a fair way to split what they do "
    "together, and not the only one"
)


@dataclass(frozen=True)
class Split:
    """The parts of a scenario, and the runs that tell them apart."""

    parts: Parts
    root: Path
    flow: str | None = None

    @classmethod
    def of(cls, project: str | Path, scenario: str, flow: str | None = None) -> Split:
        """`parts.wrong` says why it can't be told apart, where it can't."""
        decl = ProjectDecl.load(project, flow=flow, scenario=scenario)
        assert decl.scenario is not None
        return cls(Parts.of(decl.scenario, ProjectDecl.load(project, flow=flow)), decl.root, flow)

    @property
    def name(self) -> str:
        """Of its folder in runs/."""
        return f"{self.parts.scenario.name}{SUFFIX}"

    @cached_property
    def names(self) -> list[str]:
        """Of its parts."""
        return [part.name for part in self.parts.parts]

    @cached_property
    def runs(self) -> dict[str, Those]:
        """A run -> the parts that it has. The base, which has none, is not among them."""
        every = range(len(self.names))
        slugs = _slugs(self.names)
        out: dict[str, Those] = {}
        for those in effect_of_each_change.runs(len(self.names))[1:]:
            if len(those) == 1:
                out[f"{ONLY}_{slugs[next(iter(those))]}"] = those
            elif len(those) == len(self.names):
                out[WHOLE] = those
            else:  # of three parts and more, those without one: `effect_of_each_change.runs` has no others
                out[f"{WITHOUT}_{slugs[next(i for i in every if i not in those)]}"] = those
        return out

    @cached_property
    def asked(self) -> list[Asked]:
        """The runs, as a batch makes them."""
        return [
            Asked(run, self.parts.files(run, effect_of_each_change.named(self.names, those)))
            for run, those in self.runs.items()
        ]

    def refused(self, base: str | Path | None = None) -> str:
        """Why no run can stand beside this base: it is not there, or the project was edited since. Empty when one can."""
        try:
            base_of(self.root, base, self.flow)
        except NotRun as exc:
            return str(exc).replace(str(base), runs.called(base)) if isinstance(base, Path) else str(exc)
        return ""

    def standing(self, base: str | Path | None = None) -> tuple[dict[str, Path | None], str]:
        """What is there of the runs, and what stands in the way (`extra_runs.standing`)."""
        return standing(self.root, self.asked, kind=KIND, name=self.name, base=base, flow=self.flow)

    @contextlib.contextmanager
    def made(self, base: str | Path | None = None, **machine: Any) -> Iterator[tuple[Board, str]]:
        """The runs, on a board that knows them by their names, and what the base is called there. machine: as `Batch.open` takes it."""
        if self.parts.wrong:
            raise SpecError(self.parts.wrong)
        with Batch.open(self.root, kind=KIND, name=self.name, base=base, flow=self.flow, **machine) as b:
            b.say(scenario=self.parts.scenario.ref)
            folders = b.make(self.asked)
            if failed := [name for name, f in folders.items() if f is None]:
                why = [f"{name}: {b.why(name)}" for name in failed]
                raise NotRun(f"{and_(failed)} failed, so the parts can't be told apart:", why)
            yield self.board(b.base, {name: f for name, f in folders.items() if f is not None}, b.start)

    def board(self, base: Path, there: Mapping[str, Path], start: Path | None = None) -> tuple[Board, str]:
        """`made`, of runs that are all there. start: what the changes are measured from (`Batch.start`)."""
        folder, called = runs.run_folder(self.root, self.name), runs.called(base)
        if start is None:
            start = extra_run_files.folders(folder)[extra_run_files.START] if extra_run_files.is_batch(folder) else base
        return Board(self.root, {**there, called: start}), called

    def called(self, base: str, segment: str | None = None) -> str:
        """The command that prints the shares."""
        flags = [f"--base {base}"] + ([f"--segment {segment}"] if segment else [])
        return " ".join(["choicegraph compare", self.parts.scenario.given, "--parts", *flags])


def out_of_reach(there: Mapping[str, Path], filters: Mapping[str, str]) -> str:
    """Why the filters can't be asked of the runs; empty where they can. Once a run of a batch was read, it keeps its numbers for everyone
    and for each segment that was saved then."""
    thin = [folder for folder in there.values() if results_only_runs.left(folder)] if filters else []
    if all(any(segments.same(f, filters) for f in results_only_runs.filters_of(folder).values()) for folder in thin):
        return ""
    return "the runs keep their numbers for everyone and for each segment that was saved before they were made, and this filter is none of these"


def columns(names: Sequence[str], detail: bool = False) -> dict[str, Weights]:
    """What each column adds up: everything together, the share of each part, and what no part has for itself. detail: also what each does
    alone and as the last, `alone:NAME` and `last:NAME`, and the sum of all alone, `alone:`."""
    k = len(names)
    whole = frozenset(range(k))
    out: dict[str, Weights] = {WHOLE: {whole: 1.0}, **dict(zip(names, effect_of_each_change.weights(k), strict=True))}
    if (rest := effect_of_each_change.rest(k)) is not None:
        out[TOGETHER] = rest
    if detail:
        for i, name in enumerate(names):
            out[f"{ALONE}:{name}"] = {frozenset([i]): 1.0}
            out[f"{LAST}:{name}"] = {whole: 1.0, whole - {i}: -1.0}
        out[ONE_BY_ONE] = effect_of_each_change.alone(k)
    return out


def sums(names: Sequence[str], runs: Mapping[Those, str], detail: bool = False) -> dict[str, dict[str, float]]:
    """`columns` by the names of the runs, as `Board.look` takes them."""
    return {name: {runs[those]: x for those, x in of.items()} for name, of in columns(names, detail).items()}


def look(board: Board, base: str, split: Split, filters: Mapping[str, str] | None = None) -> View:
    """What did what, as the Results screen has it: `columns` in place of runs, and how many in place of shares."""
    of = sums(split.names, {those: run for run, those in split.runs.items()}, detail=True)
    view = board.look(base, list(split.runs), filters, sums=of, counts=True)
    segment = view.said["segment"]
    view.said["command"] = split.called(base, segment) if segment or not filters else None
    return view


def compared(board: Board, base: str, split: Split, segment: str | None = None) -> Compared:
    """The columns that `choicegraph compare --parts` prints (core.compare_printout), also of what no segment reaches: the roads, the transit
    lines and the trips in the matrices, which have no range."""
    asked, of = named(board, segment), sums(split.names, {those: run for run, those in split.runs.items()})
    view = board.look(base, list(split.runs), asked.filters if asked else {}, sums=of)
    rows = {}
    if asked is None:
        each = compare_printout.region({run: region(board, base, run) for run in split.runs}, base)
        rows = {name: _added(row, of) for name, row in each.items()}
    return Compared(view, asked, {}, not_reached(view, asked), region=rows)


def _added(row: Mapping, of: Mapping[str, Mapping[str, float]]) -> dict:
    """A row of runs as one of what is added up of them."""
    was = row["values"][BASE_SIDE]
    changes: dict[str, float | None] = {}
    for name, weights in of.items():
        each = [x * w for run, w in weights.items() if (x := (row["changes"].get(run) or {}).get("change")) is not None]
        changes[name] = sum(each) if len(each) == len(weights) else None
    values = {name: None if x is None or was is None else was + x for name, x in changes.items()}
    none = {"low": None, "high": None, "clear": False}
    return {
        "values": {BASE_SIDE: was, **values},
        "changes": {name: {"change": x, **none} for name, x in changes.items()},
    }


def _slugs(names: Sequence[str]) -> list[str]:
    """The names as a folder can have them, each its own."""
    out: list[str] = []
    for name in names:
        slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "part"
        n = 2
        while slug in out:
            slug, n = f"{slug.removesuffix(f'_{n - 1}')}_{n}", n + 1
        out.append(slug)
    return out
