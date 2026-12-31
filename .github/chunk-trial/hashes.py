"""Hold the choices of two runs against each other without passing on their tables.

python hashes.py make RUN OUT.npz        # for each table and column: its rows' hashes summed in 65,536 groups of rows
python hashes.py compare A.npz B.npz     # columns that differ, and in how many groups
"""

import hashlib
import sys
from pathlib import Path

import numpy as np
import polars as pl

GROUPS = 1 << 16
U = np.uint64


def mix(x: np.ndarray) -> np.ndarray:  # splitmix64
    x = x + U(0x9E3779B97F4A7C15)
    x = (x ^ (x >> U(30))) * U(0xBF58476D1CE4E5B9)
    x = (x ^ (x >> U(27))) * U(0x94D049BB133111EB)
    return x ^ (x >> U(31))


def number(s: pl.Series) -> np.ndarray:
    """A column as 64-bit numbers that are the same on every machine."""
    if s.dtype == pl.String:
        names = s.unique().drop_nulls()
        codes = [int.from_bytes(hashlib.blake2b(n.encode(), digest_size=8).digest(), "little") for n in names]
        s = s.replace_strict(names, pl.Series(codes, dtype=pl.UInt64), default=None, return_dtype=pl.UInt64)
        return s.fill_null(77).to_numpy()
    if s.dtype == pl.Boolean:
        return s.cast(pl.UInt64).fill_null(77).to_numpy()
    return s.cast(pl.Int64).fill_null(-7777777).to_numpy().astype(U)


def make(run: Path, out: str) -> None:
    found: dict[str, np.ndarray] = {}
    for path in sorted((run / "outputs" / "activitysim").glob("final_*.parquet")):
        table, schema = path.stem.removeprefix("final_"), pl.read_parquet_schema(path)
        key_name = next(iter(schema))
        key = pl.read_parquet(path, columns=[key_name])[key_name]
        k = mix(number(key))
        group = (k % U(GROUPS)).astype(np.int64)
        found[f"{table}|rows"] = np.array([len(key)])
        for name, dtype in schema.items():
            if dtype == pl.Null:
                continue
            s = pl.read_parquet(path, columns=[name])[name]
            if dtype.is_float():
                found[f"{table}|{name}|sum"] = np.array([float(s.cast(pl.Float64).sum()), s.null_count()])
                continue
            total = np.zeros(GROUPS, dtype=U)
            np.add.at(total, group, mix(k ^ mix(number(s))))
            found[f"{table}|{name}"] = (total >> U(32)).astype(np.uint32)
        print(table, len(key), flush=True)
    np.savez_compressed(out, **found)


def compare(a_path: str, b_path: str) -> None:
    a, b = np.load(a_path), np.load(b_path)
    same = 0
    print("only in one:", sorted(set(a.files) ^ set(b.files)))
    for name in a.files:
        if name not in b.files:
            continue
        x, y = a[name], b[name]
        if name.endswith("|rows"):
            print(f"{name}: {x[0]:,} and {y[0]:,}")
        elif name.endswith("|sum"):
            if abs(x[0] - y[0]) > 1e-9 * max(1.0, abs(x[0])) or x[1] != y[1]:
                print(f"{name}: {x[0]:.10g} and {y[0]:.10g}; empty {x[1]:.0f} and {y[1]:.0f}")
        elif (x != y).any():
            print(f"{name}: differs in {int((x != y).sum()):,} of {GROUPS:,} groups of rows")
        else:
            same += 1
    print(f"SAME: {same} columns of whole numbers and names are equal in every row")


if __name__ == "__main__":
    make(Path(sys.argv[2]), sys.argv[3]) if sys.argv[1] == "make" else compare(*sys.argv[2:4])
