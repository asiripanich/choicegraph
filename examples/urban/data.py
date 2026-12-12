"""Synthetic base-year data for the urban example (no real data).

25 zones (401-425, zone 412 is the CBD), households and persons, parcels,
buildings and firms, plus dense skims. Only the entities and attributes that
the loaded packages declare are written, so the same builder serves a
travel-only STM run and the full three-package run.

segment_size > 1 turns the population into weighted rows: each household row
stands for segment_size households, which is how an STM segment is held.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from choicegraph import Skims

ZONES = np.arange(401, 426)
CBD = 412


def _zones(rng):
    Z = len(ZONES)
    xy = rng.uniform(0, 20, size=(Z, 2))
    xy[ZONES == CBD] = (10, 10)
    near = np.hypot(xy[:, 0] - 10, xy[:, 1] - 10)
    jobs = np.round(rng.uniform(300, 1500, Z) * np.exp(-near / 8)) + 50
    jobs[ZONES == CBD] = 6000
    dist = np.hypot(*(xy[:, None, :] - xy[None, :, :]).transpose(2, 0, 1)) + 1.0
    return xy, jobs, dist


def _skims(dist):
    Z = len(ZONES)
    mats = {}
    for period, congestion in (("AM", 1.4), ("IP", 1.0)):
        peak = period == "AM"
        mats[("dist", period)] = dist
        mats[("car_time", period)] = 3 + dist * 1.5 * congestion
        mats[("car_cost", period)] = 1 + dist * 0.25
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
    return Skims(ZONES, mats)


def build(
    world, year: int, *, packages=None, households: int = 1500, firms: int = 300, segment_size: int = 1, seed: int = 7
) -> None:
    rng = np.random.default_rng(seed)
    decl = world.decl

    def add(entity, df):
        e = decl.entities.get(entity)
        if e is not None:
            world.add(entity, df.select([c for c in df.columns if c in e.columns]), year)

    def link(name, src, dst):
        if name in decl.links:
            world.link(name, src, dst, year)

    xy, jobs, dist = _zones(rng)
    world.use_skims(_skims(dist), "zones")

    # ---- households and persons --------------------------------------------
    n_hh = households // segment_size
    attract = np.where(ZONES == CBD, 0.5, 1.0) * rng.uniform(0.6, 1.4, len(ZONES))
    home = rng.choice(ZONES, n_hh, p=attract / attract.sum())
    hh = pl.DataFrame(
        {
            "hh_id": np.arange(1, n_hh + 1),
            "income": rng.lognormal(11.3, 0.5, n_hh).round(),
            "cars": rng.choice([0, 1, 2, 3], n_hh, p=[0.1, 0.4, 0.4, 0.1]),
            "weight": np.full(n_hh, float(segment_size)),
        }
    )
    size = rng.choice([1, 2, 3, 4], n_hh, p=[0.25, 0.35, 0.2, 0.2])
    member = np.repeat(hh["hh_id"].to_numpy(), size)
    n_p = len(member)
    age = rng.integers(0, 90, n_p)
    worker = (age >= 22) & (age < 67) & (rng.random(n_p) < 0.75)
    persons = pl.DataFrame(
        {
            "person_id": np.arange(1, n_p + 1),
            "birth_year": year - age,
            "female": rng.random(n_p) < 0.5,
            "has_licence": (age >= 17) & (rng.random(n_p) < 0.85),
            "worker": worker,
            "weight": np.full(n_p, float(segment_size)),
        }
    )
    used = np.bincount(np.searchsorted(ZONES, home), minlength=len(ZONES)) * segment_size
    zones = pl.DataFrame(
        {
            "zone_id": ZONES,
            "jobs": jobs,
            "dwellings": np.ceil(used * 1.15 + 5),
            "parking_cost": np.where(ZONES == CBD, 20.0, 0.0),
            "is_cbd": (ZONES == CBD).astype(np.int64),
        }
    )
    add("zones", zones)
    add("households", hh)
    add("persons", persons)
    link("households.home_zone", hh["hh_id"].to_numpy(), home)
    link("persons.household", persons["person_id"].to_numpy(), member)
    w = persons.filter(pl.col("worker"))["person_id"].to_numpy()
    link("persons.work_zone", w, rng.choice(ZONES, len(w), p=jobs / jobs.sum()))

    # ---- parcels, buildings and firms --------------------------------------
    if "firms" not in decl.entities:
        return
    parcel_zone = np.repeat(ZONES, 3)
    parcels = pl.DataFrame(
        {
            "parcel_id": np.arange(1, len(parcel_zone) + 1),
            "zone_id": parcel_zone,
            "area_m2": rng.uniform(2000, 8000, len(parcel_zone)).round(),
            "zoning": rng.choice(["commercial", "mixed"], len(parcel_zone)),
        }
    )
    add("parcels", parcels)
    b_parcel = np.repeat(parcels["parcel_id"].to_numpy(), 2)
    b_zone = np.repeat(parcel_zone, 2)
    nb = len(b_parcel)
    centre = np.hypot(*(xy[np.searchsorted(ZONES, b_zone)] - 10).T)
    price = 250 + 350 * np.exp(-centre / 6) + rng.normal(0, 20, nb)
    n_f = firms
    employees = np.clip(rng.lognormal(2.6, 0.9, n_f).round(), 2, 400)
    pick = rng.choice(nb, n_f, p=np.exp(-centre / 8) / np.exp(-centre / 8).sum())
    need = np.bincount(pick, weights=employees * 25, minlength=nb)
    buildings = pl.DataFrame(
        {
            "bldg_id": np.arange(1, nb + 1),
            "floorspace": np.round(need * 1.3 + 400),
            "use": rng.choice(["office", "industrial", "retail"], nb, p=[0.5, 0.3, 0.2]),
            "price": price.round(1),
        }
    )
    add("buildings", buildings)
    link("buildings.parcel", buildings["bldg_id"].to_numpy(), b_parcel)
    f = pl.DataFrame(
        {
            "firm_id": np.arange(1, n_f + 1),
            "sector": rng.choice(["services", "industry", "retail"], n_f),
            "employees": employees,
            "weight": np.ones(n_f),
        }
    )
    add("firms", f)
    link("firms.building", f["firm_id"].to_numpy(), buildings["bldg_id"].to_numpy()[pick])
