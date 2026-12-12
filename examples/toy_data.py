"""Data layer for the examples: raw tables -> derived variables -> validated context.

Synthetic data only. In the STM this module's job is done by the data
processing pipeline (population synthesis outputs, land use, EMME skims).
"""

from __future__ import annotations

import numpy as np
import polars as pl

from choicegraph import Column, DataContext, Schema, Skims
from choicegraph.data import DerivedRegistry

# ---- derived variables: Polars expressions; inputs are read from the expression
derived = DerivedRegistry()
derived("households", "income_k", (pl.col("income") / 1000).clip(10, 250))
derived("persons", "licensed_adult", (pl.col("age") >= 17) & pl.col("has_licence"))
derived("zones", "log_jobs", pl.col("jobs").log1p())
derived(
    "households",
    "income_group",
    pl.when(pl.col("income_k") < 60)
    .then(pl.lit("low"))
    .when(pl.col("income_k") < 120)
    .then(pl.lit("mid"))
    .otherwise(pl.lit("high")),
)
derived("persons", "has_transit_pass", (pl.col("age") < 26) | (pl.col("age") >= 65))  # concession

# ---- contracts the model-ready tables must meet --------------------------
SCHEMAS = [
    Schema(
        "households",
        "hh_id",
        {
            "income": Column("float", ge=0),
            "cars": Column("int", ge=0, le=6),
            "income_k": Column("float", ge=10, le=250),
        },
    ),
    Schema(
        "persons",
        "person_id",
        {"hh_id": Column("int"), "age": Column("int", ge=0, le=110), "licensed_adult": Column("bool")},
    ),
    Schema(
        "zones",
        "zone_id",
        {"jobs": Column("float", ge=0), "parking_cost": Column("float", ge=0), "is_cbd": Column("int", ge=0, le=1)},
    ),
    Schema(
        "tours",
        "tour_id",
        {
            "person_id": Column("int"),
            "home_zone": Column("int"),
            "dest_zone": Column("int"),
            "purpose": Column("category"),
            "period": Column("category"),
        },
    ),
]
IDS = {"households": "hh_id", "persons": "person_id", "zones": "zone_id", "tours": "tour_id", "segments": "seg_id"}


def _zone_system(rng, Z: int = 8):
    """Zones and dense skims shared by the micro and fractional examples."""
    zone_ids = np.arange(101, 101 + Z)
    xy = rng.uniform(0, 20, size=(Z, 2))
    xy[0] = (10, 10)  # zone 101 is the CBD
    jobs = rng.integers(500, 5000, Z).astype(float)
    jobs[0] = 30000.0
    zones = pl.DataFrame(
        {
            "zone_id": zone_ids,
            "jobs": jobs,
            "parking_cost": np.where(zone_ids == 101, 20.0, 0.0),
            "is_cbd": (zone_ids == 101).astype(np.int64),
        }
    )
    dist = np.hypot(*(xy[:, None, :] - xy[None, :, :]).transpose(2, 0, 1)) + 1.0
    mats = {}
    for period, congestion in (("AM", 1.4), ("IP", 1.0)):
        mats[("dist", period)] = dist
        mats[("car_time", period)] = 3 + dist * 1.5 * congestion
        mats[("car_cost", period)] = 1 + dist * 0.25
        pt_ivt = 8 + dist * 2.2
        pt_ivt[3, :] = pt_ivt[:, 3] = 999.0  # zone 104 has no PT
        mats[("pt_ivt", period)] = pt_ivt
        mats[("pt_wait", period)] = np.full((Z, Z), 6.0 if period == "AM" else 10.0)
        mats[("pt_fare", period)] = 3.0 + dist * 0.1
        # PT sub-modes for the WTP example (deterministic: no random draws)
        peak = period == "AM"
        mats[("train_ivt", period)] = np.where(dist > 3, 4 + dist * 1.2, 999.0)
        mats[("train_wait", period)] = np.full((Z, Z), 5.0 if peak else 10.0)
        mats[("train_fare", period)] = 3.5 + dist * 0.15
        mats[("train_transfers", period)] = (dist > 10).astype(float)
        mats[("bus_ivt", period)] = 6 + dist * 2.6
        mats[("bus_wait", period)] = np.full((Z, Z), 7.0 if peak else 12.0)
        mats[("bus_fare", period)] = 3.0 + dist * 0.06
        mats[("bus_transfers", period)] = (dist > 8).astype(float)
        harbour = np.arange(Z) % 3 == 1
        ferry = harbour[:, None] & harbour[None, :] & ~np.eye(Z, dtype=bool)
        mats[("ferry_ivt", period)] = np.where(ferry, 5 + dist * 1.8, 999.0)
        mats[("ferry_wait", period)] = np.full((Z, Z), 15.0)
        mats[("ferry_fare", period)] = np.full((Z, Z), 7.5)
        mats[("ferry_transfers", period)] = np.zeros((Z, Z))
    return zone_ids, zones, mats


