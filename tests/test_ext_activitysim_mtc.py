"""The activitysim extension's starter MTC project."""

import re
import shutil
from pathlib import Path

import pytest

import choicegraph
from choicegraph.core.check.graph import describe
from choicegraph.core.steps.steps import ModelStep

MTC = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "mtc"


def test_starter_project_runs_activitysim_models_in_order():
    from choicegraph.core.settings.project_settings import ProjectDecl

    decl = ProjectDecl.load(MTC)
    assert decl.packages == ["activitysim"]
    steps = decl.declarations(decl.packages).packages["activitysim"].steps
    assert [s.label for s in steps] == [
        "accessibility_peak",
        "accessibility_offpeak",
        "school_location",
        "workplace_location",
        "auto_ownership",
        "free_parking",
        "initialize_vehicles",
        "vehicle_type_choice",
        "cdap",
        "mandatory_tour_frequency",
        "mandatory_tour_scheduling_work",
        "mandatory_tour_scheduling_school",
        "school_escort_participants",
        "school_escorting_outbound",
        "school_escorting_inbound",
        "school_escorting_outbound_cond",
        "school_escort_tours",
        "joint_tour_frequency",
        "joint_tour_composition",
        "joint_tour_participation",
        "joint_tour_destination",
        "joint_tour_scheduling",
        "non_mandatory_tour_frequency",
        "renumber_tours",
        "non_mandatory_tour_destination",
        "non_mandatory_tour_scheduling",
        "vehicle_allocation",
        "tour_mode_choice",
        "school_escort_tour_modes",
        "atwork_subtour_frequency",
        "atwork_subtour_destination",
        "atwork_subtour_scheduling",
        "atwork_subtour_mode_choice",
        "stop_frequency",
        "school_escort_trips",
        "trip_purpose",
        "trip_destination",
        "trip_purpose_and_destination",
        "trip_scheduling",
        "trip_mode_choice",
        "school_escort_trip_modes",
        "od_matrices.trip_matrices",
        "write_trip_matrices",
        "trip_distances",
        "write_tables",
    ]


def test_use_step_takes_the_extensions_definition():
    from choicegraph.core.settings.project_settings import ProjectDecl

    decl = ProjectDecl.load(MTC)
    steps = {s.label: s for s in decl.declarations(decl.packages).packages["activitysim"].steps}
    step = steps["auto_ownership"]
    assert isinstance(step, ModelStep) and step.target.endswith("auto_ownership.yaml")
    assert step.options["use"] == "activitysim.auto_ownership"
    assert step.options["as"] == "auto_ownership" and step.options["choosers"] == "households"
    vehicles = steps["vehicle_type_choice"]  # one vehicle at a time
    assert vehicles.options["use"] == "activitysim.vehicle_type_choice" and vehicles.options["choosers"] == "vehicles"
    work = steps["workplace_location"]
    assert work.options["link"] == "workplace_zone_id" and work.target.endswith("workplace_location.yaml")


def test_mandatory_tour_frequency_reads_the_projects_counts_table():
    from choicegraph.core.choices.models import load_model
    from choicegraph.core.settings.project_settings import ProjectDecl

    decl = ProjectDecl.load(MTC)
    steps = decl.declarations(decl.packages).packages["activitysim"].steps
    step = next(s for s in steps if s.label == "mandatory_tour_frequency")
    w = step.options["with"]
    assert w["makes"] == "tours" and w["types"] == ["work", "school"]
    assert "counts" not in w  # the spec declares one table, so the step reads that one
    spec = load_model(step.target)
    assert Path(spec.files["mtf_alts"]).name == "mandatory_tour_frequency_alternatives.csv"
    assert Path(spec.files["mtf_alts"]).exists()


def test_initialize_vehicles_makes_one_row_per_car(tmp_path):
    from types import SimpleNamespace

    import polars as pl

    from choicegraph.core.packages.declarations import Declarations
    from choicegraph.core.steps.package_files import load_package
    from choicegraph.core.world.run_tables import World
    from choicegraph.extensions.activitysim.vehicles import initialize_vehicles

    (tmp_path / "package.yaml").write_text(
        "package: p\nentities:\n  households: {key: household_id, attrs: [auto_ownership]}\n"
        "  vehicles: {key: vehicle_id, attrs: [vehicle_num, body_type], links: {household: {to: households}}}\n"
    )
    decl = Declarations()
    decl.add(load_package(tmp_path))
    world = World(decl)
    hh = pl.DataFrame({"household_id": [1, 2, 3], "auto_ownership": [2, 0, 1], "weight": [1.0, 1.0, 2.0]})
    world.add("households", hh)
    initialize_vehicles(SimpleNamespace(table=lambda name: hh, world=world))
    df = world.snapshot().table("vehicles")
    assert df["vehicle_id"].to_list() == [11, 12, 31] and df["vehicle_num"].to_list() == [1, 2, 1]
    assert df["body_type"].null_count() == 3 and df["weight"].to_list() == [1.0, 1.0, 2.0]
    assert df["household"].to_list() == [1, 1, 3]


def test_disaggregate_accessibility_is_ready_to_list_and_fits_the_projects_tables(tmp_path):
    import polars as pl

    from choicegraph.core.settings.project_settings import ProjectDecl

    (tmp_path / "project.yaml").write_text(
        "extends: activitysim/mtc\nsteps:\n"
        "  activitysim.disaggregate_accessibility: {after: activitysim.accessibility_offpeak}\n"
    )
    decl = ProjectDecl.load(tmp_path)
    d = decl.declarations(decl.packages)
    step = next(s for s in d.packages["activitysim"].steps if s.target == "activitysim.disaggregate_accessibility")
    opts = step.options["with"]
    labels = {s.label for s in d.packages["activitysim"].steps}
    assert {c["step"] for c in opts["columns"].values()} <= labels
    assert set(opts["columns"]) <= set(d.entities["households"].attrs)
    for name, rel in opts["templates"].items():
        t = pl.read_csv(d.packages["activitysim"].find(step.folder + rel), comment_prefix="#")
        e = d.entities[name]
        links = {lk.name for lk in d.links.values() if lk.source == name}
        assert set(t.columns) <= {e.key, *e.attrs, *links}, name
    assert (
        pl.read_csv(
            d.packages["activitysim"].find(step.folder + opts["templates"]["households"]), comment_prefix="#"
        ).height
        == 24
    )


@pytest.mark.slow  # checks every MTC model, about 3 s
def test_the_models_that_are_ready_to_swap_in_pass_check(tmp_path):
    root = shutil.copytree(MTC, tmp_path / "mtc", ignore=shutil.ignore_patterns("__pycache__")) / "packages/activitysim"
    steps, cdap = root / "package.yaml", root / "models/cdap.yaml"
    text = steps.read_text()
    for old, new in (
        ("[joint_tour_frequency, joint_tour_composition, ", "[joint_tour_frequency_composition, "),
        ("          trip_scheduling,", "          trip_scheduling_choice, trip_departure_choice,"),  # ARC's
    ):
        assert old in text
        text = text.replace(old, new)
    steps.write_text(text)
    # the commented group_option block in cdap.yaml, switched on
    text = cdap.read_text()
    block = re.search(r"^# group_option:\n(?:#   .*\n)+", text, re.M)
    assert block is not None
    cdap.write_text(text.replace(block[0], re.sub(r"^# ", "", block[0], flags=re.M)))
    d = describe(tmp_path / "mtc")
    assert not d.problems, d.problems
