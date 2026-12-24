"""The activitysim.allocation kind: which household vehicle each tour uses, per occupancy level."""

import polars as pl
import pytest

import choicegraph
from choicegraph.core.lint.graph import describe
from choicegraph.errors import SpecError

ENTITIES = """
entities:
  households:
    key: household_id
    attrs: [cars]
  persons:
    key: person_id
    links: {household: {to: households}}
  tours:
    key: tour_id
    attrs: [vehicle_occup_1]
    links: {person: {to: persons}}
  vehicles:
    key: vehicle_id
    attrs: [vehicle_num, body_type, age, fuel_type]
    links: {household: {to: households}}
"""

# a lone rider takes the household's first vehicle, a group of 2 or more its second,
# a household with one vehicle always takes it, and one with none borrows one
SPEC = """
model: vehicle_allocation
unit: tours
prepare:
  derived:
    occup: 1
    cars: person.household.cars
alternatives: [veh_num1, veh_num2, non_hh_veh]
availability:
  veh_num1: chooser.cars >= 1
  veh_num2: chooser.cars >= 2
attributes:
  veh_num1: {is_veh_num1: 1, is_veh_num1_veh_num2: 1}
  veh_num2: {is_veh_num1_veh_num2: 1, is_veh_num2: 1}
utilities:
  - is_veh_num1 * (30 * (chooser.occup < 1.5))
  - is_veh_num1_veh_num2 * 15
  - is_veh_num2 * (30 * (chooser.occup >= 1.5))
"""

DATA = """
import polars as pl

def build(world, **_):
    world.add("households", pl.DataFrame({"household_id": [1, 2, 3], "cars": [2, 1, 0]}))
    world.add("persons", pl.DataFrame({"person_id": [10, 20, 30]}))
    world.link("persons.household", [10, 20, 30], [1, 2, 3])
    world.add("tours", pl.DataFrame({"tour_id": [100, 200, 300], "vehicle_occup_1": [None, None, None]},
                                    schema={"tour_id": pl.Int64, "vehicle_occup_1": pl.String}))
    world.link("tours.person", [100, 200, 300], [10, 20, 30])
    world.add("vehicles", pl.DataFrame({"vehicle_id": [11, 12, 21], "vehicle_num": [1, 2, 1],
        "body_type": ["Car", "SUV", "Van"], "age": [3, 7, 12], "fuel_type": ["Gas", "BEV", "Hybrid"]}))
    world.link("vehicles.household", [11, 12, 21], [1, 1, 2])
"""


def make(tmp_path, with_="{levels: [1, 2, 3.5]}", spec=SPEC):
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("seed: 1\ndata: data.py:build\nrun: [travel]\n")
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "package.yaml").write_text(
        f"package: travel\nsteps:\n  - model: models/va.yaml\n    kind: activitysim.allocation\n    with: {with_}\n"
    )
    (pkg / "models" / "va.yaml").write_text(spec)
    return tmp_path


def test_each_level_writes_the_chosen_vehicle_type_or_non_hh_veh(tmp_path):
    cg = choicegraph.open(make(tmp_path))
    cg.simulate()
    tours = cg.view("tours").sort("tour_id")
    # level 1 is declared, so it is stored
    assert tours["vehicle_occup_1"].to_list() == ["Car_3_Gas", "Van_12_Hybrid", "non_hh_veh"]
    log = cg.log.frame
    assert "does not record reasons" in cg.log.where(model=log["model"][0]).explain().text
    by_level = {m: sorted(log.filter(pl.col("model") == m)["option"].to_list()) for m in log["model"].unique()}
    assert by_level["vehicle_allocation_1"] == [0, 0, 2]
    # 2 and 3.5 pick the second vehicle where the household has one, else the first
    assert by_level["vehicle_allocation_2"] == [0, 1, 2]
    assert by_level["vehicle_allocation_3_5"] == [0, 1, 2]
    step = cg.progress.frame().filter(name="va").row(0, named=True)
    assert step["engine"] == "numpy" and step["numpy_pairs"] > 0 and step["kernel_note"] is None  # not blank


def test_the_log_has_the_logsum_of_each_tours_vehicles(tmp_path):
    cg = choicegraph.open(make(tmp_path))
    cg.simulate()
    log = cg.log.frame.sort("key")
    level = lambda name: log.filter(pl.col("model") == f"vehicle_allocation_{name}")["logsum"].to_list()
    # the best vehicle's utility is far above the others': 45 for the one the level favours, 15 for the other
    assert level("1") == pytest.approx([45, 45, 0])
    assert level("2") == level("3_5") == pytest.approx([45, 15, 0], abs=1e-6)


@pytest.mark.parametrize("with_", ["{levels: [1, 2]}", "{levels: [1, 2], prefix: car, keep: [age]}"])
def test_lints_clean(tmp_path, with_):
    g = describe(make(tmp_path, with_=with_))
    assert not g.problems, g.problems


def test_keep_writes_columns_of_the_chosen_vehicle(tmp_path):
    cg = choicegraph.open(make(tmp_path, with_="{levels: [1, 2], keep: [age]}"))
    cg.simulate()
    tours = cg.view("tours").sort("tour_id")
    assert tours["vehicle_occup_1_age"].to_list() == [3, 12, None]  # none from outside the household
    assert tours["vehicle_occup_2_age"].to_list() == [7, 12, None]


def test_the_alternatives_must_be_the_vehicles_by_number_then_non_hh_veh(tmp_path):
    spec = SPEC.replace("[veh_num1, veh_num2, non_hh_veh]", "[veh_num2, veh_num1, non_hh_veh]")
    with pytest.raises(SpecError, match="the alternatives must be"):
        choicegraph.open(make(tmp_path, spec=spec)).simulate()


def test_with_takes_levels(tmp_path):
    with pytest.raises(SpecError, match="with: takes levels"):
        choicegraph.open(make(tmp_path, with_="{occupancy: [1]}")).simulate()


@pytest.mark.parametrize("method", ["monte_carlo", "eet"])
def test_chunks_choose_what_one_chunk_chooses(tmp_path, method):
    from choicegraph.core.choices.choice import METHOD
    from choicegraph.core.choices.chunks import chunked

    def run(path, mb):
        token = METHOD.set(method)
        try:
            with chunked(mb):
                cg = choicegraph.open(make(path))
                cg.simulate()
        finally:
            METHOD.reset(token)
        return cg.log.frame.sort("model", "chooser_id" if "chooser_id" in cg.log.frame.columns else "key")

    assert run(tmp_path / "a", None).equals(run(tmp_path / "b", 1e-9))
