"""type: activitysim.joint in a project: a household's members choose together, through the cdap kind."""

import polars as pl
import pytest

import choicegraph
from choicegraph.core.graph import describe
from choicegraph.spec import SpecError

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

def build(world, year, **_):
    world.add("households", pl.DataFrame({"household_id": [10, 20, 30]}), year)
    world.add("persons", pl.DataFrame({"person_id": [1, 2, 3, 4, 5, 6, 7, 8, 9],
                                       "ptype": [1, 2, 1, 1, 3, 1, 2, 3, 3],
                                       "cdap_rank": [1, 2, 1, 2, 3, 1, 2, 3, 4],
                                       "x": [0.5, -0.2, 0.1, 0.3, -0.4, 0.0, 0.2, 0.7, -0.1],
                                       "age": [40, 38, 35, 33, 8, 45, 12, 9, 5]}), year)
    world.link("persons.household", [1, 2, 3, 4, 5, 6, 7, 8, 9], [10, 10, 20, 20, 20, 30, 30, 30, 30], year)
"""


KIND = "    kind: activitysim.cdap\n    with: {workers: [1], children: [3]}\n"


def make(tmp_path, cdap=CDAP, step_extra="    as: cdap_activity\n" + KIND):
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text(
        "packages: [travel]\nbase_year: 2025\nseed: 2\ndata: data.py:build\nrun: {base: [travel]}\n"
    )
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "package.yaml").write_text(f"package: travel\nsteps:\n  - model: models/cdap.yaml\n{step_extra}")
    (pkg / "models" / "cdap.yaml").write_text(cdap)
    (pkg / "models" / "cdap_indiv.yaml").write_text(INDIV)
    (pkg / "models" / "cdap_extra.yaml").write_text(EXTRA)
    (pkg / "models" / "cdap.csv").write_text("name,index,value,note\nb_m,*,1.5,\nasc_n,*,-0.3,\ncoef_H_11,*,4.0,\n")
    return tmp_path


def test_members_choose_and_the_pattern_lands_on_persons(tmp_path):
    cg = choicegraph.open(make(tmp_path))
    cg.simulate()
    log = cg.log.frame.filter(pl.col("model") == "cdap")
    assert sorted(log["key"]) == list(range(1, 10))
    assert "(cdap does not record reasons)" in cg.log.where(model="cdap").explain().text
    assert log["prob"].is_between(0, 1).all() and (log["prob"] > 0).all()
    persons = cg.view("persons", 2025)
    assert set(persons["cdap_activity"]) <= {"M", "N", "H"} and persons["cdap_activity"].null_count() == 0
    # members of a household share the household's logsum
    ls = log.join(persons.select(pl.col("person_id").alias("key"), "household"), on="key")
    assert (ls.group_by("household").agg(pl.col("logsum").n_unique())["logsum"] == 1).all()


def test_runs_are_reproducible(tmp_path):
    a = choicegraph.open(make(tmp_path / "a"))
    a.simulate()
    b = choicegraph.open(make(tmp_path / "b"))
    b.simulate()
    pick = lambda cg: cg.view("persons", 2025).sort("person_id")["cdap_activity"].to_list()
    assert pick(a) == pick(b)


def test_lints_clean_and_shows_the_group(tmp_path):
    g = describe(make(tmp_path))
    assert not g.problems, g.problems
    assert any("together by household" in d for n in g.nodes.values() for d in n.detail)


def test_lint_catches_wrong_group_and_member(tmp_path):
    g = describe(
        make(tmp_path, CDAP.replace("group: household", "group: family").replace("member: person_id", "member: pid"))
    )
    assert any("group 'family'" in p for p in g.problems) and any("member 'pid'" in p for p in g.problems)


def test_micro_only(tmp_path):
    cg = choicegraph.open(make(tmp_path, step_extra=KIND))
    with pytest.raises(SpecError, match="micro mode"):
        cg.run("travel", 2025, mode="fractional")


def test_member_model_must_be_a_file(tmp_path):
    with pytest.raises(SpecError, match="spec file beside"):
        choicegraph.open(make(tmp_path, CDAP.replace("cdap_indiv.yaml", "cdap_indiv"))).simulate()


def test_a_step_without_the_kind_is_refused_and_lint_says_so(tmp_path):
    root = make(tmp_path, step_extra="    as: cdap_activity\n")
    assert any("run by a model kind" in p for p in describe(root).problems)
    with pytest.raises(SpecError, match="run by a model kind"):
        choicegraph.open(root).simulate()


def test_a_type_from_an_extension_that_is_not_installed_is_named_in_the_error(tmp_path):
    with pytest.raises(SpecError, match="no installed extension 'nope'"):
        choicegraph.open(make(tmp_path, CDAP.replace("activitysim.joint", "nope.joint"))).simulate()
