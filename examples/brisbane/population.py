"""The region's households and people: those of the survey, repeated until each zone adds up to what the census says of it.

Nobody in them is a real person at a real address. The Bureau of Statistics publishes sums and no answers, so someone has to be put
together, and what is real is what they add up to in each zone (census.py):

- people by age, in ten groups,
- how many of them work, and how many study,
- households of one, two and so on up to six or more people,
- homes where one parent lives with children under 15. The survey hears from few of these: it has 7 in 100 homes with children, and the
  census 17.

Everything else about a household (who in it works, in what industry, how many bicycles it has) comes along with the household that the
survey asked. How many cars it has is for the models to say, and the census can then tell whether they are right (check.py)."""

from __future__ import annotations

import census
import numpy as np
import polars as pl

KNOWN = [*census.PEOPLE, "workers", "students", "one_parent", *census.HOMES]  # what is known of each zone
NEAREST, CLOSE = (
    1000,
    100,
)  # how many of the survey's households may stand in a zone, and which one of them counts as near
LOOSE = 0.01  # how closely a zone has to meet a number: about this share of it, as the census itself changes small ones a little
ROUNDS = 100  # at most


def members(homes: pl.DataFrame, people: pl.DataFrame) -> pl.DataFrame:
    """What each household counts for in each of KNOWN."""
    age, ends = pl.col("age"), [*census.AGES[1:], 200]
    who = people.group_by("household_id").agg(
        *(
            age.is_between(a, b, closed="left").sum().alias(p)
            for p, a, b in zip(census.PEOPLE, census.AGES, ends, strict=True)
        ),
        workers=(pl.col("pemploy") <= 2).sum(),
        students=(pl.col("ptype") == 3).sum(),
        one_parent=(((age >= 15).sum() == 1) & (pl.len() > 1)).cast(pl.Int64),
    )
    size = pl.col("hhsize").clip(1, len(census.HOMES))
    sizes = ((size == n).cast(pl.Int64).alias(h) for n, h in enumerate(census.HOMES, 1))
    return homes.join(who, on="household_id").with_columns(sizes)


def solve(weight: np.ndarray, who: np.ndarray, total: np.ndarray) -> np.ndarray:
    """The weights nearest to `weight` (zone, household) with which each zone adds up to its `total` (zone, kind).

    `who` (zone, household, kind) is what a household counts for. A weight changes by one factor for each kind and zone, which Newton's
    method finds. The more a factor has to do, the further it may leave its total, by LOOSE: so there is always an answer."""
    change, slack = np.zeros(total.shape), LOOSE * total + 0.1
    each = np.arange(total.shape[1])
    for _ in range(ROUNDS):
        w = weight * np.exp(np.clip((who @ change[..., None])[..., 0], -30, 30))
        off = total - (w[:, None] @ who)[:, 0] - slack * change
        if np.abs(off).max() < 0.01:
            return w
        a = np.swapaxes(who * w[..., None], 1, 2) @ who
        a[:, each, each] += slack
        step = np.linalg.solve(a, off[..., None])[..., 0]
        change += step * np.minimum(1, 1 / np.maximum(np.abs(step).max(1, keepdims=True), 1e-9))
    raise ValueError("no population was found that adds up to the census")


def fit(zone: pl.DataFrame, homes: pl.DataFrame, known: pl.DataFrame) -> pl.DataFrame:
    """How many households like each of the survey's live in each zone: not whole numbers yet. Those who live nearer count for more.

    `homes`: the survey's households, with where they live (x, y), their weight and what they count for in KNOWN."""
    out = []
    zone = zone.select("zone_id", "x", "y").join(known, on="zone_id", maintain_order="left")
    who, w0 = homes.select(KNOWN).to_numpy().astype(float), homes["weight"].to_numpy()
    ids = homes["household_id"].to_numpy()
    for area in zone.filter(pl.sum_horizontal(census.PEOPLE) >= 1).iter_slices(100):
        far = np.hypot(*(area[c].to_numpy()[:, None] - homes[c].to_numpy()[None] for c in "xy"))
        pick = np.argsort(far, axis=1, kind="stable")[:, :NEAREST]
        d = np.take_along_axis(far, pick, 1)
        start = w0[pick] * np.exp(-d / np.maximum(d[:, min(CLOSE, d.shape[1]) - 1][:, None], 1))
        total = area.select(KNOWN).to_numpy()
        start *= (total[:, -len(census.HOMES) :].sum(1) / start.sum(1))[:, None]
        w = solve(start, who[pick], total)
        z = np.repeat(area["zone_id"].to_numpy(), pick.shape[1])
        out.append(pl.DataFrame({"home_zone_id": z, "like": ids[pick].ravel(), "n": w.ravel()}))
    return pl.concat(out)


def whole(n: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Whole numbers that add up as `n` does, over any stretch of rows to within one: every step of one along the sum is a household."""
    up_to = np.floor(np.cumsum(n) + rng.random())
    return np.diff(up_to, prepend=0).astype(int)


def make(
    zone: pl.DataFrame,
    area: pl.DataFrame,
    homes: pl.DataFrame,
    people: pl.DataFrame,
    known: pl.DataFrame,
    seed: int = 0,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """The households and persons of the region, in the columns that the models read. `known`: what each zone adds up to (KNOWN)."""
    rng = np.random.default_rng(seed)
    asked = people.group_by("household_id").len()  # a few have members that the survey did not ask
    kept = homes.filter(pl.col("weight") > 0).join(asked, on="household_id").filter(pl.col("len") == pl.col("hhsize"))
    kept = members(kept, people).join(area.select("x", "y", home_sa1="sa1"), on="home_sa1")
    kept = kept.sort("household_id")  # a join keeps no order, and of two that live as near the first one counts
    kinds = kept.select(
        "hhsize", "one_parent", "workers", older="age_65", oldest="age_75", children="age_5", like="household_id"
    )
    n = fit(zone, kept, known).join(kinds, on="like")
    # so that each zone gets its share of each kind
    n = n.sort("home_zone_id", "hhsize", "one_parent", "workers", "oldest", "older", "children", "like")
    n = n.with_columns(count=whole(n["n"].to_numpy(), rng)).filter(pl.col("count") > 0)
    new = n.select(pl.col("home_zone_id", "like").repeat_by("count").explode()).with_row_index("household_id", 1)
    new = new.with_columns(pl.col("household_id").cast(pl.Int64), weekday=pl.Series(rng.integers(1, 6, len(new))))
    who = people.select(
        "PNUM", "age", "sex", "licence", "pemploy", "ptype", "school_segment", "industry", like="household_id"
    )
    persons = new.select("household_id", "like").join(who, on="like").sort("household_id", "PNUM")
    # numbered again, as some of the survey's households have no first person, who books the joint tours
    persons = persons.with_columns(PNUM=pl.int_range(1, pl.len() + 1, dtype=pl.Int64).over("household_id"))
    persons = persons.drop("like").with_row_index("person_id", 1).with_columns(pl.col("person_id").cast(pl.Int64))
    same = kept.select("hhsize", "num_workers", "bikes", like="household_id")
    new = new.join(same, on="like", maintain_order="left").drop("like")
    return new.with_columns(after_covid=pl.lit(True), cheap_fares=pl.lit(True)), persons
