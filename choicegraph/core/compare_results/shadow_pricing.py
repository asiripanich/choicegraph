"""The shadow pricing of one model in several runs, side by side, from their saved files alone, as plain values for JSON:

panel              the model
among              what it chooses among: zones
segments           what sets the segments apart, by group: a list of {value, label} each; empty where everyone competes for the same places
column             the column that the segments are of, TABLE.COLUMN; None where there is none, or no run has its tables
seeded             the runs of several seeds, which are shown by their first
at, of             each place that had a target in one of the runs, or was chosen: its number, and its group of `segments`
runs               a run each, in the order they were asked for:
  method, balance  as its specification has them: expected; match, or ceiling, where a target is a cap
  settled          whether the last round met the method's own test
  kept             whether it took the prices of another run as they were
  rounds           how many it took
  off              the places that were off after each round, as the method counts them, and `off_of`, out of how many; empty where
                   the run kept no log. Those of the last pass of a loop
  target, chose    for each place: how many it should have got and how many chose it
  low, high        its price, of its segments the lowest and the highest; None where it is closed. Of ctramp they are what the size
                   of a place is multiplied by, and else what is added to its utility
without            run -> why it has none
furthest           the rows of `at` that are furthest from their target in any of the runs, the furthest first

Segments with the same targets compete for the same places, so they count together (as in core.saved.odd_results.crowded_share), and
each other group has its own line for a place. The simulation method compares shares, so its targets are scaled here to those who chose.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import numpy as np
import polars as pl

from ...spec import ChoiceModel
from ..result_tables.choice_sets import step_of
from ..result_tables.index import Index
from ..saved.results import Results
from ..world.run_folder_layout import Layout

CLOSED = -999.0  # the price at which the simulation method closes a place
FURTHEST = 10


def file_of(run: Results, panel: str) -> Path:
    return Layout(run.folder).shadow / f"{panel.rpartition('.')[2]}.parquet"


def has(run: Results, panel: str) -> bool:
    return file_of(run, panel).is_file()


@dataclass(frozen=True)
class Priced:
    """What one run saved of a model."""

    run: Results
    table: pl.DataFrame
    rounds: pl.DataFrame  # no rows: the run kept no log

    @classmethod
    def read(cls, run: Results, panel: str) -> Priced:
        path = file_of(run, panel)
        log = Layout(run.folder).log / "shadow_rounds.parquet"
        rounds = pl.read_parquet(log) if log.is_file() else pl.DataFrame(schema={"model": pl.String})
        rounds = rounds.filter(pl.col("model") == path.stem)
        if rounds.height:
            rounds = rounds.filter(pl.col("iteration") == pl.col("iteration").max()).sort("round")
        return cls(run, pl.read_parquet(path), rounds)

    @cached_property
    def segments(self) -> list[str]:
        return self.table["segment"].unique(maintain_order=True).to_list()

    @cached_property
    def zones(self) -> np.ndarray:
        return self.table["zone"].unique(maintain_order=True).to_numpy()

    def by_segment(self, column: str) -> np.ndarray:
        """(segments, zones), as every method saves them: one segment after the other, each with every zone."""
        return self.table[column].to_numpy().astype(float).reshape(len(self.segments), len(self.zones))

    @property
    def method(self) -> str:
        return str(self.table["method"][0])

    @property
    def balance(self) -> str:
        return str(self.table["balance"][0])

    def alike(self) -> dict[str, bytes]:
        """Each segment -> what its targets are, the same for those that compete for the same places."""
        target, cap = self.by_segment("target"), self.balance == "ceiling"
        whole = np.ones(len(target)) if cap else np.where((total := target.sum(axis=1)) > 0, total, 1.0)
        return {s: np.round(row / n, 9).tobytes() for s, row, n in zip(self.segments, target, whole, strict=True)}

    def off_of(self) -> int:
        """Out of how many its rounds count those that are off: the simulation method counts a zone once, the expected one once for each
        group, and the others once for each segment."""
        target = self.by_segment("target")
        if self.method == "simulation":
            return int((target.max(axis=0, initial=0.0) > 0).sum())
        if self.method != "expected":
            return int((target > 0).sum())
        rows = {mark: i for i, mark in enumerate(self.alike().values())}
        return int((target[sorted(rows.values())] > 0).sum())

    def said(self, groups: Sequence[Sequence[str]]) -> tuple[dict, pl.DataFrame]:
        """What the run has of its own, and a row for each place of each group."""
        target, chose, price = (self.by_segment(c) for c in ("target", "modelled", "value"))
        price = np.where(np.isfinite(price) & (price != CLOSED), price, np.nan)
        parts = []
        for g, group in enumerate(groups):
            rows = [i for i, s in enumerate(self.segments) if s in group]
            if not rows:
                continue
            held = chose[rows].sum(axis=0)
            if self.method == "simulation":
                whole = target[rows[0]].sum()
                aim = target[rows[0]] / whole * held.sum() if whole > 0 else np.zeros_like(held)
            else:
                aim = target[rows[0]] if self.balance == "ceiling" else target[rows].sum(axis=0)
            its = price[rows]
            shut = np.isnan(its).all(axis=0)
            low = np.where(shut, np.nan, np.where(np.isnan(its), np.inf, its).min(axis=0))
            high = np.where(shut, np.nan, np.where(np.isnan(its), -np.inf, its).max(axis=0))
            columns = {"target": aim, "chose": held, "low": low, "high": high}
            parts.append(pl.DataFrame({"at": self.zones, "of": np.full(len(held), g), **columns}))
        off = self.rounds["zones_off"].to_list() if self.rounds.height else []
        last = self.table.row(0, named=True)
        about = {
            "method": self.method,
            "balance": self.balance,
            "settled": bool(last["converged"]),
            "kept": bool(self.run.meta.get("kept_prices")),
            "rounds": int(last["iterations"]),
            "off": off,
            "off_of": self.off_of(),
        }
        return about, pl.concat(parts)


def side_by_side(panel: str, runs: Mapping[str, Results], without: Mapping[str, str]) -> dict:
    """runs: those that are asked for, by name. without: those that can't have any, with why."""
    found = {name: Priced.read(run, panel) for name, run in runs.items() if has(run, panel)}
    without = {**without, **{name: "it has no shadow prices of this model" for name in runs if name not in found}}
    groups = _groups(list(found.values()))
    said = {name: priced.said(groups) for name, priced in found.items()}
    every = pl.concat([rows.select("at", "of", "target", "chose") for _, rows in said.values()])
    places = (
        every.filter((pl.col("target") > 0) | (pl.col("chose") > 0))
        .select("at", "of")
        .unique()
        .sort("of", "at", maintain_order=True)
    )
    out, gap = {}, np.zeros(places.height)
    for name, (about, rows) in said.items():
        its = places.join(rows, on=["at", "of"], how="left", maintain_order="left")
        target, chose = (its[c].fill_null(0.0).to_numpy() for c in ("target", "chose"))
        beyond = chose - target
        gap = np.maximum(gap, np.maximum(beyond, 0) if about["balance"] == "ceiling" else np.abs(beyond))
        numbers = {"target": _plain(target, 2), "chose": _plain(chose, 2)}
        out[name] = {**about, **numbers, **{c: _plain(its[c].to_numpy(), 3) for c in ("low", "high")}}
    furthest = [int(k) for k in np.argsort(-gap, kind="stable")[:FURTHEST] if gap[k] > 0]
    return {
        "panel": panel,
        "at": places["at"].to_list(),
        "of": places["of"].to_list(),
        "segments": groups if len(groups) > 1 else [],
        "runs": out,
        "without": without,
        "furthest": furthest,
    }