def build_context(n_tours: int = 2000, seed: int = 7) -> DataContext:
    """Micro-simulation data: households, persons and tours as individual rows."""
    rng = np.random.default_rng(seed)
    zone_ids, zones, mats = _zone_system(rng)

    n_hh = n_tours // 2
    households = pl.DataFrame(
        {
            "hh_id": np.arange(1, n_hh + 1),
            "income": rng.lognormal(11.3, 0.5, n_hh).round(),
            "cars": rng.choice([0, 1, 2, 3], n_hh, p=[0.1, 0.4, 0.4, 0.1]),
        }
    )
    persons = pl.DataFrame(
        {
            "person_id": np.arange(1, n_tours + 1),
            "hh_id": rng.integers(1, n_hh + 1, n_tours),
            "age": rng.integers(5, 80, n_tours),
            "has_licence": rng.random(n_tours) < 0.8,
        }
    )
    tours = pl.DataFrame(
        {
            "tour_id": np.arange(1, n_tours + 1),
            "person_id": persons["person_id"].to_numpy(),
            "home_zone": rng.choice(zone_ids, n_tours),
            "dest_zone": rng.choice(zone_ids, n_tours),
            "purpose": np.where(persons["age"].to_numpy() < 18, "education", "work"),
            "period": rng.choice(["AM", "IP"], n_tours, p=[0.6, 0.4]),
        }
    ).with_columns(pl.col("purpose", "period").cast(pl.Categorical))

    tables = derived.apply({"zones": zones, "households": households, "persons": persons, "tours": tours})
    problems = [p for s in SCHEMAS for p in s.validate(tables[s.table])]
    if problems:
        raise ValueError("model-ready data fails its schema:\n  " + "\n  ".join(problems))

    return DataContext(
        tables=tables,
        ids={k: v for k, v in IDS.items() if k in tables},
        relations={"person": ("persons", "person_id"), "hh": ("households", "person.hh_id")},
        skims=Skims(zone_ids, mats),
        zones="zones",
    )


# ---- fractional population: weighted segments instead of individuals -------
derived_frac = DerivedRegistry()
derived_frac("segments", "income_k", (pl.col("income") / 1000).clip(10, 250))
derived_frac("segments", "licensed_adult", (pl.col("age") >= 17) & pl.col("has_licence"))
derived_frac("zones", "log_jobs", pl.col("jobs").log1p())
derived_frac(
    "segments",
    "income_group",
    pl.when(pl.col("income_k") < 60)
    .then(pl.lit("low"))
    .when(pl.col("income_k") < 120)
    .then(pl.lit("mid"))
    .otherwise(pl.lit("high")),
)
derived_frac("segments", "has_transit_pass", pl.col("income") < 60_000)  # low-income concession

SEGMENT_SCHEMA = Schema(
    "segments",
    "seg_id",
    {
        "home_zone": Column("int"),
        "age": Column("int", ge=0, le=110),
        "income_k": Column("float", ge=10, le=250),
        "licensed_adult": Column("bool"),
        "w": Column("float", ge=0),
    },
)

# segment shares within each zone; the period split is applied here for simplicity
_AGES = ((30, 0.5), (55, 0.5))
_LICENCE = ((True, 0.85), (False, 0.15))
_INCOME = ((50_000.0, 0.4), (150_000.0, 0.6))
_PERIOD = (("AM", 0.6), ("IP", 0.4))


def build_fractional_context(seed: int = 7, zones: int = 8) -> DataContext:
    """Same zones and skims as build_context; the population is weighted segments.

    Person and household attributes sit on the segment row, so the relations
    point at the chooser row and the specs need no change.
    """
    rng = np.random.default_rng(seed)
    zone_ids, zone_table, mats = _zone_system(rng, zones)
    grid = [
        (z, age, lic, inc, per, (800 if z == 101 else 2500) * a * l_ * i * p)
        for z in zone_ids
        for age, a in _AGES
        for lic, l_ in _LICENCE
        for inc, i in _INCOME
        for per, p in _PERIOD
    ]
    z, age, lic, inc, per, w = map(list, zip(*grid))
    segments = pl.DataFrame(
        {
            "seg_id": np.arange(1, len(grid) + 1),
            "home_zone": z,
            "age": age,
            "has_licence": lic,
            "income": inc,
            "purpose": ["work"] * len(grid),
            "period": per,
            "w": np.round(np.asarray(w, dtype=float)),
        }
    )
    tables = derived_frac.apply({"zones": zone_table, "segments": segments})
    problems = SEGMENT_SCHEMA.validate(tables["segments"])
    if problems:
        raise ValueError("segments fail their schema:\n  " + "\n  ".join(problems))
    return DataContext(
        tables=tables,
        ids={"zones": "zone_id", "segments": "seg_id"},
        relations={"person": "chooser", "hh": "chooser"},
        skims=Skims(zone_ids, mats),
        zones="zones",
    )


def micro_population(ctx: DataContext) -> DataContext:
    """Individuals from the segments: each row repeated w times, weight 1."""
    seg = ctx.table("segments")
    persons = seg[np.repeat(np.arange(seg.height), seg["w"].to_numpy().astype(int))]
    persons = persons.with_columns(w=pl.lit(1.0), person_id=pl.int_range(1, persons.height + 1))
    return ctx.with_table("segments", persons, id_column="person_id")
