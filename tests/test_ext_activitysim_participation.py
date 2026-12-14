"""The activitysim.participation kind: who goes on each joint tour."""

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.extensions.activitysim.participation import fits
from choicegraph.spec import SpecError


def test_a_party_fits_its_composition():
    tour = np.array([1, 1, 1, 2, 2, 3, 3])
    adult = np.array([1, 1, 0, 1, 0, 1, 1]).astype(bool)
    comp = np.array(["mixed"] * 3 + ["mixed"] * 2 + ["adults"] * 2)
    going = np.array([1, 1, 0, 1, 1, 1, 0]).astype(bool)
    # tour 1: two adults and no child; tour 2: an adult and a child; tour 3: one adult alone
    assert fits(tour, adult, comp, going, np.array([1, 2, 3])).tolist() == [False, True, False]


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
  tour_participants:
    key: participant_id
    attrs: [participant_num]
    links: {tour: {to: tours}, person: {to: persons, back: joint_tours}}
"""

SPEC = """
model: joint_tour_participation
unit: tour_participants
alternatives: [participate, not_participate]
attributes:
  participate: {is_participate: 1}
utilities:
  - is_participate * p.b * person.x
coefficients: coef.csv
"""

DATA = """
import polars as pl

def build(world, year, **_):
    world.add("households", pl.DataFrame({"household_id": [10, 20, 30]}), year)
    world.add("persons", pl.DataFrame({"person_id": [1, 2, 3, 4, 5, 6, 7, 8],
                                       "adult": [True, True, False, True, True, True, False, False],
                                       "PNUM": [1, 2, 3, 1, 2, 1, 2, 3],
                                       "x": [0.0] * 8}), year)
    world.link("persons.household", [1, 2, 3, 4, 5, 6, 7, 8], [10, 10, 10, 20, 20, 30, 30, 30], year)
    world.add("tours", pl.DataFrame({"tour_id": [100, 200, 300, 301], "tour_category": ["joint"] * 4,
                                     "composition": ["mixed", "adults", "children", "mixed"],
                                     "number_of_participants": [None] * 4}), year)
    world.link("tours.person", [100, 200, 300, 301], [2, 4, 6, 6], year)
"""


def make(tmp_path, with_="{participate: participate, max_iterations: 5000}"):
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text(
        "packages: [travel]\nbase_year: 2025\nseed: 3\ndata: data.py:build\nrun: {base: [travel]}\n"
    )
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "package.yaml").write_text(
        f"package: travel\nsteps:\n  - model: models/jtp.yaml\n    kind: activitysim.participation\n    with: {with_}\n"
    )
    (pkg / "models" / "jtp.yaml").write_text(SPEC)
    (pkg / "models" / "coef.csv").write_text("name,index,value,note\nb,*,1.0,\n")
    return tmp_path


def test_every_party_fits_and_tours_point_to_participant_one(tmp_path):
    cg = choicegraph.open(make(tmp_path))
    cg.simulate()
    parts = cg.view("tour_participants", 2025).sort("participant_id")
    tours = cg.view("tours", 2025).sort("tour_id")
    persons = cg.view("persons", 2025).select(pl.col("person_id").alias("person"), "adult")
    p = parts.join(persons, on="person")
    by = p.group_by("tour").agg(
        pl.len().alias("n"),
        pl.col("adult").sum().alias("adults"),
        pl.col("person").min().alias("first"),
        pl.col("participant_num").sort().alias("nums"),
    )
    by = by.sort("tour").join(
        tours.select(pl.col("tour_id").alias("tour"), "composition", "person", "number_of_participants"), on="tour"
    )
    for row in by.iter_rows(named=True):
        assert row["n"] >= 2 and row["n"] == row["number_of_participants"]
        assert row["nums"] == list(range(1, row["n"] + 1))
        assert row["person"] == row["first"]  # participant 1 leads the tour
        if row["composition"] == "adults":
            assert row["adults"] == row["n"]
        if row["composition"] == "children":
            assert row["adults"] == 0
        if row["composition"] == "mixed":
            assert 0 < row["adults"] < row["n"]
    # the children tour of household 30 can only take its two children
    assert sorted(p.filter(pl.col("tour") == 300)["person"].to_list()) == [7, 8]
    # candidates who stayed home were never alive; participants last for the year
    assert cg.view("tour_participants", 2026).height == 0
    assert set(parts["participant_id"].to_list()) <= {t * 100 + n for t in (100, 200, 300, 301) for n in (1, 2, 3)}
    log = cg.log.frame.filter(pl.col("model") == "joint_tour_participation")
    assert log.height == 3 + 2 + 2 + 3  # one logged choice per candidate


def test_a_run_is_reproducible(tmp_path):
    a = choicegraph.open(make(tmp_path / "a"))
    b = choicegraph.open(make(tmp_path / "b"))
    a.simulate()
    b.simulate()
    assert (
        a.view("tour_participants", 2025)
        .sort("participant_id")
        .equals(b.view("tour_participants", 2025).sort("participant_id"))
    )


def test_chunks_keep_each_party_whole(tmp_path):
    def run(root, mb):
        make(root)
        with (root / "project.yaml").open("a") as f:
            f.write(mb)
        cg = choicegraph.open(root)
        cg.simulate()
        return cg.log.frame.sort("model", "key"), cg.view("tour_participants", 2025).sort("participant_id")

    whole, small = run(tmp_path / "whole", ""), run(tmp_path / "small", "chunk_mb: 0.000001\n")  # one tour a chunk
    assert small[0].equals(whole[0]) and small[1].equals(whole[1])


def test_with_names_the_alternative_that_means_going(tmp_path):
    with pytest.raises(SpecError, match="participate"):
        choicegraph.open(make(tmp_path, with_="{participate: going, max_iterations: 10}")).simulate()


def test_force_takes_everyone_who_could_go_when_no_party_fits(tmp_path):
    # nobody wants to go (utility -40), so no draw makes a party
    for name, with_ in (("a", ""), ("b", ", force: true")):
        root = make(tmp_path / name, with_=f"{{participate: participate, max_iterations: 3{with_}}}")
        (root / "packages/travel/models/jtp.yaml").write_text(SPEC.replace("person.x", "-40"))
    with pytest.raises(SpecError, match="no party that fits after 3 draws"):
        choicegraph.open(tmp_path / "a").simulate()
    cg = choicegraph.open(tmp_path / "b")
    cg.simulate()
    assert cg.view("tours", 2025).sort("tour_id")["number_of_participants"].to_list() == [3, 2, 2, 3]
