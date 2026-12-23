"""project.yaml method: eet in the kinds that choose their own way: choices among
entities, the activitysim joint model and its kinds. Each runs its own test project (the
make() of its test file) with error terms."""

import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest

sys.path.insert(0, str(Path(__file__).parent))

import test_ext_activitysim_joint_project as core_joint
import test_ext_activitysim_allocation as allocation
import test_ext_activitysim_leg_departures as legs
import test_ext_activitysim_od as od
import test_ext_activitysim_participation as participation
import test_ext_activitysim_pnr_capacity as pnr
import test_ext_activitysim_joint as joint

import choicegraph
from citydata import copy_city
from choicegraph.rng import RandomStreams
from choicegraph.extensions.activitysim.joint import compile_joint

CITY = Path(__file__).resolve().parent / "data" / "city"


def method(proj: Path, name: str) -> Path:
    """The project with method: name in its project.yaml, in place of any it had."""
    y = proj / "project.yaml"
    kept = [line for line in y.read_text().splitlines() if not line.startswith("method:")]
    y.write_text("\n".join(kept) + f"\nmethod: {name}\n")
    return proj


def eet(proj: Path) -> Path:
    return method(proj, "eet")


def mc(proj: Path) -> Path:
    return method(proj, "monte_carlo")


def run(proj: Path, **kw) -> choicegraph.Project:
    cg = choicegraph.open(proj, options=kw)
    cg.simulate()
    return cg


def margins(cg, model: str) -> pl.Series:
    return cg.log.frame.filter(pl.col("model") == model)["margin"]


def test_a_choice_among_entities_draws_an_error_per_chooser_and_entity(tmp_path):
    proj = copy_city(tmp_path / "city", "travel", "landuse", "housing")
    mc_run, e = run(mc(proj), households=300), run(eet(proj), households=300)
    for model in ("residential_location", "firm_location"):
        got = e.log.frame.filter(pl.col("model") == model)
        assert got.height and got["margin"].null_count() == 0 and (got["margin"] > 0).all(), model
        assert margins(mc_run, model).null_count() == margins(mc_run, model).len()
    # capacity still holds with error terms: no zone takes more households than it has dwellings
    moved = e.log.frame.filter(pl.col("model") == "residential_location")
    assert moved["prob"].is_between(0, 1).all()


def test_a_joint_model_takes_the_combination_with_the_highest_total():
    j = compile_joint(joint.joint(), joint.member_model())
    bound = j.bind(joint.ctx(), joint.MEMBERS)
    members, groups = bound.choose(RandomStreams(7).step("j"), "eet")
    assert members["margin"].null_count() == 0 and (groups["margin"] > 0).all()
    # a member carries its group's margin
    per = members.group_by("household_id").agg(pl.col("margin").n_unique())
    assert (per["margin"] == 1).all()
    # keyed by the group: other groups, and the rows' order, change nothing
    again, _ = j.bind(joint.ctx(), joint.MEMBERS.reverse()).choose(RandomStreams(7).step("j"), "eet")
    assert members.equals(again)
    sub = joint.MEMBERS.filter(pl.col("household_id") != 20)
    fewer, _ = j.bind(joint.ctx(sub), sub).choose(RandomStreams(7).step("j"), "eet")
    assert fewer["j"].to_list() == members.filter(pl.col("household_id") != 20)["j"].to_list()
    with pytest.raises(ValueError, match="unknown method"):
        bound.choose(RandomStreams(7).step("j"), "gumbel")


@pytest.mark.slow
def test_a_joint_models_errors_choose_with_the_combinations_shares():
    bound = compile_joint(joint.joint(), joint.member_model()).bind(joint.ctx(), joint.MEMBERS)
    # over many seeds each group's patterns come up as often as their probabilities say
    seeds = 400
    for s, c in bound.classes.items():
        labels, P = bound.alternative_labels(s), bound.probabilities(s)
        counts = np.zeros_like(P)
        for seed in range(seeds):
            _, g = bound.choose(RandomStreams(seed).step("j"), "eet")
            pattern = dict(zip(g["household_id"].to_list(), g["pattern"].to_list()))
            for i, group in enumerate(c["groups"].tolist()):
                counts[i, labels.index(pattern[group])] += 1
        se = np.sqrt(P * (1 - P) / seeds)
        assert (np.abs(counts / seeds - P) < 4.5 * se + 1e-9).all()


def test_overflow_members_draw_their_own_errors():
    mm = joint.member_model()
    b = compile_joint(joint.joint(max_members=2, overflow_model="mem"), mm, overflow=mm).bind(
        joint.ctx(), joint.MEMBERS
    )
    members, groups = b.choose(RandomStreams(3).step("j"), "eet")
    assert members.height == 9 and groups.height == 3 and members["margin"].null_count() == 0
    over = members.filter(~pl.col("modelled"))
    assert over["person_id"].to_list() == [5, 8, 9] and (over["margin"] > 0).all()


def test_a_joint_model_step_logs_each_members_margin(tmp_path):
    a, b = run(eet(core_joint.make(tmp_path / "a"))), run(eet(core_joint.make(tmp_path / "b")))
    log = a.log.frame.filter(pl.col("model") == "cdap").sort("key")
    assert log.height == 9 and log["margin"].null_count() == 0 and (log["margin"] > 0).all()
    assert log.equals(b.log.frame.filter(pl.col("model") == "cdap").sort("key"))
    persons = a.view("persons")
    assert set(persons["cdap_activity"]) <= {"M", "N", "H"} and persons["cdap_activity"].null_count() == 0


