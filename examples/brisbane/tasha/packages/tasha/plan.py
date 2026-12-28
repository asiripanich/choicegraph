"""The words and the bands that the survey's shares and the day planner have in common."""

from __future__ import annotations

import numpy as np
import polars as pl

OWN = ["business", "escort", "othmaint", "social", "othdiscr", "eatout", "shopping"]  # in the order they are planned
JOINT = ["shopping", "othmaint", "eatout", "social", "othdiscr"]
FOUR = 240  # the day begins at four in the morning, in minutes from midnight
DAY = 420, 1260  # the part of it that the time left for other things is counted in: seven to nine at night
QUARTERS = 96  # of an hour, from four to four
STUDY = ["school", "univ"]
DEAR = {
    True: 1.1,
    False: 3.0,
}  # how many times the minutes of a driver count who leaves home only for a lift: to study, to other places
LENGTHS = [
    0,
    3,
    8,
    13,
    18,
    25,
    35,
    50,
    70,
    100,
    140,
    200,
    280,
    400,
    600,
    900,
]  # minutes that anything else takes, in bands
EARLY = [390, 450, 495, 540, 600, 780]  # when work or school begins, in bands: when it ends depends on it
PARTS = [540, 720, 900, 1080]  # and of anything else: before nine, to noon, to three, to six, later
DAYS = ["work", "school", "none"]  # what else a person has that day
WHERE = [
    "there",
    "back",
    "before",
    "after",
    "alone",
]  # on the way to work or school, on the way back, joined to an outing, by itself
IN_CAR = ["DRIVEALONE", "SHARED2", "SHARED3"]  # by how many are in the car
MODES = [
    "PARK_RIDE",
    "KISS_RIDE",
    "WALK_TRANSIT",
    "SCHOOL_BUS",
    "RIDEHAIL",
    "SHARED3",
    "SHARED2",
    "DRIVEALONE",
    "BIKE",
    "WALK",
]  # a tour's is the first of them on it
SPELLS = ["trade", "office", "other", "mother", "part", "part mother", "work 1 of 2", "work 2 of 2",
          "care", "primary", "high", "tertiary", "school 2 of 2"]  # fmt: skip
TRADE = ["construction", "manufacturing", "transport", "mining", "utilities", "agriculture", "wholesale"]
OFFICE = ["professional", "financial", "it", "admin", "publicAdmin", "realEstate"]


def spell() -> pl.Expr:
    """Which of SPELLS someone's work or school is. Reads `kind` (work or school), `nth` and `many` (of that kind that day), `both`
    (whether the day has work and school), and the person's `pemploy`, `industry`, `mother` and `school_segment`."""
    full = pl.col("pemploy") == 1
    job = pl.when("mother").then(pl.lit("mother"))
    job = (
        job.when(pl.col("industry").is_in(TRADE))
        .then(pl.lit("trade"))
        .when(pl.col("industry").is_in(OFFICE))
        .then(pl.lit("office"))
    )
    less = pl.when("mother").then(pl.lit("part mother")).otherwise(pl.lit("part"))
    names = pl.col("school_segment").replace_strict(
        {0: "care", 1: "primary", 2: "high"}, default="tertiary", return_dtype=pl.String
    )
    work = (
        pl.when((pl.col("nth") > 1) | pl.col("both"))
        .then(pl.lit("work 2 of 2"))
        .when(pl.col("many") > 1)
        .then(pl.lit("work 1 of 2"))
    )
    work = work.when(full).then(job.otherwise(pl.lit("other"))).otherwise(less)
    return (
        pl.when(pl.col("kind") == "work")
        .then(work)
        .when(pl.col("nth") > 1)
        .then(pl.lit("school 2 of 2"))
        .otherwise(names)
    )


def with_child(work: pl.Expr) -> list[pl.Expr]:
    """How a tour to work lies to the children's to school, by `there` and `back` of the parent (empty for all others): 2 if it leaves
    (`goes`), or is back (`comes`), together with a child, 1 if not, 0 for who has no child to take. Reads `nth` and `many` too."""
    code = lambda of, when: (
        pl.when(work & pl.col(of).is_not_null()).then(1 + ((pl.col(of) == 1) & when).cast(pl.Int64)).otherwise(0)
    )
    return [
        code("there", pl.col("nth") == 1).alias("goes"),
        code("back", pl.col("nth") == pl.col("many")).alias("comes"),
    ]


def kind() -> pl.Expr:
    """What a tour is for, in the four kinds that share their luck differently: work, study, together, other."""
    own = pl.col("tour_type").replace_strict({"work": "work"} | dict.fromkeys(STUDY, "study"), default="other")
    return pl.when(pl.col("tour_category") == "joint").then(pl.lit("together")).otherwise(own)


def shared_luck(uniform: np.ndarray, own: float | np.ndarray) -> np.ndarray:
    """The part of its luck that a way has on all trips of an outing (see ../../same_way.py): the log of a positive stable number with
    index `own`, made from two uniform numbers each. uniform: (outings, 2 * ways)."""
    k = uniform.shape[1] // 2
    angle, rate = np.pi * uniform[:, :k], -np.log(uniform[:, k:])
    rest = np.log(np.sin((1 - own) * angle)) - np.log(rate) if np.any(np.asarray(own) < 1) else 0.0
    return np.log(np.sin(own * angle)) - np.log(np.sin(angle)) / own + (1 - own) / own * rest


def band(of: str | pl.Expr, edges: list[int]) -> pl.Expr:
    """Which band a number is in: 0 below the first edge, 1 from it on, and so on."""
    of = pl.col(of) if isinstance(of, str) else of
    return pl.sum_horizontal([(of >= e).cast(pl.Int64) for e in edges])
