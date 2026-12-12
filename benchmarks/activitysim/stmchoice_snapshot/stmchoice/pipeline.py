"""Orchestration layer: wires steps together. No choice logic lives here.

Each step reads a context, returns its own result table, and the pipeline
attaches the result to a NEW context for later steps. Nothing is edited in
place, so every intermediate state can be checkpointed and inspected.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import polars as pl

from .data import DataContext
from .engine import CompiledModel
from .rng import RandomStreams


@dataclass(frozen=True)
class Step:
    name: str
    model: CompiledModel
    writes: str                      # "table.column" the result is attached to
    how: str = "simulate"            # simulate | eet
    chunk_size: int | None = None

    @property
    def reads(self) -> set[str]:
        return {str(r) for r in self.model.spec.requires()}


def run_pipeline(steps: list[Step], ctx: DataContext, streams: RandomStreams,
                 checkpoint_dir: str | Path | None = None) -> tuple[DataContext, dict[str, pl.DataFrame]]:
    results: dict[str, pl.DataFrame] = {}
    for step in steps:
        table, column = step.writes.split(".")
        id_col = ctx.id_column(table)
        method = "eet" if step.how == "eet" else "monte_carlo"
        out = step.model.simulate(ctx, streams, step.chunk_size, method).rename({step.model.spec.name: column})
        results[step.name] = out
        if checkpoint_dir:
            Path(checkpoint_dir).mkdir(parents=True, exist_ok=True)
            out.write_parquet(Path(checkpoint_dir) / f"{step.name}.parquet")
        base = ctx.table(table)
        merged = base.join(out.rename({column: "_new"}), on=id_col, how="left", maintain_order="left")
        if column in base.columns:       # filtered-out rows keep their old value
            merged = merged.with_columns(pl.coalesce("_new", column).alias(column)).drop("_new")
        else:
            merged = merged.rename({"_new": column})
        ctx = ctx.with_table(table, merged)
    return ctx, results
