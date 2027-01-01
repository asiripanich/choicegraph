"""Who lives in each zone: the census of 2021 by its smallest areas (SA1), brought to the residents and ages of June 2025.

The census says how the zones differ. The Bureau's estimates say how many live there now, and how many of a suburb are children, of
working age, or older. Three things had to be settled on the way:

- **People in no household.** A prison, a nursing home or a college is home to people whom the travel survey never asks. The tables do not
  count them by area, but they show: there are more residents than its households have members. A few more is usual, as some
  homes send no form back. What is beyond that, and beyond no more than the people counted in such places, is left out of the population.
- **New suburbs.** Where the census found (nearly) nobody and thousands live now, the zone is taken to be like the rest of its suburb.
- **Students.** The census counts everyone enrolled, and the survey those whose main occupation it is. So the census says where they live,
  and the survey how many they are."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import polars as pl

AGES = 0, 5, 15, 20, 25, 35, 45, 55, 65, 75  # where each group of ages starts
ADULT = np.array(AGES) >= 15
GROUPS = ["0_4", "5_14", "15_19", "20_24", "25_34", "35_44", "45_54", "55_64", "65_74", "75_84", "85ov"]
SIZES = 1, 2, 3, 4, 5, "6mo"
LARGEST = 6.5  # people in a household of six or more, on average, in the survey
BANDS = "children", "working_age", "older"  # under 15, 15 to 64, 65 and older: the ages the Bureau estimates by suburb
FEW = 100  # with fewer people in the census a zone is taken to be like its suburb
PEOPLE = [f"age_{a}" for a in AGES]
HOMES = [f"size_{s}" for s in range(1, 7)]
CARS = [f"cars_{n}" for n in range(5)]


def ages(book: Path) -> pl.DataFrame:
    """The share of each of BANDS in the residents of each suburb (SA2), June 2025."""
    rows = pl.read_csv(book.read_bytes().decode("latin-1").encode(), has_header=False, infer_schema_length=0)
    rows = rows.select(pl.nth(0, 2, 3, 4).str.replace_all(",", "").cast(pl.Int64, strict=False))
    rows.columns = ["sa2", *BANDS]
    rows = rows.drop_nulls().filter(pl.sum_horizontal(BANDS) > 0)
    return rows.with_columns(pl.col(b) / pl.sum_horizontal(BANDS) for b in BANDS)


def counts(books: list[Path], area: pl.DataFrame) -> pl.DataFrame:
    """The census's counts of each zone, on census day in 2021. `area` says the zone of each SA1."""
    table = area.select("sa1", "zone_id")
    for book in books:
        rows = pl.read_csv(book, infer_schema=False)
        rows = rows.select(pl.all().cast(pl.Int64, strict=False)).rename({"SA1_CODE_2021": "sa1"})
        table = table.join(rows, on="sa1", how="left", maintain_order="left")
    old = pl.col("Age_75_84_yr_P") + pl.col("Age_85ov_P")
    told = pl.col("P_Tot_Tot") - pl.col("P_LFS_NS_Tot")  # who said whether they work
    table = table.select(
        "zone_id",
        *(pl.col(f"Age_{g}_yr_P").alias(p) for g, p in zip(GROUPS[:-2], PEOPLE[:-1], strict=True)),
        old.alias(PEOPLE[-1]),
        *(pl.col(f"Num_Psns_UR_{s}_Total").alias(h) for s, h in zip(SIZES, HOMES, strict=True)),
        *(pl.col(f"Num_MVs_per_dweling_{n}_MVs").alias(c) for n, c in zip([0, 1, 2, 3, "4mo"], CARS, strict=True)),
        one_parent="OPF_ChU15_a_no_DSs_no_NdCh_F",
        workers="P_Tot_Emp_Tot",
        told=told,
        students=pl.sum_horizontal(
            f"Tert_{k}_Ft_{a}_P" for k in ("Voc_edu", "Uni_oth_h_edu") for a in ("15_24", "25_ov")
        ),
        elsewhere="Count_Persons_other_dwgs_P",
        house="OPDs_Separate_house_Dwellings",
        townhouse="OPDs_SD_r_t_h_th_Tot_Dwgs",
        flat="OPDs_Flt_apart_Tot_Dwgs",
    )
    return table.group_by("zone_id", maintain_order=True).sum()


