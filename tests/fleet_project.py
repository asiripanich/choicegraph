"""A tiny project of households that choose their vehicles one by one, and then which of them each tour takes."""

from projects import write_project

ENTITIES = """
entities:
  households:
    key: household_id
    attrs: [cars, x]
    derived:
      n_vans: count(vehicles, body_type == 'Van')
      n_known: count(vehicles, body_type != '')
      cost_1: sum(vehicles, where(vehicle_num == 1, cost, 0))
      cost_2: sum(vehicles, where(vehicle_num == 2, cost, 0))
      van_1: sum(vehicles, where(vehicle_num == 1 and body_type == 'Van', 1, 0))
      van_2: sum(vehicles, where(vehicle_num == 2 and body_type == 'Van', 1, 0))
  persons:
    key: person_id
    links: {household: {to: households}}
  vehicles:
    key: vehicle_id
    attrs: [vehicle_num, body_type, age, fuel_type, cost]
    links: {household: {to: households, back: vehicles}}
  fleet:
    key: fleet_id
    attrs: [body_type, year, fuel_type, cost]
    derived: {age: 2018 - year}
  tours:
    key: tour_id
    attrs: [far]
    links: {person: {to: persons}}
"""

FLEET = """body_type,year,fuel_type,cost
Car,2017,Gas,2.0
Car,2017,BEV,1.0
Car,2008,Gas,2.5
Van,2017,Gas,3.0
Van,2008,Gas,3.5
Van,2008,BEV,1.5
"""

TYPE = """
model: vehicle_type
unit: vehicles
alternatives: [ft]
alternatives_from: fleet
files: {fleet: fleet.csv}
coefficients: type.csv
prepare:
  derived: {has_van: household.n_vans > 0}
utilities:
  - p.b_van * (alt.body_type == 'Van')
  - p.b_van_x * (alt.body_type == 'Van') * household.x
  - p.b_second_van * (alt.body_type == 'Van') * chooser.has_van
  - p.b_later_bev * (alt.fuel_type == 'BEV') * household.n_known
  - p.b_age * alt.age
  - p.b_cost * alt.cost
sequence: {rounds: vehicle_num, keep: [body_type, age, fuel_type, cost]}
"""
TYPE_VALUES = {
    "b_van": -0.4,
    "b_van_x": 0.8,
    "b_second_van": -1.2,
    "b_later_bev": 0.7,
    "b_age": -0.1,
    "b_cost": -0.5,
}

USE = """
model: vehicle_use
unit: tours
coefficients: use.csv
prepare:
  derived:
    occup: 1
    cars: person.household.cars
    cost_1: person.household.cost_1
    cost_2: person.household.cost_2
    van_1: person.household.van_1
    van_2: person.household.van_2
attributes:
  veh_num1: {own: 1, cost: chooser.cost_1, van: chooser.van_1}
  veh_num2: {own: 1, cost: chooser.cost_2, van: chooser.van_2}
alternatives: [veh_num1, veh_num2, non_hh_veh]
availability:
  veh_num1: chooser.cars >= 1
  veh_num2: chooser.cars >= 2
utilities:
  - p.b_own * own
  - p.b_cost_far * cost * chooser.far
  - p.b_van_many * van * (chooser.occup >= 2)
"""
USE_VALUES = {"b_own": 1.0, "b_cost_far": -0.6, "b_van_many": 1.1}

DATA = """
import numpy as np, polars as pl

def build(world, **_):
    rng = np.random.default_rng(3)
    n = {homes}
    cars = rng.integers(0, 3, n)
    world.add("households", pl.DataFrame({{"household_id": np.arange(1, n + 1), "cars": cars, "x": rng.normal(size=n).round(3)}}))
    world.add("persons", pl.DataFrame({{"person_id": np.arange(1, n + 1) * 10}}))
    world.link("persons.household", np.arange(1, n + 1) * 10, np.arange(1, n + 1))
    home = np.repeat(np.arange(1, n + 1), cars)
    m = len(home)
    number = 1 + np.arange(m) - np.repeat(np.cumsum(cars) - cars, cars)
    empty = lambda kind: pl.Series([None] * m, dtype=kind)
    world.add("vehicles", pl.DataFrame({{"vehicle_id": np.arange(1, m + 1), "vehicle_num": number, "body_type": empty(pl.String),
        "age": empty(pl.Int64), "fuel_type": empty(pl.String), "cost": empty(pl.Float64)}}))
    world.link("vehicles.household", np.arange(1, m + 1), home)
    t = 2 * n
    world.add("tours", pl.DataFrame({{"tour_id": np.arange(1, t + 1) + 500, "far": rng.integers(0, 2, t)}}))
    world.link("tours.person", np.arange(1, t + 1) + 500, rng.integers(1, n + 1, t) * 10)
"""


def coefficients(values: dict[str, float]) -> str:
    return "name,index,value\n" + "".join(f"{k},,{v}\n" for k, v in values.items())


def make(tmp_path, homes: int = 40, type_spec: str = TYPE):
    models = {
        "vehicle_type.yaml": type_spec,
        "type.csv": coefficients(TYPE_VALUES),
        "fleet.csv": FLEET,
        "vehicle_use.yaml": USE,
        "use.csv": coefficients(USE_VALUES),
    }
    steps = (
        "  - model: models/vehicle_type.yaml\n"
        "  - {model: models/vehicle_use.yaml, kind: activitysim.allocation, with: {levels: [1, 2, 3.5]}}\n"
    )
    return write_project(tmp_path, DATA.format(homes=homes), ENTITIES, steps, models, project="seed: 4\n")
