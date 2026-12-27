"""Projects on the core: the entity choice grammar, running packages, logs and saved runs (travel only)."""

import re
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.cli import main
from choicegraph.core.choices.entity_choice import _with_measures, parse_entity_choice
from choicegraph.core.lint.graph import describe
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.errors import SpecError
from citydata import CITY
from projects import write_project


# ===================================================================== entity choice grammar
def test_entity_choice_values_come_from_a_coefficient_csv(tmp_path):
    from choicegraph.core.choices.models import compile_any, load_model

    head = "chooser: firms\nalternatives: buildings\nutility:\n  - p.rent * price\n"
    spec = tmp_path / "firm_location.yaml"
    spec.write_text(head)
    with pytest.raises(
        SpecError, match=r"firm_location\.csv not found; it holds the values of p\.rent, in the columns"
    ):
        compile_any(load_model(spec))
    spec.write_text(head + "parameters: {rent: -0.01}\n")
    with pytest.raises(SpecError, match=r"unknown keys \['parameters'\]"):
        load_model(spec)
    spec.write_text(head + "coefficients: {rent: -0.01}\n")
    with pytest.raises(SpecError, match="name a coefficient CSV file"):
        load_model(spec)
    (tmp_path / "firm_location.csv").write_text("name,index,value\nrent,,-0.01\n")
    for text in (head, head + "coefficients: firm_location.csv\n"):
        spec.write_text(text)
        assert compile_any(load_model(spec)).parameter("rent", ()) == -0.01


@pytest.mark.parametrize(
    "term, shown",
    [
        ("p.b * (floorspace + 1)", "b * (dest.floorspace + 1)"),
        ("p.k * boxcox(age, c.lam)", "k * boxcox(dest.age, c.lam)"),
        ("p.a", "a"),
        ("floorspace / 2", "dest.floorspace / 2"),
    ],
)
def test_entity_choice_shows_its_terms_as_they_are_read(term, shown):
    raw = {
        "model": "m",
        "chooser": "firms",
        "alternatives": "buildings",
        "utility": [term],
        "available": "cost < c.cap",
    }
    (alternative,) = parse_entity_choice(raw).spec.alternatives
    assert [t.source for t in alternative.terms] == [shown]
    assert alternative.available.source == "dest.cost < c.cap"


def test_entity_choice_grammar():
    m = parse_entity_choice(
        {
            "model": "firm_location",
            "chooser": "firms[relocating]",
            "alternatives": "buildings[vacant > 0]",
            "utility": ["p.access * travel.logsum(zone, purpose=work)", "p.rent * price"],
            "shadow_pricing": {"supply": "vacant", "demand": "space_need", "balance": "ceiling"},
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
                "shadow_pricing": {"supply": "s", "balance": "auction"},
            }
        )
    bare = {"model": "x", "chooser": "firms", "alternatives": "buildings", "utility": ["p.a * price"]}
    with pytest.raises(SpecError):
        parse_entity_choice({**bare, "shadow_pricing": {"supply": "s", "balance": "shadow"}})
    with pytest.raises(SpecError, match="balance must be one of"):
        parse_entity_choice({**bare, "shadow_pricing": {"supply": "s", "balance": "price"}})
    with pytest.raises(SpecError, match="unknown keys"):
        parse_entity_choice({**bare, "shadow_pricing": {"supply": "s", "price": "price"}})
    with pytest.raises(SpecError):
        parse_entity_choice({**bare, "shadow_pricing": {"supply": "s", "max_iter": 50}})


@pytest.mark.parametrize("by", ["1", "1.0"])
@pytest.mark.parametrize("dtype", [pl.Int64, pl.Float64])
def test_a_measure_is_found_by_its_code_however_its_table_holds_it(by, dtype):
    raw = {"model": "m", "chooser": "firms", "alternatives": "buildings"}
    model = parse_entity_choice({**raw, "utility": [f"p.a * travel.logsum(zone, segment={by})"]})
    values = pl.DataFrame({"key": [7, 8, 7, 8], "segment": [1, 1, 2, 2], "value": [0.1, 0.2, 0.3, 0.4]})
    world = SimpleNamespace(measure=lambda name: values.with_columns(pl.col("segment").cast(dtype)))
    sites = pl.DataFrame({"building": [1, 2, 3], "zone": [8, 7, 8]})
    got = _with_measures("m", model.measures, sites, "buildings", world)
    assert got[model.measures[0].column].to_list() == [0.2, 0.1, 0.2]


FIRMS = """
import polars as pl
def build(world, **_):
    world.add("zones", pl.DataFrame({"zone_id": [1, 2], "cbd": [0, 1]}))
    world.add("buildings", pl.DataFrame({"building_id": [10, 20, 30], "price": [1.0, 2.0, 0.5]}))
    world.add("firms", pl.DataFrame({"firm_id": [1, 2, 3, 4], "size": [1, 1, 1, 9]}))
    world.link("buildings.zone", [10, 20, 30], [1, 1, 2])
    world.link("firms.home", [1, 2, 3, 4], [1, 2, 2, 2])
"""
FIRMS_ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [cbd]}
  buildings: {key: building_id, attrs: [price], links: {zone: {to: zones}}}
  firms: {key: firm_id, attrs: [size], links: {building: {to: buildings, back: tenants}, home: {to: zones}}}
"""
FIRMS_CODE = """
import polars as pl
def open_zones(step):
    step.attach("zones", pl.DataFrame({"zone_id": [1, 2], "open": [0, 1]}))
