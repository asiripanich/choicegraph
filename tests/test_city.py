"""The test city: travel, land use and housing on one world, in one run."""

import polars as pl
import pytest

import choicegraph
from choicegraph.errors import SpecError
from citydata import CITY, copy_city


@pytest.fixture(scope="module")
def city():
    cg = choicegraph.open(CITY, options={"households": 600, "firms": 400})
    cg.simulate()
    return cg


def test_project_runs_every_package_and_logs_every_model(city):
    models = set(city.log.frame["model"].unique())
    assert models == {"household_move", "residential_location", "firm_relocation", "firm_location", "tour_mode"}
    assert city.world.measure("travel.logsum").height > 0  # published by travel, read by the others


def test_link_step_moves_choosers(city):
    chosen = city.log.view("firm_location")
    firms = city.world.snapshot().table("firms").select("firm_id", "building")
    joined = chosen.join(firms, left_on="key", right_on="firm_id")
    assert joined.height == chosen.height > 0
    assert (joined["firm_location"] == joined["building"]).all()


def test_as_makes_a_view_column(city):
    v = city.view("firms")
    moved = city.log.where(model="firm_relocation", option="move").frame["key"]
    assert v.filter(pl.col("relocating"))["firm_id"].sort().to_list() == moved.sort().to_list()


def test_explain_names_reasons(city):
    q = city.log.where(model="firm_location")
    e = q.explain()
    assert e.count == q.frame.height
    assert e.text.startswith(f"{e.count:,.0f} firms chose.")
    assert "Compared with the average option:" in e.text
    assert {"access", "rent"} <= set(e.terms["term"].to_list())
    zone = city.world.snapshot().table("buildings").select("bldg_id", "zone")
    picked = q.frame.join(zone, left_on="option", right_on="bldg_id")
    top = picked["zone"].mode()[0]
    assert (
        city.log.where(model="firm_location", chosen_zone=top).explain().count
        == picked.filter(pl.col("zone") == top).height
    )


def test_runs_are_reproducible():
    a = choicegraph.open(CITY, options={"households": 200, "firms": 100})
    b = choicegraph.open(CITY, options={"households": 200, "firms": 100})
    for cg in (a, b):
        cg.simulate()
    assert a.log.frame.equals(b.log.frame)


def test_as_needs_micro_mode():
    cg = choicegraph.open(CITY, options={"households": 200, "firms": 100})
    with pytest.raises(SpecError, match="micro"):
        cg.run_package("landuse", mode="fractional")


def test_capacity_holds_firms_within_floorspace(city):
    res = city.results["firm_location"]
    assert res.capacity.converged
    assert (res.capacity.demand <= res.capacity.supply * 1.01).all()


def test_the_choosers_of_a_choice_among_entities_may_be_said_by_0_and_1(tmp_path):
    root = tmp_path / "city"
    copy_city(root, "travel", "landuse")
    model = root / "packages/landuse/models/firm_location.yaml"
    text = model.read_text(encoding="utf-8")
    assert "firms[relocating]" in text
    model.write_text(text.replace("firms[relocating]", "firms[relocating * 1]"), encoding="utf-8")
    cg = choicegraph.open(root, options={"households": 100})
    cg.run_package("travel")
    cg.run_package("landuse")
    assert cg.log.choices("firm_location").height == cg.view("firms")["relocating"].sum() > 0
