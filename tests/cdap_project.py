"""A tiny project of the kind activitysim.cdap: two households whose members choose a day pattern together."""

from projects import write_project

ENTITIES = """
entities:
  households:
    key: household_id
    attrs: []
    derived: {n_home: "count(members, cdap_activity == 'H')"}
  persons:
    key: person_id
    attrs: [ptype, age, x, cdap_activity]
    links: {household: {to: households, back: members}}
"""

CDAP = """
model: cdap
type: activitysim.joint
group: household
member: person_id
order: cdap_rank
member_type: ptype
member_alternatives: [M, N, H]
max_members: 2
member_model: cdap_indiv.yaml
overflow_model: cdap_indiv.yaml
coefficients: cdap.csv
interactions:
  - {alt: H, types: [1, 1], coef: coef_H_11}
"""

INDIV = """
model: cdap_indiv
unit: persons
alternatives: [M, N, H]
attributes:
  M: {is_M: 1}
  N: {is_N: 1}
utilities:
  - is_M * p.b_m * chooser.x
  - is_N * p.asc_n
coefficients: cdap.csv
"""

DATA = """
import polars as pl

def build(world, **_):
    world.add("households", pl.DataFrame({"household_id": [10, 20]}))
    world.add("persons", pl.DataFrame({"person_id": [1, 2, 3, 4, 5], "ptype": [1, 1, 7, 1, 4],
                                       "age": [40, 38, 8, 50, 70], "x": [0.5, -0.2, 0.1, 0.3, -0.4],
                                       "cdap_activity": [None] * 5}))
    world.link("persons.household", [1, 2, 3, 4, 5], [10, 10, 10, 20, 20])
"""

COEFS = "name,index,value\nb_m,,1.5\nasc_n,,-0.3\ncoef_H_11,,4.0\n"


def make(tmp_path, cdap=CDAP, coefs=COEFS, data=DATA):
    steps = (
        "  - model: models/cdap.yaml\n    kind: activitysim.cdap\n"
        "    with: {workers: [1, 2], children: [6, 7, 8]}\n    as: cdap_activity\n"
    )
    models = {"cdap.yaml": cdap, "cdap_indiv.yaml": INDIV, "cdap.csv": coefs}
    return write_project(tmp_path, data, ENTITIES, steps, models, project="seed: 2\n")
