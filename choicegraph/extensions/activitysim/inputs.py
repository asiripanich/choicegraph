"""Input reader for ActivitySim's alternatives files.

Every alternatives file a project uses (tour departure and duration, the tour and stop
frequency counts, school escorting's bundles, vehicle types) becomes a table of the same
name, declared in entities.yaml, so specs and steps read alternatives one way:
`alternatives_from: <table>` in a spec, or `counts: <table>` in a generation step.
A project's input adapter names the files in project.yaml:

    options:
      alternatives:          # table: file, paths from the project folder
        tdd_alts: packages/activitysim/models/tour_departure_and_duration_alternatives.csv
        mtf_alts: packages/activitysim/models/mandatory_tour_frequency_alternatives.csv

and calls read_alternatives(world, root, alternatives). A table takes its key from
the file's column of that name when the file has one (school escorting's Alt); otherwise
its rows are numbered from 0 in file order (ActivitySim's tdd and alternative numbers).
A file's own `alt` labels (work1, 0out_1in) stay as the table's alt column.
"""

from __future__ import annotations

from pathlib import Path

import polars as pl

from ...spec import SpecError


def read_table(folder: Path, name: str, **csv_options) -> pl.DataFrame:
    """`name`.parquet in `folder` when it is there, else `name`.csv (read with `csv_options`)."""
    parquet = Path(folder) / f"{name}.parquet"
    if parquet.exists():
        return pl.read_parquet(parquet)
    return pl.read_csv(Path(folder) / f"{name}.csv", **csv_options)


def read_alternatives(world, root: Path, files: dict[str, str]) -> None:
    """Each alternatives file into the table it names, keeping the table's declared columns."""
    for name, rel in files.items():
        entity = world.decl.entities.get(name)
        if entity is None:
            raise SpecError(f"alternatives: {name} is not a table entities.yaml declares")
        df = pl.read_csv(Path(root) / rel, comment_prefix="#")
        if entity.key not in df.columns:
            df = df.with_row_index(entity.key)
        df = df.with_columns(pl.col(entity.key).cast(pl.Int64))
        missing = [a for a in entity.attrs if a not in df.columns]
        if missing:
            raise SpecError(f"alternatives: {rel} lacks {name}'s columns {missing}")
        world.add(name, df.select(entity.key, *entity.attrs))