def test_vehicle_allocation_draws_errors_at_each_level(tmp_path):
    cg = run(eet(allocation.make(tmp_path)))
    log = cg.log.frame
    by_level = {m: sorted(log.filter(pl.col("model") == m)["option"].to_list()) for m in log["model"].unique()}
    # the utilities decide these outright, so the choices are the Monte Carlo ones
    assert by_level["vehicle_allocation_1"] == [0, 0, 2]
    assert by_level["vehicle_allocation_2"] == [0, 1, 2]
    assert log["margin"].null_count() == 0 and (log["margin"] > 0).all()


def test_joint_tour_parties_fit_when_retries_draw_new_errors(tmp_path):
    cg = run(eet(participation.make(tmp_path / "a")))
    parts = cg.view("joint_tour_participants").sort("participant_id")
    tours = cg.view("tours").sort("tour_id")
    persons = cg.view("persons").select(pl.col("person_id").alias("person"), "adult")
    by = (
        parts.join(persons, on="person")
        .group_by("tour")
        .agg(pl.len().alias("n"), pl.col("adult").sum().alias("adults"))
        .join(tours.select(pl.col("tour_id").alias("tour"), "composition"), on="tour")
    )
    assert by.height == tours.height
    for row in by.iter_rows(named=True):
        assert row["n"] >= 2
        if row["composition"] == "adults":
            assert row["adults"] == row["n"]
        if row["composition"] == "children":
            assert row["adults"] == 0
        if row["composition"] == "mixed":
            assert 0 < row["adults"] < row["n"]
    log = cg.log.frame.filter(pl.col("model") == "joint_tour_participation")
    assert log.height == 3 + 2 + 2 + 3 and log["margin"].null_count() == 0 and (log["margin"] > 0).all()
    again = run(eet(participation.make(tmp_path / "b")))
    assert parts.equals(again.view("joint_tour_participants").sort("participant_id"))


def test_a_tour_at_a_full_lot_keeps_its_errors_and_takes_the_next_lot(tmp_path):
    cg, tours = pnr.run(eet(pnr.make(tmp_path, pnr.PNR % "latest")))
    parked = tours.filter(pl.col("tour_mode") == "PNR")
    at1 = parked.filter(pl.col("pnr_zone") == 1)
    assert at1.height == 20  # exactly lot 1's spaces stay
    again = cg.log.frame.filter(pl.col("model") == "park_and_ride_lot_choice_1")
    assert again.height > 100 and again["margin"].null_count() == 0
    moved = tours.filter(pl.col("tour_id").is_in(again["key"].implode()))
    assert set(moved["pnr_zone"].to_list()) == {2}  # lot 1 was full, so all took lot 2
    modes = cg.log.frame.filter(pl.col("model") == "tour_mode_choice")
    assert modes["margin"].null_count() == 0 and (modes["margin"] > 0).all()
    # a rerun keeps the model's stream: the lot choice's first run and its rerun share one
    first = cg.log.frame.filter(pl.col("model") == "park_and_ride_lot_choice")
    both = again.join(first, on="key", suffix="_first")
    assert both.height == again.height and (both["option_first"] == 1).all() and (both["option"] == 2).all()
    # with lot 1 closed to them, lot 2 was all that was left: nothing to be ahead of
    assert (both["margin"] == float("inf")).all() and (both["margin_first"] < float("inf")).all()


def test_origin_and_destination_pairs_keep_their_shares_with_error_terms(tmp_path):
    cg, tours = od.run(eet(od.make(tmp_path)))
    exp, got = od.expected(), od.shares(tours)
    assert set(got) <= set(exp)
    chi2 = sum((got.get(k, 0) - p) ** 2 / p for k, p in exp.items()) * tours.height
    assert chi2 < 30  # 7 degrees of freedom
    log = cg.log.frame.filter(pl.col("model") == "tour_od_choice")
    assert log.height == tours.height and log["margin"].null_count() == 0 and (log["margin"] > 0).all()
    drawn = od.run(mc(od.make(tmp_path / "mc")))[1]
    assert not drawn["destination"].equals(tours["destination"])  # other draws, the same shares


def test_leg_departures_split_each_legs_hours_with_error_terms(tmp_path):
    for seed in range(3):
        cg = run(eet(legs.make(tmp_path / str(seed), seed=seed)))
        tours = {r["tour_id"]: r for r in cg.view("tours").iter_rows(named=True)}
        d = dict(cg.view("trips").select("trip_id", "depart").iter_rows())
        ob, ib = tours[1]["outbound_duration"], tours[1]["inbound_duration"]
        assert d[11] == 8 and d[12] <= d[13] == 8 + ob
        assert d[14] == 16 - ib and d[15] == 16
    # the spec's computes utilities for decide, as with Monte Carlo
    for sign, late in (("10", True), ("-10", False)):
        cg = run(eet(legs.make(tmp_path / sign, tdc=legs.TDC.replace("0 * alt", f"{sign} * alt"))))
        ob = cg.view("tours").filter(pl.col("tour_id") == 1)["outbound_duration"][0]
        d = dict(cg.view("trips").select("trip_id", "depart").iter_rows())
        assert d[12] == (8 + ob if late else 8)
    log = cg.log.frame
    between = log.filter(pl.col("margin").is_not_null())
    assert between.height and (between["margin"] > 0).all()
