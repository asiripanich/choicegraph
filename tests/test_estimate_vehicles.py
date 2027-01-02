"""Estimating the vehicles: their types, chosen one after the other, and which of them each tour takes. On a survey of
what a run of a tiny project chose."""

import numpy as np
import polars as pl
import pytest

import fleet_project
from choicegraph.cli import main
from choicegraph.core.estimation import estimation_file
from choicegraph.core.estimation.estimation_data import NOT_AN_ALTERNATIVE
from choicegraph.errors import SpecError
from choicegraph.testing import LOG_DIGITS
from surveydata import ask, bundle_of, fit_of, ran, survey_of, tables_of, within

BOTH = "survey: ../../survey\nmodels:\n  vehicle_type:\n  vehicle_use:\n"
TYPE = "survey: ../../survey\nmodels:\n  vehicle_type:\n"
USE = "survey: ../../survey\nmodels:\n  vehicle_use:\n"
TABLES = ("households", "persons", "vehicles", "tours")
OCCUPS = ("vehicle_occup_1", "vehicle_occup_2", "vehicle_occup_3_5")


def surveyed(root, tables, declares=OCCUPS):
    """The survey project of these tables, with the tours columns it `declares`."""
    at = survey_of(root, tables)
    if declares:
        (at / "packages/travel/entities.yaml").write_text(
            f"entities:\n  tours: {{key: tour_id, attrs: [far, {', '.join(declares)}]}}\n"
        )
    return at


def one_level(tours: pl.DataFrame) -> pl.DataFrame:
    """The tours as a survey knows them: the vehicle at the one level they had, none for every fourth tour."""
    turn = pl.int_range(pl.len()) % 4
    return tours.with_columns(pl.when(turn == i).then(pl.col(c)).alias(c) for i, c in enumerate(OCCUPS))


@pytest.fixture(scope="module")
def fleet(tmp_path_factory):
    """(the project's folder, its run of 40 households)."""
    root = fleet_project.make(tmp_path_factory.mktemp("fleet"))
    return root, ran(root)


@pytest.fixture
def own(fleet, tmp_path):
    """The same project in a folder of its own, to give it other surveys: (its folder, the run's tables)."""
    return fleet_project.make(tmp_path / "own"), tables_of(fleet[1], *TABLES)


def problems(root, body) -> str:
    ask(root, body)
    found = estimation_file.survey(root, "modes")
    return "\n".join(found.problems).replace("\\", "/")


# ---------------------------------------------------------------- the type of each vehicle, one after the other
def test_each_vehicle_is_computed_as_the_run_did_after_the_ones_before_it(fleet, own):
    root, tables = own
    surveyed(root, tables)
    ask(root, BOTH)
    b, done = bundle_of(root, "modes", "vehicle_type")
    theirs = fleet[1].model("vehicle_type").utilities().with_columns(pl.col("alternative").cast(pl.Int64))
    both = b.utilities().join(
        theirs, left_on=["vehicle_id", "alternative"], right_on=["key", "alternative"], suffix="_run", validate="1:1"
    )
    assert done.written == tables["vehicles"].height and both.height == 6 * done.written
    np.testing.assert_allclose(both["utility"], both["utility_run"], rtol=0, atol=1e-12)
    seconds = b.choosers.join(tables["vehicles"].select("vehicle_id", "vehicle_num"), on="vehicle_id")
    assert seconds.filter(pl.col("vehicle_num") == 1)["has_van"].any() is False
    assert seconds.filter(pl.col("vehicle_num") == 2)["has_van"].any()


def test_a_survey_needs_only_what_tells_the_types_apart(own):
    """The cost of each vehicle follows from its type: neither model needs it from the survey."""
    root, tables = own
    survey = surveyed(root, tables)
    ask(root, BOTH)
    whole = {m: bundle_of(root, "modes", m)[0].utilities() for m in ("vehicle_type", "vehicle_use")}
    tables["vehicles"].drop("cost").write_parquet(survey / "inputs/vehicles.parquet")
    found = estimation_file.survey(root, "modes")
    assert not found.problems
    assert "observed: vehicles.body_type, age, fuel_type\n" in "\n".join(found.lines()) + "\n"
    for model, utilities in whole.items():
        assert bundle_of(root, "modes", model)[0].utilities().equals(utilities)
    tables["vehicles"].drop("age").write_parquet(survey / "inputs/vehicles.parquet")
    assert "age" in problems(root, TYPE) and "vehicle_type chooses it" not in problems(root, TYPE)


def test_a_vehicle_that_is_no_alternative_still_counts_for_the_next(own):
    root, tables = own
    odd = tables["vehicles"].filter(vehicle_num=2)["household"][0]
    first = (pl.col("household") == odd) & (pl.col("vehicle_num") == 1)
    tables["vehicles"] = tables["vehicles"].with_columns(
        body_type=pl.when(first).then(pl.lit("Van")).otherwise("body_type"),
        age=pl.when(first).then(77).otherwise("age"),
    )
    surveyed(root, tables)
    ask(root, TYPE)
    b, done = bundle_of(root, "modes", "vehicle_type")
    assert done.left_out == {NOT_AN_ALTERNATIVE: 1}
    second = tables["vehicles"].filter(household=odd, vehicle_num=2)["vehicle_id"][0]
    assert b.choosers.filter(vehicle_id=second)["has_van"].item() is True


