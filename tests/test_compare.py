"""choicegraph compare: a scenario's saved run beside its base run (core.compare)."""

import json

import numpy as np
import polars as pl
import pytest
import yaml

from choicegraph.cli import main
from choicegraph.core.compare import compare, road_totals, side_by_side, transit_totals
from choicegraph.skimstore import write_omx
from choicegraph.spec import SpecError
from citydata import copy_city

OPT = ["--option", "households=30", "-q", "--no-compile"]


@pytest.fixture()
def city(tmp_path):
    """The test city run as it is (runs/base) and with walking made rare (runs/short_walks)."""
    proj = copy_city(tmp_path / "city")
    spec = proj / "packages" / "travel" / "models" / "tour_mode.yaml"
    spec.write_text(spec.read_text().replace("od.dist <= 3", "od.dist <= c.walk_limit"))
    (proj / "constants.yaml").write_text("walk_limit: 3\n")
    (proj / "scenarios").mkdir()
    (proj / "scenarios" / "short_walks.yaml").write_text(yaml.safe_dump({"constants": {"walk_limit": 0.5}}))
    assert main(["run", str(proj), *OPT]) == 0
    assert main(["run", str(proj), "--scenario", "short_walks", *OPT]) == 0
    return proj


def test_compare_puts_every_summary_beside_the_base(city, capsys):
    capsys.readouterr()
    assert main(["compare", "short_walks", str(city)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("short_walks beside base") and "peak memory (GB)" in out
    folder = city / "runs" / "short_walks" / "compare"
    assert json.loads((folder / "compare.json").read_text()) == {
        "base": "base",
        "scenario": "short_walks",
        "left_out_households": {"base": 0, "short_walks": 0},
        "told_differently": [],
    }
    periods = pl.read_csv(folder / "summaries" / "tour_periods.csv")
    assert periods.columns == [
        "purpose", "period", "count_base", "count_scenario", "count_change",
        "share_base", "share_scenario", "share_change",
    ]  # fmt: skip
    base = pl.read_csv(city / "runs" / "base" / "outputs" / "travel" / "summaries" / "tour_periods.csv")
    assert periods["count_base"].sum() == base["count"].sum()
    assert (periods["count_scenario"] - periods["count_base"] == periods["count_change"]).all()
    runs = pl.read_csv(folder / "runs.csv")
    assert runs["measure"].to_list()[:2] == ["seconds", "peak memory (GB)"]
    assert sorted(p.name for p in (folder / "summaries").iterdir()) == [
        "household_income.csv", "tour_count.csv", "tour_periods.csv",
    ]  # fmt: skip


def test_households_either_run_skipped_are_left_out_of_both(city, capsys):
    scen = city / "runs" / "short_walks"
    households = pl.read_csv(city / "runs" / "base" / "outputs" / "travel" / "summaries" / "household_income.csv")
    one = int(pl.read_parquet(next((scen / "state").rglob("households*.parquet")))["hh_id"][0])
    skipped = pl.DataFrame({"household": [one], "model": ["tour_mode"]}, schema_overrides={"household": pl.Int64})
    skipped.write_parquet(scen / "outputs" / "skipped_households.parquet")
    capsys.readouterr()
    assert main(["compare", "short_walks", str(city)]) == 0
    assert "households left out of both runs: those a run skipped (1 by short_walks)" in capsys.readouterr().out
    income = pl.read_csv(scen / "compare" / "summaries" / "household_income.csv")
    assert income["count_base"].sum() == households["count"].sum() - 1  # the base's own summaries, without it
    assert income["count_scenario"].sum() == households["count"].sum() - 1


def test_trip_matrices_and_road_volumes_are_added_up(city):
    for name, scale in (("base", 1.0), ("short_walks", 2.0)):
        out = city / "runs" / name / "outputs" / "roads"
        out.mkdir()
        write_omx(out / "trips_am.omx", np.array([1, 2]), [("car", np.full((2, 2), scale))])
        pl.DataFrame(
            {
                "link_id": [1, 2],
                "period": ["AM", "PM"],
                "time": [6.0, 30.0],
                "volume": [10.0 * scale, 2.0],
                "distance": [1.5, 4.0],
            }  # fmt: skip
        ).write_parquet(out / "links.parquet")
    roads = road_totals(city / "runs" / "base")
    assert roads.filter(pl.col("period") == "all").rows() == [
        ("all", "vehicle_distance", 23.0),
        ("all", "vehicle_hours", 2.0),
    ]
    result = compare(city / "runs" / "short_walks", city / "runs" / "base")
    assert result.trips.row(0) == ("roads/trips_am.omx", "car", 4.0, 8.0, 4.0)
    am = result.roads.filter(pl.col("period") == "AM")
    assert am["measure"].to_list() == ["vehicle_distance", "vehicle_hours"] and am["change"].to_list() == [15.0, 1.0]
    lines = result.lines()
    assert any(line.startswith("vehicle distance") and "+15 (+65.2%)" in line for line in lines)


def test_transit_riders_are_added_up(city):
    for name, scale in (("base", 1.0), ("short_walks", 3.0)):
        out = city / "runs" / name / "outputs" / "transit"
        out.mkdir()
        pl.DataFrame(
            {
                "segment_id": [1, 2, 1],
                "line": ["A", "A", "A"],
                "type": ["local", "local", "local"],
                "period": ["AM", "AM", "PM"],
                "minutes": [6.0, 3.0, 6.0],
                "distance": [1.0, 0.5, 1.0],
                "boardings": [10.0 * scale, 0.0, 4.0],
                "load": [10.0 * scale, 10.0 * scale, 4.0],
            }  # fmt: skip
        ).write_parquet(out / "transit.parquet")
    riders = transit_totals(city / "runs" / "base")
    assert riders.filter((pl.col("period") == "all") & (pl.col("type") == "all")).rows() == [
        ("all", "all", "boardings", 14.0),
        ("all", "all", "passenger_hours", 1.9),  # (10 x 6 + 10 x 3 + 4 x 6) / 60
        ("all", "all", "passenger_distance", 19.0),
    ]
    result = compare(city / "runs" / "short_walks", city / "runs" / "base")
    am = result.transit.filter((pl.col("period") == "AM") & (pl.col("type") == "local"))
    assert am["measure"].to_list() == ["boardings", "passenger_hours", "passenger_distance"]
    assert am["change"].to_list() == pytest.approx([20.0, 3.0, 30.0])
    assert any(line.startswith("transit boardings") and "+20 (+142.9%)" in line for line in result.lines())


def test_rows_only_one_run_has_count_zero_and_rows_without_keys_match_in_order():
    base = pl.DataFrame({"mode": ["car", "walk"], "count": [3.0, 1.0]})
    scen = pl.DataFrame({"mode": ["car", "bike"], "count": [2.0, 2.0]})
    out = side_by_side(base, scen, ["mode"])
    assert out.rows() == [("bike", 0.0, 2.0, 2.0), ("car", 3.0, 2.0, -1.0), ("walk", 1.0, 0.0, -1.0)]
    assert side_by_side(base, scen, ["mode"], zero=False)["count_scenario"].to_list() == [2.0, 2.0, None]
    total = side_by_side(pl.DataFrame({"count": [4.0]}), pl.DataFrame({"count": [5.0]}), [])
    assert total.rows() == [(4.0, 5.0, 1.0)]


def test_compare_needs_a_finished_base(city):
    meta = city / "runs" / "base" / "run.json"
    meta.write_text(meta.read_text().replace('"status": "finished"', '"status": "failed"'))
    with pytest.raises(SpecError, match="the run is failed; compare reads finished runs"):
        compare(city / "runs" / "short_walks", city / "runs" / "base")
    with pytest.raises(SpecError, match="give --base another run"):
        compare(city / "runs" / "short_walks", city / "runs" / "short_walks")
    (city / "runs" / "base" / "run.json").unlink()
    assert main(["compare", "short_walks", str(city)]) == 2  # no base run to compare with


def test_compare_stops_when_the_runs_are_of_different_people(city, capsys):
    base, scen = city / "runs" / "base", city / "runs" / "short_walks"
    meta = scen / "run.json"
    was = json.loads(meta.read_text())
    meta.write_text(json.dumps({**was, "sample_rates": {"households": 0.2}}))
    with pytest.raises(SpecError, match="base ran all households and short_walks 20% of households, .*--anyway"):
        compare(scen, base)
    meta.write_text(json.dumps({**was, "seed": 7, "options": {**was["options"], "households": 60}}))
    assert main(["compare", "short_walks", str(city)]) == 2
    capsys.readouterr()
    assert main(["compare", "short_walks", str(city), "--anyway"]) == 0
    out = capsys.readouterr().out
    assert "note: base ran with seed 42 and short_walks with seed 7" in out
    assert "note: option households: base 30, short_walks 60" in out
    assert len(json.loads((scen / "compare" / "compare.json").read_text())["told_differently"]) == 2


def test_compare_does_not_name_an_option_the_scenario_sets(city):
    base, scen = city / "runs" / "base", city / "runs" / "short_walks"
    was = json.loads((scen / "run.json").read_text())
    source = {**was["option_sources"], "fare": "scenarios/short_walks.yaml"}
    (scen / "run.json").write_text(
        json.dumps({**was, "options": {**was["options"], "fare": 3}, "option_sources": source})
    )
    assert compare(scen, base).told == []