"""


def firms(root, chooser, alternatives, before=""):
    """A project whose firms choose a building, after the steps in `before`."""
    spec = f"""
model: go
chooser: {chooser}
alternatives: {alternatives}
utility:
  - p.b * price
coefficients: go.csv
"""
    models = {"go.yaml": spec, "go.csv": "name,index,value\nb,,1.0\n"}
    steps = before + "  - model: models/go.yaml\n    link: building\n"
    return write_project(root, FIRMS, FIRMS_ENTITIES, steps, models, code=FIRMS_CODE)


def who_took(project):
    """The firms that chose a building."""
    cg = choicegraph.open(project)
    cg.simulate()
    return cg.view("firms").filter(pl.col("building").is_not_null()).sort("firm_id").select("firm_id", "building")


def test_a_filter_of_choosers_or_alternatives_reads_through_links(tmp_path):
    """Firms of zone 2 choose among the buildings of zone 1, which only its zone's cbd says of either."""
    took = who_took(firms(tmp_path, "firms[home.cbd == 1 and size < 5]", "buildings[zone.cbd == 0]"))
    assert took["firm_id"].to_list() == [2, 3] and set(took["building"].to_list()) <= {10, 20}


def test_what_a_filter_reads_through_a_link_is_read_by_its_step(tmp_path, capsys):
    """So status, trace and the order of the steps know it, and the step is given a column that an earlier one attached."""
    opens = "  - python: steps.open_zones\n    reads: [zones]\n    writes: [zones.open]\n"
    project = firms(tmp_path / "a", "firms[home.open == 1 and size < 5]", "buildings[zone.cbd == 0]", opens)
    graph = describe(project)
    assert not graph.problems and [d.columns for d in graph.depends] == [["zones.open"]]
    assert main(["trace", "zones.cbd", str(project)]) == 0
    assert "travel.go" in capsys.readouterr().out.partition("read by:")[2]
    assert who_took(project)["firm_id"].to_list() == [2, 3]


@pytest.mark.parametrize(
    "chooser, alternatives, says",
    [
        ("firms[home.cbdd == 1]", "buildings", r"go.yaml:3: .*firms\[home.cbdd == 1\]: link path 'home.cbdd' does not"),
        ("firms", "buildings[zone.city.id == 1]", "link path 'zone.city.id' does not resolve"),
        ("firms", "buildings[count(tenants) > 0]", r"cannot count or sum other rows: 'count\(tenants\)'; make it a"),
    ],
)
def test_lint_checks_the_filters_of_a_choice_among_entities(tmp_path, chooser, alternatives, says):
    (problem,) = describe(firms(tmp_path, chooser, alternatives)).problems
    assert re.search(says, str(problem))


@pytest.fixture(scope="module")
def travel():
    cg = choicegraph.open(CITY, packages=["travel"], options={"households": 600})
    cg.simulate()
    return cg


def test_travel_runs_on_the_core(travel):
    f = travel.log.frame
    assert set(f["model"].unique()) == {"tour_mode"}
    tours = travel.world.snapshot().table("tours")
    assert f.height == tours.height > 0
    assert tours["home_zone"].null_count() == 0 and tours["dest_zone"].null_count() == 0
    assert travel.world.measure("travel.logsum").height > 0


def test_runs_are_reproducible(travel):
    again = choicegraph.open(CITY, packages=["travel"], options={"households": 600})
    again.simulate()
    assert again.log.frame.equals(travel.log.frame)


def test_fractional_travel_keeps_weights():
    cg = choicegraph.open(CITY, packages=["travel"], options={"households": 600, "segment_size": 20})
    cg.run_package("travel", mode="fractional")
    f = cg.log.frame
    tours = cg.world.snapshot().table("tours")
    assert np.isclose(f["weight"].sum(), tours["weight"].sum())
    assert np.allclose(f.group_by("key").agg(pl.col("prob").sum())["prob"], 1.0)


def test_run_must_name_packages_that_are_there(tmp_path):
    (tmp_path / "project.yaml").write_text("run: [landuse]\n")
    with pytest.raises(SpecError, match="landuse"):
        ProjectDecl.load(tmp_path).declarations()
    (tmp_path / "project.yaml").write_text("packages: [landuse]\nrun: [landuse]\n")
    with pytest.raises(SpecError, match="packages: run: is the only list of packages now; delete packages:"):
        ProjectDecl.load(tmp_path)


def test_a_project_opened_as_the_current_folder_has_the_folders_name(monkeypatch):
    monkeypatch.chdir(CITY)
    assert ProjectDecl.load(".").name == ProjectDecl.load(CITY).name == "city"


def test_a_run_is_one_year_so_run_is_a_list_of_packages(tmp_path):
    for old in ("{base: [travel]}", "{each_year: [travel]}"):
        (tmp_path / "project.yaml").write_text(f"run: {old}\n")
        with pytest.raises(SpecError, match="a run is a list of packages, stages and loops"):
            ProjectDecl.load(tmp_path)
    (tmp_path / "project.yaml").write_text("seed: 1\n")
    with pytest.raises(SpecError, match="run: names the packages to run, in order"):
        ProjectDecl.load(tmp_path)


def test_save_and_load_run(travel, tmp_path):
    travel.save(tmp_path / "run")
    again = choicegraph.load(tmp_path / "run")
    assert again.log.frame.equals(travel.log.frame)
    assert again.view("tours").equals(travel.view("tours"))
    assert str(again.log.where(model="tour_mode", option="bus").explain()) == str(
        travel.log.where(model="tour_mode", option="bus").explain()
    )
