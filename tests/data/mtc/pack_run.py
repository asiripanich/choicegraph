"""Pack the tables of an ActivitySim run for the tests: python pack_run.py OUTPUT/pipeline.parquetpipeline FOLDER

The same values as ActivitySim wrote, in less than half the bytes: zstd, and without the pandas and Arrow descriptions
that each file holds twice, but for the names of the index columns. Runs in ActivitySim's environment (pyarrow)."""

import json
import sys
from pathlib import Path

import pyarrow.parquet as pq

run, out = map(Path, sys.argv[1:])
for file in run.rglob("*.parquet"):
    table, to = pq.read_table(file), out / file.relative_to(run)
    index = json.loads(table.schema.metadata.get(b"pandas", b"{}")).get("index_columns", [])
    to.parent.mkdir(parents=True, exist_ok=True)
    small = {"compression": "zstd", "compression_level": 19, "write_statistics": False, "store_schema": False}
    with pq.ParquetWriter(to, table.schema, **small) as writer:
        writer.write_table(table)
        writer.add_key_value_metadata({"pandas": json.dumps({"index_columns": index})})