def cars(zone: pl.DataFrame, census: pl.DataFrame, homes: pl.DataFrame) -> pl.DataFrame:
    """The share of the region's `homes` with no car, one, and so on up to four or more, if those of each suburb own as many
    as the census counted there."""
    counted = census.join(zone.select("zone_id", "sa2"), on="zone_id").group_by("sa2").agg(pl.col(CARS).sum())
    counted = counted.filter(pl.sum_horizontal(CARS) > 0)
    now = (
        homes.select(zone_id="home_zone_id")
        .join(zone.select("zone_id", "sa2"), on="zone_id")
        .group_by("sa2")
        .len("homes")
    )
    each = [(pl.col(c) / pl.sum_horizontal(CARS) * pl.col("homes")).sum() / pl.col("homes").sum() for c in CARS]
    share = counted.join(now, on="sa2").select(each).row(0)
    return pl.DataFrame({"auto_ownership": range(len(CARS)), "target": share})


def at_home(n: np.ndarray, members: np.ndarray, elsewhere: np.ndarray, usual: np.ndarray) -> np.ndarray:
    """Of the people of each age `n` (zone, age), those who live in a household.

    More residents than `members` of households are usual, by one factor. Who is beyond that, up to the number counted `elsewhere`, lives in
    a prison, a home or a college. They are of the ages that the zone has more of than its suburb has (`usual`, shares)."""
    total = n.sum(1)
    factor = np.median(total[members > 0] / members[members > 0])
    away = np.clip(total - factor * members, 0, np.minimum(elsewhere, total))
    more = np.clip(n - usual * (total - away)[:, None], 0, None)
    return n - more * (away / np.maximum(more.sum(1), 1e-9))[:, None]


def now(zone: pl.DataFrame, census: pl.DataFrame, share: pl.DataFrame, students: float) -> pl.DataFrame:
    """What the population of each zone has to add up to: its people in households by age, how many of them work and study, its homes with children
    and one parent, and its households by size. `share` is of `ages`, and `students` the share of all people whose main occupation is to study."""
    names = [c for c in census.columns if c != "zone_id"]
    t = zone.select("zone_id", "sa2", "residents").join(census, on="zone_id", how="left", maintain_order="left")
    t = t.with_columns(pl.col(names).cast(pl.Float64).fill_null(0))
    few = pl.sum_horizontal(PEOPLE) < FEW
    t = t.with_columns(pl.when(few).then(pl.col(c).sum().over("sa2")).otherwise(pl.col(c)).alias(c) for c in names)
    get = lambda cols: t.select(cols).to_numpy()

    n, homes = get(PEOPLE), get(HOMES)
    members = homes @ np.array([1, 2, 3, 4, 5, LARGEST])
    suburb = t.select(pl.col(PEOPLE).sum().over("sa2")).to_numpy()
    usual = suburb / np.maximum(suburb.sum(1, keepdims=True), 1)
    at_home_then = at_home(n, members, get("elsewhere")[:, 0], usual)
    kept = at_home_then.sum(1) / np.maximum(n.sum(1), 1)

    # four years on: each suburb has the children, working ages and older people of the newest estimate
    band = np.searchsorted([15, 65], AGES, side="right")
    then = np.stack([usual[:, band == b].sum(1) for b in range(3)], 1)
    newest = t.select("sa2").join(share, on="sa2", how="left", maintain_order="left").select(BANDS).to_numpy()
    grown = np.where(np.isfinite(newest) & (then > 0), newest / np.maximum(then, 1e-9), 1)
    left = at_home_then * grown[:, band]
    people = t["residents"].to_numpy() * kept
    left *= (people / np.maximum(left.sum(1), 1e-9))[:, None]

    grown_up = left[:, ADULT].sum(1)
    asked = get("told")[:, 0] * at_home_then[:, ADULT].sum(1) / np.maximum(n[:, ADULT].sum(1), 1)
    working = grown_up * np.clip(get("workers")[:, 0] / np.maximum(asked, 1), 0, 0.95)
    study = get("students")[:, 0] / np.maximum(n.sum(1), 1) * people
    study *= students * people.sum() / study.sum()
    more = (people / np.maximum(members, 1e-9))[:, None]
    out = np.column_stack([left, working, study, get("one_parent") * more, homes * more])
    out = pl.DataFrame(out, schema=[*PEOPLE, "workers", "students", "one_parent", *HOMES])
    return pl.concat([zone.select("zone_id"), out], how="horizontal")
