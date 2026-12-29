"""Targets: what a summary should be, beside the summary that says what the run made.

    # models/summaries.yaml
    summaries:
      work_modes: {from: tours, where: tour_type == 'work', share_of: tour_mode}
    targets:
      work_modes: {file: targets/work_modes.csv, tolerance: 0.01, source: 2023 household travel survey}

A target belongs to a summary of the same name. Its CSV, beside summaries.yaml, has the summary's group columns
(a share's `within:` columns and its `share_of:` column; `by:`; `lo` and `hi` of a histogram's bins), then `target`,
and optionally `tolerance` (that row's own), `n` (the observations behind the value), `use` and `note`; beside a
share, `count` too. A group with no row has no target.

`n` is how many observations a value was worked out from: for a share, all those of its group (every work tour of
the survey, not the ones by bike); for a count, those counted. It gives the row's `error`, one standard error of a
simple random sample as a share of the target: 10% from 100 observations is 0.10 give or take 0.03, an error of 30%.
A row with no tolerance of its own is then held no tighter than two of those errors, which the truth is within 19
times in 20, so a target nobody knows well pulls less (`widen: false` keeps `tolerance:` for every row), and a
calibration warns of the rows whose error is large (`warn: [25%, 50%]`). A sum or a mean needs the spread of its
values, which `n` does not say, so its `n` is only shown. `count` is for the reader: of the `n` behind a share, the
observations of the row itself (the tours by bike). Without it, it is worked out as the share times `n`. `use` is yes or no: a row that is not used is shown beside
the others and counts for nothing.

`tolerance:` is how far the model may be from the target and still be inside: a number in the value's own unit
(0.01 of a share is one percentage point), or `5%` of the target. `value:` names the summary's column the target is
for when it is not the usual one: `share` of a share or a histogram, the statistic otherwise.

Every run that has targets writes `outputs/<package>/targets/<name>.csv`: the group columns, then `model`, `target`,
`gap` (model less target), `tolerance`, `inside`, and `noise`, the standard deviation a drawn share has at this
run's number of rows (so a gap of a few times the noise is not worth chasing). `choicegraph calibrate` moves
coefficients until the rows are inside (core.calibration.calibrate).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import polars as pl

from ...errors import SpecError
from ..reporting.colour import mark
from . import road_counts
from .summaries import Summary, edges_named

FOLDER = "targets"  # outputs/<package>/targets/<name>.csv
KEYS = {"file", "tolerance", "source", "value", "description", "widen", "warn"}
EXTRA = ("tolerance", "n", "use", "note")  # a target CSV's optional columns
MADE = ("asked", "error")  # what `rows` adds where the CSV has n: the tolerance before it was widened, and the error
SURE = 2  # the standard errors a row's tolerance is at least
COUNT = "count"  # beside n, of a share: the observations of the row itself
SHOWN = 5  # rows without a value that one line names
WARN = (0.25, 0.5)  # an error to warn of, and one to warn of strongly, as shares of the target
_PERCENT = re.compile(r"^\s*([0-9]*\.?[0-9]+)\s*%\s*$")


@dataclass(frozen=True)
class Target:
    """One entry of targets:, read and checked but for its file's rows."""

    name: str  # the summary it is for
    file: Path
    tolerance: float
    relative: bool  # tolerance is a share of the target (5%), not a number in the value's unit
    source: str | None = None
    value: str | None = None  # the summary's column (None: the usual one)
    where: str = ""  # how messages name the entry
    widen: bool = True  # a row is held no tighter than SURE of its own errors
    warn: tuple[float, float] = WARN

    def column(self, summary: Summary) -> str:
        """The summary's column the target is for."""
        if self.value is not None:
            return self.value
        if summary.kind == road_counts.KIND:
            return road_counts.VALUE
        if summary.kind in ("share_of", "bins"):
            return "share"
        if summary.kind == "stat":
            return str(summary.stat)
        raise SpecError(f"{self.where}: a Python summary's target needs value:, the column of its table it is for")

    def groups(self, summary: Summary, columns: list[str]) -> list[str]:
        """The columns a target row is matched to the summary's rows on. columns: the target CSV's."""
        if summary.kind == "share_of":
            return [*summary.by, str(summary.share_of)]
        if summary.kind == "bins":
            return [*summary.by, "lo", "hi"]
        if summary.kind in ("stat", road_counts.KIND):
            return list(summary.by)
        return [c for c in columns if c not in ("target", *EXTRA, *MADE)]

    def rows(self, summary: Summary) -> pl.DataFrame:
        """The target CSV: its group columns, `target`, and `tolerance` as a number in the value's unit on every row;
        `use` as true or false, and `asked` and `error` (MADE), where the CSV has `use` and `n`."""
        if summary.counts is not None:
            return road_counts.target(
                summary.counts, summary.by, self.tolerance, self.relative, self.widen, SURE, self.where
            )
        try:
            df = _as_written(self.file, lambda columns: self.groups(summary, columns))
        except (pl.exceptions.PolarsError, OSError) as exc:
            raise SpecError(f"{self.where}: cannot read {self.file.name}: {exc}") from None
        groups = self.groups(summary, df.columns)
        missing = [c for c in (*groups, "target") if c not in df.columns]
        shares = summary.kind in ("share_of", "bins") and self.column(summary) == "share"
        known = (*EXTRA, COUNT) if shares and COUNT not in groups else EXTRA
        unknown = [c for c in df.columns if c not in (*groups, "target", *known)]
        if missing or unknown:
            raise SpecError(
                f"{self.where}: {self.file.name} has the columns {', '.join([*groups, 'target'])} "
                f"(and optionally {', '.join(known)}); got {', '.join(df.columns)}"
            )
        if df.is_empty():
            raise SpecError(f"{self.where}: {self.file.name} has no rows")
        try:
            df = df.with_columns(pl.col("target").cast(pl.Float64, strict=True))
        except pl.exceptions.PolarsError:
            raise SpecError(f"{self.where}: {self.file.name}: target is a number on every row") from None
        if df["target"].is_null().any() or (groups and df.select(groups).is_duplicated().any()):
            raise SpecError(f"{self.where}: {self.file.name}: every row has a target, and each group has one row")
        own = pl.Series([False] * df.height)
        default = pl.col("target").abs() * self.tolerance if self.relative else pl.lit(self.tolerance)
        if "tolerance" in df.columns:  # a row's own: a number, or 5%
            said = [_tolerance(v, f"{self.where}: {self.file.name}: tolerance") for v in df["tolerance"].to_list()]
            own = pl.Series([t is not None for t in said])
            df = df.with_columns(
                __tol=pl.Series([None if t is None else t[0] for t in said], dtype=pl.Float64),
                __rel=pl.Series([None if t is None else t[1] for t in said], dtype=pl.Boolean),
            )
            df = df.with_columns(
                tolerance=pl.when(pl.col("__tol").is_null())
                .then(default)
                .when(pl.col("__rel"))
                .then(pl.col("target").abs() * pl.col("__tol"))
                .otherwise(pl.col("__tol"))
            ).drop("__tol", "__rel")
        else:
            df = df.with_columns(tolerance=default)
        exact = df.filter(pl.col("tolerance") <= 0)
        if exact.height:
            row = ", ".join(str(v) for v in exact.select(groups).row(0)) if groups else "the target"
            raise SpecError(
                f"{self.where}: {self.file.name}: {row}: the tolerance is a share of the target and the target is 0, "
                f"so no value but 0 is inside; give the row a number under a tolerance column, such as 0.005"
            )
        if shares:
            by = list(summary.by)
            total = df.group_by(by).agg(pl.col("target").sum()) if by else df.select(pl.col("target").sum())
            if (total["target"] > 1 + 1e-6).any() or (df["target"] < 0).any():
                raise SpecError(
                    f"{self.where}: {self.file.name}: target shares are between 0 and 1 and add up to at most 1 "
                    f"within {', '.join(by) if by else 'the table'}"
                )
        if "use" in df.columns and "use" not in groups:
            df = df.with_columns(use=pl.Series([_use(v, f"{self.where}: {self.file.name}") for v in df["use"]]))
        return self._with_error(summary, df, own) if "n" in df.columns and "n" not in groups else df

    def _with_error(self, summary: Summary, df: pl.DataFrame, own: pl.Series) -> pl.DataFrame:
        """The rows with the `error` their `n` gives them, and a tolerance no tighter than SURE of them but where
        the row has its own."""
        at = f"{self.where}: {self.file.name}: n"
        try:
            df = df.with_columns(pl.col("n").cast(pl.Float64, strict=True))
        except pl.exceptions.PolarsError:
            raise SpecError(f"{at}: is the number of observations behind the row, or blank") from None
        if (df["n"] <= 0).any():
            raise SpecError(f"{at}: is above 0; leave it blank where it is not known")
        p, n = pl.col("target"), pl.col("n")
        column = self.column(summary)
        if column == "share" and summary.kind in ("share_of", "bins"):
            by = list(summary.by)
            each = df.group_by(by).agg(n.drop_nulls().n_unique()) if by else df.select(n.drop_nulls().n_unique())
            if (each["n"] > 1).any():
                raise SpecError(
                    f"{at}: is one number for all the shares of {'a group' if by else 'the table'}: the observations "
                    f"they are shares of, not the ones that chose each"
                )
            least = pl.min_horizontal(1 / n, pl.lit(0.5))  # none or all of n observed is not known for certain
            q = pl.when(p <= 0).then(least).when(p >= 1).then(1 - least).otherwise(p)
            spread = (q * (1 - q) / n).sqrt()
            if COUNT not in self.groups(summary, df.columns):
                df = self._with_count(df)
        elif column == "count":
            spread = p.abs() / n.sqrt()
        else:
            spread = pl.lit(None, dtype=pl.Float64)
        df = df.with_columns(asked=pl.col("tolerance"), error=pl.when(p != 0).then(spread / p.abs()))
        if not self.widen:
            return df
        return df.with_columns(
            tolerance=pl.when(own).then("tolerance").otherwise(pl.max_horizontal("tolerance", SURE * spread))
        )

    def _with_count(self, df: pl.DataFrame) -> pl.DataFrame:
        """The rows of shares with `count`, the observations of each row itself: as the CSV says, else its share of n."""
        its = pl.col("target") * pl.col("n")
        if COUNT not in df.columns:
            return df.with_columns(its.alias(COUNT))
        try:
            df = df.with_columns(pl.col(COUNT).cast(pl.Float64, strict=True))
        except pl.exceptions.PolarsError:
            raise SpecError(
                f"{self.where}: {self.file.name}: {COUNT}: is the number of observations of the row itself, or blank"
            ) from None
        return df.with_columns(pl.col(COUNT).fill_null(its))


