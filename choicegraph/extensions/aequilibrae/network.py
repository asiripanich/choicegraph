"""Reading a road network into the links table."""

from __future__ import annotations

from pathlib import Path

import polars as pl

from choicegraph.extend import DataError


def clip_links(df: pl.DataFrame, zones=None, centroids: tuple[int, int] | None = None) -> pl.DataFrame:
    """The links of a run on some of a network's zones: `zones`, the ones it has, and `centroids`,
    the first and last node number that the network keeps for zones (given together). Links to
    the other zones' centroids are left out: no trip ends there, and paths would otherwise cut
    through them."""
    if (zones is None) != (centroids is None):
        raise DataError("read_links: give zones and centroids together")
    if zones is not None and centroids is not None:
        for node in ("from_node", "to_node"):
            other_zone = pl.col(node).is_between(*centroids) & ~pl.col(node).is_in(list(zones))
            df = df.filter(~other_zone)
    return df


def read_links(world, path: str | Path, zones=None, centroids: tuple[int, int] | None = None) -> None:
    """Add a links file (Parquet or CSV, one row per direction of travel) to the links
    table, keeping the columns the project declares.

    A run on some of a network's zones gives `zones`, the ones it has, and `centroids`,
    the first and last node number that the network keeps for zones. Links to the other
    zones' centroids are left out: no trip ends there, and paths would otherwise cut
    through them."""
    path = Path(path)
    df = pl.read_parquet(path) if path.suffix == ".parquet" else pl.read_csv(path, infer_schema_length=None)
    columns = world.decl.entities["links"].columns
    missing = [c for c in columns if c not in df.columns and c != "weight"]
    if missing:
        raise DataError(f"{path}: the links file has no columns {missing}")
    df = clip_links(df, zones, centroids)
    world.add("links", df.select([c for c in df.columns if c in columns]))
