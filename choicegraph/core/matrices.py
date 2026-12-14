"""Origin-destination matrices summed from a table during a run: the `od_matrices` step.

    - od_matrices:
        name: demand                 # what later steps read: reads: [od_matrices.demand]
        from: tours                  # one row per tour (or trip)
        mode: tour_mode_choice       # the model whose choices give each row's mode
        origin: home_zone
        destination: destination
        period: {outbound: start_period, return: end_period}
        classes: supply.yaml#classes # car: {modes: [DRIVEALONE, SHARED2], occupancy: {SHARED2: 2}}

Each class sums the rows whose mode it lists, each row counting its weight (a
fractional run's chooser weight x the mode's probability) divided by the mode's
occupancy, so a class counts vehicles where occupancy is given and people where
not. A class with no modes counts every row of its own table (trucks), and a class
with `where:` only the rows whose named column is true. `mode_column:` reads the
mode from a column instead of the model's choices, and `weight:` names a column
that multiplies each row's count (the people on a joint tour). When the run uses a
random sample of households, the rows linked to them are divided by the sampled share,
so the matrices hold everyone's trips; `expand: false` leaves the sample's own. A period of
{outbound, return} adds each row twice: origin to destination in the outbound
period and destination to origin in the return period.

Matrices are dense float64, zones by zones, one per class and period, in the
zone order of the year's skims. Inside a `loop:` they are averaged over the
iterations (MSA), and that average is what later steps in the loop read.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import polars as pl

from ..data import DataError

DEMAND_SCHEMA = {
    "run": pl.String,
    "year": pl.Int32,
    "name": pl.String,
    "class": pl.String,
    "period": pl.String,
    "origin": pl.Int64,
    "destination": pl.Int64,
    "trips": pl.Float64,
}


@dataclass
class OdMatrices:
    """One named set of matrices: (class, period) -> zones x zones float64."""

    name: str
    zone_ids: np.ndarray
    cells: dict[tuple[str, str], np.ndarray] = field(default_factory=dict)

    def __getitem__(self, key: tuple[str, str]) -> np.ndarray:
        if key not in self.cells:
            raise KeyError(f"od_matrices.{self.name} has no class and period {key}; it has {sorted(self.cells)}")
        return self.cells[key]

    def keys(self) -> list[tuple[str, str]]:
        return sorted(self.cells)

    def total(self) -> float:
        return float(sum(m.sum() for m in self.cells.values()))

    def scaled(self, factor: float) -> "OdMatrices":
        return OdMatrices(self.name, self.zone_ids, {k: m * factor for k, m in self.cells.items()})

    def frame(self) -> pl.DataFrame:
        """The cells that hold trips, one row each: class, period, origin, destination, trips."""
        parts = []
        for (cls, period), m in sorted(self.cells.items()):
            o, d = np.nonzero(m)
            parts.append(
                pl.DataFrame(
                    {
                        "class": np.full(len(o), cls, dtype=object).astype(str),
                        "period": np.full(len(o), period, dtype=object).astype(str),
                        "origin": self.zone_ids[o].astype(np.int64),
                        "destination": self.zone_ids[d].astype(np.int64),
                        "trips": m[o, d],
                    },
                    schema={k: DEMAND_SCHEMA[k] for k in ("class", "period", "origin", "destination", "trips")},
                )
            )
        if not parts:
            return pl.DataFrame(
                schema={k: DEMAND_SCHEMA[k] for k in ("class", "period", "origin", "destination", "trips")}
            )
        return pl.concat(parts)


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
    zone_ids = np.asarray(zone_ids)
    n = len(zone_ids)
    order = np.argsort(zone_ids, kind="stable")
    sorted_ids = zone_ids[order]

    def positions(column: str, values: pl.Series) -> np.ndarray:
        if values.null_count():
            raise DataError(f"{where}: {values.null_count()} rows of {options['from']} have no {column}")
        v = values.to_numpy()
        i = np.searchsorted(sorted_ids, v).clip(0, n - 1)
        bad = sorted_ids[i] != v
        if bad.any():
            raise DataError(
                f"{where}: {options['from']}.{column} holds zones that are not in the skims: "
                f"{sorted(set(v[bad].tolist()))[:5]}"
            )
        return order[i] if whole is None else whole[1][order[i]]

    if modes is not None:
        rows = rows.drop("weight", "mode", strict=False).join(modes, left_on=key, right_on="key", how="inner")
    else:
        column = options.get("mode_column")
        if column and column not in rows.columns:
            raise DataError(f"{where}: {options['from']} has no column {column!r}")
        weight = rows["weight"].cast(pl.Float64) if "weight" in rows.columns else pl.Series(np.ones(rows.height))
        mode = pl.col(column).cast(pl.String) if column else pl.lit(None, pl.String)
        rows = rows.with_columns(weight.alias("weight"), mode.alias("mode"))
    times = options.get("weight")
    if times:
        if times not in rows.columns:
            raise DataError(f"{where}: {options['from']} has no column {times!r}")
        if rows[times].null_count():
            raise DataError(f"{where}: {rows[times].null_count()} rows of {options['from']} have no {times}")
        rows = rows.with_columns((pl.col("weight") * pl.col(times).cast(pl.Float64)).alias("weight"))
    out = OdMatrices(name, zone_ids if whole is None else whole[0])
    size = len(out.zone_ids)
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
            if p_col is None:
                periods = np.full(picked.height, "all", dtype=object)
            else:
                p = picked[p_col]
                if p.null_count():
                    raise DataError(f"{where}: {p.null_count()} rows of {options['from']} have no {p_col}")
                periods = p.cast(pl.String).to_numpy()
            for period in sorted(set(periods.tolist())) if picked.height else []:
                sel = periods == period
                m = np.bincount(oi[sel] * size + di[sel], weights=w[sel], minlength=size * size).reshape(size, size)
                have = out.cells.get((cls, str(period)))
                out.cells[(cls, str(period))] = m if have is None else have + m
    return out


@dataclass
class Msa:
    """The running MSA average of one matrices set over a loop's iterations, and how
    far each iteration's raw sums moved from the average before it."""

    average: OdMatrices | None = None
    count: int = 0

    def add(self, raw: OdMatrices) -> tuple[float, float]:
        """Fold in an iteration's raw sums; (sum of |raw - previous average|, previous
        average's total). Both are 0 on the first iteration."""
        self.count += 1
        prev = self.average
        if prev is None:
            self.average = OdMatrices(raw.name, raw.zone_ids, {k: m.copy() for k, m in raw.cells.items()})
            return 0.0, 0.0
        moved = base = 0.0
        step = 1.0 / self.count
        cells = {}
        for k in sorted(set(prev.cells) | set(raw.cells)):
            a = prev.cells.get(k)
            r = raw.cells.get(k)
            if a is None:
                a = np.zeros_like(r)
            if r is None:
                r = np.zeros_like(a)
            moved += float(np.abs(r - a).sum())
            base += float(a.sum())
            cells[k] = a + (r - a) * step
        self.average = OdMatrices(raw.name, raw.zone_ids, cells)
        return moved, base
