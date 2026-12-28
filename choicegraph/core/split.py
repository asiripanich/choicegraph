"""What did what: how much of a scenario's change each of its parts did (`choicegraph compare SCENARIO --parts`).

The parts are what the scenario's file changes (core.settings.parts), and the runs that tell them apart, with what each run counts for in
the share of a part, are those of core.dashboard.shares. They are a batch of runs beside the scenario's base run (core.batch), in
runs/<scenario>-parts: `only_X` has one part alone, `without_X` all the others. The scenario's own run is the one with all of them, and
is taken as it is where it is there.

    split = Split.of(project, "pricing")
    split.runs                        the names of its runs, which `make` makes, those that are missing
    split.look(board, folder, ...)    a column for all parts together, and one for the share of each, as a View of the Results screen

A change of what the parts are called makes no run again: a run is known by what it changes.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property

import polars as pl

from . import compare_table
from .compare_many import Compared, named, not_reached, region
from .dashboard import shares
from .dashboard.board import Board, View
from .dashboard.rows import BASE_SIDE
from .dashboard.shares import Those, Weights
from .settings.parts import TOGETHER, WHOLE, Parts
from .settings.project_decl import ProjectDecl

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

    @classmethod
    def of(cls, project: str, scenario: str, flow: str | None = None) -> Split:
        """`parts.wrong` says why it can't be told apart, where it can't."""
        decl = ProjectDecl.load(project, flow=flow, scenario=scenario)
        assert decl.scenario is not None
        return cls(Parts.of(decl.scenario, ProjectDecl.load(project, flow=flow)))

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
        for those in shares.runs(len(self.names))[1:]:
            if len(those) == 1:
                out[f"{ONLY}_{slugs[next(iter(those))]}"] = those
            elif len(those) == len(self.names):
                out[WHOLE] = those
            else:  # of three parts and more, those without one: `shares.runs` has no others
                out[f"{WITHOUT}_{slugs[next(i for i in every if i not in those)]}"] = those
        return out

    def files(self, run: str) -> dict[str, str]:
        """The scenario file of a run, and the CSVs beside it."""
        return self.parts.files(run, shares.named(self.names, self.runs[run]))


def columns(names: Sequence[str], detail: bool = False) -> dict[str, Weights]:
    """What each column adds up: everything together, the share of each part, and what no part has for itself. detail: also what each does
    alone and as the last, `alone:NAME` and `last:NAME`, and the sum of all alone, `alone:`."""
    k = len(names)
    whole = frozenset(range(k))
    out: dict[str, Weights] = {WHOLE: {whole: 1.0}, **dict(zip(names, shares.weights(k), strict=True))}
    if (rest := shares.rest(k)) is not None:
        out[TOGETHER] = rest
    if detail:
        for i, name in enumerate(names):
            out[f"{ALONE}:{name}"] = {frozenset([i]): 1.0}
            out[f"{LAST}:{name}"] = {whole: 1.0, whole - {i}: -1.0}
        out[ONE_BY_ONE] = shares.alone(k)
    return out


def sums(names: Sequence[str], runs: Mapping[Those, str], detail: bool = False) -> dict[str, dict[str, float]]:
    """`columns` by the names of the runs, as `Board.look` takes them."""
    return {name: {runs[those]: x for those, x in of.items()} for name, of in columns(names, detail).items()}


def look(
    board: Board, base: str, names: Sequence[str], runs: Mapping[Those, str], filters: Mapping[str, str] | None = None
) -> View:
    """What did what, as the Results screen has it: `columns` in place of runs. runs: what the board calls the run that has these parts."""
    return board.look(base, list(runs.values()), filters, sums=sums(names, runs, detail=True))


def compared(
    board: Board, base: str, names: Sequence[str], runs: Mapping[Those, str], segment: str | None = None
) -> Compared:
    """The columns that `choicegraph compare --parts` prints (core.compare_table), also of what no segment reaches: the roads, the transit
    lines and the trips in the matrices, which have no range."""
    asked, of = named(board, segment), sums(names, runs)
    view = board.look(base, list(runs.values()), asked.filters if asked else {}, sums=of)
    rows = {}
    if asked is None:
        each = compare_table.region({run: region(board, base, run) for run in runs.values()})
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


def table(view: View) -> pl.DataFrame:
    """Every number of `look`, a line for each row of a summary and each part, to work on in other programs."""
    out = []
    for panel in [*view.said["heads"], *view.said["panels"]]:
        for kind in ("groups", "alternatives"):
            for row in panel[kind]:
                for column, c in row["changes"].items():
                    how, _, part = (
                        column.partition(":") if column.startswith((f"{ALONE}:", f"{LAST}:")) else ("share", "", column)
                    )
                    if column != ONE_BY_ONE:
                        about = {
                            "summary": panel["name"],
                            "row": row["label"],
                            "nest": kind == "groups",
                            "part": part,
                            "how": how,
                        }
                        out.append(
                            {
                                **about,
                                "base": row["values"][BASE_SIDE],
                                "change": c["change"],
                                "low": c["low"],
                                "high": c["high"],
                            }
                        )
    return pl.DataFrame(out, infer_schema_length=None)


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
