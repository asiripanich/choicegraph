"""A made-up base population: couples with children, lone parents and singles.

Every draw is keyed by the household, so the first n households are the same
whatever n is.
"""
import numpy as np
import polars as pl


def build(world, year, households=200, **_):
    n = int(households)
    hh = np.arange(1, n + 1)
    u = np.stack([world.draw(f"toy.{k}", hh) for k in ("kind", "age", "kids", "gap")], axis=1)
    rows = []                                     # person_id, household, birth_year, female, mother, father, partner
    pid = 0
    for h, (kind, age_u, kids_u, gap_u) in zip(hh, u):
        age = int(22 + age_u * 45)
        adults = []
        if kind < 0.55:                           # a couple
            pid += 2
            she, he = pid - 1, pid
            rows += [(she, h, year - age, True, None, None, he),
                     (he, h, year - age - int(gap_u * 6) + 2, False, None, None, she)]
            adults = [she, he]
        elif kind < 0.70:                         # a lone parent
            pid += 1
            rows.append((pid, h, year - age, gap_u < 0.8, None, None, None))
            adults = [pid]
        else:                                     # a single adult
            pid += 1
            rows.append((pid, h, year - age, gap_u < 0.5, None, None, None))
            continue
        mother = next((r[0] for r in rows[-len(adults):] if r[3]), None)
        father = next((r[0] for r in rows[-len(adults):] if not r[3]), None)
        for k in range(int(kids_u * 4) if age < 55 else 0):
            pid += 1
            child_age = min(age - 20, int((k + 1) * 4 * kids_u + k))
            rows.append((pid, h, year - max(child_age, 0), (pid % 2) == 0, mother, father, None))
    p = pl.DataFrame(rows, schema=["person_id", "household", "birth_year", "female", "mother", "father", "partner"],
                     orient="row")
    world.add("households", pl.DataFrame({"household_id": hh}), year)
    world.add("persons", p.select("person_id", "birth_year", "female"), year)
    world.link("persons.household", p["person_id"], p["household"], year)
    for link in ("mother", "father", "partner"):
        has = p.filter(pl.col(link).is_not_null())
        world.link(f"persons.{link}", has["person_id"], has[link], year)