def _as_written(file: Path, groups: Callable[[list[str]], list[str]]) -> pl.DataFrame:
    """A CSV whose group columns stay text where a number would not read as the file has it: the code 01 is not 1.
    groups: which of its columns those are."""
    df = pl.read_csv(file, comment_prefix="#", infer_schema_length=None)
    text = pl.read_csv(file, comment_prefix="#", infer_schema=False)
    codes = [c for c in groups(df.columns) if c in df.columns and c not in ("lo", "hi")]
    return df.with_columns(text[c] for c in codes if not text[c].equals(df[c].cast(pl.String)))


def as_in(rows: pl.DataFrame, schema: Mapping[str, pl.DataType], groups: list[str]) -> list[pl.Series]:
    """The group columns of target rows as a table with this schema has them. Raises a PolarsError for a value that is
    none of the column's type."""
    out = []
    for c in groups:
        have, dtype = rows[c], schema[c]
        if have.dtype == pl.String and dtype == pl.Boolean:
            said = have.str.to_lowercase()
            have = said.replace_strict({"true": True, "false": False}, default=None, return_dtype=pl.Boolean)
            if have.null_count() > said.null_count():
                raise pl.exceptions.InvalidOperationError(f"{c} is true or false")
        elif have.dtype == pl.String and dtype.is_integer():
            have = have.cast(pl.Float64)  # 2.0 beside 01
        out.append(have.cast(dtype))
    return out


