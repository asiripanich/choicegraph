"""One measure of a validation beside the saved base run: its rows, and how far the worst of them is from the limit.

Nothing runs a model. A summary is counted again from the tables the run saved, as `compare` and the app's New summary
count it; a Python summary is the table the run wrote; traffic counts stand beside what the run's last road assignment
put on the links. Of several seeds, the model's value is their mean.

How far a measure is from its limits is one number, its `ratio`: 1.0 is at the limit. For rows with a tolerance it is
the gap in tolerances of the worst row, or, with `at_least:`, of the worst of the share of rows that must be inside.
With `rmse:` it is the RMSE over the mean count, over the limit. With both, the larger.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import numpy as np
import polars as pl

from ...errors import DataError, SpecError
from ..compare_results.results_screen import Board
from ..packages.declarations import Declarations
from ..packages.run_order import label_in, package_of
from ..saved.results import Results
from ..settings.validation import Measure
from ..steps.steps import MatricesStep, ShippedStep
from ..tables import road_counts, summaries
from ..tables.summaries import Summary
from ..tables.targets import Target, against, one_target, sample_scale, used
from ..world.links import link_path
from ..world.run_folder_layout import Layout

CLOSE = 1e-9  # a gap of exactly the limit is inside, whatever floating point makes of it
ROAD_KIND = "road_kind"  # a column of a file of counts that the report adds up by


@dataclass(frozen=True)
class Saved:
    """One saved run that is validated: the base, or one of its seeds."""

    name: str  # as the board asks for it: base, or base/seed_1
    folder: Path
    results: Results

    @property
    def meta(self) -> dict:
        return self.results.meta

    def rate(self, decl: Declarations, table: str) -> float:
        """The share of all its rows that the run has of a table (Project.sample_rate)."""
        for sampled, rate in (self.meta.get("sample_rates") or {}).items():
            if link_path(decl, table, sampled) is not None:
                return rate
        return 1.0

    @cached_property
    def assignment(self) -> tuple[str, ShippedStep]:
        """The last step of the run that put traffic on the roads, with its package: (package, step)."""
        decl = self.results.declarations
        if decl is None:
            raise SpecError(f"{self.folder}: what the run declared cannot be read, so its roads cannot be found")
        steps = ((self.meta.get("state") or {}).get("plan") or {}).get("steps") or ()
        for sid in reversed(steps):
            package, label = package_of(sid), label_in(sid)
            for step in decl.packages[package].steps if package in decl.packages else ():
                if step.label == label and isinstance(step, ShippedStep) and step.shipped.volumes:
                    return package, step
        raise SpecError("no step of the run puts traffic on roads, so nothing stands beside the counts")

    @property
    def periods(self) -> dict[str, float]:
        """The periods of the assignment, with the hours each lasts."""
        return (self.assignment[1].options.get("with") or {}).get("periods") or {}

    @cached_property
    def volumes(self) -> pl.DataFrame:
        package, step = self.assignment
        decl = self.results.declarations
        assert decl is not None
        matrices = (step.options.get("with") or {}).get("matrices")
        sampled = self.meta.get("sample_rates")
        for pkg in decl.packages.values():
            for other in pkg.steps:
                if sampled and isinstance(other, MatricesStep) and other.target == matrices:
                    if not other.options["expand"]:
                        raise DataError(
                            "the run is a sample of households and its assignment was not expanded to everyone "
                            "(expand: false under od_matrices), so its vehicles are not those of a day: "
                            "run all households, or expand the matrices"
                        )
        assert step.shipped.volumes is not None
        file = Layout(self.folder).of_package(package) / step.shipped.volumes
        if not file.is_file():
            raise DataError(f"{self.folder}: the run wrote no {step.shipped.volumes} for its roads")
        return pl.read_parquet(file)


@dataclass
class Compared:
    """What a measure says of the run."""

    measure: Measure
    rows: pl.DataFrame  # row, model, observed, gap, tolerance, geh, ratio, inside, noise, n, error, note, use
    keys: list[str]  # the group columns that name a row
    ratio: float  # 1.0 at the limit; inf where a row has no value to compare
    inside: bool
    rows_inside: int | None  # None: no row has a limit of its own (rmse: alone)
    rows_used: int
    limit: str  # the limit as a sentence reads it
    source: str
    rmse: float | None = None  # the RMSE over the mean count, where the measure has rmse:
    why_used: tuple[str, ...] = ()
    pairs: pl.DataFrame | None = None  # of counts: link_id, period, road_kind, observed, model
    kind: str = ""  # of its summary: share_of, bins, count, sum, mean, or counts
    table: str | None = None  # whose rows the summary counts; None for counts and Python
    homes_aside: bool = False  # of a survey, worked out from the homes it keeps aside
    # how far the rest of that survey is from those homes, in limits: no model can be expected to come nearer
    apart: float | None = None

    @property
    def group(self) -> str:
        return "used" if self.why_used else "kept aside" if self.homes_aside else "independent"


def compare(
    m: Measure,
    file: Path,
    decl: Declarations,
    board: Board,
    saved: list[Saved],
    source: str | None,
    homes_aside: bool = False,
    rest: Path | None = None,
) -> Compared:
    """file: the measure's CSV (of a survey measure, the one the survey gave just now). source: where it is from.
    homes_aside: the file is of the homes that a survey keeps aside. rest: then the CSV of the others, to be held
    against those homes as a run is."""
    goal = m.goal
    summary, home = _summary(m, file, decl, saved)
    target = _target(m, summary, file)
    # counted before the file is read as this summary's, so that a column the run has not is what is said
    tables = [table_of(m, summary, home, board, run) for run in saved]
    asked = target.rows(summary)
    groups = target.groups(summary, asked.columns)
    models, noises = [], []
    for run, table in zip(saved, tables, strict=True):
        scale = sample_scale(summary, target, run.rate(decl, summary.table) if summary.table else 1.0)
        out = against(summary, target, table, asked, scale=scale)
        models.append(out["model"])
        noises.append(out["noise"])
    mean = pl.DataFrame({f"m{i}": s for i, s in enumerate(models)}).mean_horizontal()
    noise = pl.DataFrame({f"n{i}": s for i, s in enumerate(noises)}).mean_horizontal() / math.sqrt(len(saved))
    out = out.with_columns(model=mean, noise=noise)
    out = out.with_columns(gap=pl.col("model") - pl.col("target"))

    rows, pairs = _rows(out, groups, m.name), None
    if summary.counts is not None:
        pairs = _pairs(file, summary.by, saved, goal.where)
    if m.geh is not None:
        rows = rows.with_columns(geh=_geh(m, file, rows, saved[0].periods, groups, summary))
    else:
        rows = rows.with_columns(geh=pl.lit(None, dtype=pl.Float64))
    rows = rows.with_columns(tolerance=pl.when(pl.col("tolerance").is_finite()).then("tolerance"))
    if m.geh is not None:
        ratio = pl.col("geh") / m.geh
    elif goal.tolerance is not None:
        ratio = pl.col("gap").abs() / pl.col("tolerance")
    else:  # rmse alone: no row has a limit of its own
        ratio = None
    if ratio is None:
        rows = rows.with_columns(ratio=pl.lit(None, dtype=pl.Float64))
    else:  # a row that the run has no value for is outside
        rows = rows.with_columns(ratio=pl.when(pl.col("model").is_null()).then(float("inf")).otherwise(ratio))
    rows = rows.with_columns(inside=pl.when(pl.col("ratio").is_not_null()).then(pl.col("ratio") <= 1 + CLOSE))
    if rest is not None:
        theirs = _rest(m, rest, summary, asked, groups, out["model"])
        rows = rows.with_columns(rest=theirs)
    else:
        rows = rows.with_columns(rest=pl.lit(None, dtype=pl.Float64))
    judged = _judged(m, rows, groups, source or target.source or "", pairs)
    judged.kind, judged.table = summary.kind, summary.table or None
    judged.homes_aside = homes_aside
    if rest is not None:
        judged.apart = _apart(m, rows)
    return judged


def _rest(
    m: Measure, file: Path, summary: Summary, asked: pl.DataFrame, groups: list[str], model: pl.Series
) -> pl.Series:
    """The rest of the survey's value for each row of the kept-aside homes' file. A group that none of them is in has
    none of a count or a share, and no mean."""
    others = _target(m, summary, file).rows(summary)
    text = [pl.col(c).cast(pl.String).fill_null("") for c in groups]
    mine = asked.select(text).with_row_index("__at")
    theirs = others.select(*text, rest=pl.col("target").cast(pl.Float64))
    found = (
        mine.join(theirs, on=groups, how="left", maintain_order="left") if groups else mine.join(theirs, how="cross")
    )
    out = found.sort("__at")["rest"]
    return out if summary.kind == "mean" else out.fill_null(0.0)


def _apart(m: Measure, rows: pl.DataFrame) -> float | None:
    """The ratio that the rest of the survey would have if it were the model."""
    if m.geh is not None:
        return None
    gap = pl.col("rest") - pl.col("observed")
    ratio = None if m.goal.tolerance is None else gap.abs() / pl.col("tolerance")
    other = rows.with_columns(model=pl.col("rest"), gap=gap)
    if ratio is not None:
        other = other.with_columns(ratio=pl.when(pl.col("rest").is_null()).then(float("inf")).otherwise(ratio))
        other = other.with_columns(inside=pl.col("ratio") <= 1 + CLOSE)
    return _judged(m, other, [], "", None).ratio


def _judged(m: Measure, rows: pl.DataFrame, groups: list[str], source: str, pairs: pl.DataFrame | None) -> Compared:
    counted = rows.filter(pl.col("use"))
    if not counted.height:
        raise DataError(f"{m.where}: no row of the file is used, so there is nothing to compare")
    parts, rmse = [], None
    ratios = counted["ratio"]
    if ratios.null_count() < ratios.len():
        worst = np.sort(ratios.to_numpy())
        need = len(worst) if m.at_least is None else math.ceil(m.at_least * len(worst) - CLOSE)
        parts.append(float(worst[max(need, 1) - 1]))
    if m.rmse is not None:
        if counted["model"].null_count():
            rmse = float("inf")
        else:
            square = (counted["gap"].to_numpy() ** 2).mean()
            rmse = float(math.sqrt(square) / counted["observed"].to_numpy().mean())
        parts.append(rmse / m.rmse)
    ratio = max(parts)
    return Compared(
        m,
        rows,
        groups,
        ratio,
        ratio <= 1 + CLOSE,
        None if counted["inside"].null_count() == counted.height else int(counted["inside"].sum()),
        counted.height,
        limit_said(m),
        source,
        rmse,
        pairs=pairs,
    )


def limit_said(m: Measure) -> str:
    parts = []
    if m.geh is not None:
        parts.append(f"GEH {m.geh:g} of hourly vehicles")
    elif m.goal.tolerance is not None:
        tolerance = m.goal.tolerance
        parts.append(f"{tolerance}" if isinstance(tolerance, str) else f"{tolerance:g}")
        parts[-1] = f"tolerance {parts[-1]}"
    if m.at_least is not None:
        parts[-1] += f" for at least {m.at_least:.0%} of rows"
    if m.rmse is not None:
        parts.append(f"RMSE at most {m.rmse:.0%} of the mean count")
    return ", and ".join(parts)


def _summary(m: Measure, file: Path, decl: Declarations, saved: list[Saved]) -> tuple[Summary, str]:
    """The measure's summary, and the package whose output it is (only a Python one is read from it)."""
    goal = m.goal
    if goal.counts is not None:
        if not file.is_file():
            raise SpecError(f"{goal.where}: no file {goal.counts} beside validation.yaml: counts: is a CSV")
        by = road_counts.groups(file, goal.by, goal.where)
        road_counts.check(road_counts.read(file, goal.where), None, saved[0].periods, file, goal.where)
        return Summary(m.name, road_counts.KIND, by=by, counts=file.resolve()), ""
    if goal.summary is not None:
        s = summaries._parse(m.name, goal.summary, f"{goal.where}.summary")
        if s.kind == "python":
            raise SpecError(
                f"{goal.where}.summary: a Python summary goes in models/summaries.yaml, beside its code; name it here"
            )
        if s.table not in decl.entities:
            raise SpecError(f"{goal.where}.summary: from: {s.table!r} is not a table of the project")
        return s, ""
    ran = saved[0].meta.get("packages") or decl.packages
    homes = [p for p in ran if p in decl.packages and m.name in decl.packages[p].summaries]
    if not homes:
        raise SpecError(
            f"{goal.where}: no package of the run has a summary of that name; write it here too, under summary:, such "
            f"as summary: {{from: tours, share_of: tour_mode}}"
        )
    return decl.packages[homes[-1]].summaries[m.name], homes[-1]


