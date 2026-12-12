"""Step-level check: choicegraph probabilities on ActivitySim's own choosers vs ActivitySim's choices.

Expected count of each alternative = sum of choicegraph probabilities. ActivitySim's
count is one Monte Carlo draw from (what should be) the same probabilities, so the
difference should be within sampling noise: sd = sqrt(sum p (1 - p)). |z| > 3 flags
a real difference in the spec or the data.
"""

import numpy as np
import polars as pl


def compare(P: np.ndarray, alts, actual, label="") -> pl.DataFrame:
    actual = np.asarray(actual)
    rows = []
    for j, a in enumerate(alts):
        p = P[:, j]
        exp, sd = p.sum(), np.sqrt((p * (1 - p)).sum())
        obs = int((actual == a).sum())
        rows.append(
            (
                label,
                str(a),
                round(float(exp), 1),
                obs,
                round(float(sd), 1),
                round(float((obs - exp) / sd), 2) if sd > 0 else 0.0,
            )
        )
    return pl.DataFrame(rows, schema=["step", "alt", "expected", "asim", "sd", "z"], orient="row")


def pooled(frames: list[pl.DataFrame]) -> pl.DataFrame:
    """Pool several seeds: sums of expected and observed, combined sd."""
    df = pl.concat(frames)
    return (
        df.group_by("step", "alt", maintain_order=True)
        .agg(pl.col("expected").sum(), pl.col("asim").sum(), (pl.col("sd") ** 2).sum().sqrt().alias("sd"))
        .with_columns(
            z=((pl.col("asim") - pl.col("expected")) / pl.col("sd")).round(2),
            share_stm=(pl.col("expected") / pl.col("expected").sum().over("step")).round(4),
            share_asim=(pl.col("asim") / pl.col("asim").sum().over("step")).round(4),
        )
    )
