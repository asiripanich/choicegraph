"""The activitysim.participation kind: who goes on each joint tour."""

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.errors import SpecError
from choicegraph.extensions.activitysim.joint_tour_participation import fits
from participation_project import SPEC, make


def test_a_party_fits_its_composition():
    """The answers are in the order of the tours asked about."""
    people = [  # tour, adult, composition, going
        *((1, True, "mixed", True), (1, True, "mixed", True), (1, False, "mixed", False)),  # two adults and no child
        *((5, True, "mixed", True), (5, False, "mixed", True)),
        *((7, True, "adults", True), (7, True, "adults", True)),
        *((9, True, "adults", True), (9, True, "adults", False)),  # one adult alone
    ]
    tour, adult, comp, going = (np.array(column) for column in zip(*people, strict=True))
    asked = np.array([9, 5, 11, 7, 1])  # 11 has no candidates
    assert fits(tour, adult, comp, going, asked).tolist() == [False, True, False, True, False]


def test_every_party_fits_and_tours_point_to_participant_one(tmp_path):
    cg = choicegraph.open(make(tmp_path))
    cg.simulate()
    parts = cg.view("joint_tour_participants").sort("participant_id")
    tours = cg.view("tours").sort("tour_id")
    persons = cg.view("persons").select(pl.col("person_id").alias("person"), "adult")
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
    # candidates who stayed home were removed; the participants stay
    assert set(parts["participant_id"].to_list()) <= {t * 100 + n for t in (100, 200, 300, 301) for n in (1, 2, 3)}
    log = cg.log.frame.filter(pl.col("model") == "joint_tour_participation")
    assert log.height == 3 + 2 + 2 + 3  # one logged choice per candidate


def test_chunks_keep_each_party_whole(tmp_path):
    def run(root, mb):
        make(root)
        (root / "local.yaml").write_text(mb)
        cg = choicegraph.open(root)
        cg.simulate()
        return cg.log.frame.sort("model", "key"), cg.view("joint_tour_participants").sort("participant_id")

    whole, small = run(tmp_path / "whole", ""), run(tmp_path / "small", "chunk_mb: 0.000001\n")  # one tour a chunk
    assert small[0].equals(whole[0]) and small[1].equals(whole[1])


def test_force_takes_everyone_who_could_go_when_no_party_fits(tmp_path):
    # nobody wants to go (utility -40), so no draw makes a party
    for name, with_ in (("a", ""), ("b", ", force: true")):
        root = make(tmp_path / name, with_=f"{{participate: participate, max_iterations: 3{with_}}}")
        (root / "packages/travel/models/jtp.yaml").write_text(SPEC.replace("person.x", "-40"))
    with pytest.raises(SpecError, match="no party that fits after 3 draws"):
        choicegraph.open(tmp_path / "a").simulate()
    cg = choicegraph.open(tmp_path / "b")
    cg.simulate()
    assert cg.view("tours").sort("tour_id")["number_of_participants"].to_list() == [3, 2, 2, 3]
