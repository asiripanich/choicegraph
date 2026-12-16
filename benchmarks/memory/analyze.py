"""Print a run's memory inventory by holder and by table.

    python benchmarks/memory/analyze.py OUT "(end)"

OUT is the folder measure.py wrote; the second argument is the step whose inventory to print
("(end)" for the last). bytes counts each buffer once, est is Polars' own estimate, and
bytes_per_hh divides by the households.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import polars as pl


def main() -> None:
    out, step = Path(sys.argv[1]), sys.argv[2]
    pl.Config.set_tbl_rows(60)
    pl.Config.set_tbl_width_chars(200)
    pl.Config.set_fmt_str_lengths(50)
    inv = {}
    for line in (out / "inventory.jsonl").read_text().splitlines():
        j = json.loads(line)
        inv[j["step"]] = j
    df = pl.DataFrame(inv[step]["rows"], infer_schema_length=None)
    households = json.loads((out / "counts.json").read_text())["households"]
    print(f"== {out} {step}: {households} households")
    by_holder = (
        df.group_by("holder")
        .agg(pl.col("bytes").sum(), pl.col("est").sum())
        .sort("bytes", descending=True)
        .with_columns(
            (pl.col("bytes") / households).round(0).alias("bytes_per_hh"), (pl.col("bytes") / 1e6).round(1).alias("MB")
        )
    )
    print(by_holder)
    print("python objects MB", {k: round(v / 1e6, 1) for k, v in inv[step]["python_bytes"].items() if v > 1e5})
    print("inventory total MB", round(float(df["bytes"].sum()) / 1e6, 1))
    by_table = (
        df.group_by("holder", "table")
        .agg(
            pl.col("rows").max(),
            pl.len().alias("cols"),
            (pl.col("bytes").sum() / 1e6).round(1).alias("held_MB"),
            (pl.col("est").sum() / 1e6).round(1).alias("est_MB"),
        )
        .with_columns((pl.col("est_MB") * 1e6 / pl.col("rows")).round(0).alias("est_B_per_row"))
        .sort("est_MB", descending=True)
    )
    print(by_table.head(45))
    by_dtype = (
        df.filter(pl.col("holder").is_in(["world.rows", "world.derived", "world.links"]))
        .with_columns(pl.col("dtype").str.replace(r"\(.*", ""))
        .group_by("holder", "dtype")
        .agg(pl.len(), (pl.col("est").sum() / 1e6).round(1).alias("est_MB"))
        .sort("est_MB", descending=True)
    )
    print(by_dtype)


if __name__ == "__main__":
    main()
