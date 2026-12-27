"""Tiny projects of models that choose in rounds (sequence:): tours scheduled on a person's time windows, joint tours and
at-work subtours, and a household's vehicles."""

from projects import write_project

ENTITIES = """
entities:
  persons: {key: person_id, attrs: [worker]}
  tours:   {key: tour_id, attrs: [kind, tour_num], links: {person: {to: persons}}}
"""

SCHEDULE = """
model: {name}
unit: tours
filter: chooser.kind == '{kind}'
alternatives: [tdd]
alternatives_from:
  grid: {{start: 8..14, end: start..14}}
  columns: {{duration: end - start}}
utilities:
  - p.b_dur * alt.duration
  - p.b_late * (alt.start < chooser.end_previous)
  - p.b_free * tt.adjacent_before
availability:
  tdd: tt.fits
sequence: {{rounds: tour_num, timetable: person, carry: [start, end]}}
coefficients: coef.csv
"""

DATA = """
import polars as pl

def build(world, **_):
    world.add("persons", pl.DataFrame({"person_id": [1, 2, 3], "worker": [1, 1, 0]}))
    world.add("tours", pl.DataFrame({"tour_id": [10, 11, 12, 20, 30, 31, 32],
                                     "kind": ["work", "work", "other", "work", "other", "other", "work"],
                                     "tour_num": [1, 2, 3, 1, 1, 2, 1]}))
    world.link("tours.person", [10, 11, 12, 20, 30, 31, 32], [1, 1, 1, 2, 3, 3, 3])
"""


def make(tmp_path, kinds=("work", "other")):
    """The tours of three persons, scheduled a kind at a time."""
    steps = "".join(f"  - model: models/{k}_schedule.yaml\n" for k in kinds)
    models = {f"{k}_schedule.yaml": SCHEDULE.format(name=f"{k}_schedule", kind=k) for k in kinds}
    models["coef.csv"] = "name,index,value,note\nb_dur,*,0.4,\nb_late,*,-3.0,\nb_free,*,0.1,\n"
    return write_project(tmp_path, DATA, ENTITIES, steps, models, project="seed: 3\n")


GROUP_ENTITIES = """
entities:
  households: {key: household_id, attrs: []}
  persons: {key: person_id, attrs: [], links: {household: {to: households}}}
  tours:
    key: tour_id
    attrs: [kind, tour_num]
    links:
      person: {to: persons, missing: ok}
      tour_household: {to: households, missing: ok}
      participants: {to: persons, many: true}
      parent_tour: {to: tours, missing: ok}
"""

GROUP_SPEC = """
model: {name}
unit: tours
filter: chooser.kind == '{kind}'
alternatives: [tdd]
alternatives_from:
  grid: {{start: 8..14, end: start..14}}
  columns: {{duration: end - start}}
utilities:
  - p.b_dur * alt.duration
  - p.b_free * tt.adjacent_before
availability:
  tdd: tt.fits
sequence: {seq}
coefficients: coef.csv
"""

GROUP_DATA = """
import polars as pl

def build(world, **_):
    world.add("households", pl.DataFrame({"household_id": [1]}))
    world.add("persons", pl.DataFrame({"person_id": [1, 2]}))
    world.link("persons.household", [1, 2], [1, 1])
    world.add("tours", pl.DataFrame({"tour_id": [10, 50, 60], "kind": ["work", "joint", "atwork"],
                                     "tour_num": [1, 1, 1]}))
    world.link("tours.person", [10, 60], [1, 1])
    world.link("tours.tour_household", [50], [1])
    world.link("tours.participants", [50, 50], [1, 2])
    world.link("tours.parent_tour", [60], [10])
"""

GROUP_STEPS = {
    "work": "{rounds: tour_num, timetable: person, keep: [start, end]}",
    "joint": "{rounds: tour_num, timetable: participants, previous_by: tour_household, keep: [start, end]}",
    "atwork": "{rounds: tour_num, timetable: parent_tour, inside: [start, end], keep: [start, end]}",
}


def make_group(tmp_path, kinds=("work", "joint", "atwork")):
    """A work tour, a joint tour of two persons, and a subtour inside the work tour."""
    steps = "".join(f"  - model: models/{k}.yaml\n" for k in kinds)
    models = {f"{k}.yaml": GROUP_SPEC.format(name=k, kind=k, seq=GROUP_STEPS[k]) for k in kinds}
    models["coef.csv"] = "name,index,value,note\nb_dur,*,0.6,\nb_free,*,0.1,\n"
    return write_project(tmp_path, GROUP_DATA, GROUP_ENTITIES, steps, models, project="seed: 5\n")


VEHICLE_ENTITIES = """
entities:
  households:
    key: household_id
    derived:
      n_vans: count(vehicles, kind == 1)
  vehicles:
    key: vehicle_id
    attrs: [vehicle_num, kind]
    links: {household: {to: households, back: vehicles}}
    derived: {hh_vans: household.n_vans}
"""

VEHICLE_SPEC = """
model: vehicle_kind
unit: vehicles
alternatives: [vk]
alternatives_from:
  grid: {{kind: 0..1}}
prepare:
  derived: {{has_van: hh_vans > 0}}
utilities:
  - p.b_van * alt.kind
  - -p.b_second_van * alt.kind * chooser.has_van
sequence: {seq}
coefficients: coef.csv
"""

VEHICLE_DATA = """
import polars as pl

def build(world, **_):
    world.add("households", pl.DataFrame({"household_id": [1, 2, 3]}))
    world.add("vehicles", pl.DataFrame({"vehicle_id": [10, 11, 20, 30, 31, 32],
                                        "vehicle_num": [1, 2, 1, 1, 2, 3],
                                        "kind": pl.Series([None] * 6, dtype=pl.Int64)}))
    world.link("vehicles.household", [10, 11, 20, 30, 31, 32], [1, 1, 2, 3, 3, 3])
"""

KIND_TABLE = """
  kinds: {key: kind_id, attrs: [kind]}
"""


def make_vehicles(tmp_path, seq="{rounds: vehicle_num, keep: [kind]}", table=False):
    """The kind of each vehicle of three households; with `table` the alternatives are a declared table, not a grid."""
    data, entities, spec = VEHICLE_DATA, VEHICLE_ENTITIES, VEHICLE_SPEC.format(seq=seq)
    if table:
        data += '    world.add("kinds", pl.DataFrame({"kind_id": [7, 8], "kind": [0, 1]}))\n'
        entities += KIND_TABLE
        spec = spec.replace("alternatives_from:\n  grid: {kind: 0..1}", "alternatives_from: kinds")
    models = {
        "vehicle_kind.yaml": spec,
        "coef.csv": "name,index,value,note\nb_van,*,30,\nb_second_van,*,60,\n",
    }
    steps = "  - model: models/vehicle_kind.yaml\n"
    return write_project(tmp_path, data, entities, steps, models, project="seed: 2\n", package="cars")
