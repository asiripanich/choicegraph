"""What a later step of the run made of the choices of a model, for `choicegraph explain`: a parent's car, say, in the place of the
school bus that the child's own trip had taken. The log keeps what was chosen, and the table of the choosers what the run ended
with (core.saved.current_choices)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import polars as pl

from ..reporting.colour import mark
from ..reporting.text_format import count
from ..world.choice_log import Names
from .current_choices import Held

if TYPE_CHECKING:
    from ..project import Project


@dataclass(frozen=True)
class Ended:
    """The choices that a later step changed."""

    rows: pl.DataFrame  # key, now (the option that the run ended with), weight and by (the steps that may have done it)
    of: float  # how many choices were asked about

    @classmethod
    def read(cls, project: Project, model: str, choices: pl.DataFrame) -> Ended:
        """choices: key, option and weight of choosers of the model, one each."""

        def stored(table: str, name: str) -> pl.Series | None:
            rows = project.view(table, set())
            return rows[name] if name in rows.columns else None

        def chosen(model: str, _: str) -> set[int]:  # what somebody chose in the run is an option for certain
            return set(project.log.choices(model, columns=["option"])["option"].unique())

        held, table = Held(project, stored, chosen), project.log.models[model].chooser
        none = choices.select("key", now="option", weight="weight", by=pl.lit("")).clear()
        of = float(choices["weight"].sum())
        entity = project.declarations.entities.get(table)
        columns = held.columns(model)
        if entity is None or not columns:
            return cls(none, of)
        rows = project.view(table, set())
        rows = rows.select(pl.col(entity.key).alias("key"), *(c for c in columns if c in rows.columns))
        both = choices.select("key", "option", "weight").join(rows, on="key", how="left")
        # far fewer pairs of a choice and what the table holds than choosers
        pairs = both.select(pl.exclude("key", "weight")).unique(maintain_order=True)
        now = [held.holds(model, row["option"], row) for row in pairs.iter_rows(named=True)]
        pairs = pairs.with_columns(now=pl.Series(now, dtype=pl.Int64))
        both = both.join(pairs, on=pairs.columns[:-1], how="left", nulls_equal=True)
        both = both.filter(pl.col("now").is_not_null() & (pl.col("now") != pl.col("option")))
        if not both.height:
            return cls(none, of)
        by = [
            pl.when(pl.lit(True) if chose is None else pl.col("key").is_in(chose.implode())).then(pl.lit(label))
            for label, chose in held.changed_by(model)
        ]
        said = pl.concat_list(by).list.drop_nulls().list.join(" or ") if by else pl.lit("")
        return cls(both.select("key", "now", "weight", by=said), of)

    def of_one(self, key: int) -> tuple[int, str] | None:
        """What the run ended with for a chooser, and the steps that may have changed it; None where none did."""
        mine = self.rows.filter(pl.col("key") == key)
        return (mine["now"][0], mine["by"][0]) if mine.height else None

    def notes(self, names: Names) -> list[str]:
        """What to say of the choices together, where a later step changed some."""
        if not self.rows.height:
            return []
        steps = sorted({step for by in self.rows["by"].unique() if by for step in by.split(" or ")})
        who = "a later step" if len(steps) < 2 else "later steps"
        n, named = float(self.rows["weight"].sum()), f" ({', '.join(steps)})" if steps else ""
        which = f"{count(n)} of these {count(self.of)} choices"
        if self.of == 1:
            which = f"this choice to {mark('strong', names.option(self.rows['now'][0]))}"
        return [f"{who}{named} changed {which} afterwards; the answer is about what the model chose"]
