"""Projects on the core: the entity choice grammar, running packages, logs and saved runs (travel only)."""

from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph
from citydata import CITY
from choicegraph.core.choice import parse_entity_choice
from choicegraph.core.project import ProjectDecl
from choicegraph.spec import SpecError

CITY = Path(__file__).resolve().parent / "data" / "city"


# ===================================================================== entity choice grammar
def test_entity_choice_values_come_from_a_coefficient_csv(tmp_path):
    from choicegraph.core.choice import load_model, compile_any

    head = "model: firm_location\nchooser: firms\nalternatives: buildings\nutility:\n  - p.rent * price\n"
    spec = tmp_path / "firm_location.yaml"
    spec.write_text(head)
    with pytest.raises(SpecError, match=r"p\.rent.*coefficients: firm_location\.csv"):
        load_model(spec)
    spec.write_text(head + "parameters: {rent: -0.01}\n")
    with pytest.raises(SpecError, match=r"unknown keys \['parameters'\]"):
        load_model(spec)
    spec.write_text(head + "coefficients: {rent: -0.01}\n")
    with pytest.raises(SpecError, match="name a coefficient CSV file"):
        load_model(spec)
    spec.write_text(head + "coefficients: firm_location.csv\n")
    (tmp_path / "firm_location.csv").write_text("name,index,value\nrent,,-0.01\n")
    assert compile_any(load_model(spec)).parameter("rent", ()) == -0.01


def test_entity_choice_grammar():
    m = parse_entity_choice(
        {
            "model": "firm_location",
            "chooser": "firms[relocating]",
            "alternatives": "buildings[vacant > 0]",
            "utility": ["p.access * travel.logsum(zone, purpose=work)", "p.rent * price"],
            "capacity": {"supply": "vacant", "demand": "space_need", "balance": "price"},
            "coefficients": "firm_location.csv",
        }
    )
    assert (m.chooser, m.chooser_filter, m.alternatives, m.alt_filter) == (
        "firms",
        "relocating",
        "buildings",
        "vacant > 0",
    )
    assert str(m.measures[0]) == "travel.logsum(zone, purpose=work)"
    reads = m.reads()
    assert {"price", "vacant", "zone"} <= reads["alternatives"] and reads["chooser"] == {"relocating", "space_need"}
    with pytest.raises(SpecError):
        parse_entity_choice(
            {"model": "x", "chooser": "firms", "alternatives": "buildings", "utility": ["p.a * price"], "capcity": {}}
        )
    with pytest.raises(SpecError):
        parse_entity_choice(
            {
                "model": "x",
                "chooser": "firms",
                "alternatives": "buildings",
                "utility": ["p.a * price"],
                "capacity": {"supply": "s", "balance": "auction"},
            }
        )


@pytest.fixture(scope="module")
def travel():
    cg = choicegraph.open(CITY, packages=["travel"], households=600)
    cg.simulate()
    return cg


def test_travel_runs_on_the_core(travel):
    f = travel.log.frame
    assert set(f["model"].unique()) == {"tour_mode"}
    assert set(f["year"].unique()) == {2025}
    tours = travel.world.snapshot(2025).table("tours")
    assert f.height == tours.height > 0
    assert tours["home_zone"].null_count() == 0 and tours["dest_zone"].null_count() == 0
    assert travel.world.measure("travel.logsum", 2025)["_year"][0] == 2025


def test_runs_are_reproducible(travel):
    again = choicegraph.open(CITY, packages=["travel"], households=600)
    again.simulate()
    assert again.log.frame.equals(travel.log.frame)


def test_fractional_travel_keeps_weights():
    cg = choicegraph.open(CITY, packages=["travel"], households=600, segment_size=20)
    cg.run("travel", 2025, mode="fractional")
    f = cg.log.frame
    tours = cg.world.snapshot(2025).table("tours")
    assert np.isclose(f["weight"].sum(), tours["weight"].sum())
    assert np.allclose(f.group_by("key").agg(pl.col("prob").sum())["prob"], 1.0)


def test_run_order_must_name_loaded_packages(tmp_path):
    (tmp_path / "project.yaml").write_text("packages: [travel]\nrun: [landuse]\n")
    with pytest.raises(SpecError, match="landuse"):
        ProjectDecl.load(tmp_path)


def test_a_run_is_one_year_so_run_is_a_list_of_packages(tmp_path):
    for old in ("{base: [travel]}", "{each_year: [travel], years: 2026-2030}"):
        (tmp_path / "project.yaml").write_text(f"packages: [travel]\nrun: {old}\n")
        with pytest.raises(SpecError, match="a run is one year; list the packages under run:"):
            ProjectDecl.load(tmp_path)
    (tmp_path / "project.yaml").write_text("packages: [travel]\n")
    assert ProjectDecl.load(tmp_path).run == ["travel"]  # left out: every package, in order


def test_save_and_load_run(travel, tmp_path):
    travel.save(tmp_path / "run")
    again = choicegraph.load(tmp_path / "run")
    assert again.log.frame.equals(travel.log.frame)
    assert again.view("tours", 2025).equals(travel.view("tours", 2025))
    assert str(again.log.where(model="tour_mode", year=2025, option="bus").explain()) == str(
        travel.log.where(model="tour_mode", year=2025, option="bus").explain()
    )
