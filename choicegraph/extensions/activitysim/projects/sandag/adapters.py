"""SANDAG ABM3's inputs that are not a file as it stands, one function for one table.

A zone here is one of SANDAG's small zones (MAZs), under its own number; its large zone (TAZ) is a column.

SANDAG's road and transit skims are between large zones, and its walk and bike values
between pairs of small zones near each other. choicegraph.twozone.write_two_zone_store
writes each at its own level, and choicegraph reads them by ActivitySim's rule for two zone systems: the pair's
own value where there is one, else the value between the pair's large zones, else 0 when
the large zones have no skim of that name.
"""

from __future__ import annotations

import polars as pl

from choicegraph.core.inputs import read_input
from choicegraph.twozone import write_two_zone_store


def write_skims(world, table, *, project, data_dir, skim_store, zone_skims, ignore_skims, pair_skims):
    """The land use as it is; and, the first run, the skim store between large zones and between pairs of small ones."""
    data = (project / data_dir).resolve()
    store = project / skim_store
    if not (store / "small" / "manifest.json").exists():
        write_two_zone_store(
            store,
            table["zone_id"].to_numpy(),
            table["TAZ"].to_numpy(),
            sorted(p for pattern in zone_skims for p in data.glob(pattern)),
            {data / name: skims for name, skims in pair_skims.items()},
            ignore=ignore_skims,
        )
    return table


def select_households(world, table, *, project, households):
    """The households a run uses: all (null), the first n by id (a number), or those a CSV or parquet file
    with a household_id column lists."""
    if isinstance(households, str) and not households.isdigit():
        ids = read_input(project / households)
        return table.filter(pl.col("household_id").is_in(ids["household_id"].implode()))
    if households:
        return table.sort("household_id").head(int(households))
    return table


def naics_code(world, table):
    """annotate_persons.csv's naics_code: the original code, with its three letter codes numbered."""
    return table.with_columns(
        naics_code=pl.col("naics2_original_code").replace({"3M": "3000", "4M": "4000", "MIL": "9000"}).cast(pl.Int64)
    )
