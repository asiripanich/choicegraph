"""Origin-destination matrices summed from a table during a run: the `od_matrices` step.

    - od_matrices:
        name: demand                 # what later steps read: reads: [od_matrices.demand]
        from: tours                  # one row per tour (or trip)
        mode: tour_mode_choice       # the model whose choices give each row's mode
        origin: home_zone
        destination: destination
        period: {outbound: start_period, return: end_period}
        classes: supply.yaml#classes # car: {modes: [DRIVEALONE, SHARED2], occupancy: {SHARED2: 2}}
        by: {income: person.household.income_segment}   # optional: who makes the trips

Each class sums the rows whose mode it lists, each row counting its weight (a
fractional run's chooser weight x the mode's probability) divided by the mode's
occupancy, so a class counts vehicles where occupancy is given and people where
not. A class with no modes counts every row of its own table (trucks), and a class
with `where:` only the rows whose named column is true. In a file that the assignment shares, a class with
only `trips:` (matrices the assignment reads) is not summed. `mode_column:` reads the
mode from a column instead of the model's choices, and `weight:` names a column
that multiplies each row's count (the people on a joint tour). When the run uses a
random sample of households, the rows linked to them are divided by the sampled share,
so the matrices hold everyone's trips; `expand: false` leaves the sample's own. A period of
{outbound, return} adds each row twice: origin to destination in the outbound
period and destination to origin in the return period.

`by:` splits each class's trips by the values of columns, or of columns at the end of link paths, for a step that says who
uses a road or a line: beside its whole matrix, a class has one for each value (`OdMatrices.split`). It changes no matrix.

Matrices are zones by zones, one per class and period, in the zone order of the
skims. They are held sparse: each holds only the cells that hold trips (a sorted
array of cell numbers, origin position x zones + destination position, and a float64
array of trips), so a matrix costs memory by its trips, not by its zones squared.
`OdMatrices.dense(key)` makes one full zones x zones float64 array when a reader needs
one. Inside a `loop:` they are averaged over the iterations (MSA), and that average is
what later steps in the loop read.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

import numpy as np
import polars as pl

from ..._closest_name import near
from ..._yaml import read_yaml
from ...data import RowIndex, key_text, key_texts
from ...errors import DataError, SpecError

OD_MATRICES = "od_matrices"  # the step's key, and what its matrices go by: od_matrices.NAME
DEMAND_SCHEMA = {
    "run": pl.String,
    "name": pl.String,
    "class": pl.String,
    "period": pl.String,
    "origin": pl.Int64,
    "destination": pl.Int64,
    "trips": pl.Float64,
}
_KEYS = {
    "name",
    "from",
    "mode",
    "mode_column",
    "origin",
    "destination",
    "period",
    "weight",
    "expand",
    "classes",
    "by",
    "description",
}
_CLASS_KEYS = ("modes", "occupancy", "where", "from")


def settings(step: dict, where: str, find: Callable[[str], Path | None]) -> tuple[str, dict]:
    """An od_matrices step as written, checked: the matrices' name, and the settings that `sum_trips` and the step
    read. find: a file by the name the step gives it."""
    extra = set(step) - {OD_MATRICES, "description"}
    if extra:
        raise SpecError(f"{where}: an od_matrices step holds its settings inside od_matrices:, not {sorted(extra)}")
    body = step[OD_MATRICES]
    if not isinstance(body, dict):
        raise SpecError(f"{where}: od_matrices: must be a mapping (from, origin, destination, classes)")
    unknown = set(body) - _KEYS
    if unknown:
        raise SpecError(f"{where}: od_matrices has unknown keys {sorted(unknown)}; it takes {sorted(_KEYS)}")
    for k in ("from", "origin", "destination", "classes"):
        if k not in body:
            raise SpecError(f"{where}: od_matrices needs {k}:")
    for k in ("from", "origin", "destination", "mode", "mode_column", "weight"):
        if k in body and not isinstance(body[k], str):
            raise SpecError(f"{where}: od_matrices {k}: names one table, column or model")
    if "mode" in body and "mode_column" in body:
        raise SpecError(f"{where}: od_matrices takes mode: (a model) or mode_column: (a column), not both")
    expand = body.get("expand", True)
    if not isinstance(expand, bool):
        raise SpecError(f"{where}: od_matrices expand: is true or false, not {expand!r}")
    by = body.get("by", {})
    if not isinstance(by, dict) or not all(str(k).isidentifier() and isinstance(v, str) for k, v in by.items()):
        raise SpecError(
            f"{where}: od_matrices by: gives each split of the trips a name and a column, such as "
            f"{{income: person.household.income_segment}}"
        )
    name = str(body.get("name", "demand"))
    if not name.isidentifier():
        raise SpecError(f"{where}: od_matrices name {name!r} must be a plain name such as demand")
    return name, {
        "from": body["from"],
        "mode": body.get("mode"),
        "mode_column": body.get("mode_column"),
        "weight": body.get("weight"),
        "expand": expand,
        "legs": _legs(body, where),
        "classes": _classes(body, where, find),
        "by": by,
        "description": body.get("description", step.get("description", "")),
    }


def _legs(body: dict, where: str) -> list[tuple[str, str, str | None]]:
    """The columns that say where from, where to and when (None: no periods), for each time a row is added."""
    origin, destination, period = body["origin"], body["destination"], body.get("period")
    if period is None or isinstance(period, str):
        return [(origin, destination, period)]
    if isinstance(period, dict) and set(period) == {"outbound", "return"}:
        return [(origin, destination, str(period["outbound"])), (destination, origin, str(period["return"]))]
    raise SpecError(
        f"{where}: od_matrices period: is a column, or {{outbound: column, return: column}} for a "
        f"tour's two legs (the return leg runs destination to origin)"
    )


def _classes(body: dict, where: str, find: Callable[[str], Path | None]) -> dict[str, dict]:
    """The classes summed from the step's table, {class: {modes, occupancy, where}}: written in the step, or in the
    file it names (supply.yaml#classes)."""
    classes, table = body["classes"], body["from"]
    shared = isinstance(classes, str)
    if shared:
        file, _, key = classes.partition("#")
        path = find(file)
        if path is None or not key:
            raise SpecError(f"{where}: od_matrices classes: {classes!r} should name file.yaml#key in the package")
        classes = (read_yaml(path) or {}).get(key)
        if classes is None:
            raise SpecError(f"{where}: od_matrices classes: {file} has no {key}:")
    if not isinstance(classes, dict) or not classes:
        raise SpecError(f"{where}: od_matrices classes: maps each class to its modes, {{car: {{modes: [DRIVE]}}}}")
    out = {}
    for name, c in classes.items():
        at = f"{where}: od_matrices class {name}"
        if not isinstance(c, dict):
            raise SpecError(f"{at}: must be a mapping (modes, occupancy)")
        for k in c:
            meant = near(k, _CLASS_KEYS)
            # an assignment step reads the shared file too, with keys of its own: only a misspelt one is refused here
            if k not in _CLASS_KEYS and (meant or not shared):
                raise SpecError(f"{at} has an unknown key {k!r}{meant or f'; it takes {sorted(_CLASS_KEYS)}'}")
        # a class with trips: carries a file's, which the assignment reads; alone, or with modes: [], it takes none of the run's
        own = {"modes", "where", "from"} & set(c)
        if c.get("trips") and (c.get("modes") == [] or not own and not c.get("skims")):
            continue
        if c.get("trips") and not own:
            raise SpecError(
                f"{at} has trips: and skims:; list under modes: whose trips it takes too, or modes: [] for none"
            )
        if c.get("from", table) == table:  # any other is summed by the od_matrices step that reads its table
            out[str(name)] = _class(c, at, body)
    if not out:
        raise SpecError(f"{where}: od_matrices: no class is summed from {table}")
    return out


def _class(c: dict, at: str, body: dict) -> dict:
    """What a class sums, checked: the modes it counts, their occupancy, and the column that picks its rows."""
    modes = c.get("modes")
    if not isinstance(modes, (str, list, type(None))):
        raise SpecError(f"{at}: modes: is a mode, or a list of modes")
    modes = [] if modes is None else [key_text(m) for m in ([modes] if isinstance(modes, str) else modes)]
    if modes and "mode" not in body and "mode_column" not in body:
        raise SpecError(f"{at} lists modes; name the mode model with mode:, or the column with mode_column:")
    occupancy = c.get("occupancy") or {}
    if not isinstance(occupancy, dict) or not all(
        key_text(m) in modes and isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0
        for m, v in occupancy.items()
    ):
        raise SpecError(f"{at}: occupancy: maps some of its modes to people per vehicle above 0")
    out = {"modes": modes, "occupancy": {key_text(m): float(v) for m, v in occupancy.items()}}
    only = c.get("where")
    if only is None:
        return out
    if not isinstance(only, str):
        raise SpecError(f"{at}: where: names a true or false column of {body['from']}")
    return {**out, "where": only}


_SEP = "\x1f"  # between the parts of a group's name, which no name or value has


def _group(cls: str, by: str, value: str) -> str:
    """What the trips of one class with this value go by among the groups of their matrices."""
    return _SEP.join((cls, by, value))


class Cells(NamedTuple):
    """The cells of one matrix that hold trips: sorted cell numbers (origin position x
    zones + destination position; int32 while zones squared fits, else int64) and trips."""

    cell: np.ndarray
    trips: np.ndarray


def _cell_dtype(n: int) -> type:
    return np.int32 if n * n <= np.iinfo(np.int32).max else np.int64


def added_up(cells: np.ndarray, trips: np.ndarray, zones: int) -> Cells:
    """The trips of rows that are each in one cell, by cell."""
    cell, at = np.unique(cells, return_inverse=True)
    return Cells(cell.astype(_cell_dtype(zones)), np.bincount(at.ravel(), weights=trips, minlength=len(cell)))


def _aligned(a: Cells, b: Cells) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Both sets' trips over the union of their cells (0 where a set has none)."""
    union = np.union1d(a.cell, b.cell)
    x = np.zeros(len(union))
    y = np.zeros(len(union))
    x[np.searchsorted(union, a.cell)] = a.trips
    y[np.searchsorted(union, b.cell)] = b.trips
    return union, x, y


@dataclass
class OdMatrices:
    """One named set of matrices: (class, period) -> the cells that hold trips, in zones
    x zones. Held sparse; `dense(key)` makes a full float64 array."""

    name: str
    zone_ids: np.ndarray
    sparse: dict[tuple[str, str], Cells] = field(default_factory=dict)
    groups: "OdMatrices | None" = None  # the same trips split by who makes them (by:), its classes named by _group
    rows: dict[tuple[str, str], float] = field(default_factory=dict)  # with groups: the rows that each matrix counts

    def __contains__(self, key: object) -> bool:
        return key in self.sparse

    def get(self, key: tuple[str, str]) -> np.ndarray | None:
        """The matrix as a full zones x zones array, or None where there is no such class and period."""
        return self.dense(key) if key in self.sparse else None

    def dense(self, key: tuple[str, str]) -> np.ndarray:
        """One matrix as a new zones x zones float64 array, zeros where no trips. Make one
        at a time: it holds zones squared x 8 bytes."""
        if key not in self.sparse:
            raise KeyError(f"od_matrices.{self.name} has no class and period {key}; it has {self.keys()}")
        return self.full(self.sparse[key])

    def split(self, cls: str, period: str) -> "dict[str, dict[str, Cells]]":
        """One matrix by who makes its trips: the split's name -> the value -> its cells. Empty without by:."""
        out: dict[str, dict[str, Cells]] = {}
        for (group, when), cells in sorted(self.groups.sparse.items()) if self.groups is not None else ():
            of, by, value = group.split(_SEP)
            if (of, when) == (cls, period):
                out.setdefault(by, {})[value] = cells
        return out

    def full(self, cells: Cells) -> np.ndarray:
        """These cells as a new zones x zones float64 array."""
        n = len(self.zone_ids)
        out = np.zeros(n * n)
        out[cells.cell] = cells.trips
        return out.reshape(n, n)

    def keys(self) -> list[tuple[str, str]]:
        return sorted(self.sparse)

    def total(self) -> float:
        return float(sum(c.trips.sum() for c in self.sparse.values()))

    def scaled(self, factor: float) -> "OdMatrices":
        """The same cells with every trip count times factor (the cell numbers are shared)."""
        return OdMatrices(
            self.name,
            self.zone_ids,
            {k: Cells(c.cell, c.trips * factor) for k, c in self.sparse.items()},
            None if self.groups is None else self.groups.scaled(factor),
            self.rows,
        )

    def added(self, others: "list[OdMatrices]") -> "OdMatrices":
        """These matrices and the others' added up, cell by cell (the trips of every block of a run
        in blocks): a cell has the sum of the trips it holds in each."""
        sets = [self, *others]
        keys = sorted({k for m in sets for k in m.sparse})
        sparse: dict[tuple[str, str], Cells] = {}
        for k in keys:
            held = [m.sparse[k] for m in sets if k in m.sparse]
            cell = np.unique(np.concatenate([c.cell for c in held]))
            trips = np.zeros(len(cell))
            for c in held:
                trips[np.searchsorted(cell, c.cell)] += c.trips
            sparse[k] = Cells(cell.astype(held[0].cell.dtype, copy=False), trips)
        groups = [m.groups for m in sets if m.groups is not None]
        rows = {k: sum(m.rows.get(k, 0.0) for m in sets) for k in sorted({k for m in sets for k in m.rows})}
        return OdMatrices(self.name, self.zone_ids, sparse, groups[0].added(groups[1:]) if groups else None, rows)

    def save(self, path: str | Path) -> None:
        """The matrices as one .npz file: the zone ids, then each (class, period)'s cells and trips, and those of by:."""
        keys = self.keys()
        split = None if self.groups is None else self.groups.keys()
        arrays: dict[str, np.ndarray] = {"zone_ids": np.asarray(self.zone_ids)}
        for i, k in enumerate(keys):
            arrays[f"cell_{i}"], arrays[f"trips_{i}"] = self.sparse[k]
        if self.groups is not None:
            for i, k in enumerate(split or ()):
                arrays[f"by_cell_{i}"], arrays[f"by_trips_{i}"] = self.groups.sparse[k]
        rows = [[*k, v] for k, v in self.rows.items()]
        arrays["keys"] = np.array(json.dumps({"name": self.name, "keys": keys, "split": split, "rows": rows}))
        np.savez(path, **arrays)  # type: ignore[arg-type]  # numpy types the keyword names as flags

    @classmethod
    def load(cls, path: str | Path) -> "OdMatrices":
        """Matrices saved by `save`."""
        with np.load(path) as z:
            head = json.loads(str(z["keys"]))

            def cells(keys: list, of: str) -> dict[tuple[str, str], Cells]:
                return {(k[0], k[1]): Cells(z[f"{of}cell_{i}"], z[f"{of}trips_{i}"]) for i, k in enumerate(keys)}

            zones, split = z["zone_ids"], head["split"]
            groups = None if split is None else cls(head["name"], zones, cells(split, "by_"))
            return cls(
                head["name"], zones, cells(head["keys"], ""), groups, {(c, p): float(n) for c, p, n in head["rows"]}
            )

    def frame(self) -> pl.DataFrame:
        """The cells that hold trips, one row each: class, period, origin, destination, trips."""
        schema = {k: DEMAND_SCHEMA[k] for k in ("class", "period", "origin", "destination", "trips")}
        n = len(self.zone_ids)
        parts = []
        for (cls, period), c in sorted(self.sparse.items()):
            held = c.trips != 0
            cell = c.cell[held].astype(np.int64)
            parts.append(
                pl.DataFrame(
                    {
                        "class": pl.repeat(cls, len(cell), dtype=pl.String, eager=True),
                        "period": pl.repeat(period, len(cell), dtype=pl.String, eager=True),
                        "origin": self.zone_ids[cell // n].astype(np.int64),
                        "destination": self.zone_ids[cell % n].astype(np.int64),
                        "trips": c.trips[held],
                    },
                    schema=schema,
                )
            )
        if not parts:
            return pl.DataFrame(schema=schema)
        return pl.concat(parts)


class Counted(NamedTuple):
    """Rows of the step's table that one matrix counts, for one class, leg and period."""

    cls: str
    period: str
    table: pl.DataFrame  # the rows of the class
    at: np.ndarray  # which of them
    cell: np.ndarray  # the cell of each, int64
    trips: np.ndarray  # what each adds to it


def sum_trips(
    where: str,
    name: str,
    rows: pl.DataFrame,
    key: str,
    options: dict,
    modes: pl.DataFrame | None,
    zone_ids: np.ndarray,
    whole: tuple[np.ndarray, np.ndarray] | None = None,
) -> OdMatrices:
    """Sum `rows` (the step's table) into matrices. `modes` holds the mode model's
    choices (key, mode, weight); without a mode model each row counts its own
    weight column, or 1, and takes its mode from options["mode_column"] if given. zone_ids are the zones trips go
    between. whole, with two zone levels: the large zones the matrices are between, and
    the position among them of each zone in zone_ids."""
    out = OdMatrices(name, np.asarray(zone_ids) if whole is None else whole[0])
    size = len(out.zone_ids)
    by = options.get("by") or {}
    if by:
        out.groups = OdMatrices(name, out.zone_ids)

    def put(into: OdMatrices, key: tuple[str, str], cells: np.ndarray, trips: np.ndarray) -> None:
        """Add trips to the cells of a matrix."""
        got = added_up(cells, trips, size)
        have = into.sparse.get(key)
        if have is not None:
            union, x, y = _aligned(have, got)
            got = Cells(union.astype(_cell_dtype(size)), x + y)
        into.sparse[key] = got

    for c in _counted(where, rows, key, options, modes, zone_ids, whole):
        put(out, (c.cls, c.period), c.cell, c.trips)
        if out.groups is None:
            continue
        out.rows[c.cls, c.period] = out.rows.get((c.cls, c.period), 0.0) + len(c.at)
        for split, column in by.items():
            values = c.table[column].gather(c.at)
            for value in values.unique().sort().to_list():
                its = (values == value).to_numpy()
                put(out.groups, (_group(c.cls, split, value), c.period), c.cell[its], c.trips[its])
    return out


def each_trip(
    where: str,
    rows: pl.DataFrame,
    key: str,
    options: dict,
    modes: pl.DataFrame | None,
    zone_ids: np.ndarray,
    whole: tuple[np.ndarray, np.ndarray] | None,
    period: str,
    keep: list[str],
) -> dict[str, pl.DataFrame]:
    """The rows that `sum_trips` adds up in a period, one by one: class -> `cell` and `trips` as in its matrix, and these columns
    of the rows."""
    parts: dict[str, list[pl.DataFrame]] = {}
    for c in _counted(where, rows, key, options, modes, zone_ids, whole):
        if c.period == period and len(c.at):
            its = c.table.select(keep)[c.at].with_columns(pl.Series("cell", c.cell), pl.Series("trips", c.trips))
            parts.setdefault(c.cls, []).append(its)
    return {cls: pl.concat(each) for cls, each in parts.items()}


def _counted(
    where: str,
    rows: pl.DataFrame,
    key: str,
    options: dict,
    modes: pl.DataFrame | None,
    zone_ids: np.ndarray,
    whole: tuple[np.ndarray, np.ndarray] | None,
) -> Iterator[Counted]:
    """What each matrix counts, a class, leg and period at a time (the arguments of sum_trips)."""
    zone_ids = np.asarray(zone_ids)
    zones = RowIndex(zone_ids)

    def positions(column: str, values: pl.Series) -> np.ndarray:
        if values.null_count():
            raise DataError(f"{where}: {values.null_count()} rows of {options['from']} have no {column}")
        v = values.to_numpy()
        at = zones.find(v)
        if (at < 0).any():
            raise DataError(
                f"{where}: {options['from']}.{column} holds zones that are not in the skims: "
                f"{sorted(set(v[at < 0].tolist()))[:5]}"
            )
        return at if whole is None else whole[1][at]

    if modes is not None:
        rows = rows.drop("weight", "mode", strict=False).join(modes, left_on=key, right_on="key", how="inner")
    else:
        column = options.get("mode_column")
        if column and column not in rows.columns:
            raise DataError(f"{where}: {options['from']} has no column {column!r}")
        weight = rows["weight"].cast(pl.Float64) if "weight" in rows.columns else pl.Series(np.ones(rows.height))
        mode = pl.col(column) if column else pl.lit(None, pl.String)
        rows = rows.with_columns(weight.alias("weight"), mode.alias("mode"))
    rows = rows.with_columns(key_texts(rows["mode"]).alias("mode"))
    times = options.get("weight")
    if times:
        if times not in rows.columns:
            raise DataError(f"{where}: {options['from']} has no column {times!r}")
        if rows[times].null_count():
            raise DataError(f"{where}: {rows[times].null_count()} rows of {options['from']} have no {times}")
        rows = rows.with_columns((pl.col("weight") * pl.col(times).cast(pl.Float64)).alias("weight"))
    size = len(zone_ids if whole is None else whole[0])
    by = list(dict.fromkeys((options.get("by") or {}).values()))
    for column in by:
        if rows[column].null_count():
            raise DataError(f"{where}: by: {rows[column].null_count()} rows of {options['from']} have no {column}")
    rows = rows.with_columns(key_texts(rows[column]).alias(column) for column in by)

    for cls, c in options["classes"].items():
        picked = rows.filter(pl.col("mode").is_in(c["modes"])) if c["modes"] else rows
        only = c.get("where")
        if only:
            if only not in picked.columns or picked[only].dtype != pl.Boolean:
                raise DataError(
                    f"{where}: class {cls}: where: {only!r} is not a true or false column of {options['from']}"
                )
            picked = picked.filter(pl.col(only))
        occupancy = c["occupancy"]
        people = (
            picked["mode"].replace_strict(occupancy, default=1.0, return_dtype=pl.Float64).to_numpy()
            if occupancy
            else 1.0
        )
        w = picked["weight"].to_numpy().astype(np.float64) / people  # vehicles where occupancy is given
        for o_col, d_col, p_col in options["legs"]:
            for col in (o_col, d_col) + ((p_col,) if p_col else ()):
                if col not in picked.columns:
                    raise DataError(f"{where}: {options['from']} has no column {col!r}")
            oi, di = positions(o_col, picked[o_col]), positions(d_col, picked[d_col])
            periods, codes = ["all"] if picked.height else [], None
            if p_col is not None:
                p = key_texts(picked[p_col])
                if p.null_count():
                    raise DataError(f"{where}: {p.null_count()} rows of {options['from']} have no {p_col}")
                periods = sorted(p.unique().to_list())
                codes = p.cast(pl.Enum(periods)).to_physical().to_numpy()
            for i, period in enumerate(periods):
                sel = np.arange(len(oi)) if codes is None else np.flatnonzero(codes == i)
                yield Counted(cls, period, picked, sel, oi[sel].astype(np.int64) * size + di[sel], w[sel])


@dataclass
class Msa:
    """The running MSA average of one matrices set over a loop's iterations, and how
    far each iteration's raw sums moved from the average before it.

    The first iteration's sums are the average until the second replaces them: they were
    made on the skims from before the loop (empty roads, as a rule), far from where the loop
    settles, and kept in the average at 1/k they would hold the demand away from the models'
    own for many iterations. From then on iteration k counts 1/(k - 1), as MTC's Travel Model
    One averages its feedback iterations after the first."""

    average: OdMatrices | None = None
    count: int = 0
    groups: "Msa | None" = None  # of the matrices split by by:, which are averaged as the whole ones are

    def add(self, raw: OdMatrices) -> tuple[float, float]:
        """Fold in an iteration's raw sums; (sum of |raw - previous average|, previous
        average's total). Both are 0 on the first iteration. The second iteration's sums
        replace the first's; iteration k > 2 moves the average 1/(k - 1) of the way."""
        self.count += 1
        prev = self.average
        groups = None
        if raw.groups is not None:
            self.groups = self.groups or Msa()
            self.groups.add(raw.groups)
            groups = self.groups.average
        if prev is None:
            whole = {k: Cells(c.cell, c.trips.copy()) for k, c in raw.sparse.items()}
            self.average = OdMatrices(raw.name, raw.zone_ids, whole, groups, dict(raw.rows))
            return 0.0, 0.0
        moved = base = 0.0
        step = 1.0 / (self.count - 1)  # the first iteration's sums leave the average at the second
        empty = Cells(np.zeros(0, dtype=np.int32), np.zeros(0))
        sparse = {}
        for k in sorted(set(prev.sparse) | set(raw.sparse)):
            union, a, r = _aligned(prev.sparse.get(k, empty), raw.sparse.get(k, empty))
            moved += float(np.abs(r - a).sum())
            base += float(a.sum())
            sparse[k] = Cells(union.astype(_cell_dtype(len(raw.zone_ids))), a + (r - a) * step)
        rows = {k: prev.rows.get(k, 0.0) * (1 - step) + raw.rows.get(k, 0.0) * step for k in {*prev.rows, *raw.rows}}
        self.average = OdMatrices(raw.name, raw.zone_ids, sparse, groups, rows)
        return moved, base
