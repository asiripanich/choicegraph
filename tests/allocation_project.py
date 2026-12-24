"""A tiny project of the kind activitysim.allocation: which vehicle a tour takes at each occupancy."""

from projects import write_project

ENTITIES = """
entities:
  households:
    key: household_id
    attrs: [cars]
  persons:
    key: person_id
    links: {household: {to: households}}
  tours:
    key: tour_id
    attrs: [vehicle_occup_1]
    links: {person: {to: persons}}
  vehicles:
    key: vehicle_id
    attrs: [vehicle_num, body_type, age, fuel_type]
    links: {household: {to: households}}
"""

# a lone rider takes the household's first vehicle, a group of 2 or more its second,
# a household with one vehicle always takes it, and one with none borrows one
SPEC = """
model: vehicle_allocation
unit: tours
prepare:
  derived:
    occup: 1
    cars: person.household.cars
alternatives: [veh_num1, veh_num2, non_hh_veh]
availability:
  veh_num1: chooser.cars >= 1
  veh_num2: chooser.cars >= 2
attributes:
  veh_num1: {is_veh_num1: 1, is_veh_num1_veh_num2: 1}
  veh_num2: {is_veh_num1_veh_num2: 1, is_veh_num2: 1}
utilities:
  - is_veh_num1 * (30 * (chooser.occup < 1.5))
  - is_veh_num1_veh_num2 * 15
  - is_veh_num2 * (30 * (chooser.occup >= 1.5))
"""

DATA = """
import polars as pl

def build(world, **_):
    world.add("households", pl.DataFrame({"household_id": [1, 2, 3], "cars": [2, 1, 0]}))
    world.add("persons", pl.DataFrame({"person_id": [10, 20, 30]}))
    world.link("persons.household", [10, 20, 30], [1, 2, 3])
    world.add("tours", pl.DataFrame({"tour_id": [100, 200, 300], "vehicle_occup_1": [None, None, None]},
                                    schema={"tour_id": pl.Int64, "vehicle_occup_1": pl.String}))
    world.link("tours.person", [100, 200, 300], [10, 20, 30])
    world.add("vehicles", pl.DataFrame({"vehicle_id": [11, 12, 21], "vehicle_num": [1, 2, 1],
        "body_type": ["Car", "SUV", "Van"], "age": [3, 7, 12], "fuel_type": ["Gas", "BEV", "Hybrid"]}))
    world.link("vehicles.household", [11, 12, 21], [1, 1, 2])
"""


def make(tmp_path, with_="{levels: [1, 2, 3.5]}", spec=SPEC):
    steps = f"  - model: models/va.yaml\n    kind: activitysim.allocation\n    with: {with_}\n"
    return write_project(tmp_path, DATA, ENTITIES, steps, {"va.yaml": spec}, project="seed: 1\n")
