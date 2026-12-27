"""What a process holds after each thing it loads (promised, touched; GB)."""

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from watch import held


def say(what: str) -> None:
    print(f"{what:34s} promised {held(os.getpid())[0] / 1e9:.3f}  touched {held(os.getpid())[1] / 1e9:.3f}", flush=True)


say("python")
import numpy as np

say("numpy")
np.ones((800, 800)) @ np.ones((800, 800))
say("numpy, a product (BLAS)")
import polars as pl

say("polars")
pl.DataFrame({"a": np.arange(5_000_000) % 1000, "b": np.arange(5_000_000.0)}).lazy().group_by("a").agg(
    pl.col("b").sum()
).collect()
say("polars, a group_by of 80 MB")
import numba

say("numba")


@numba.njit(parallel=True)
def f(x):
    s = 0.0
    for i in numba.prange(x.size):
        s += x[i] ** 0.5
    return s


f(np.ones(1000))
say("numba, a compiled parallel loop")

say("choicegraph")

say("scipy.linalg")
