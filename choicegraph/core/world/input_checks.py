"""The input checks: every loaded table against what entities.yaml says it holds.

check_inputs runs once, after the project's data function and before any model. It
collects every problem, so one report says all there is to fix:

    input checks found 3 problems:
      persons.age: 12 rows above 120, e.g. person_id 4, 88, 91
      persons.ptype: 1 row with a value that is not one of its codes (9), e.g. person_id 17
      persons.household: 2 rows point to households that don't exist (70001), e.g. person_id 5, 6

Tables the models make (tours, trips) are empty then, and are not checked.
"""

from __future__ import annotations

import warnings
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import polars as pl

from ...compact_columns import widen_series
from ...errors import BlocksError, DataError, SpecError
from ..packages.columns import ColumnDecl
from .links import household_links

if TYPE_CHECKING:
    from .run_tables import World

EXAMPLES = 5  # ids and values named per problem
ELSEWHERE = "of another household, which another process holds"


@dataclass
class Found:
    """What `check --data` says of a project's data. A `Project` that is given one writes what its input checks find into
    it instead of stopping at it (`core.data_check`)."""

    errors: list[str] = field(default_factory=list)  # a run would stop
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # what is not checked


def check_inputs(
    world: World, elsewhere: Mapping[str, pl.Series] | None = None, empty: list[str] | None = None
) -> None:
    """Raise DataError with every problem in the tables as they stand, BlocksError when one piece would have none of them.
    Checks of level warn never stop a run; on their own they are a warning.
    elsewhere: the keys of the rows that other processes hold, by table. empty: what `empty_links` found, before the
    sample left out the rows that some links lead to."""
    errors, notes = problems(world, elsewhere)
    errors = [*(empty_links(world) if empty is None else empty), *errors]
    if errors:
        kind = BlocksError if all(ELSEWHERE in error for error in errors) else DataError
        raise kind(_report(errors + [f"{n} (warning)" for n in notes]))
    if notes:
        warnings.warn(_report(notes), stacklevel=2)


def check_needed(world: World, graph, gather: Callable[[str, list], list]) -> None:
    """Raise DataError when a column or link that steps read before any step writes it (the graph's
    `needs`) is missing from the loaded tables or holds no value in any row: a model would stop on it,
    far into the run, as blank utilities. gather: every process's list, where each holds a share of the
    households (`Team.gather`): a value that another one holds is a value."""
    errors = needed_problems(world, graph, gather)
    if errors:
        raise DataError(_report(errors))


def needed_problems(world: World, graph, gather: Callable[[str, list], list]) -> list[str]:
    """The lines of `check_needed`."""
    from .inputs import missing_columns

    if not graph.touched:
        return []
    found = gather("needed columns", missing_columns(world, graph.needs))
    return [next(filter(None, said)) for said in zip(*found, strict=True) if any(said) and "" not in said]


def _report(found: list[str]) -> str:
    return f"input checks found {len(found)} problem{'s' * (len(found) != 1)}:\n  " + "\n  ".join(found)


def empty_links(world: World) -> list[str]:
    """A line for each link that rows of the inputs leave empty, unless entities.yaml says missing: ok. One that no row has
    is a step's to fill, and `check_needed` reports it where a step reads it before. Not so when it leaves the rows of a
    table with no household: whose they are is there from the start."""
    decl, out, whose = world.decl, list[str](), set[str]()
    for table, links in household_links(decl).items():
        rows = world._rows.get(table)
        if rows is not None and all(rows[link.name].null_count() == rows.height for link in links):
            whose.add(links[0].id)
    for link in decl.links.values():
        rows = world._rows.get(link.source)
        if rows is None or link.many or link.missing:
            continue
        keys = rows[decl.entities[link.source].key].filter(rows[link.name].is_null())
        if keys.len() and (keys.len() < rows.height or link.id in whose):
            out.append(
                f"{link.id}: {_rows(keys.len())} with no value, e.g. {keys.name} {_some(keys)}; fill it in, or write "
                f"missing: ok at the link in entities.yaml if it may be empty"
            )
    return out


