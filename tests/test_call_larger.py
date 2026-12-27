"""cg.model(name) and `explain` on the kinds that are no plain choice: a choice that is part of a larger one, or made on
tables the step itself changes (Kind.before, Kind.logged, Kind.again)."""

import re

import numpy as np
import polars as pl
import pytest

import allocation_project
import cdap_project
import choicegraph
import departures_project
import participation_project
import stops_project
from choicegraph.errors import DataError, SpecError
from choicegraph.testing import LOG_DIGITS

CROWD = """
import numpy as np, polars as pl

def build(world, **_):
    rng = np.random.default_rng(1)
    homes = np.repeat(np.arange(60), rng.integers(1, 5, 60))  # households of 1 to 4, of whom 2 choose together
    n = len(homes)
    world.add("households", pl.DataFrame({"household_id": np.arange(60)}))
    world.add("persons", pl.DataFrame({"person_id": np.arange(n), "ptype": rng.choice([1, 4, 7], n),
        "age": rng.integers(5, 90, n), "x": rng.normal(size=n), "cdap_activity": pl.Series([None] * n, dtype=pl.String)}))
    world.link("persons.household", np.arange(n), homes)
"""
WITH_JOINT = (
    "group_option:\n  label: J\n  requires: \"n('M') + n('N') >= 2\"\n"
    "  terms:\n    - {when: \"n('M') + n('N') >= 2\", coef: coef_joint}\n"
)


def cdap(folder, more="", coefs=""):
    return cdap_project.make(folder, cdap_project.CDAP + more, cdap_project.COEFS + coefs, CROWD)


def relative(folder):
    made = departures_project.make(folder, with_="{first_hour: 0, relative: true}")
    models = next(folder.rglob("ts.yaml")).parent
    (models / "ts.yaml").write_text(departures_project.RELATIVE)
    (models / "rel.csv").write_text(departures_project.REL.replace(",2,0,1,0", ",2,0.2,0.5,0.3"))
    return made


CASES = {
    "stops": (stops_project.make, ["trip_destination"], True),
    "allocation": (
        allocation_project.make,
        ["vehicle_allocation_1", "vehicle_allocation_2", "vehicle_allocation_3_5"],
        True,
    ),
    "participation": (participation_project.make, ["joint_tour_participation"], True),
    "cdap": (cdap, ["cdap"], True),
    "cdap with a joint tour": (lambda f: cdap(f, WITH_JOINT, "coef_joint,,0.5\n"), ["cdap"], True),
    "departures": (departures_project.make, ["trip_scheduling"], False),
    "departures after the trip before": (relative, ["trip_scheduling"], False),
}


def ran(folder, make, seed=3):
    project = make(folder)
    file = folder / "project.yaml"
    file.write_text(re.sub(r"seed: \d+", f"seed: {seed}", file.read_text()))
    cg = choicegraph.open(project)
    cg.simulate()
    return cg


def tables(cg):
    snap, decl = cg.world.snapshot(), cg.declarations
    return {n: snap.table(n) for n in decl.entities} | {f"link {n}": snap.links(n) for n in decl.links}


def same_as_logged(cg, name, drawn, keys=None):
    """The call gives each chooser the chance that the run logged for its choice, and makes the choice again."""
    logged = cg.log.choices(name).unique("key", keep="last", maintain_order=True).sort("key")
    if keys is not None:
        logged = logged.filter(pl.col("key").is_in(keys))
    call = cg.model(name, sample="run")
    call.only = logged["key"]
    found = call.weigh(logged.select("key", "option", "prob", "margin", "weight"), None, 2, draws=True).choosers
    both = logged.join(found, on="key")
    assert both.height == logged.height
    assert np.allclose(both["taken"], both["prob"], rtol=0, atol=LOG_DIGITS)
    assert not drawn or both["drawn"].all()


@pytest.mark.parametrize("seed", [3, 4])
@pytest.mark.parametrize("case", CASES)
def test_a_call_gives_the_chances_and_the_choices_of_the_run(tmp_path, case, seed):
    make, names, drawn = CASES[case]
    cg = ran(tmp_path / "p", make, seed)
    before = tables(cg)
    for name in names:
        same_as_logged(cg, name, drawn)
        key = cg.log.choices(name)["key"][0]
        same_as_logged(cg, name, drawn, [key])  # one chooser alone: the rest of its choice is found
        assert cg.explain(name, key=key).text and cg.explain(name, key=key, detail=True).text
    after = tables(cg)  # a call leaves the tables as they were
    assert all(rows.equals(after[name]) for name, rows in before.items())


@pytest.mark.parametrize("case", ["cdap", "participation", "departures"])
def test_a_saved_run_and_chunks_give_the_same(tmp_path, case):
    make, (name, *_), drawn = CASES[case]
    cg = ran(tmp_path / "p", make)
    cg.save(tmp_path / "saved")
    loaded = choicegraph.load(tmp_path / "saved")
    same_as_logged(loaded, name, drawn)
    whole = loaded.model(name).utilities()
    step = loaded._step(name)[1]
    step.options["chunk_mb"] = 0.001
    assert loaded.model(name).utilities().sort("key", "alternative").equals(whole.sort("key", "alternative"))


def test_a_member_is_explained_with_the_rest_of_the_household(tmp_path):
    cg = ran(tmp_path, cdap)
    size = cg.view("persons").group_by("household").agg(pl.len(), pl.col("person_id").first()).sort("household")
    alone, together = (size.filter(pl.col("len") == n)["person_id"][0] for n in (1, 2))
    assert "the rest of the household" in cg.explain("cdap", key=together, detail=True).text
    assert "the rest of the household" not in cg.explain("cdap", key=alone, detail=True).text
    call = cg.model("cdap")
    assert "b_m" in call.coefficients()["name"].to_list()
    with pytest.raises(SpecError, match="choose together takes no other coefficients"):
        call.with_coefficients({"b_m": 1.0})


