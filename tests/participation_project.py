"""A tiny project of the kind activitysim.participation: who goes on each joint tour."""

from projects import write_project

ENTITIES = """
entities:
  households: {key: household_id, attrs: []}
  persons:
    key: person_id
    attrs: [adult, PNUM, x]
    links: {household: {to: households, back: members}}
  tours:
    key: tour_id
    attrs: [tour_category, composition, number_of_participants]
    links: {person: {to: persons}, participants: {to: persons, many: true}}
  joint_tour_participants:
    key: participant_id
    attrs: [participant_num]
    links: {tour: {to: tours}, person: {to: persons, back: joint_tours}}
"""

SPEC = """
model: joint_tour_participation
unit: joint_tour_participants
alternatives: [participate, not_participate]
attributes:
  participate: {is_participate: 1}
utilities:
  - is_participate * p.b * person.x
coefficients: coef.csv
"""

DATA = """
import polars as pl

def build(world, **_):
    world.add("households", pl.DataFrame({"household_id": [10, 20, 30]}))
    world.add("persons", pl.DataFrame({"person_id": [1, 2, 3, 4, 5, 6, 7, 8],
                                       "adult": [True, True, False, True, True, True, False, False],
                                       "PNUM": [1, 2, 3, 1, 2, 1, 2, 3],
                                       "x": [0.0] * 8}))
    world.link("persons.household", [1, 2, 3, 4, 5, 6, 7, 8], [10, 10, 10, 20, 20, 30, 30, 30])
    world.add("tours", pl.DataFrame({"tour_id": [100, 200, 300, 301], "tour_category": ["joint"] * 4,
                                     "composition": ["mixed", "adults", "children", "mixed"],
                                     "number_of_participants": [None] * 4}))
    world.link("tours.person", [100, 200, 300, 301], [2, 4, 6, 6])
"""


def make(tmp_path, with_="{participate: participate, max_iterations: 5000}"):
    steps = f"  - model: models/jtp.yaml\n    kind: activitysim.participation\n    with: {with_}\n"
    models = {"jtp.yaml": SPEC, "coef.csv": "name,index,value,note\nb,*,1.0,\n"}
    return write_project(tmp_path, DATA, ENTITIES, steps, models, project="seed: 3\n")
