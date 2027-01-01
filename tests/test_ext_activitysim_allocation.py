"""The activitysim.allocation kind: which household vehicle each tour uses, per occupancy level."""

import polars as pl
import pytest

import choicegraph
from allocation_project import SPEC, make
from choicegraph.core.check.graph import describe
from choicegraph.errors import SpecError


def test_each_level_writes_the_chosen_vehicle_type_or_non_hh_veh(tmp_path):
    cg = choicegraph.open(make(tmp_path))
    cg.simulate()
    tours = cg.view("tours").sort("tour_id")
    # level 1 is declared, so it is stored
    assert tours["vehicle_occup_1"].to_list() == ["Car_3_Gas", "Van_12_Hybrid", "non_hh_veh"]
    log = cg.log.frame
    assert "this kind of model keeps no reasons" in cg.log.where(model=log["model"][0]).explain().text
    by_level = {m: sorted(log.filter(pl.col("model") == m)["option"].to_list()) for m in log["model"].unique()}
    assert by_level["vehicle_allocation_1"] == [0, 0, 2]
    # 2 and 3.5 pick the second vehicle where the household has one, else the first
    assert by_level["vehicle_allocation_2"] == [0, 1, 2]
    assert by_level["vehicle_allocation_3_5"] == [0, 1, 2]
    # the best vehicle's utility is far above the others': 45 for the one the level favours, 15 for the other
    logsums = {m: log.filter(pl.col("model") == m).sort("key")["logsum"].to_list() for m in by_level}
    assert logsums["vehicle_allocation_1"] == pytest.approx([45, 45, 0])
    assert logsums["vehicle_allocation_2"] == pytest.approx([45, 15, 0], abs=1e-6)
    assert logsums["vehicle_allocation_3_5"] == logsums["vehicle_allocation_2"]
    step = cg.progress.frame().filter(name="va").row(0, named=True)
    assert step["engine"] == "numpy" and step["numpy_pairs"] > 0 and step["kernel_note"] is None  # not blank


def test_keep_writes_columns_of_the_chosen_vehicle(tmp_path):
    root = make(tmp_path, with_="{levels: [1, 2], prefix: car, keep: [age]}")
    assert describe(root).problems == []
    cg = choicegraph.open(root)
    cg.simulate()
    tours = cg.view("tours").sort("tour_id")
    assert tours["car_1_age"].to_list() == [3, 12, None]  # none from outside the household
    assert tours["car_2_age"].to_list() == [7, 12, None]


def test_the_alternatives_must_be_the_vehicles_by_number_then_non_hh_veh(tmp_path):
    spec = SPEC.replace("[veh_num1, veh_num2, non_hh_veh]", "[veh_num2, veh_num1, non_hh_veh]")
    with pytest.raises(SpecError, match="the alternatives must be"):
        choicegraph.open(make(tmp_path, spec=spec)).simulate()


def test_no_tours_at_all(tmp_path):
    root = make(tmp_path)
    data = root / "data.py"
    data.write_text(
        data.read_text()
        .replace(
            '"tour_id": [100, 200, 300], "vehicle_occup_1": [None, None, None]', '"tour_id": [], "vehicle_occup_1": []'
        )
        .replace("[100, 200, 300], [10, 20, 30]", "[], []")
    )
    cg = choicegraph.open(root)
    cg.simulate()
    tours = cg.view("tours")
    assert tours.height == 0 and {f"vehicle_occup_{i}" for i in ("1", "2", "3_5")} <= set(tours.columns)