def _tolerance(raw, where: str) -> tuple[float, bool] | None:
    """(the number, whether it is a share of the target) of a tolerance as written: 0.01 or '5%'. None for a blank."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    if isinstance(raw, bool):
        raise SpecError(f"{where}: is a number such as 0.01, or a share of the target such as 5%; got {raw!r}")
    if isinstance(raw, (int, float)):
        value, relative = float(raw), False
    else:
        m = _PERCENT.match(str(raw))
        try:
            value, relative = (float(m[1]) / 100, True) if m else (float(str(raw)), False)
        except ValueError:
            raise SpecError(
                f"{where}: is a number such as 0.01, or a share of the target such as 5%; got {raw!r}"
            ) from None
    if not value > 0:
        raise SpecError(f"{where}: is above 0; got {raw!r}")
    return value, relative


def _use(raw, where: str) -> bool:
    """use: of a row as written: yes, no, true, false, or blank for yes."""
    if raw is None or isinstance(raw, bool):
        return raw is not False
    said = {"": True, "yes": True, "true": True, "no": False, "false": False}.get(str(raw).strip().lower())
    if said is None:
        raise SpecError(f"{where}: use: is yes or no (blank: yes); got {raw!r}")
    return said


def _warn(raw, where: str) -> tuple[float, float]:
    """warn: [25%, 50%]: the errors a calibration warns of, and warns of strongly, as shares of the target."""
    if raw is None:
        return WARN
    out = []
    for v in raw if isinstance(raw, (list, tuple)) else ():
        m = _PERCENT.match(v) if isinstance(v, str) else None
        if m:
            out.append(float(m[1]) / 100)
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            out.append(float(v))
    if len(out) != 2 or not 0 < out[0] <= out[1]:
        raise SpecError(
            f"{where}: is two errors as shares of the target, the one to warn of and the one to warn of strongly, "
            f"such as [25%, 50%]; got {raw!r}"
        )
    return out[0], out[1]


def one_target(name: str, body: dict, file: Path, at: str) -> Target:
    """One target from its settings (tolerance:, and optionally value: and source:) and its CSV, found already."""
    if "tolerance" not in body or body["tolerance"] is None:
        raise SpecError(
            f"{at}: needs tolerance:, how far the model may be from the target: a number in the value's unit "
            f"(0.01 of a share is one percentage point) or a share of the target (5%)"
        )
    found = _tolerance(body["tolerance"], f"{at}.tolerance")
    if found is None:
        raise SpecError(f"{at}.tolerance: is a number such as 0.01, or a share of the target such as 5%")
    widen = body.get("widen")
    if widen is not None and not isinstance(widen, bool):
        raise SpecError(
            f"{at}.widen: is true (a row with n and no tolerance of its own is held no tighter than twice its sampling error) or false; got {widen!r}"
        )
    return Target(
        name,
        file.resolve(),
        found[0],
        found[1],
        None if body.get("source") is None else str(body["source"]),
        None if body.get("value") is None else str(body["value"]),
        at,
        widen is not False,
        _warn(body.get("warn"), f"{at}.warn"),
    )


def parse_targets(
    raw: dict, summaries: dict[str, Summary], find: Callable[[str], Path | None], where: str
) -> dict[str, Target]:
    """targets: of a package's summaries.yaml. find: a file of the package by its path from the package folder, from
    the nearest folder that has it (a project's own, then the ones it extends), as every package file is found."""
    if not isinstance(raw, dict):
        raise SpecError(f"{where}: targets: maps a summary's name to its target, such as {{file: targets/x.csv}}")
    out = {}
    for name, body in raw.items():
        at = f"{where}: targets.{name}"
        if name not in summaries:
            raise SpecError(f"{at}: there is no summary {name}; a target is for a summary of the same name")
        if not isinstance(body, dict) or not isinstance(body.get("file"), str):
            raise SpecError(f"{at}: needs file:, a CSV beside summaries.yaml, such as file: targets/{name}.csv")
        unknown = sorted(set(body) - KEYS)
        if unknown:
            raise SpecError(f"{at}: unknown keys {unknown}; a target takes {sorted(KEYS)}")
        file = find(f"models/{body['file']}")
        if file is None or not file.is_file():
            raise SpecError(f"{at}: no file models/{body['file']} in the package: file: is a CSV beside summaries.yaml")
        out[str(name)] = one_target(str(name), body, file, at)
    return out


def sample_scale(summary: Summary, target: Target, rate: float) -> float:
    """What a target's values and tolerances are multiplied by in a run that has this share of the summary's table
    (a sample of households): a count or a sum is of the whole population and a sample has its share of it; a share,
    a mean or a histogram's share is the same in a sample."""
    if rate == 1 or summary.kind in (
        "python",
        road_counts.KIND,
    ):  # an assignment has the sample's trips scaled up already
        return 1.0
    return rate if target.column(summary) in ("count", "sum") else 1.0


def scaled(rows: pl.DataFrame, scale: float) -> pl.DataFrame:
    """Target rows with their target and tolerance multiplied by scale (sample_scale)."""
    if scale == 1:
        return rows
    return rows.with_columns(pl.col(c) * scale for c in ("target", "tolerance", "asked") if c in rows.columns)


def used(rows: pl.DataFrame) -> np.ndarray:
    """The target rows that count: all but those whose CSV says `use` is no."""
    return rows["use"].to_numpy().astype(bool) if "use" in rows.columns else np.ones(rows.height, bool)


def few(target: Target, rows: pl.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """(the used rows with an error to warn of, the ones of them to warn of strongly), by the target's warn:."""
    if "error" not in rows.columns:
        return np.zeros(rows.height, bool), np.zeros(rows.height, bool)
    error = np.where(used(rows), rows["error"].fill_null(0.0).to_numpy(), 0.0)
    return error >= target.warn[0], error > target.warn[1]


def against(
    summary: Summary,
    target: Target,
    table: pl.DataFrame,
    rows: pl.DataFrame | None = None,
    expected: np.ndarray | None = None,
    scale: float = 1.0,
) -> pl.DataFrame:
    """The summary's table beside its target: one row per target row, with the group columns, model, target, gap,
    tolerance, inside and noise, and what the CSV and `rows` have of asked, n, error, use and note. rows: target.rows(summary), when the caller has them.
    expected: the value of each row before drawing, which then gives the noise (the drawn one gives none at 0).
    scale: what targets and tolerances are multiplied by: a sample's share, for a count or a sum (sample_scale)."""
    rows = scaled(target.rows(summary) if rows is None else rows, scale)
    value = target.column(summary)
    if value not in table.columns:
        raise SpecError(
            f"{target.where}: the summary's table has no column {value!r}; value: is one of "
            f"{', '.join(c for c in table.columns if table[c].dtype.is_numeric())}"
        )
    groups = target.groups(summary, rows.columns)
    missing = [c for c in groups if c not in table.columns]
    if missing:
        raise SpecError(f"{target.where}: {target.file.name} has {missing}, which the summary's table has not")
    shares = summary.kind in ("share_of", "bins") and {"count", "share"} <= set(table.columns)
    model = table.select(
        *groups,
        pl.col(value).cast(pl.Float64).alias("model"),
        *([pl.col("count").cast(pl.Float64).alias("__n"), pl.col("share").alias("__p")] if shares else []),
    )
    if shares:  # the rows behind each share: its group's count
        by = list(summary.by)
        model = model.with_columns(__n=pl.col("__n").sum().over(by) if by else pl.col("__n").sum())
    try:
        rows = rows.with_columns(as_in(rows, table.schema, groups))
    except pl.exceptions.PolarsError as exc:
        raise SpecError(
            f"{target.where}: {target.file.name}: a group value is not one the summary has: {str(exc).splitlines()[0]}"
        ) from None
    if groups:
        out = _edged(summary, rows).join(model, on=groups, how="left", nulls_equal=True, maintain_order="left")
        out = out.with_columns(rows.select(groups).get_columns())  # as the file has them
    else:
        out = pl.concat([rows, model.head(1)], how="horizontal")
    if summary.kind in ("share_of", "bins") or summary.stat in ("count", "sum"):
        out = out.with_columns(pl.col("model").fill_null(0.0))  # a group the run has no rows of
    noise = pl.lit(None, dtype=pl.Float64)
    if shares:
        p, n = pl.col("__p").fill_null(0.0), pl.col("__n")
        if expected is not None:
            by = list(summary.by)
            n = n.max().over(by) if by else n.max()
            p = (pl.lit(pl.Series(expected, dtype=pl.Float64)) / (1.0 if value == "share" else n)).clip(0.0, 1.0)
        spread = (p * (1 - p) / n).sqrt()
        noise = pl.when(n > 0).then(spread if value == "share" else spread * n if value == "count" else None)
    out = out.with_columns(gap=pl.col("model") - pl.col("target"), noise=noise)
    out = out.with_columns(inside=(pl.col("gap").abs() <= pl.col("tolerance")).fill_null(False))
    kept = [c for c in ("asked", COUNT, "n", "error", "use", "note") if c in out.columns and c not in groups]
    return out.select(*groups, "model", "target", "gap", "tolerance", "inside", "noise", *kept)


def _edged(summary: Summary, rows: pl.DataFrame) -> pl.DataFrame:
    """The target rows with the edges of equal bins as the summary's table has them (edges_named), to join the two by."""
    if not summary.width:
        return rows
    return rows.with_columns(pl.Series(c, edges_named(summary, rows[c].to_numpy())) for c in ("lo", "hi"))


def lacking(summary: Summary, target: Target, table: pl.DataFrame, rows: pl.DataFrame) -> np.ndarray:
    """The target rows that the summary's table has no row for: a row without a value is there."""
    out = np.full(rows.height, table.is_empty())
    if groups := target.groups(summary, rows.columns):
        rows = _edged(summary, rows.select(as_in(rows, table.schema, groups))).with_row_index("__at")
        out[rows.join(table, on=groups, how="anti", nulls_equal=True)["__at"].to_numpy()] = True
    return out


def line(name: str, table: pl.DataFrame, groups: list[str]) -> str:
    """One line on a summary against its target, with marks: how many of the used rows are inside, the worst of them, and
    those that the run has no value for."""
    every = table.height
    table = table.filter(used(table)) if "use" not in groups else table
    inside = int(table["inside"].sum())
    met = mark("good" if inside == table.height else "care", f"{inside} of {table.height}")
    text = f"{name}: {met} target rows inside"
    if table.height < every:
        text += f" ({every - table.height} more not used)"
    off = table.filter(~pl.col("inside") & pl.col("gap").is_not_null())
    if off.height:
        worst = (
            off.with_columns(__by=(pl.col("gap").abs() / pl.col("tolerance")))
            .sort("__by", descending=True)
            .row(0, named=True)
        )
        text += (
            f"; furthest: {_called(name, worst, groups)} is {worst['model']:.4g} against {worst['target']:.4g} "
            f"(tolerance {worst['tolerance']:.3g})"
        )
    without = [_called(name, row, groups) for row in table.filter(pl.col("model").is_null()).iter_rows(named=True)]
    if without:
        more = f" and {len(without) - SHOWN} more" if len(without) > SHOWN else ""
        text += f"; no value for {'; '.join(without[:SHOWN])}{more}"
    return text


def _called(name: str, row: dict, groups: list[str]) -> str:
    """What a message calls a target row: its groups, or the summary's name for its only one."""
    named = groups[:-2] if groups[-2:] == ["lo", "hi"] else groups  # a bin reads as "2 to 5"
    parts = [str(row[c]) for c in named]
    if len(named) < len(groups):
        parts.append(f"{row['lo']:g} to {row['hi']:g}")
    return ", ".join(parts) or name


def lines_of(folder: str | Path) -> list[str]:
    """`line` of every summary a saved run wrote beside its target, for the run command to print."""
    out = []
    for path in sorted(Path(folder).glob(f"outputs/*/{FOLDER}/*.csv")):
        table = _as_written(path, lambda columns: columns[: columns.index("model")])
        out.append(line(path.stem, table, table.columns[: table.columns.index("model")]))
    return out
