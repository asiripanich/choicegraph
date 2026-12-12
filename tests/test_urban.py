"""The example city: demography, land use and travel on one world, 2026 onwards."""

from pathlib import Path

import polars as pl
import pytest

import choicegraph
from choicegraph.spec import SpecError

URBAN = Path(__file__).resolve().parents[1] / "examples" / "urban"


@pytest.fixture(scope="module")
def city():
    cg = choicegraph.open(URBAN, households=600, firms=400)
    cg.simulate(years="2026-2028")
    return cg


def test_project_runs_the_loop_and_logs_every_model(city):
    models = set(city.log.frame["model"].unique())
    assert models == {
        "survival",
        "birth",
        "household_move",
        "residential_location",
        "firm_relocation",
        "firm_location",
        "tour_mode",
    }
    assert set(city.log.frame["year"].unique()) == {2025, 2026, 2027, 2028}
    assert city.world.measure("travel.logsum", 2028)["_year"][0] == 2028


def test_link_step_moves_choosers(city):
    chosen = city.log.view("firm_location", year=2027)
    firms = city.world.snapshot(2027).table("firms").select("firm_id", "building")
    joined = chosen.join(firms, left_on="key", right_on="firm_id")
    assert joined.height == chosen.height > 0
    assert (joined["firm_location"] == joined["building"]).all()


def test_as_makes_a_view_column(city):
    v = city.view("firms", 2027)
    moved = city.log.where(model="firm_relocation", year=2027, option="move").frame["key"]
    assert v.filter(pl.col("relocating"))["firm_id"].sort().to_list() == moved.sort().to_list()


def test_explain_names_reasons(city):
    q = city.log.where(model="firm_location", year=2027)
    e = q.explain()
    assert e.count == q.frame.height
    assert e.text.startswith(f"{e.count:,.0f} firms made the firm_location choice; top reasons:")
    assert {"access", "rent"} <= set(e.terms["term"].to_list())
    zone = city.world.snapshot(2027).table("buildings").select("bldg_id", "zone")
    picked = q.frame.join(zone, left_on="option", right_on="bldg_id")
    top = picked["zone"].mode()[0]
    assert (
        city.log.where(model="firm_location", year=2027, chosen_zone=top).explain().count
        == picked.filter(pl.col("zone") == top).height
    )


def test_runs_are_reproducible():
    a = choicegraph.open(URBAN, households=200, firms=100)
    b = choicegraph.open(URBAN, households=200, firms=100)
    for cg in (a, b):
        cg.simulate(years="2026")
    assert a.log.frame.equals(b.log.frame)


def test_as_needs_micro_mode():
    cg = choicegraph.open(URBAN, households=200, firms=100)
    with pytest.raises(SpecError, match="micro"):
        cg.run("landuse", 2026, mode="fractional")


def test_capacity_holds_firms_within_floorspace(city):
    res = city.results[(2027, "firm_location")]
    assert res.capacity.converged
    assert (res.capacity.demand <= res.capacity.supply * 1.01).all()