def problems(world: World, elsewhere: Mapping[str, pl.Series] | None = None) -> tuple[list[str], list[str]]:
    """(errors, warnings), one line each."""
    snap, decl = world.snapshot(), world.decl
    errors: list[str] = []
    notes: list[str] = []
    for e in decl.entities.values():
        if not any(c.type for c in e.attrs.values()):
            continue
        df = snap.raw(e.name)
        for name, column in e.attrs.items():
            if column.type and df.height:
                errors += [f"{e.name}.{name}: {p}" for p in column_problems(df[name], df[e.key], column)]
    for link in decl.links.values():
        rows = snap.links(link.id)
        for side, entity in (("source", link.source), ("target", link.target)):
            ids = snap.raw(entity)[decl.entities[entity].key]
            lost = rows.filter(~pl.col(side).is_in(ids.implode()))
            if lost.height and elsewhere and entity in elsewhere:
                there = lost[side].is_in(elsewhere[entity].implode())
                if side == "target" and there.any():
                    errors.append(
                        f"{link.id}: {_rows(int(there.sum()))} {'lead' if there.sum() > 1 else 'leads'} to {entity} "
                        f"{ELSEWHERE}, e.g. {decl.entities[link.source].key} "
                        f"{_some(lost['source'].filter(there))}: run the project in one piece, with --blocks 1"
                    )
                lost = lost.filter(~there)
            if lost.height and side == "target":
                errors.append(
                    f"{link.id}: {_rows(lost.height)} {'point' if lost.height > 1 else 'points'} to {entity} that "
                    f"don't exist ({_some(lost['target'].unique().sort())}), "
                    f"e.g. {decl.entities[link.source].key} {_some(lost['source'])}"
                )
            elif lost.height:
                errors.append(f"{link.id}: links from {entity} that don't exist: {_some(lost['source'])}")
    for e in decl.entities.values():
        for check in e.checks:
            if not snap.raw(e.name).height:
                continue
            says = f": {check.says}" if check.says else ""
            try:
                good = snap.formula(e.name, check.that).cast(pl.Boolean)
            except (pl.exceptions.PolarsError, SpecError, DataError) as exc:
                errors.append(f"{e.name}: check {check.that!r} could not be worked out: {exc}")
                continue
            bad = snap.raw(e.name)[e.key].filter(~good.fill_null(True))  # a missing value is not this check's to report
            if bad.len():
                line = f"{e.name}: {_rows(bad.len())} not {check.that!r}{says}, e.g. {e.key} {_some(bad)}"
                (notes if check.level == "warn" else errors).append(line)
    return errors, notes


def column_problems(values: pl.Series, keys: pl.Series, column: ColumnDecl) -> list[str]:
    """What is wrong with one column's values, one line for each kind of problem."""

    def tell(bad: pl.Series, what: str, show: bool = False) -> None:
        bad = bad.fill_null(False)
        n = int(bad.sum())
        if n:
            found = f" ({_some(values.filter(bad).unique().sort())})" if show else ""
            out.append(f"{_rows(n)} {what}{found}, e.g. {keys.name} {_some(keys.filter(bad))}")

    out: list[str] = []
    values = widen_series(values)  # compared with the declared limits in 64 bits, and reported as such
    absent = values.is_null()
    if values.dtype.is_float():
        absent = absent | values.is_nan().fill_null(False)
    if not column.missing:
        tell(absent, "with no value")
    if absent.all():  # an empty column has no type to check
        return out
    if not _fits(values.dtype, column.type):
        return [*out, f"holds {values.dtype}, not {column.type}"]
    if values.dtype.is_float():
        endless = values.is_infinite().fill_null(False)
        tell(endless, "with an infinite value")
        absent = absent | endless  # told once, not again as below min or above max
    if column.type == "int" and values.dtype.is_float():
        tell(~absent & (values != values.floor()), "not a whole number", show=True)
    if column.min is not None:
        tell(~absent & (values < column.min), f"below {column.min:g}")
    if column.max is not None:
        tell(~absent & (values > column.max), f"above {column.max:g}")
    if column.codes:
        codes = pl.Series(list(column.codes))
        codes = codes.cast(pl.Float64) if values.dtype.is_float() else codes
        tell(~absent & ~values.is_in(codes.implode()), "with a value that is not one of its codes", show=True)
    return out


def _fits(dtype: pl.DataType, kind: str | None) -> bool:
    """Whether a stored type can hold the declared one: a whole-number column may come as
    floats (a CSV column with gaps), and a float column as whole numbers."""
    if kind in ("int", "float"):
        return dtype.is_numeric()
    if kind == "bool":
        return dtype == pl.Boolean
    return dtype in (pl.String, pl.Categorical, pl.Enum)


def _rows(n: int) -> str:
    return f"{n:,} row{'s' * (n != 1)}"


def _some(values: pl.Series) -> str:
    shown = ", ".join(str(v) for v in values.head(EXAMPLES).to_list())
    return shown + (", ..." if values.len() > EXAMPLES else "")