def test_what_if_says_where_choices_hang_on_each_other(tmp_path):
    cg = ran(tmp_path, cdap)
    note = "Note: choices of this model hang on each other, and each is made again here with the others as they were"
    assert note in cg.explain("cdap", what_if=True).text and note in cg.explain("cdap", option="H", what_if=True).text
    alone = cg.explain("cdap", key=cg.view("persons")["person_id"][0], what_if=True).text
    assert "hang on each other" not in alone  # the others are as they were, and nobody else is asked about


def test_the_part_of_the_others_is_what_their_best_answer_is_worth(tmp_path):
    """Two people: a pattern's part is the logsum over what the other may do, with what the two get for both staying
    at home."""
    cg = ran(tmp_path, cdap)
    members = cg.view("persons").sort("person_id")
    pair = members.group_by("household", maintain_order=True).agg("person_id", "x", "ptype")
    pair = pair.filter((pl.col("ptype").list.len() == 2) & (pl.col("ptype").list.eval(pl.element() == 1).list.all()))
    (a, _), (_, x) = pair["person_id"][0].to_list(), pair["x"][0].to_list()
    told = cg.explain("cdap", key=a, detail=True).terms.filter(pl.col("label") == "the rest of the household")
    told = dict(told.select("option", "value").iter_rows())
    other = np.array([1.5 * x, -0.3, 0.0])  # M, N, H of the other
    assert told["M"] == pytest.approx(np.log(np.exp(other).sum()), abs=1e-6)
    assert told["H"] == pytest.approx(np.log(np.exp(other + [0, 0, 4.0]).sum()), abs=1e-6)


def test_a_party_is_explained_with_those_who_stayed_at_home(tmp_path):
    cg = ran(tmp_path, participation_project.make, seed=1)
    log = cg.log.labelled(cg.log.choices("joint_tour_participation"))
    home = log.filter(pl.col("label") == "not_participate")["key"].to_list()
    assert home and not set(home) & set(cg.view("joint_tour_participants")["participant_id"])
    assert "took not_participate" in cg.explain("joint_tour_participation", key=home[0]).text
    with pytest.warns(UserWarning, match="a party that does not fit its tour's composition is drawn again"):
        cg.model("joint_tour_participation").check()


def test_an_hour_is_one_of_those_the_trips_around_it_left_open(tmp_path):
    cg = ran(tmp_path, departures_project.make, seed=1)
    hour = dict(cg.view("trips").select("trip_id", "depart").iter_rows())
    assert "the only option it had" in cg.explain("trip_scheduling", key=11).text  # the first trip out
    P = cg.model("trip_scheduling").probabilities().filter(pl.col("prob") > 0)
    open_ = lambda key: sorted(map(int, P.filter(pl.col("key") == key)["alternative"]))
    assert open_(12) == [8, 9, 10] and open_(14) == list(range(max(hour[11], hour[12]), 15))
    assert open_(13) == list(range(hour[12], hour[14] + 1))
    assert f"took {hour[14]}" in cg.explain("trip_scheduling", key=14).text
    assert "took 8" in cg.explain("trip_scheduling", option=8).text
    with pytest.raises(SpecError, match="no part of its utilities is an amount"):
        cg.explain("trip_scheduling", key=14, what_if=True)
    shares = cg.model("trip_scheduling").check()
    assert set(shares["alternative"]) <= {str(h) for h in range(8, 15)}


def test_each_run_of_the_allocation_is_a_model(tmp_path):
    cg = ran(tmp_path, allocation_project.make)
    with pytest.raises(
        SpecError, match="name one of vehicle_allocation_1, vehicle_allocation_2, vehicle_allocation_3_5"
    ):
        cg.model("vehicle_allocation")
    first, second = (cg.model(f"vehicle_allocation_{n}").probabilities() for n in (1, 2))
    best = lambda P: P.sort("prob").group_by("key").agg(pl.col("alternative").last()).sort("key")["alternative"]
    assert best(first)[0] == "veh_num1" and best(second)[0] == "veh_num2"  # by how many are in the vehicle


def test_a_stop_is_chosen_from_where_the_one_before_it_was(tmp_path):
    cg = ran(tmp_path, stops_project.make)
    P = cg.model("trip_destination", sample="run").probabilities().filter(pl.col("prob") > 0)
    assert dict(P.select("key", "alternative").iter_rows()) == {11: 2, 12: 3, 21: 5}


def test_a_call_before_the_stops_are_chosen_is_refused(tmp_path):
    """Its second stops started where the leg does, as no stop had a place yet, and nothing said so."""
    cg = choicegraph.open(stops_project.make(tmp_path / "p"))
    cg.run_until("trip_destination")
    with pytest.raises(DataError, match="this project has none yet. Run it past the step, or open a finished run"):
        cg.model("trip_destination").probabilities()
    cg.simulate()
    assert cg.model("trip_destination").probabilities().height


@pytest.mark.parametrize("case", ["cdap", "participation", "departures", "allocation"])
def test_a_call_before_the_step_gives_what_the_step_will_compute(tmp_path, case):
    make, (name, *_), _ = CASES[case]
    cg = choicegraph.open(make(tmp_path / "p"))
    pkg = cg.declarations.packages[cg.packages[-1]]
    cg.run_until(pkg.steps[-1].label)
    early = cg.model(name).probabilities().sort("key", "alternative")
    cg.simulate()
    late = cg.model(name).probabilities().sort("key", "alternative")
    assert early.select("key", "alternative").equals(late.select("key", "alternative"))
    assert np.allclose(early["prob"], late["prob"], rtol=0, atol=1e-12)
