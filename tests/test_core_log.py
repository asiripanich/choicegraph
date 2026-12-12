"""The choice log: records, views, queries, explain and storage."""

import numpy as np
import polars as pl
import pytest

from choicegraph.core.decl import Declarations, load_package
from choicegraph.core.log import ChoiceLog
from choicegraph.core.store import World


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "package.yaml").write_text("""package: p
entities:
  zones: {key: zone_id, attrs: [cbd]}
  buildings: {key: bldg_id, attrs: [rent], links: {zone: {to: zones, dated: true}}}
  firms: {key: firm_id}
  tours: {key: tour_id}
""")
    decl = Declarations()
    decl.add(load_package(root))
    w = World(decl)
    w.add("zones", pl.DataFrame({"zone_id": [1, 2], "cbd": [True, False]}), 2025)
    w.add("buildings", pl.DataFrame({"bldg_id": [10, 11, 12], "rent": [5.0, 4.0, 3.0]}), 2025)
    w.link("buildings.zone", [10, 11, 12], [1, 1, 2], 2025)
    return w


def _modes(log, year=2026, run="run", options=(0, 2, 2, 1), kind="micro"):
    n = len(options)
    reasons = pl.DataFrame(
        {
            "key": np.repeat(np.arange(1, n + 1), 2),
            "option": np.repeat(options, 2),
            "term": ["time", "cost"] * n,
            "value": [-1.0, 0.5] * n,
        }
    )
    log.record(
        run=run,
        year=year,
        model="tour_mode",
        chooser="tours",
        keys=np.arange(1, n + 1),
        options=options,
        prob=[0.5, 0.4, 0.6, 0.3],
        logsum=[0.1] * n,
        weight=[1.0] * n,
        labels=["car", "bus", "walk"],
        kind=kind,
        reasons=reasons,
    )


def test_view_decodes_labels(world):
    log = ChoiceLog(world)
    _modes(log)
    v = log.view("tour_mode", year=2026)
    assert v.columns == ["key", "tour_mode", "prob"]
    assert v["tour_mode"].to_list() == ["car", "walk", "walk", "bus"]
    s = log.where(model="tour_mode").shares().sort("label")
    assert s["label"].to_list() == ["bus", "car", "walk"] and s["share"].to_list() == [0.25, 0.25, 0.5]


def test_view_of_whole_number_alternatives_is_a_number_column(world):
    log = ChoiceLog(world)
    log.record(
        run="run",
        year=2026,
        model="cars",
        chooser="tours",
        keys=np.arange(1, 4),
        options=[2, 0, 1],
        prob=[0.5] * 3,
        logsum=[0.1] * 3,
        weight=[1.0] * 3,
        labels=["0", "1", "2"],
    )
    v = log.view("cars", year=2026)
    assert v["cars"].dtype == pl.Int64 and v["cars"].to_list() == [2, 0, 1]


def test_rerun_replaces_the_same_run_year_and_model(world):
    log = ChoiceLog(world)
    _modes(log)
    _modes(log, options=(1, 1, 1, 1))
    _modes(log, year=2027)
    assert log.frame.height == 8
    assert log.view("tour_mode", year=2026)["tour_mode"].to_list() == ["bus"] * 4
    with pytest.raises(ValueError, match="several years"):
        log.view("tour_mode")


def test_where_and_explain(world):
    log = ChoiceLog(world)
    _modes(log)
    q = log.where(model="tour_mode", year=2026, option="walk")
    assert q.frame["key"].to_list() == [2, 3]
    e = q.explain()
    assert e.count == 2
    assert e.text == "2 tours chose walk; top reasons: time -1.0, cost +0.5"
    assert str(log.where(model="tour_mode").explain()).startswith("4 tours made the tour_mode choice")


def test_chosen_attribute_reads_the_world_as_of_the_year(world):
    log = ChoiceLog(world)
    log.record(
        run="run",
        year=2026,
        model="firm_location",
        chooser="firms",
        keys=[1, 2, 3],
        options=[10, 11, 12],
        prob=[0.2, 0.3, 0.4],
        logsum=[0.0] * 3,
        weight=[1.0] * 3,
        alternatives="buildings",
    )
    assert log.where(model="firm_location", year=2026, chosen_zone=1).frame["key"].to_list() == [1, 2]
    world.link("buildings.zone", [11], [2], 2026)  # building 11 is in zone 2 from 2026
    assert log.where(model="firm_location", year=2026, chosen_zone=1).frame["key"].to_list() == [1]
    assert log.view("firm_location", year=2026)["firm_location"].to_list() == [10, 11, 12]


def test_fractional_rows_carry_weight_times_probability(world):
    log = ChoiceLog(world)
    log.record(
        run="run",
        year=2026,
        model="tour_mode",
        chooser="tours",
        keys=[1, 1, 1],
        options=[0, 1, 2],
        prob=[0.2, 0.3, 0.5],
        logsum=[0.4] * 3,
        weight=[20.0, 30.0, 50.0],
        labels=["car", "bus", "walk"],
        kind="fractional",
    )
    v = log.view("tour_mode", year=2026)
    assert v.columns == ["key", "tour_mode", "prob", "weight"]
    assert log.where(model="tour_mode", option="walk").explain().count == 50.0


def test_save_and_load(world, tmp_path):
    log = ChoiceLog(world)
    _modes(log)
    log.save(tmp_path / "log")
    again = ChoiceLog.load(tmp_path / "log")
    assert again.frame.equals(log.frame)
    assert again.reasons.equals(log.reasons)
    assert again.models == log.models