def _target(m: Measure, summary: Summary, file: Path) -> Target:
    goal = m.goal
    if goal.counts is None and not file.is_file():
        raise SpecError(f"{goal.where}: no file {goal.file} beside validation.yaml: file: is the CSV to compare with")
    body = {k: getattr(goal, k) for k in ("tolerance", "value", "source", "widen", "warn")}
    if goal.tolerance is None:  # geh or rmse alone: the rows have no tolerance
        found = one_target(m.name, {**body, "tolerance": 1}, file, goal.where)
        return Target(
            m.name, found.file, float("inf"), False, found.source, found.value, goal.where, found.widen, found.warn
        )
    return one_target(m.name, body, file, goal.where)


def table_of(m: Measure, summary: Summary, home: str, board: Board, run: Saved) -> pl.DataFrame:
    """The measure's summary of one saved run."""
    if summary.counts is not None:
        return road_counts.modelled(summary.counts, summary.by, run.volumes, m.where)
    if summary.kind == "python":
        path = Layout(run.folder).summaries(home) / f"{summary.name}.csv"
        if not path.is_file():
            raise DataError(f"{m.where}: the run wrote no summary {summary.name}: run it again")
        return pl.read_csv(path, infer_schema_length=None)
    return board.worked_out(run.name, summary)


