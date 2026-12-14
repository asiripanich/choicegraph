"""The choice log: one record of every choice every model made.

Each row says who chose (chooser entity and key), in which model, run and
year, which option, with what probability, the chooser's logsum and the
weight the row carries. Micro runs log one row per chooser with the drawn
option; fractional runs log one row per chooser and option with weight x
probability, so they store probabilities instead of draws.

Columns such as tours.tour_mode are views of the log, not stored columns, so
explain, calibration and appraisal read one source:

    log.view("tour_mode", year=2026)          # key, tour_mode, prob
    log.where(model="firm_location", year=2031, chosen_zone=412).explain()

Options are stored as integers: the alternative's entity key when the
alternatives are entities (buildings, zones), otherwise the position of a
named alternative, decoded through the model's labels. Why each option was
chosen is kept as reasons: for each term of the utility, its value at the
chosen option minus its probability-weighted mean over all options.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from .matrices import DEMAND_SCHEMA

if TYPE_CHECKING:
    from .matrices import OdMatrices
    from .store import World

_WHOLE = re.compile(r"-?\d+")

SCHEMA = {
    "run": pl.String,
    "year": pl.Int32,
    "model": pl.String,
    "chooser": pl.String,
    "key": pl.Int64,
    "option": pl.Int64,
    "prob": pl.Float64,
    "logsum": pl.Float64,
    "weight": pl.Float64,
}
SKIMS_SCHEMA = {
    "run": pl.String,
    "year": pl.Int32,
    "model": pl.String,
    "skims_year": pl.Int32,  # the catalog entry the year read (null: the entry for every year)
    "store": pl.String,  # the store folder, or "in memory"
    "digest": pl.String,  # the store's manifest digest (null in memory)
    "version": pl.String,  # the skim version written during the run and laid over the store (null: none)
    "version_digest": pl.String,
    "iteration": pl.Int32,  # the version's iteration (1, 2, ... in a demand-supply loop)
}
LOOP_SCHEMA = {  # one row per loop iteration; numbers a step reports (gap, vehicle_hours) add columns
    "run": pl.String,
    "year": pl.Int32,
    "loop": pl.String,
    "iteration": pl.Int32,
    "demand_change": pl.Float64,  # sum |trips - previous average| / previous average's trips (null on the first)
    "trips": pl.Float64,  # the averaged matrices' total after the iteration
    "skim_change": pl.Float64,  # the largest change in any skim cell a step wrote (null: none written)
    "converged": pl.Boolean,  # demand_change fell under until: on this iteration
}
LOOP_COLUMNS = frozenset(LOOP_SCHEMA)
REASON_SCHEMA = {
    "run": pl.String,
    "year": pl.Int32,
    "model": pl.String,
    "key": pl.Int64,
    "option": pl.Int64,
    "term": pl.String,
    "value": pl.Float64,
}


@dataclass
class ModelInfo:
    chooser: str
    labels: list[str] | None = None  # named alternatives, decoded from option positions
    alternatives: str | None = None  # entity whose keys the options are
    kind: str = "micro"  # micro | fractional


@dataclass
class ChoiceLog:
    world: World | None = None  # set by the project, for chosen_<attr> filters
    models: dict[str, ModelInfo] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._parts: list[pl.DataFrame] = []
        self._reasons: list[pl.DataFrame] = []
        self._frame: pl.DataFrame | None = None
        self._reason_frame: pl.DataFrame | None = None
        self._skims: dict[tuple[str, int, str], dict] = {}  # (run, year, model) -> skims read
        self._loops: dict[tuple[str, int, str], list[dict]] = {}  # (run, year, loop) -> a row per iteration
        self._demand: dict[tuple[str, int, str], pl.DataFrame] = {}  # (run, year, name) -> a loop's final matrices

    # ---------------------------------------------------------------- writes
    def record(
        self,
        *,
        run: str,
        year: int,
        model: str,
        chooser: str,
        keys,
        options,
        prob,
        logsum,
        weight,
        labels=None,
        alternatives: str | None = None,
        kind: str = "micro",
        reasons: pl.DataFrame | None = None,
    ) -> None:
        info = ModelInfo(chooser, list(labels) if labels is not None else None, alternatives, kind)
        have = self.models.get(model)
        if have is not None and (have.labels, have.alternatives, have.chooser) != (
            info.labels,
            info.alternatives,
            info.chooser,
        ):
            raise ValueError(f"model {model!r} is logged with different options or chooser than before")
        self.models[model] = info
        n = len(keys)
        part = pl.DataFrame(
            {
                "run": np.full(n, run, dtype=object).astype(str),
                "year": np.full(n, year, np.int32),
                "model": np.full(n, model, dtype=object).astype(str),
                "chooser": np.full(n, chooser, dtype=object).astype(str),
                "key": np.asarray(keys, np.int64),
                "option": np.asarray(options, np.int64),
                "prob": np.asarray(prob, float),
                "logsum": np.asarray(logsum, float),
                "weight": np.asarray(weight, float),
            },
            schema=SCHEMA,
        )
        # replace an earlier record of the same run, year and model (a re-run)
        self._parts = (
            [
                p
                for p in self._parts
                if not (p.height and p["run"][0] == run and p["year"][0] == year and p["model"][0] == model)
            ]
            if self._parts
            else []
        )
        self._parts.append(part)
        self._reasons = [
            r
            for r in self._reasons
            if not (r.height and r["run"][0] == run and r["year"][0] == year and r["model"][0] == model)
        ]
        if reasons is not None and reasons.height:
            self._reasons.append(
                reasons.with_columns(
                    pl.lit(run).alias("run"), pl.lit(year, pl.Int32).alias("year"), pl.lit(model).alias("model")
                )
                .select(list(REASON_SCHEMA))
                .cast(REASON_SCHEMA)  # type: ignore[arg-type]  # polars stub: invariant Mapping key union
            )
        used = self.world.skim_catalog.record(year) if self.world is not None else None
        self._skims.pop((run, year, model), None)
        if used is not None:
            self._skims[(run, year, model)] = used
        self._frame = self._reason_frame = None

    def record_loop(self, *, run: str, year: int, loop: str, iteration: int, reported: dict, **row) -> None:
        """One iteration of a loop: a re-run of the year starts the loop's rows afresh."""
        rows = [] if iteration == 1 else self._loops.get((run, year, loop), [])
        self._loops[(run, year, loop)] = [
            *rows,
            {"run": run, "year": year, "loop": loop, "iteration": iteration, **row, **reported},
        ]

    def record_demand(self, run: str, year: int, matrices: "OdMatrices") -> None:
        """A loop's final averaged matrices: the demand its last assignment saw."""
        df = matrices.frame().with_columns(
            pl.lit(run).alias("run"), pl.lit(year, pl.Int32).alias("year"), pl.lit(matrices.name).alias("name")
        )
        self._demand[(run, year, matrices.name)] = df.select(list(DEMAND_SCHEMA))

    # ---------------------------------------------------------------- reads
    @property
    def loops(self) -> pl.DataFrame:
        """Each loop iteration: demand change, total trips, the largest skim change and any
        numbers its steps reported (step.report), so a modeller sees whether it settled."""
        parts = [pl.DataFrame(rows).cast({k: v for k, v in LOOP_SCHEMA.items()}) for rows in self._loops.values()]
        frame = pl.concat([pl.DataFrame(schema=LOOP_SCHEMA), *parts], how="diagonal_relaxed")
        return frame

    @property
    def demand(self) -> pl.DataFrame:
        """The final averaged matrices of each loop, by year: name, class, period,
        origin, destination, trips (cells with trips only)."""
        return pl.concat([pl.DataFrame(schema=DEMAND_SCHEMA), *self._demand.values()])

    @property
    def skims(self) -> pl.DataFrame:
        """The skims each model read in each run and year: the catalog year, the store
        and its digest, so any result traces back to the exact skims it used."""
        rows = [{"run": r, "year": y, "model": m, **v} for (r, y, m), v in self._skims.items()]
        return pl.DataFrame(rows, schema=SKIMS_SCHEMA)

    @property
    def frame(self) -> pl.DataFrame:
        if self._frame is None:
            self._frame = pl.concat(self._parts) if self._parts else pl.DataFrame(schema=SCHEMA)
        return self._frame

    @property
    def reasons(self) -> pl.DataFrame:
        if self._reason_frame is None:
            self._reason_frame = pl.concat(self._reasons) if self._reasons else pl.DataFrame(schema=REASON_SCHEMA)
        return self._reason_frame

    def labelled(self, df: pl.DataFrame) -> pl.DataFrame:
        """Add `label`: the alternative's name, or its entity key as text."""
        parts = []
        for model, sub in df.partition_by("model", as_dict=True, maintain_order=True).items():
            info = self.models[model[0]]
            if info.labels is not None:
                sub = sub.with_columns(pl.Series("label", info.labels, pl.String).gather(sub["option"]))
            else:
                sub = sub.with_columns(pl.col("option").cast(pl.String).alias("label"))
            parts.append(sub)
        return pl.concat(parts) if parts else df.with_columns(label=pl.lit(None, pl.String))

    def view(
        self, model: str, year: int | None = None, run: str | None = None, name: str | None = None
    ) -> pl.DataFrame:
        """A model's choices as a column: key, <name>, prob (and weight for fractional runs).

        Alternatives named by whole numbers (alternatives: [0, 1, 2, 3, 4]) give
        a whole-number column, so later specs can count and compare with it.
        Micro runs give one row per chooser. Fractional runs give one row per
        chooser and option, the weight being the chooser's weight x probability.
        """
        info = self.models.get(model)
        if info is None:
            raise KeyError(f"model {model!r} has no choices in the log")
        df = self.frame.filter(pl.col("model") == model)
        if year is not None:
            df = df.filter(pl.col("year") == year)
        if run is not None:
            df = df.filter(pl.col("run") == run)
        runs = df["run"].unique()
        if len(runs) > 1:
            raise ValueError(f"model {model!r} has choices from several runs {runs.to_list()}; pass run=")
        years = df["year"].unique()
        if len(years) > 1:
            raise ValueError(f"model {model!r} has choices in several years; pass year=")
        df = self.labelled(df)
        name = name or model
        value = pl.col("label") if info.labels is not None else pl.col("option")
        if info.labels is not None and all(_WHOLE.fullmatch(lab) for lab in info.labels):
            value = value.cast(pl.Int64)  # alternatives: [0, 1, 2] make a number column
        cols = ["key", value.alias(name), "prob"] + (["weight"] if info.kind == "fractional" else [])
        return df.select(cols)

    def where(self, **filters) -> "LogQuery":
        return LogQuery(self, self.frame, {}).where(**filters)

    # ---------------------------------------------------------------- storage
    def save(self, folder: str | Path) -> None:
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        self.frame.write_parquet(folder / "choices.parquet")
        self.reasons.write_parquet(folder / "reasons.parquet")
        (folder / "models.json").write_text(json.dumps({k: asdict(v) for k, v in self.models.items()}, indent=1))
        self.skims.write_parquet(folder / "skims.parquet")
        self.loops.write_parquet(folder / "loops.parquet")
        self.demand.write_parquet(folder / "demand.parquet")

    @classmethod
    def load(cls, folder: str | Path) -> "ChoiceLog":
        folder = Path(folder)
        log = cls(models={k: ModelInfo(**v) for k, v in json.loads((folder / "models.json").read_text()).items()})
        log._parts = [pl.read_parquet(folder / "choices.parquet")]
        r = pl.read_parquet(folder / "reasons.parquet")
        log._reasons = [r] if r.height else []
        for row in pl.read_parquet(folder / "skims.parquet").iter_rows(named=True):
            log._skims[(row.pop("run"), row.pop("year"), row.pop("model"))] = row
        for (run, year, loop), rows in pl.read_parquet(folder / "loops.parquet").group_by(
            "run", "year", "loop", maintain_order=True
        ):
            log._loops[(str(run), int(year), str(loop))] = rows.to_dicts()
        for (run, year, name), rows in pl.read_parquet(folder / "demand.parquet").group_by(
            "run", "year", "name", maintain_order=True
        ):
            log._demand[(str(run), int(year), str(name))] = rows
        return log


