"""The activitysim extension's starter MTC project: it lints clean without its data."""

from pathlib import Path

import pytest

import choicegraph
from choicegraph.core.graph import describe

MTC = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "mtc"


@pytest.mark.slow  # lints every MTC model, about 3 s
def test_starter_project_lints_clean():
    d = describe(MTC)
    assert not d.problems, d.problems


def test_starter_project_runs_activitysim_models_in_order():
    from choicegraph.core.project import ProjectDecl

    decl = ProjectDecl.load(MTC)
    assert decl.packages == ["mtc", "activitysim"]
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
        "participants",
        "school_escorting_outbound",
        "school_escorting_inbound",
        "school_escorting_outbound_cond",
        "joint_tour_frequency",
        "joint_tour_composition",
        "joint_tour_participation",
        "joint_tour_destination",
        "joint_tour_scheduling",
        "non_mandatory_tour_frequency",
        "non_mandatory_tour_destination",
        "non_mandatory_tour_scheduling",
        "vehicle_allocation",
        "tour_mode_choice",
        "atwork_subtour_frequency",
        "atwork_subtour_destination",
        "atwork_subtour_scheduling",
        "atwork_subtour_mode_choice",
        "stop_frequency",
        "trip_purpose",
        "trip_destination",
        "trip_scheduling",
        "trip_mode_choice",
    ]


def test_use_step_takes_the_extensions_definition():
    from choicegraph.core.project import ProjectDecl

    decl = ProjectDecl.load(MTC)
    steps = decl.declarations(decl.packages).packages["activitysim"].steps
    step = steps[4]
    assert step.kind == "model" and step.target.endswith("auto_ownership.yaml")
    assert step.options["use"] == "activitysim.auto_ownership"
    assert step.options["as"] == "auto_ownership" and step.options["choosers"] == "households"
    work = steps[3]
    assert work.options["link"] == "work_zone" and work.target.endswith("workplace_location.yaml")


def test_vehicle_type_choice_chooses_one_vehicle_at_a_time():
    from choicegraph.core.project import ProjectDecl

    decl = ProjectDecl.load(MTC)
    step = decl.declarations(decl.packages).packages["activitysim"].steps[7]
    assert step.options["use"] == "activitysim.vehicle_type_choice" and step.options["choosers"] == "vehicles"


def test_mandatory_tour_frequency_merges_the_projects_counts_file():
    from choicegraph.core.project import ProjectDecl

    decl = ProjectDecl.load(MTC)
    step = decl.declarations(decl.packages).packages["activitysim"].steps[9]
    w = step.options["with"]
    assert w["makes"] == "tours" and w["types"] == ["work", "school"]
    assert w["counts"] == "mandatory_tour_frequency_alternatives.csv"
    assert (MTC / "packages" / "activitysim" / w["counts"]).exists()


def test_initialize_vehicles_makes_one_row_per_car():
    from types import SimpleNamespace

    import polars as pl

    from choicegraph.extensions.activitysim.vehicles import initialize_vehicles

    calls = []
    world = SimpleNamespace(
        add=lambda *a: calls.append(("add", *a)),
        link=lambda *a: calls.append(("link", *a)),
        remove=lambda *a: calls.append(("remove", *a)),
    )
    hh = pl.DataFrame({"household_id": [1, 2, 3], "auto_ownership": [2, 0, 1], "weight": [1.0, 1.0, 2.0]})
    vehicles = SimpleNamespace(attrs=["vehicle_num", "body_type"])
    ctx = SimpleNamespace(
        table=lambda name: hh,
        world=world,
        year=2020,
        project=SimpleNamespace(declarations=SimpleNamespace(entities={"vehicles": vehicles})),
    )
    initialize_vehicles(ctx)
    (_, table, df, year), (_, link, ids, parents, _), (_, _, gone, until) = calls
    assert (table, year, link, until) == ("vehicles", 2020, "vehicles.household", 2021)
    assert df["vehicle_id"].to_list() == [11, 12, 31] and df["vehicle_num"].to_list() == [1, 2, 1]
    assert df["body_type"].null_count() == 3 and df["weight"].to_list() == [1.0, 1.0, 2.0]
    assert parents.tolist() == [1, 1, 3] and gone.tolist() == ids.tolist() == [11, 12, 31]


def test_joint_tour_frequency_composition_spec_compiles():
    from choicegraph import compile_model, load_spec

    model = load_spec(MTC / "packages/activitysim/models/joint_tour_frequency_composition.yaml")
    assert model.alternatives_from == "jtfc_alts"
    compile_model(model)


@pytest.mark.slow  # lints every MTC model, about 3 s
def test_joint_tour_frequency_composition_swaps_in_cleanly(tmp_path):
    # the step package.yaml shows, in place of joint_tour_frequency and joint_tour_composition
    import shutil

    root = tmp_path / "mtc"
    shutil.copytree(MTC, root, ignore=shutil.ignore_patterns("__pycache__"))
    pkg = root / "packages/activitysim/package.yaml"
    text = pkg.read_text()
    old = (
        "  - use: activitysim.joint_tour_frequency\n"
        "    spec: models/joint_tour_frequency.yaml\n"
        "    with: {counts: joint_tour_frequency_alternatives.csv}\n"
        "  - use: activitysim.joint_tour_composition\n"
        "    spec: models/joint_tour_composition.yaml\n"
    )
    assert old in text
    new = "  - use: activitysim.joint_tour_frequency_composition\n    spec: models/joint_tour_frequency_composition.yaml\n"
    pkg.write_text(text.replace(old, new))
    d = describe(root)
    assert not d.problems, d.problems


@pytest.mark.slow  # lints every MTC model, about 3 s
def test_cdap_joint_tour_option_swaps_in_cleanly(tmp_path):
    # the commented group_option block in cdap.yaml, switched on
    import re
    import shutil

    root = tmp_path / "mtc"
    shutil.copytree(MTC, root, ignore=shutil.ignore_patterns("__pycache__"))
    spec = root / "packages/activitysim/models/cdap.yaml"
    text = spec.read_text()
    block = re.search(r"^# group_option:\n(?:#   .*\n)+", text, re.M)
    assert block is not None
    spec.write_text(text.replace(block[0], re.sub(r"^# ", "", block[0], flags=re.M)))
    d = describe(root)
    assert not d.problems, d.problems
