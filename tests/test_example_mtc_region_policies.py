"""examples/mtc/loop-region/policies.py: what each policy does to the data it is given, on tables made up here."""

import polars as pl
import pytest

from region_project import ROOT, load

policies = load("mtc_region_policies", ROOT / "examples" / "mtc" / "loop-region" / "policies.py")
check = load("mtc_region_check_policies", ROOT / "examples" / "mtc" / "loop-region" / "check_policies.py")

LAND_USE = pl.DataFrame(
    {"TAZ": [1, 2, 3], "COUNTY": [1, 1, 4], "area_type": [0, 3, 1], "TOTHH": [10, 20, 30], "TOTPOP": [20, 40, 60]}
    | {"AGE0519": [2, 4, 6], "HSENROLL": [0.0, 5.0, 5.0], "COLLFTE": [0.0] * 3, "COLLPTE": [0.0] * 3}
    | {name: [100, 200, 300] for name in policies.JOBS}
)
HOUSEHOLDS = pl.DataFrame({"HHID": range(1, 101), "TAZ": [2] * 100, "workers": [2] * 100})
PERSONS = pl.DataFrame(
    {
        "PERID": range(1, 301),
        "household_id": [h for h in range(1, 101) for _ in range(3)],
        "age": [40, 41, 10] * 100,
        "pemploy": [1, 2, 4] * 100,
        "ptype": [1, 2, 7] * 100,
    }
)


def test_jobs_change_only_where_asked_and_in_every_kind():
    more = policies.jobs(LAND_USE, 1.25, policies.DOWNTOWN)
    assert more["TOTEMP"].to_list() == more["RETEMPN"].to_list() == [125, 200, 300]
    assert more.schema == LAND_USE.schema


def test_a_recession_takes_jobs_from_workers_and_from_their_households_alike():
    homes, people = policies.recession(HOUSEHOLDS, PERSONS)
    lost = (people["pemploy"] != PERSONS["pemploy"]).sum()
    assert 5 <= lost <= 40  # a tenth of 200 workers, by chance
    assert homes["workers"].sum() == 200 - lost == people.filter(pl.col("pemploy") <= 2).height
    assert people.filter(pl.col("ptype") == 7).equals(PERSONS.filter(pl.col("ptype") == 7))
    assert homes["HHID"].equals(HOUSEHOLDS["HHID"]) and homes.schema == HOUSEHOLDS.schema


def test_growth_adds_whole_households_in_the_centres_and_counts_them_in_the_land_use():
    homes, people, zones = policies.growth(HOUSEHOLDS, PERSONS, LAND_USE, scale=2.0)
    new = homes.filter(pl.col("HHID") > 100)
    assert new.height == 10 and set(new["TAZ"]) <= {1, 3}  # zone 2 is no centre
    assert homes["HHID"].is_unique().all() and people["PERID"].is_unique().all()
    assert people.filter(pl.col("household_id") > 100).group_by("household_id").len()["len"].to_list() == [3] * 10
    assert zones["TOTHH"].sum() - LAND_USE["TOTHH"].sum() == 10 * 2
    assert zones["TOTPOP"].sum() - LAND_USE["TOTPOP"].sum() == 30 * 2
    assert zones["TOTEMP"].to_list() == [110, 220, 330]
    assert zones.columns == LAND_USE.columns


def test_the_rail_line_takes_the_place_of_the_bus():
    lines = ["21_38RIN", "21_38RIN", "21_38ROUT", "9_1"]
    segments = pl.DataFrame(
        {
            "segment_id": [1, 2, 3, 4],
            "line": lines,
            "type": ["local"] * 4,
            "mode": [21] * 4,
            "minutes": [10.0, 20, 30, 5],
        }
        | {"road_link": [7, None, 8, 9], "delay": [0.5] * 4}
        | {f"headway_{p}": [6.0] * 4 for p in ("EA", "AM", "MD", "PM", "EV")}
    )
    rail = policies.geary(segments)
    assert sorted(set(rail["line"])) == ["9_1", "GEARY_IN", "GEARY_OUT"] and rail["segment_id"].is_unique().all()
    line = rail.filter(pl.col("line") == "GEARY_IN")
    assert line["minutes"].sum() == pytest.approx(policies.GEARY_MINUTES)
    assert line["road_link"].null_count() == 2 and set(line["type"]) == {"light_rail"}
    with pytest.raises(SystemExit, match="lacks a line"):
        policies.geary(segments.filter(pl.col("line") == "9_1"))


def test_the_closed_span_is_closed_to_every_class_and_nothing_else_is():
    links = pl.DataFrame(
        {"from_node": [2783, 6973, 1], "to_node": [6972, 2784, 2], "closed_DA": [False] * 3, "cost_DA": [1.0] * 3}
    )
    assert policies.close_span(links)["closed_DA"].to_list() == [True, True, False]
    with pytest.raises(SystemExit, match="east span"):
        policies.close_span(links.head(1))


def test_us_101_gets_a_lane_between_the_two_cities_only():
    roads = pl.DataFrame(
        {
            "A": [1.0, 2.0, 1.0, 1.0],
            "FT": [2.0] * 4,
            "USE": [1.0, 1.0, 3.0, 1.0],
            "ROUTENUM": [101.0, 101.0, 101.0, 280.0],
        }
        | {"LANES": [4.0] * 4}
    )
    nodes = pl.DataFrame({"N": [1.0, 2.0], "Y": [4_150_000.0, 4_200_000.0]})  # node 2 is north of San Francisco
    assert policies.widen(roads, nodes)["LANES"].to_list() == [5, 4, 4, 4]


def test_every_scenario_has_an_expected_result():
    source = (ROOT / "examples" / "mtc" / "loop-region" / "policies.py").read_text(encoding="utf-8")
    assert all(f'"{name}": {{' in source for name in check.EXPECTED) and len(check.EXPECTED) == 17