def test_a_filter_that_reads_the_rounds_before_is_refused(fleet, tmp_path):
    spec = fleet_project.TYPE.replace("unit: vehicles\n", "unit: vehicles\nfilter: household.n_vans == 0\n")
    root = fleet_project.make(tmp_path, type_spec=spec)
    surveyed(root, tables_of(fleet[1], *TABLES))
    ask(root, TYPE)
    with pytest.raises(SpecError, match="its filter: reads what the rounds before chose"):
        bundle_of(root, "modes", "vehicle_type")


# ---------------------------------------------------------------- the vehicle of each tour
def test_each_tour_is_computed_at_the_number_of_people_it_had(fleet, own):
    root, tables = own
    tables["tours"] = one_level(tables["tours"])
    surveyed(root, tables)
    ask(root, USE)
    b, done = bundle_of(root, "modes", "vehicle_use")
    assert (done.choosers, done.written) == (80, 60) and list(done.left_out.values()) == [20]
    assert b.key == "choice_id" and set(b.choosers["occup"]) == {1.0, 2.0, 3.5}
    chance = b.utilities().with_columns(p=pl.col("utility").exp() / pl.col("utility").exp().sum().over("choice_id"))
    chance = chance.join(b.choosers.select("choice_id", "tour_id", "occup"), on="choice_id")
    for level, name in ((1.0, "1"), (2.0, "2"), (3.5, "3_5")):
        logged = fleet[1].log.choices(f"vehicle_use_{name}")
        mine = chance.filter(pl.col("occup") == level).with_columns(
            option=pl.col("alternative").replace_strict({"veh_num1": 0, "veh_num2": 1, "non_hh_veh": 2})
        )
        both = mine.join(logged, left_on=["tour_id", "option"], right_on=["key", "option"], validate="1:1")
        assert both.height == 20
        np.testing.assert_allclose(both["p"], both["prob"], rtol=0, atol=LOG_DIGITS)


def test_a_vehicle_is_named_by_its_number_or_its_type(own):
    root, tables = own
    homes = tables["households"].filter(cars=2)["household_id"][:1]
    twins = pl.col("household").is_in(homes.implode())
    tables["vehicles"] = tables["vehicles"].with_columns(
        pl.when(twins).then(pl.lit("Van")).otherwise("body_type").alias("body_type"),
        pl.when(twins).then(1).otherwise("age").alias("age"),
        pl.when(twins).then(pl.lit("Gas")).otherwise("fuel_type").alias("fuel_type"),
        pl.when(twins).then(3.0).otherwise("cost").alias("cost"),
    )
    person = homes[0] * 10
    said = ["Van_1_Gas", "2", "veh_num1", "non_hh_veh", "Truck", ""]
    tables["tours"] = pl.DataFrame(
        {"tour_id": range(1, 7), "far": 0, "person": person, "vehicle_occup_2": said},
        schema_overrides={"far": pl.Int64},
    )
    surveyed(root, tables, OCCUPS[1:2])
    ask(root, USE)
    b, done = bundle_of(root, "modes", "vehicle_use")
    assert b.choosers["observed"].to_list() == ["veh_num1", "veh_num2", "veh_num1", "non_hh_veh"]
    left = pl.read_parquet(b.folder / "left_out.parquet")
    assert left.select("tour_id", "observed").rows() == [(5, "Truck"), (6, None)]


def test_check_says_how_a_survey_holds_the_vehicle_of_a_tour(own, capsys):
    root, tables = own
    tables["tours"] = one_level(tables["tours"])
    survey = surveyed(root, tables)
    ask(root, USE)
    assert main(["check", str(root), "--estimation", "modes"]) == 0
    assert (
        "observed: tours.vehicle_occup_1, vehicle_occup_2, vehicle_occup_3_5, each a choice" in capsys.readouterr().out
    )
    assert "leave observed: out" in problems(root, USE.replace("use:", "use: {observed: tours.vehicle_occup_1}"))
    (survey / "packages/travel/entities.yaml").unlink()
    assert "vehicle_use makes a choice for each of vehicle_occup_1, vehicle_occup_2, vehicle_occup_3_5: declare" in (
        problems(root, USE)
    )


# ---------------------------------------------------------------- the fit
@pytest.mark.slow
def test_the_fit_finds_what_the_vehicles_were_chosen_with(tmp_path):
    root = fleet_project.make(tmp_path, homes=4000)
    tables = tables_of(ran(root), *TABLES)
    tables["tours"] = one_level(tables["tours"])
    surveyed(root, tables)
    models = root / "packages/travel/models"
    for name, values in (("type", fleet_project.TYPE_VALUES), ("use", fleet_project.USE_VALUES)):
        (models / f"{name}.csv").write_text(fleet_project.coefficients(dict.fromkeys(values, 0.0)))
    each = (
        "parameters:\n  - rows: {vehicle_type: '*'}\n    group: each\n  - rows: {vehicle_use: '*'}\n    group: each\n"
    )
    ask(root, BOTH + each)
    assert fit_of(root).converged
    within(root, "vehicle_type", {f"{k}": v for k, v in fleet_project.TYPE_VALUES.items()})
    within(root, "vehicle_use", {f"{k}": v for k, v in fleet_project.USE_VALUES.items()})
