"""A tiny project whose households share their cars (kind activitysim.mode with cars:), and what sharing them has to give."""

from collections.abc import Sequence
from itertools import combinations
from pathlib import Path

import numpy as np
import polars as pl

import choicegraph
from choicegraph.core.check.graph import describe
from projects import write_project

# its cars, and its tours: when each leaves and is back, what a car is worth to it, and its category when it is made from work
Home = tuple[int, list[tuple]]

ENTITIES = """
entities:
  households: {key: household_id, attrs: [auto_ownership]}
  persons: {key: person_id, attrs: [licence], links: {household: {to: households}}}
  tours:
    key: tour_id
    attrs: [start, end, worth, tour_category, tour_mode, car_available, car]
    links: {person: {to: persons}}
"""

# a home's tours are those of its three persons in turn, of whom the last has no licence
DATA = """
import polars as pl

HOMES = {homes}

def build(world, **_):
    rows = [(10 * home + k % 3, *tour, "mandatory")[:5] for home, (_, tours) in enumerate(HOMES, 1) for k, tour in enumerate(tours)]
    person, start, end, worth, category = map(list, zip(*rows))
    homes, tours = list(range(1, len(HOMES) + 1)), list(range(1, len(rows) + 1))
    people = [10 * home + k for home in homes for k in range(3)]
    world.add("households", pl.DataFrame({{"household_id": homes, "auto_ownership": [cars for cars, _ in HOMES]}}))
    world.add("persons", pl.DataFrame({{"person_id": people, "licence": [p % 10 < 2 for p in people]}}))
    world.link("persons.household", people, [p // 10 for p in people])
    made = {{"tour_id": tours, "start": start, "end": end, "worth": worth, "tour_category": category}}
    world.add("tours", pl.DataFrame({{**made, **dict.fromkeys(("tour_mode", "car_available", "car"), [None] * len(tours))}}))
    world.link("tours.person", tours, person)
"""

# a tour to which a car is worth 50 or more goes where no bus does
MODE = """
model: tour_mode_choice
unit: tours
coefficients: modes.csv
prepare:
  derived: {licence: person.licence}
alternatives: [DRIVE, PARK, BUS]
attributes:
  DRIVE: {drives: 1}
  PARK: {parks: 1}
utilities:
  - drives * p.sure * chooser.worth
  - parks * p.sure * (chooser.worth - 1)
availability:
  DRIVE: chooser.car_available and chooser.licence
  PARK: chooser.car_available and chooser.licence
  BUS: chooser.worth < 50
"""
OF_ITS_OWN = MODE.replace("person.licence}", "person.licence, car_available: person.household.auto_ownership > 0}")
STEP = "  - use: activitysim.tour_mode_choice\n    spec: models/modes.yaml\n    with: {with_}\n"
CARS = "{cars: {modes: [DRIVE, PARK]}}"


def make(
    root: Path,
    with_: str = CARS,
    homes: Sequence[Home] | None = None,
    mode: str = MODE,
    sure: float = 1.0,
    project: str = "seed: 1\n",
) -> Path:
    """homes: SOME when left out. sure: how much more what a car is worth counts than the error terms do."""
    models = {"modes.yaml": mode, "modes.csv": f"name,index,value\nsure,,{sure}\n"}
    data, steps = DATA.format(homes=list(homes or SOME)), STEP.format(with_=with_)
    return write_project(root, data, ENTITIES, steps, models, project=project, package="travel")


def run(project: Path) -> choicegraph.Project:
    assert describe(project).problems == []
    cg = choicegraph.open(project)
    cg.simulate()
    return cg


def tours_of(cg: choicegraph.Project) -> pl.DataFrame:
    """The tours with their home."""
    return cg.view("tours").with_columns(home=pl.col("person") // 10).sort("tour_id")


def some_homes(n: int, tours: int = 5) -> list[Home]:
    """Homes with up to three cars and as many tours, at random, about the same time of the day."""
    rng, homes = np.random.default_rng(3), list[Home]()
    for _ in range(n):
        start = rng.integers(6, 13, rng.integers(1, tours + 1))
        end, worth = start + rng.integers(0, 9, start.size), rng.normal(1.5, 2, start.size).round(3)
        homes.append((int(rng.integers(0, 4)), list(zip(start.tolist(), end.tolist(), worth.tolist()))))
    return homes


SOME = some_homes(400)


def fits(cars: int, tours: Sequence[tuple]) -> bool:
    """Whether a home has a car for each of these: among one more than it has cars, some two are never out together. A car
    that is back in an hour can leave again in it."""
    return all(
        any(a[0] >= b[1] or b[0] >= a[1] for a, b in combinations(those, 2)) for those in combinations(tours, cars + 1)
    )


def most(home: Home) -> float:
    """The most that its cars can be worth to a home, of every way to share them."""
    cars, tours = home
    ways = (those for n in range(len(tours) + 1) for those in combinations(tours, n))
    return max(sum(tour[2] for tour in those) for those in ways if fits(cars, those))
