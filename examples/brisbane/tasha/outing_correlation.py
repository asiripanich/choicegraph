"""How much luck the trips of one outing share: fits `own_luck` of packages/tasha/models/travel.yaml to the survey.

Without a car most people come back the way they went. trip_way knows some of the reasons (age, distance, waiting), and the rest is
luck that both trips share. The error of a way on a trip is  own * (log S + G):  G is a Gumbel of that trip alone, and S is one number
for that way on the whole outing, positive stable with index `own`. Such an error is again a standard Gumbel, so the coefficients of
trip_way hold for every `own`. At 1 the trips share nothing, and towards 0 they all go the same way. The likelihood of the ways of an
outing is their mean over DRAWS of S. Run it from the root of the repository, when trip_way was fitted again:

    uv run python examples/brisbane/tasha/outing_correlation.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import polars as pl

import choicegraph as cg

HERE = Path(__file__).parent
sys.path.append(str(HERE / "packages/tasha"))
import shared_terms

DRAWS = 200  # of the luck that each outing's trips share


def outings() -> tuple[np.ndarray, pl.DataFrame]:
    """The trips of the survey's outings that take nothing from home and have two trips or more: the utilities of their ways, and a table
    with the outing, what kind it is, and which way was taken."""
    of = pl.when("available").then("utility").fill_null(-np.inf)
    found = (
        cg.open(HERE / "survey").model("trip_way").utilities().filter(pl.col("alternative") != "CAR").with_columns(u=of)
    )
    names = found["alternative"].unique(maintain_order=True).to_list()
    u = found["u"].to_numpy().reshape(-1, len(names))
    read = lambda name: pl.read_parquet(HERE / f"survey/inputs/{name}.parquet")
    tours = read("tours").filter(pl.col("takes_seen") == "NOTHING").select("tour_id", kind=shared_terms.kind())
    went = pl.col("way_seen").replace_strict({n: i for i, n in enumerate(names)}, default=None, return_dtype=pl.Int64)
    trips = (
        pl.DataFrame({"trip_id": found["key"].gather_every(len(names))})
        .with_row_index("row")
        .join(read("trips"), on="trip_id")
    )
    trips = trips.join(tours, on="tour_id").with_columns(went=went).sort("tour_id", "trip_id")
    could = np.isfinite(u[trips["row"], trips["went"].fill_null(0)])
    trips = trips.with_columns(could=pl.col("went").is_not_null() & pl.Series(could))
    trips = trips.filter(pl.col("could").all().over("tour_id") & (pl.len().over("tour_id") > 1))
    return u[trips["row"]], trips


def log_likelihood(own: float, u: np.ndarray, went: np.ndarray, first: np.ndarray, uniform: np.ndarray) -> np.ndarray:
    """Of each outing. first: the row where each starts. uniform: (draws, outings, 2 * ways)."""
    of = np.repeat(np.arange(len(first)), np.diff(np.r_[first, len(u)]))
    total = np.empty(uniform.shape[:2])
    for r, draw in enumerate(uniform):
        x = u / own + shared_terms.shared_luck(draw, own)[of]
        total[r] = np.add.reduceat(x[np.arange(len(x)), went] - np.logaddexp.reduce(x, axis=1), first)
    most = total.max(axis=0)
    return most + np.log(np.exp(total - most).mean(axis=0))


def fit(u: np.ndarray, went: np.ndarray, first: np.ndarray) -> tuple[float, float, float]:
    """`own_luck` where the outings are most likely, their log-likelihood there, and with nothing shared."""
    uniform = np.random.default_rng(1).uniform(size=(DRAWS, len(first), 2 * u.shape[1]))
    at = lambda own: log_likelihood(own, u, went, first, uniform).sum()
    best = max(np.arange(0.1, 1.05, 0.1), key=at)
    best = max(best + np.arange(-0.08, 0.09, 0.02), key=at)
    return best, at(best), at(1.0)


if __name__ == "__main__":
    u, trips = outings()
    print("kind       outings  log-likelihood with nothing shared, and at the best own_luck")
    for (kind,), of in trips.with_row_index("at").group_by("kind", maintain_order=True):
        first = np.flatnonzero(np.diff(of["tour_id"].to_numpy(), prepend=-1))
        best, most, alone = fit(u[of["at"]], of["went"].to_numpy(), first)
        print(f"{kind:10} {len(first):7,}  {alone:10,.1f} {most:10,.1f}   {best:.2f}")
