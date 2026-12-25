"""What a comparison found: of each model, of each column, and of the whole run."""

from __future__ import annotations

from dataclasses import dataclass, field

import polars as pl

CHOICE_SCHEMA = {
    "table": pl.String,
    "id": pl.Int64,
    "household": pl.Int64,
    "activitysim": pl.String,
    "choicegraph": pl.String,
    "p_activitysim": pl.Float64,  # what our model gives ActivitySim's choice
    "p_choicegraph": pl.Float64,
    "draw": pl.Float64,
    "distance": pl.Float64,  # from the draw to the nearest edge of ActivitySim's choice
    "rounding": pl.Boolean,
    "known_fault": pl.String,  # of ActivitySim's (compare.known)
}


@dataclass
class ModelFound:
    """One ActivitySim step compared."""

    step: str
    models: list[str]  # the project's steps that do its work
    reads: set[str] = field(default_factory=set)  # the project's models whose logsums they read
    choices: int = 0
    differ: pl.DataFrame = field(default_factory=lambda: pl.DataFrame(schema=CHOICE_SCHEMA))
    logsum: float | None = None  # the largest difference from the logsums ActivitySim wrote
    logsums_differ: int = 0
    rows_alone: dict[str, pl.DataFrame] = field(default_factory=dict)  # table -> the rows that one side alone made
    columns: int = 0  # compared after it
    untold: str = ""  # it had choosers, and why their choices could not be compared
    gain: float = 0.0  # how well ActivitySim's random numbers explain its choices

    @property
    def rounding(self) -> int:
        return int(self.differ["rounding"].sum())

    @property
    def faults(self) -> int:
        return self.differ.height - self.rounding

    @property
    def differs(self) -> bool:
        return bool(self.faults or self.logsums_differ or self.rows_alone)

    @property
    def unexplained(self) -> bool:
        """Whether it differs in what no known fault of ActivitySim's explains."""
        ours = self.differ.filter(~pl.col("rounding") & pl.col("known_fault").is_null())
        return bool(ours.height or self.logsums_differ or self.rows_alone)


@dataclass
class ColumnFound:
    """A column that differs: where, how often and in which rows first."""

    step: str  # ActivitySim's step that made it
    table: str
    column: str
    rows: int  # compared
    differ: pl.DataFrame  # key, activitysim, choicegraph, known_fault: every row that differs

    @property
    def known_fault(self) -> str | None:
        """The fault of ActivitySim's that every row that differs comes from, if one does."""
        faults = self.differ["known_fault"].unique()
        return faults[0] if len(faults) == 1 else None


@dataclass
class Comparison:
    """A project held against an ActivitySim run."""

    households: int
    base_seed: int
    models: list[ModelFound] = field(default_factory=list)  # those compared, in ActivitySim's order
    failed: dict[str, str] = field(default_factory=dict)  # ActivitySim's step -> why the project's could not run
    left_out: dict[str, list[str]] = field(default_factory=dict)  # why -> the models not compared
    columns: list[ColumnFound] = field(default_factory=list)  # those that differ
    columns_compared: int = 0
    explained: list[tuple[str, int, pl.DataFrame]] = field(default_factory=list)  # step, chooser, our utilities

    @property
    def differs(self) -> bool:
        return bool(self.failed or self.columns or any(m.differs for m in self.models))

    @property
    def unexplained(self) -> bool:
        """Whether anything differs that no known fault of ActivitySim's explains: something to look into."""
        columns = any(c.differ["known_fault"].null_count() for c in self.columns)
        return bool(self.failed or columns or any(m.unexplained for m in self.models))

    @property
    def other_numbers(self) -> bool:
        """Whether ActivitySim's choices look drawn with random numbers of another base seed: nearly every one differs."""
        return sum(m.gain for m in self.models) < 0
