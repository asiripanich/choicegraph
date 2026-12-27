"""A small project for the tests of the dashboard: households with their people, the tours and trips these make, some of them together,
and vehicles, in the zones of two counties. Two models choose: how many cars a household has, and how each trip goes. The
summaries are one of every kind."""

import re
from pathlib import Path

from choicegraph.core.project import Project, open as open_project
from projects import write_project

ENTITIES = """
entities:
  zones: {key: zone_id, attrs: {county: {codes: {1: North, 2: South}}, jobs: {unit: jobs}}}
  households:
    key: household_id
    attrs: {income: {unit: dollars a year}, size: {}, cars: {description: how many cars the household has}}
    links: {home_zone: {to: zones}}
    derived:
      income_group: where(income < 50000, 'low', where(income < 100000, 'mid', 'high'))
      num_workers: count(members, worker)
      has_car: cars != 'none'
  persons:
    key: person_id
    as: person
    attrs: {age: {unit: years}, worker: {}, ptype: {codes: {1: works, 2: studies, 3: at home}}}
    links: {household: {to: households, back: members}, work_zone: {to: zones, missing: ok}}
  tours:
    key: tour_id
    as: tour
    attrs: {purpose: {}, start: {}, with_others: {}}
    links: {person: {to: persons}, participants: {to: persons, many: true}, destination: {to: zones}}
    derived: {num_people: 'where(with_others, count(participants), 1)'}
  trips:
    key: trip_id
    attrs: {miles: {unit: miles}, number: {}, how: {}}
    links: {tour: {to: tours}, person: {to: persons}}
    derived: {purpose: tour.purpose}
  vehicles:
    key: vehicle_id
    attrs: {body: {}, age: {}}
    links: {household: {to: households}}
"""

DATA = """
import numpy as np
import polars as pl

def build(world, homes=60, **_):
    r = np.random.default_rng(1)
    n = int(homes)
    nothing = pl.Series([None] * n, dtype=pl.String)
    world.add("zones", pl.DataFrame({"zone_id": [1, 2, 3, 4], "county": [1, 1, 2, 2], "jobs": [10.0, 0.0, 5.5, 2.25]}))
    home = 100 + r.permutation(n)
    size = r.integers(1, 5, n)
    world.add("households", pl.DataFrame({
        "household_id": home, "income": r.integers(0, 150_000, n), "size": size, "cars": nothing, WEIGHT(n)
    }))
    world.link("households.home_zone", home, r.integers(1, 5, n))
    of = np.repeat(home, size)
    p = len(of)
    person = 1 + np.arange(p)
    world.add("persons", pl.DataFrame({
        "person_id": person, "age": r.integers(0, 90, p), "worker": r.random(p) < 0.5, "ptype": r.integers(1, 4, p),
    }))
    world.link("persons.household", person, of)
    works = r.random(p) < 0.6
    world.link("persons.work_zone", person[works], r.integers(1, 5, works.sum()))
    t = 2 * p
    tour, by, together = 5 * np.arange(t), r.integers(1, p + 1, t), r.random(t) < 0.2
    world.add("tours", pl.DataFrame({
        "tour_id": tour, "purpose": r.choice(["work", "shop", "school", None], t).tolist(), "start": r.integers(5, 23, t),
        "with_others": together,
    }))
    world.link("tours.person", tour, by)
    world.link("tours.destination", tour, r.integers(1, 5, t))
    home_of = dict(zip(person.tolist(), of.tolist()))
    pairs = [(k, q) for k, b in zip(tour[together].tolist(), by[together].tolist())
             for q in person.tolist() if home_of[q] == home_of[b] and (q == b or r.random() < 0.5)]
    world.link("tours.participants", [k for k, _ in pairs], [q for _, q in pairs])
    m = 3 * t
    trip, on = 1 + r.permutation(m), r.integers(0, t, m)
    miles = [None if x < 0.03 else v for x, v in zip(r.random(m), r.gamma(1.5, 3.0, m).tolist())]
    world.add("trips", pl.DataFrame({
        "trip_id": trip, "miles": miles, "number": r.integers(1, 4, m), "how": pl.Series([None] * m, dtype=pl.String), WEIGHT(m)
    }))
    world.link("trips.tour", trip, tour[on])
    world.link("trips.person", trip, by[on])
    vehicle = 1 + np.arange(n)
    world.add("vehicles", pl.DataFrame({
        "vehicle_id": vehicle, "body": r.choice(["Car", "Van"], n), "age": r.integers(1, 20, n),
    }))
    world.link("vehicles.household", vehicle, home[r.integers(0, n, n)])
"""