def about(index: Index, panel: str) -> tuple[dict, dict[str, str]]:
    """`among` and `column`, as the run's own project has them, and what each segment stands for, where it says."""
    shown = index.shown.shown.get(panel)
    model = step_of(index.decl, shown).load() if shown is not None and shown.step is not None else None
    if shown is None or not isinstance(model, ChoiceModel) or model.shadow_pricing is None:
        return {"among": "zones", "column": None}, {}
    among, by = model.alternatives_from or "zones", model.shadow_pricing.segment
    if by is None or by.ns != "chooser" or shown.entity is None:
        return {"among": among, "column": None}, {}
    says = {str(value): text for value, text in index.meaning(shown.entity, by.name).items()}
    return {"among": among, "column": f"{shown.entity}.{by.name}"}, says


def _groups(found: Sequence[Priced]) -> list[list[str]]:
    """The segments that compete for the same places in every run."""
    marks = [priced.alike() for priced in found]
    out: dict[tuple, list[str]] = {}
    for segment in dict.fromkeys(s for priced in found for s in priced.segments):
        out.setdefault(tuple(its.get(segment) for its in marks), []).append(segment)
    return list(out.values())


def _plain(values: np.ndarray, digits: int) -> list[float | None]:
    return [None if x is None or not np.isfinite(x) else round(float(x), digits) for x in values.astype(float)]
