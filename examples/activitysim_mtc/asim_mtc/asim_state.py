"""Read ActivitySim's pipeline state at a checkpoint (parquet pipeline), for step-level checks."""

from pathlib import Path
import polars as pl


def read(run_dir, table: str, checkpoint: str) -> pl.DataFrame:
    """The table as it stood after `checkpoint` ran."""
    pipe = Path(run_dir) / "pipeline.parquetpipeline"
    cps = pl.read_parquet(pipe / "checkpoints.parquet")
    row = cps.filter(pl.col("checkpoint_name") == checkpoint)
    if row.height == 0:
        raise KeyError(f"no checkpoint {checkpoint}")
    version = row[table][0]
    if not version:
        raise KeyError(f"{table} does not exist at {checkpoint}")
    return pl.read_parquet(pipe / table / f"{version}.parquet")
