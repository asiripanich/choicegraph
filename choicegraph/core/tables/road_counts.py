"""Traffic counts as a target of a calibration: vehicles that were counted on the roads, beside those that a run puts there.

    # calibrations/traffic/calibration.yaml
    targets:
      traffic:
        counts: traffic.csv        # beside this file
        by: [screenline, period]
        tolerance: 10%

    # calibrations/traffic/traffic.csv: a row for each link and period that somebody counted
    link_id,period,count,error,screenline
    1207,AM,3410,5%,river
    1208,AM,2980,5%,river
    1207,PM,4120,,river

`count` is vehicles, of the whole period. A blank `period`, or no such column, is the whole day. The rows that `by:` gives one name
are added up, on both sides: a line across several roads is steadier than one road, whose traffic may move to the next street.
Without `by:` each row stands alone. `error` is how far off the count itself may be: one standard error, as a share of it.
A row whose `use` is no is left out of its sum.

The vehicles of a run are what its last road assignment wrote (`ExtensionStep.volumes`). They depend on every choice of
the run and on the roads, so a calibration counts them again in each pass (core.calibration.calibrate.Replies).
"""

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path

import polars as pl

from ...errors import DataError, SpecError

KIND = "counts"  # of the Summary that counts the run's vehicles where the file has a count
LINK, PERIOD, COUNTED = "link_id", "period", "count"
VALUE = "vehicles"  # the run's, in the summary's table
VOLUME = "volume"  # in what the assignment wrote
OPTIONAL = ("error", "use", "note")
_NO, _YES = ("no", "false"), ("", "yes", "true")


def read(file: Path, where: str) -> pl.DataFrame:
    """The file, checked: link_id, period (null: the whole day), count, error (null: not said), use, and its own columns as text."""
    try:
        raw = pl.read_csv(file, comment_prefix="#", infer_schema=False)
    except (pl.exceptions.PolarsError, OSError) as exc:
        raise SpecError(f"{where}: cannot read {file.name}: {exc}") from None
    missing = [c for c in (LINK, COUNTED) if c not in raw.columns]
    if missing:
        raise SpecError(
            f"{where}: {file.name} has no column {', '.join(missing)}. A file of counts has {LINK} and {COUNTED}, and "
            f"optionally {PERIOD}, {', '.join(OPTIONAL)} and columns of your own for by:; got {', '.join(raw.columns)}"
        )
    if raw.is_empty():
        raise SpecError(f"{where}: {file.name} has no rows")
    raw = raw.with_columns(pl.all().str.strip_chars())
    for column in (PERIOD, *OPTIONAL):
        if column not in raw.columns:
            raw = raw.with_columns(pl.lit(None, dtype=pl.String).alias(column))
    percent = pl.col("error").str.ends_with("%")
    error = pl.col("error").str.strip_suffix("%").cast(pl.Float64, strict=False)
    use = pl.col("use").fill_null("").str.to_lowercase()
    out = raw.with_columns(
        pl.col(LINK).cast(pl.Int64, strict=False),
        pl.col(COUNTED).cast(pl.Float64, strict=False),
        pl.when(pl.col(PERIOD) != "").then(pl.col(PERIOD)).alias(PERIOD),
        pl.when(percent).then(error / 100).otherwise(error).alias("error"),
        pl.when(use.is_in(_NO)).then(False).when(use.is_in(_YES)).then(True).alias("use"),
        __said=pl.col("error").fill_null("") != "",
    )
    for bad, what in (
        (pl.col(LINK).is_null(), f"{LINK} is the number of a link, on every row"),
        (~(pl.col(COUNTED) >= 0).fill_null(False) | pl.col(COUNTED).is_infinite(), f"{COUNTED} is vehicles, 0 or more, on every row"),
        (pl.col("__said") & ~pl.col("error").is_between(0, 1, closed="none").fill_null(False), "error is a share such as 5% or 0.05, or blank"),
        (pl.col("use").is_null(), "use is yes or no (blank: yes)"),
    ):  # fmt: skip
        found = out.with_row_index("__row", 1).filter(bad)
        if found.height:
            raise SpecError(f"{where}: {file.name}: {what}. Row {found['__row'][0]} is not so")
    return out.drop("__said")


def groups(file: Path, by: tuple[str, ...] | None, where: str) -> tuple[str, ...]:
    """The columns that name a row of the target. by: as the calibration says, None where it does not."""
    if by is not None:
        return by
    try:
        columns = pl.read_csv(file, comment_prefix="#", infer_schema=False, n_rows=0).columns
    except (pl.exceptions.PolarsError, OSError) as exc:
        raise SpecError(f"{where}: cannot read {file.name}: {exc}") from None
    return (LINK, PERIOD) if PERIOD in columns else (LINK,)