CARS = """
model: cars
unit: households
alternatives: [none, one, two]
attributes: {one: {is_one: 1}, two: {is_two: 1}}
utilities: [is_one * p.one, is_two * p.two * chooser.income / 100000]
coefficients: cars.csv
"""

HOW = """
model: how
unit: trips
alternatives: [WALK, DRIVE, BUS, RAIL]
filter: chooser.number < 3
nests: {TRANSIT: [BUS, RAIL]}
attributes: {WALK: {is_walk: 1}, DRIVE: {is_drive: 1}}
utilities: [is_walk * p.walk * tour.start, is_drive * p.drive]
coefficients: how.csv
"""

SUMMARIES = """
summaries:
  trips_count: {from: trips, stat: count}
  vehicle_bodies: {from: vehicles, share_of: body}
  how_by_purpose: {from: trips, share_of: how, within: [purpose]}
  how_by_income: {from: trips, share_of: how, within: [person.household.income_group], where: number < 3 and miles > 1}
  miles: {from: trips, value: miles, stat: sum}
  miles_by_how: {from: trips, value: miles, by: how, stat: mean}
  longest: {from: trips, value: miles, by: purpose, stat: max}
  shortest: {from: trips, value: miles, by: [purpose, how], stat: min}
  largest_tour: {from: tours, value: num_people, stat: max, by: purpose}
  people_on_tours: {from: tours, value: num_people, stat: mean}
  trip_miles: {from: trips, value: miles, bins: [0, 1, 5, .inf]}
  trip_miles_even: {from: trips, value: miles, bins: {start: 0, width: 0.75}, by: how}
  starts: {from: tours, value: start, bins: {start: 5, width: 1}, where: purpose == 'work'}
  jobs: {from: zones, value: jobs, stat: sum}
  people: {from: persons, stat: count}
  miles_each: {python: steps.miles_each, summaries: [miles, people]}
  jobs_each: {python: steps.jobs_each, summaries: [jobs, people]}
  oldest: {python: steps.oldest, reads: [persons.age, tours]}
"""

CODE = """
import polars as pl

def miles_each(miles, people):
    return pl.DataFrame({"each": [miles["sum"][0] / people["count"][0]]})  # stops when nobody is left

def jobs_each(jobs, people):
    return pl.DataFrame({"each": [jobs["sum"][0] / people["count"][0]]})

def oldest(persons, tours):
    return pl.DataFrame({"oldest": [persons["age"].max()], "tours": [tours.height], "of": ["all"]})
"""

STEPS = """  - model: models/cars.yaml
    as: cars
  - model: models/how.yaml
    as: how
"""


def make(root: Path, weights: bool = False) -> Path:
    """The project's folder. weights: of its households and trips."""
    weight = r'"weight": r.choice([0.0, 0.5, 1.0, 2.25], \1),' if weights else ""
    models = {
        "cars.yaml": CARS,
        "cars.csv": "name,index,value,note\none,*,0.4,\ntwo,*,0.9,\n",
        "how.yaml": HOW,
        "how.csv": "name,index,value,note\nwalk,*,0.03,\ndrive,*,0.8,\nmu,TRANSIT,0.5,\n",
        "summaries.yaml": SUMMARIES,
    }
    data = re.sub(r"WEIGHT\((\w)\)", weight, DATA)
    return write_project(root, data, ENTITIES, STEPS, models, code=CODE, project="seed: 4\noptions: {homes: 60}\n")


def run(root: Path, name: str = "base", **options: object) -> Path:
    """The folder of a run of it."""
    project: Project = open_project(root, run_dir=root / "runs" / name, options=options)
    project.simulate()
    return project.save()
