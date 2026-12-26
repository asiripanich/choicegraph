"""A synthetic population of the region: households of the survey, repeated where people like them live.

Nobody in it is a real person at a real address. What is real is what it adds up to:

- the people in each zone, as the Bureau of Statistics estimates them for June 2025,
- how many of them are children, of working age, and 65 or older (known by suburb, SA2),
- how many households of each size each council has (from the survey's own weights).

Everything else about a household (who works, who studies, how old each is) comes along with the household that the survey asked.
Zones of a suburb so differ in how many live there and not in who they are, and income is not known at all. The census says both:
when its tables are in, they take the place of these totals, and this file's tables keep their columns."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import polars as pl

BANDS = "children", "working_age", "older"  # under 15, 15 to 64, 65 and older: the ages the Bureau gives by suburb
SIZES = 5  # households of 1, 2, 3, 4, and 5 or more
NEAREST, CLOSE = (
    400,
    100,
)  # how many of the council's households may stand in a zone, and the distance that counts as near
ROUNDS = 100  # at most


def ages(book: Path) -> pl.DataFrame:
    """The share of each of BANDS in the residents of each suburb (SA2)."""
    rows = pl.read_csv(book.read_bytes().decode("latin-1").encode(), has_header=False, infer_schema_length=0)
    rows = rows.select(pl.nth(0, 2, 3, 4).str.replace_all(",", "").cast(pl.Int64, strict=False))
    rows.columns = ["sa2", *BANDS]
    rows = rows.drop_nulls().filter(pl.sum_horizontal(BANDS) > 0)
    return rows.with_columns(pl.col(b) / pl.sum_horizontal(BANDS) for b in BANDS)


def members(people: pl.DataFrame) -> pl.DataFrame:
    """How many of each of BANDS live in each household."""
    age = pl.col("age")
    return people.group_by("household_id").agg(
        children=(age < 15).sum(), working_age=age.is_between(15, 64).sum(), older=(age >= 65).sum()
    )


def solve(weight: np.ndarray, who: np.ndarray, total: np.ndarray, sizes: np.ndarray, wanted: np.ndarray) -> np.ndarray:
    """The weights nearest to `weight` (zone, household) that add up to two totals: in each zone, the people of each kind (`total`), and
    over all zones, the households of each size (`wanted`).

    `who` (zone, household, kind) counts a household's people, and `sizes` (zone, household) is its size. A weight changes by one
    factor for each person in the household, by zone and kind, and one for its size. Newton's method finds them all: each zone's
    are solved for the sizes' first, which leaves one small system for the sizes."""
    zone, size = np.zeros(total.shape), np.zeros(len(wanted))
    one_hot = np.eye(len(wanted))[sizes]
    for _ in range(ROUNDS):
        w = weight * np.exp(np.clip((who * zone[:, None]).sum(2) + size[sizes], -30, 30))
        off, off_size = total - (who * w[..., None]).sum(1), wanted - np.bincount(sizes.ravel(), w.ravel(), len(wanted))
        if np.abs(off).max() < 0.01 and np.abs(off_size).max() < 0.5:
            break
        heavy = np.swapaxes(who * w[..., None], 1, 2)
        a = heavy @ who + 1e-6 * np.eye(total.shape[1])
        b = heavy @ one_hot
        to_zone, to_size = np.linalg.solve(a, off[..., None])[..., 0], np.linalg.solve(a, b)
        left = np.diag(wanted - off_size) - np.einsum("zki,zkj->ij", b, to_size) + 1e-6 * np.eye(len(wanted))
        step_size = np.linalg.solve(left, off_size - np.einsum("zki,zk->i", b, to_zone))
        step = to_zone - to_size @ step_size
        short = min(1, 1 / max(np.abs(step).max(), np.abs(step_size).max()))
        zone, size = zone + short * step, size + short * step_size
    else:
        raise ValueError(
            "no population has these totals: is a suburb's age in the table, and near any household of the survey?"
        )
    return w


def fit(zone: pl.DataFrame, homes: pl.DataFrame, share: pl.DataFrame) -> pl.DataFrame:
    """How many households like each of the survey's live in each zone: not whole numbers yet.

    `homes`: the survey's households, with where they live (x, y), their weight and their members by age."""
    out = []
    for name, area in (
        zone.filter(pl.col("residents") > 0)
        .join(share, on="sa2", maintain_order="left")
        .group_by("council", maintain_order=True)
    ):
        near = homes.filter(pl.col("council") == name[0])
        who, w0 = near.select(BANDS).to_numpy().astype(float), near["weight"].to_numpy()
        size = near["hhsize"].clip(1, SIZES).to_numpy().astype(int) - 1
        far = np.hypot(*(area[c].to_numpy()[:, None] - near[c].to_numpy()[None] for c in "xy"))
        pick = np.argsort(far, axis=1, kind="stable")[:, :NEAREST]
        d = np.take_along_axis(far, pick, 1)
        start = w0[pick] * np.exp(-d / np.maximum(d[:, min(CLOSE, d.shape[1]) - 1][:, None], 1))
        people = area.select(pl.col(b) * pl.col("residents") for b in BANDS).to_numpy()
        # the council's households by size, for as many people as live there
        wanted = np.bincount(size, w0, SIZES)
        wanted *= people.sum() / (w0 * who.sum(1)).sum()
        w = solve(start, who[pick], people, size[pick], wanted)
        z = np.repeat(area["zone_id"].to_numpy(), pick.shape[1])
        out.append(
            pl.DataFrame({"home_zone_id": z, "like": near["household_id"].to_numpy()[pick].ravel(), "n": w.ravel()})
        )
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
    share: pl.DataFrame,
    seed: int = 0,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """The households and persons of the region, in the columns that the models read."""
    rng = np.random.default_rng(seed)
    kept = homes.filter(pl.col("weight") > 0).join(members(people), on="household_id")
    kept = kept.filter(pl.sum_horizontal(BANDS) == pl.col("hhsize"))  # a few have members that the survey did not ask
    where = area.select("x", "y", home_sa1="sa1").join(area.select(home_sa1="sa1", zone_id="zone_id"), on="home_sa1")
    kept = kept.join(where.join(zone.select("zone_id", "council"), on="zone_id").drop("zone_id"), on="home_sa1")
    kept = kept.sort("household_id")  # a join keeps no order, and of two that live as near the first one counts
    n = fit(zone, kept, share).join(kept.select("hhsize", *BANDS, like="household_id"), on="like")
    n = n.sort("home_zone_id", "hhsize", "older", "children", "like")  # so that each zone gets its share of each kind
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