def used_rows(file: Path, by: list[str], where: str) -> pl.DataFrame:
    """The counts that make the sums of `by`, each with a name in its columns, every place in a sum once. `__any`: whether
    the sum has a count to use. One that has none is made of those that say no."""
    counts = read(file, where)
    unknown = [c for c in by if c not in counts.columns or c in (COUNTED, *OPTIONAL)]
    if unknown:
        its = [c for c in counts.columns if c not in (COUNTED, *OPTIONAL)]
        raise SpecError(f"{where}: by: {', '.join(unknown)}: {file.name} has {', '.join(its)} to add up by")
    blank = [c for c in by if c != PERIOD and (counts[c].is_null() | (counts[c].cast(pl.String) == "")).any()]
    if blank:
        raise SpecError(f"{where}: {file.name}: {', '.join(blank)} is blank on some rows, and by: adds up by it")
    if PERIOD in by:
        counts = counts.with_columns(pl.col(PERIOD).fill_null("day"))
    place = [*dict.fromkeys([*by, LINK])]
    twice = counts.filter(
        pl.struct(*place, *([] if PERIOD in place else [PERIOD])).is_duplicated()
        | (pl.col(PERIOD).is_null().any().over(place) & (pl.len().over(place) > 1))
    )
    if twice.height:
        raise SpecError(
            f"{where}: {file.name}: link {twice[LINK][0]} is counted twice in one sum: give a link one row for each "
            f"period, or one for the whole day"
        )
    some = pl.col("use").any()
    return counts.with_columns(__any=some.over(by) if by else some).filter(pl.col("use") | ~pl.col("__any"))


def target(
    file: Path, by: tuple[str, ...], tolerance: float, relative: bool, widen: bool, sure: float, where: str
) -> pl.DataFrame:
    """The rows to meet: the group columns, `target`, `tolerance`, and where the file says how sure a count is, `asked` and
    `error`: a row is then held no tighter than `sure` of its errors (widen). The errors of the counts of a sum are taken to
    have nothing to do with each other. `use` is there where some sum has no count to use."""
    keys = list(by)
    counts = used_rows(file, keys, where)
    said, some = counts["error"].is_not_null().any(), not counts["__any"].all()
    sums = {
        "target": pl.col(COUNTED).sum(),
        "error": (pl.col("error").fill_null(0.0) * pl.col(COUNTED)).pow(2).sum().sqrt() / pl.col(COUNTED).sum(),
        "use": pl.col("__any").first(),
    }
    out = counts.group_by(keys, maintain_order=True).agg(**sums) if keys else counts.select(**sums)
    if (out["target"] <= 0).any():
        name = ", ".join(str(v) for v in out.filter(pl.col("target") <= 0).select(keys).row(0)) if keys else "the sum"
        raise SpecError(f"{where}: {file.name}: {name}: no vehicle was counted, so there is nothing to meet")
    held = pl.col("target") * tolerance if relative else pl.lit(float(tolerance))
    out = out.with_columns(tolerance=held)
    if said:
        out = out.with_columns(asked=pl.col("tolerance"))
        if widen:
            wide = sure * pl.col("error") * pl.col("target")
            out = out.with_columns(tolerance=pl.max_horizontal("tolerance", wide))
    drop = [*(() if said else ("error",)), *(() if some else ("use",))]
    return out.drop(drop)


def modelled(file: Path, by: tuple[str, ...], volumes: pl.DataFrame, where: str) -> pl.DataFrame:
    """The run's vehicles at the same places, added up alike: the group columns and VALUE. volumes: what the
    assignment wrote, LINK, PERIOD and VOLUME."""
    keys = list(by)
    counts = used_rows(file, keys, where)
    here = volumes.select(pl.col(LINK).cast(pl.Int64), pl.col(PERIOD).cast(pl.String), pl.col(VOLUME).cast(pl.Float64))
    check(counts, here[LINK], here[PERIOD].unique().to_list(), file, where)
    here = here.filter(pl.col(LINK).is_in(counts[LINK].unique().implode()))
    day = here.group_by(LINK).agg(pl.col(VOLUME).sum()).with_columns(__at=pl.lit(None, dtype=pl.String))
    each = pl.concat([here.rename({PERIOD: "__at"}).select(LINK, "__at", VOLUME), day.select(LINK, "__at", VOLUME)])
    of_day = pl.col(PERIOD).is_null() | (pl.col(PERIOD) == "day")
    counts = counts.with_columns(__at=pl.when(~of_day).then(pl.col(PERIOD)))
    found = counts.join(each, on=[LINK, "__at"], how="left", nulls_equal=True, maintain_order="left")
    total = pl.col(VOLUME).sum().alias(VALUE)
    return found.group_by(keys, maintain_order=True).agg(total) if keys else found.select(total)


def check(
    counts: pl.DataFrame, links: pl.Series | None, periods: Collection[str] | None, file: Path, where: str
) -> None:
    """Stop when a count is on a link or in a period that the assignment does not have (None: not known yet)."""
    if periods is not None:
        strange = sorted(set(counts[PERIOD].drop_nulls().to_list()) - {*periods, "day"})
        if strange:
            raise SpecError(
                f"{where}: {file.name}: the road assignment has no period {', '.join(strange)}; its periods are "
                f"{', '.join(sorted(periods))}, and a blank one is the whole day"
            )
    if links is not None:
        gone = counts.filter(~pl.col(LINK).is_in(links.cast(pl.Int64).unique().implode()))[LINK].unique().sort()
        if gone.len():
            some = ", ".join(str(v) for v in gone[:5]) + (f" and {gone.len() - 5} more" if gone.len() > 5 else "")
            raise DataError(f"{where}: {file.name}: the roads have no link {some}")
