"""The activitysim.cdap kind: members ranked as ActivitySim does, then a joint choice."""

import numpy as np
import polars as pl

import choicegraph
from choicegraph.core.graph import describe
from choicegraph.extensions.activitysim.cdap import cdap_rank


def test_rank_puts_two_workers_then_three_children_first():
    #            retiree  part   full   full   school preschool driving school
    group = np.array([1, 1, 1, 1, 1, 1, 1, 1, 2, 2])
    ptype = np.array([5, 2, 1, 1, 7, 8, 6, 7, 4, 1])
    age = np.array([70, 30, 45, 40, 9, 3, 16, 12, 60, 50])
    u = np.array([0.0, 0.1, 0.9, 0.9, 0.9, 0.9, 0.9, 0.9, 0.5, 0.5])  # the retiree and part-timer backfill first
    rank = cdap_rank(group, ptype, age, u, [1, 2], [6, 7, 8], max_members=5)
    # workers: both full-timers (by type), youngest first; children: driving age then the two at school
    # (the preschooler misses out); the random 5 add the retiree and part-timer; the preschooler is last
    assert rank.tolist() == [7, 6, 2, 1, 3, 8, 5, 4, 2, 1]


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

def build(world, year, **_):
    world.add("households", pl.DataFrame({"household_id": [10, 20]}))
    world.add("persons", pl.DataFrame({"person_id": [1, 2, 3, 4, 5], "ptype": [1, 1, 7, 1, 4],
                                       "age": [40, 38, 8, 50, 70], "x": [0.5, -0.2, 0.1, 0.3, -0.4],
                                       "cdap_activity": [None] * 5}))
    world.link("persons.household", [1, 2, 3, 4, 5], [10, 10, 10, 20, 20])
"""


def test_kind_ranks_members_and_stores_the_pattern(tmp_path):
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text(
        "packages: [travel]\nbase_year: 2025\nseed: 2\ndata: data.py:build\nrun: [travel]\n"
    )
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "package.yaml").write_text(
        "package: travel\nsteps:\n  - model: models/cdap.yaml\n"
        "    kind: activitysim.cdap\n"
        "    with: {workers: [1, 2], children: [6, 7, 8]}\n    as: cdap_activity\n"
    )
    (pkg / "models" / "cdap.yaml").write_text(CDAP)
    (pkg / "models" / "cdap_indiv.yaml").write_text(INDIV)
    (pkg / "models" / "cdap.csv").write_text("name,index,value\nb_m,,1.5\nasc_n,,-0.3\ncoef_H_11,,4.0\n")
    assert not describe(tmp_path).problems
    cg = choicegraph.open(tmp_path)
    cg.simulate()
    persons = cg.view("persons", 2025)
    assert set(persons["cdap_activity"]) <= {"M", "N", "H"} and persons["cdap_activity"].null_count() == 0
    hh = cg.view("households", 2025).sort("household_id")
    expect = persons.group_by("household").agg((pl.col("cdap_activity") == "H").sum()).sort("household")
    assert hh["n_home"].to_list() == expect["cdap_activity"].to_list()  # the stored column is counted


def test_joint_tour_option_is_stored_on_households(tmp_path):
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text(
        "packages: [travel]\nbase_year: 2025\nseed: 2\ndata: data.py:build\nrun: [travel]\n"
    )
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "package.yaml").write_text(
        "package: travel\nsteps:\n  - model: models/cdap.yaml\n"
        "    kind: activitysim.cdap\n"
        "    with: {workers: [1, 2], children: [6, 7, 8]}\n    as: cdap_activity\n"
    )
    option = (
        "group_option:\n  label: J\n  requires: \"n('M') + n('N') >= 2\"\n"
        "  terms:\n    - {when: \"n('M') + n('N') >= 2\", coef: coef_joint}\n"
    )
    (pkg / "models" / "cdap.yaml").write_text(CDAP + option)
    (pkg / "models" / "cdap_indiv.yaml").write_text(INDIV)
    (pkg / "models" / "cdap.csv").write_text(
        "name,index,value\nb_m,,1.5\nasc_n,,3.0\ncoef_H_11,,-4.0\ncoef_joint,,5.0\n"
    )
    d = describe(tmp_path)
    assert not d.problems, d.problems
    cg = choicegraph.open(tmp_path)
    cg.simulate()
    persons = cg.view("persons", 2025)
    hh = cg.view("households", 2025).sort("household_id")
    out = persons.group_by("household").agg(pl.col("cdap_activity").is_in(["M", "N"]).sum()).sort("household")
    assert hh["has_joint_tour"].dtype == pl.Int64
    # the option is only open to households with two out, and it is very likely there
    assert (hh["has_joint_tour"].to_numpy() <= (out["cdap_activity"].to_numpy() >= 2)).all()
    assert hh["has_joint_tour"].sum() >= 1


def test_ties_in_the_rank_break_by_person_id_not_row_position(tmp_path):
    # household 10 has four persons of one type and age: which two rank first (max_members is 2)
    # must not depend on the order the rows were read in
    ids = [1, 2, 3, 4, 5, 6]
    x = {1: 0.5, 2: -0.2, 3: 0.1, 4: 0.3, 5: -0.4, 6: 0.9}
    found = []
    for n, order in enumerate((ids, ids[::-1], [4, 1, 6, 3, 5, 2])):
        root = tmp_path / f"order{n}"
        pkg = root / "packages" / "travel"
        (pkg / "models").mkdir(parents=True)
        (root / "project.yaml").write_text(
            "packages: [travel]\nbase_year: 2025\nseed: 2\ndata: data.py:build\nrun: [travel]\n"
        )
        (root / "data.py").write_text(
            "import polars as pl\n"
            "def build(world, year, **_):\n"
            '    world.add("households", pl.DataFrame({"household_id": [10, 20]}))\n'
            f"    ids, x = {order!r}, {x!r}\n"
            '    world.add("persons", pl.DataFrame({"person_id": ids, "ptype": [1] * len(ids),\n'
            '        "age": [40] * len(ids), "x": [x[i] for i in ids], "cdap_activity": [None] * len(ids)}))\n'
            '    world.link("persons.household", ids, [10 if i <= 4 else 20 for i in ids])\n'
        )
        (pkg / "entities.yaml").write_text(ENTITIES)
        (pkg / "package.yaml").write_text(
            "package: travel\nsteps:\n  - model: models/cdap.yaml\n"
            "    kind: activitysim.cdap\n"
            "    with: {workers: [1, 2], children: [6, 7, 8]}\n    as: cdap_activity\n"
        )
        (pkg / "models" / "cdap.yaml").write_text(CDAP)
        (pkg / "models" / "cdap_indiv.yaml").write_text(INDIV)
        (pkg / "models" / "cdap.csv").write_text("name,index,value\nb_m,,1.5\nasc_n,,-0.3\ncoef_H_11,,4.0\n")
        cg = choicegraph.open(root)
        cg.simulate()
        persons = cg.view("persons", 2025).sort("person_id")
        found.append(persons["cdap_activity"].to_list())
    assert found[0] == found[1] == found[2]