def _rows(out: pl.DataFrame, groups: list[str], name: str) -> pl.DataFrame:
    """`against`'s table as a validation has it: a name for each row, and the columns every measure has."""
    bins = groups[-2:] == ["lo", "hi"]
    named = groups[:-2] if bins else groups
    parts = [pl.col(c).cast(pl.String).fill_null("") for c in named]
    if bins:
        parts.append(pl.format("{} to {}", pl.col("lo"), pl.col("hi")))
    label = pl.concat_str(parts, separator=", ") if parts else pl.lit(name)
    columns = {c: pl.lit(None, dtype=pl.Float64).alias(c) for c in ("n", "error", "noise")}
    columns["note"] = pl.lit(None, dtype=pl.String).alias("note")
    out = out.with_columns(v for c, v in columns.items() if c not in out.columns)
    use = pl.Series("use", used(out))
    return out.select(
        *groups,
        label.alias("row"),
        "model",
        pl.col("target").alias("observed"),
        "gap",
        "tolerance",
        "noise",
        "n",
        "error",
        pl.col("note").cast(pl.String),
        use,
    )


def _geh(
    m: Measure, file: Path, rows: pl.DataFrame, periods: dict[str, float], groups: list[str], summary: Summary
) -> pl.Series:
    """The GEH of each row: of the hourly vehicles, over the hours of the periods its counts are of."""
    by = list(summary.by)
    counted = road_counts.used_rows(file, by, m.where).filter("use")
    if counted[road_counts.PERIOD].null_count() or (counted[road_counts.PERIOD] == "day").any():
        raise SpecError(
            f"{m.where}: tolerance: geh compares hourly vehicles, so every count needs a period of the assignment; "
            f"{file.name} has counts of a whole day"
        )
    unknown = sorted(set(counted[road_counts.PERIOD].to_list()) - set(periods))
    if unknown:
        raise SpecError(f"{m.where}: tolerance: geh needs the hours of period {', '.join(unknown)}, which are unknown")
    hours = pl.col(road_counts.PERIOD).replace_strict(periods, return_dtype=pl.Float64)
    once = list(dict.fromkeys([*by, road_counts.PERIOD]))  # a period is one period however many links count in it
    each = counted.select(*once, hours.alias("h")).unique(once)
    each = each.group_by(by, maintain_order=True).agg(pl.col("h").sum()) if by else each.select(pl.col("h").sum())
    keys = each.select(by).with_columns(pl.all().cast(pl.String))
    at = pl.concat([keys, each.select("h")], how="horizontal")
    mine = rows.select(pl.col(c).cast(pl.String) for c in by).with_row_index("__at")
    found = mine.join(at, on=by, how="left", maintain_order="left") if by else mine.join(at, how="cross")
    h = found.sort("__at")["h"]
    flows = rows.select(m_=pl.col("model"), c=pl.col("observed")).with_columns(h=h)
    top, bottom = 2 * (pl.col("m_") - pl.col("c")) ** 2, pl.col("h") * (pl.col("m_") + pl.col("c"))
    return flows.select(geh=pl.when(bottom > 0).then((top / bottom).sqrt()).otherwise(0.0))["geh"]


def _pairs(file: Path, by: tuple[str, ...], saved: list[Saved], where: str) -> pl.DataFrame:
    """Each count that is used beside the vehicles of the run on its link and period, for the report's dot plot and
    sums by period and road kind. A link that is in two sums of `by` is one count."""
    keys = [road_counts.LINK, road_counts.PERIOD]
    every = tuple(dict.fromkeys([*by, *keys]))  # the columns of by:, so that no link is twice in a sum
    counts = road_counts.used_rows(file, list(every), where).filter("use").unique(keys, maintain_order=True)
    kind = pl.col(ROAD_KIND) if ROAD_KIND in counts.columns else pl.lit(None, dtype=pl.String)
    counts = counts.select(*keys, kind.alias(ROAD_KIND), pl.col(road_counts.COUNTED).alias("observed"))
    each = [road_counts.modelled(file, every, run.volumes, where) for run in saved]
    model = pl.DataFrame({f"m{i}": t[road_counts.VALUE] for i, t in enumerate(each)}).mean_horizontal()
    found = each[0].select(keys).with_columns(model=model).unique(keys, maintain_order=True)
    return counts.join(found, on=keys, how="left", maintain_order="left")
