"""A household's joint choice (type: activitysim.joint): its members in memory with their model, and a tiny project that
runs the kind activitysim.cdap on them."""

import polars as pl

from choicegraph.data import DataContext
from choicegraph.engine import compile_model
from choicegraph.extensions.activitysim.joint_spec import parse_joint_spec
from choicegraph.spec import parse_spec
from projects import write_project

ENTITIES = """
entities:
  households: {key: household_id, attrs: []}
  persons: {key: person_id, attrs: [ptype, cdap_rank, x, age], links: {household: {to: households}}}
"""

CDAP = """
model: cdap
type: activitysim.joint
group: household
member: person_id
order: cdap_rank
member_type: ptype
member_alternatives: [M, N, H]
max_members: 3
member_model: cdap_indiv.yaml
overflow_model: cdap_extra.yaml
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

EXTRA = INDIV.replace("cdap_indiv", "cdap_extra")

DATA = """
import polars as pl

def build(world, **_):
    world.add("households", pl.DataFrame({"household_id": [10, 20, 30]}))
    world.add("persons", pl.DataFrame({"person_id": [1, 2, 3, 4, 5, 6, 7, 8, 9],
                                       "ptype": [1, 2, 1, 1, 3, 1, 2, 3, 3],
                                       "cdap_rank": [1, 2, 1, 2, 3, 1, 2, 3, 4],
                                       "x": [0.5, -0.2, 0.1, 0.3, -0.4, 0.0, 0.2, 0.7, -0.1],
                                       "age": [40, 38, 35, 33, 8, 45, 12, 9, 5]}))
    world.link("persons.household", [1, 2, 3, 4, 5, 6, 7, 8, 9], [10, 10, 20, 20, 20, 30, 30, 30, 30])
"""

KIND = "    kind: activitysim.cdap\n    with: {workers: [1], children: [3]}\n"


def make(tmp_path, cdap=CDAP, step_extra="    as: cdap_activity\n" + KIND):
    models = {
        "cdap.yaml": cdap,
        "cdap_indiv.yaml": INDIV,
        "cdap_extra.yaml": EXTRA,
        "cdap.csv": "name,index,value,note\nb_m,*,1.5,\nasc_n,*,-0.3,\ncoef_H_11,*,4.0,\n",
    }
    steps = f"  - model: models/cdap.yaml\n{step_extra}"
    return write_project(tmp_path, DATA, ENTITIES, steps, models, project="seed: 2\n")


def coefs(**kv):
    return pl.DataFrame({"name": list(kv), "index": [""] * len(kv), "value": [float(v) for v in kv.values()]})


MEMBERS = pl.DataFrame(
    {
        "person_id": [1, 2, 3, 4, 5, 6, 7, 8, 9],
        "household_id": [10, 10, 20, 20, 20, 30, 30, 30, 30],
        "rank": [1, 2, 1, 2, 3, 1, 2, 3, 4],
        "ptype": [1, 2, 1, 1, 3, 1, 2, 3, 3],
        "x": [0.5, -0.2, 0.1, 0.3, -0.4, 0.0, 0.2, 0.7, -0.1],
        "adult": [True, True, True, True, False, True, True, False, False],
    }
)


def member_model(alts=("M", "N", "H")):
    terms = {"M": "p.b_m * chooser.x", "N": "p.asc_n"}  # the others have utility 0
    spec = parse_spec(
        {
            "model": "mem",
            "unit": "persons",
            "alternatives": list(alts),
            "attributes": {a: {f"is_{a.lower()}": 1} for a in terms if a in alts},
            "utilities": [f"is_{a.lower()} * {terms[a]}" for a in terms if a in alts] or [0],
        }
    )
    return compile_model(spec, coefficients=coefs(b_m=1.5, asc_n=-0.3))


def ctx(df=MEMBERS):
    return DataContext(tables={"persons": df}, ids={"persons": "person_id"}, relations={})


def joint(**extra):
    raw = {
        "model": "j",
        "type": "activitysim.joint",
        "group": "household_id",
        "member": "person_id",
        "order": "rank",
        "member_type": "ptype",
        "member_alternatives": ["M", "N", "H"],
        "member_model": "mem",
        **extra,
    }
    return parse_joint_spec(raw)
