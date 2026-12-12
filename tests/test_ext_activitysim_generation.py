"""activitysim.generation: a frequency choice that makes tour rows."""
import polars as pl
import pytest

import choicegraph
from choicegraph.core.graph import describe
from choicegraph.spec import SpecError

ENTITIES = """
entities:
  persons: {key: person_id, attrs: [worker]}
  tours:   {key: tour_id, attrs: [tour_type, tour_category, tour_num, tour_count, tour_type_num, tour_type_count]}
links:
  person: {from: tours, to: persons}
"""

SPEC = """
model: mandatory_tour_frequency
unit: persons
alternatives: [none, work1, work_and_school]
utilities:
  none: 0
  work1: p.b_work * chooser.worker
  work_and_school: p.b_both * chooser.worker
coefficients: coef.csv
"""

COUNTS = "alt,work,school\nnone,0,0\nwork1,1,0\nwork_and_school,1,1\n"

WITH = ("{makes: tours, link: person, counts: counts.csv, types: [work, school], lasts: year, "
        "columns: {type: tour_type, num: tour_num, count: tour_count, type_num: tour_type_num, "
        "type_count: tour_type_count}, set: {tour_category: mandatory}}")

DATA = '''
import polars as pl

def build(world, year, **_):
    world.add("persons", pl.DataFrame({"person_id": [1, 2, 3, 4], "worker": [1, 1, 1, 0]}), year)
'''


def make(tmp_path, with_=WITH):
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("packages: [travel]\nbase_year: 2025\nseed: 1\ndata: data.py:build\n"
                                           "run: {base: [travel]}\n")
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "package.yaml").write_text("package: travel\nsteps:\n  - model: models/mtf.yaml\n"
                                      f"    kind: activitysim.generation\n    with: {with_}\n")
    (pkg / "models" / "mtf.yaml").write_text(SPEC)
    (pkg / "models" / "coef.csv").write_text("name,index,value,note\nb_work,*,3.0,\nb_both,*,2.0,\n")
    (pkg / "counts.csv").write_text(COUNTS)
    return tmp_path


def test_micro_makes_a_row_per_count(tmp_path):
    cg = choicegraph.open(make(tmp_path))
    cg.simulate()
    chosen = dict(cg.log.frame.filter(pl.col("model") == "mandatory_tour_frequency")
                  .select("key", "option").iter_rows())        # options: 0 none, 1 work1, 2 work_and_school
    tours = cg.view("tours", 2025).sort("person", "tour_num")
    assert tours.group_by("person").len().sort("person").rows() == sorted((p, o) for p, o in chosen.items() if o)
    assert set(tours["tour_category"]) <= {"mandatory"}
    for _, g in tours.group_by("person"):
        assert g["tour_num"].to_list() == list(range(1, g.height + 1))
        assert g["tour_type"].to_list()[0] == "work"     # types in the listed order
        assert (g["tour_count"] == g.height).all()
        assert (g["tour_type_num"] == 1).all() and (g["tour_type_count"] == 1).all()
    assert cg.view("tours", 2026).height == 0              # lasts: year


def test_fractional_rows_carry_choice_weights(tmp_path):
    cg = choicegraph.open(make(tmp_path))
    cg.run("travel", 2025, mode="fractional")
    tours = cg.view("tours", 2025)
    log = cg.log.frame.filter(pl.col("model") == "mandatory_tour_frequency")
    expected_work = log.filter(pl.col("option") != 0)["weight"].sum()
    assert tours.filter(pl.col("tour_type") == "work")["weight"].sum() == pytest.approx(expected_work)


def test_lints_clean(tmp_path):
    g = describe(make(tmp_path))
    assert not g.problems, g.problems


@pytest.mark.parametrize("with_, msg", [
    ("{makes: tours}", "needs"),
    (WITH.replace("link: person", "link: nobody"), "link must name"),
    (WITH.replace("lasts: year", "lasts: week"), "lasts"),
    (WITH.replace("counts.csv", "missing.csv"), "not beside"),
    (WITH.replace("[work, school]", "[work, escort]"), "lacks columns"),
    (WITH[:-1] + ", order: 1}", "unknown"),
])
def test_errors(tmp_path, with_, msg):
    with pytest.raises(SpecError, match=msg):
        choicegraph.open(make(tmp_path, with_)).simulate()