@dataclass
class Explanation:
    text: str
    terms: pl.DataFrame  # term, mean contribution toward the chosen options
    count: float

    def __str__(self) -> str:
        return self.text

    __repr__ = __str__


class LogQuery:
    """A filtered piece of the log. Filters on log columns (model, year, run,
    key, option), on the option's label (option="bus"), or on an attribute of
    the chosen alternative entity as of the year (chosen_zone=412)."""

    def __init__(self, log: ChoiceLog, frame: pl.DataFrame, filters: dict):
        self.log, self.frame, self.filters = log, frame, filters

    def where(self, **filters) -> "LogQuery":
        df = self.frame
        for k, v in filters.items():
            if k in ("model", "run", "chooser", "key", "year"):
                df = df.filter(pl.col(k) == v)
            elif k == "option":
                df = self.log.labelled(df).filter(pl.col("label") == str(v)).drop("label")
            elif k.startswith("chosen_"):
                df = self._chosen(df, k[len("chosen_") :], v)
            else:
                raise KeyError(f"unknown filter {k!r}; use model, year, run, key, option or chosen_<attribute>")
        return LogQuery(self.log, df, {**self.filters, **filters})

    def _chosen(self, df: pl.DataFrame, attr: str, value) -> pl.DataFrame:
        world = self.log.world
        if world is None:
            raise ValueError("chosen_<attribute> filters need the world; open the project instead of the log alone")
        keep = []
        for (model, year), sub in df.partition_by(["model", "year"], as_dict=True, maintain_order=True).items():
            info = self.log.models[model]
            if info.alternatives is None:
                raise ValueError(f"{model}: options are named alternatives, so chosen_{attr} does not apply")
            t = world.snapshot(int(year)).table(info.alternatives)
            key = world.decl.entities[info.alternatives].key
            if attr not in t.columns:
                raise KeyError(f"{info.alternatives} has no attribute {attr!r}")
            ok = t.filter(pl.col(attr) == value)[key].implode()
            keep.append(sub.filter(pl.col("option").is_in(ok)))
        return pl.concat(keep) if keep else df.head(0)

    # ---------------------------------------------------------------- summaries
    def count(self) -> float:
        """Weighted number of choices (in a fractional run, expected choices)."""
        return float(self.frame["weight"].sum())

    def shares(self) -> pl.DataFrame:
        df = self.log.labelled(self.frame)
        return (
            df.group_by("model", "label")
            .agg(pl.col("weight").sum())
            .with_columns((pl.col("weight") / pl.col("weight").sum().over("model")).alias("share"))
            .sort("model", "weight", descending=[False, True])
        )

    def explain(self, top: int = 2) -> Explanation:
        """Why these choices were made: each utility term's mean pull toward the
        chosen option (its value there minus its expected value over all
        options), weighted by the rows' weights."""
        df = self.frame
        n = self.count()
        reasons = self.log.reasons.join(
            df.select("run", "year", "model", "key", "option", "weight"),
            on=["run", "year", "model", "key", "option"],
            how="inner",
        )
        if reasons.height:
            terms = (
                reasons.group_by("term")
                .agg(((pl.col("value") * pl.col("weight")).sum() / pl.col("weight").sum()).alias("mean"))
                .sort(pl.col("mean").abs(), descending=True)
            )
        else:
            terms = pl.DataFrame(schema={"term": pl.String, "mean": pl.Float64})
        explained = reasons.select("run", "year", "model", "key", "option").unique()
        models = df["model"].unique().to_list()
        chooser = self.log.models[models[0]].chooser if len(models) == 1 else "choosers"
        what = self._describe()
        count = f"{n:,.0f}" if abs(n - round(n)) < 1e-9 else f"{n:,.1f}"
        text = f"{count} {chooser} chose {what}" if what else f"{count} {chooser} made the {', '.join(models)} choice"
        if terms.height:
            text += "; top reasons: " + ", ".join(f"{t} {v:+.1f}" for t, v in terms.head(top).iter_rows())
            if explained.height < df.height:  # log: reasons: kept a sample or chosen households
                text += f" (from the {explained.height:,} of {df.height:,} choices whose reasons were kept)"
        elif n:
            text += " (no reasons were kept for these choices; see log: reasons: in project.yaml)"
        return Explanation(text, terms, n)

    def _describe(self) -> str:
        parts = []
        for k, v in self.filters.items():
            if k.startswith("chosen_"):
                parts.append(f"{k[len('chosen_') :]} {v}")
            elif k == "option":
                parts.append(str(v))
        return " and ".join(parts)
