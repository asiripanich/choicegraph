"""The import of ActivitySim's prototype_mtc_extended: the steps that prototype_mtc does not have (the vehicles of the
households, school escorting, the disaggregate accessibilities), held against the MTC starter, which has them too."""

import shutil
from pathlib import Path

import polars as pl
import pytest
import yaml

from choicegraph.core.check.graph import describe
from choicegraph.core.steps.package_files import load_package
from choicegraph.extensions.activitysim.importer.project import import_project
from mtcdata import asim_configs, copy_slice

pytestmark = pytest.mark.slow

STARTER = Path(__file__).parents[1] / "choicegraph/extensions/activitysim/projects/mtc/packages/activitysim"


@pytest.fixture(scope="module")
def imported(once):
    """(the project, the report). The trip departure probabilities are prototype_mtc's, with its rows of a fourth trip out
    also for the fifth that a chauffeur can have."""

    def make(folder):
        probs = pl.read_csv(asim_configs("prototype_mtc") / "trip_scheduling_probs.csv", infer_schema=False)
        fifth = probs.filter((pl.col("primary_purpose") == "othdiscr") & (pl.col("trip_num") == "4"))
        more = folder / "more"
        more.mkdir()
        pl.concat([probs, fifth.with_columns(trip_num=pl.lit("5"))]).write_csv(more / "trip_scheduling_probs.csv")
        configs = [asim_configs("prototype_mtc_extended"), more, asim_configs("prototype_mtc")]
        return import_project(configs, folder / "extended")

    folder, report = once("prototype_mtc_extended", make)
    return folder / "extended", report


def _model(imported, name: str) -> dict:
    return yaml.safe_load((imported[0] / f"packages/activitysim/models/{name}.yaml").read_text())


def _starter(name: str) -> dict:
    return yaml.safe_load((STARTER / f"models/{name}.yaml").read_text())


def _derived(imported, table: str) -> dict:
    return yaml.safe_load((imported[0] / "packages/activitysim/entities.yaml").read_text())["entities"][table][
        "derived"
    ]


def test_every_row_and_every_model_is_imported_and_passes_check(imported):
    out, report = imported
    assert sum(m.unconverted for m in report.models) == 0
    assert not [m for m in report.models if m.note.startswith(("not imported", "no choicegraph step"))]
    assert not [note for note in report.notes if "the import does not read" in note]
    assert describe(out).problems == []


def test_the_steps_are_the_starters(imported):
    """In its order too, but for the choice of the vehicles' types, which the starter makes after free parking. The starter
    splits the accessibility by period, and leaves the disaggregate one out: none of its models reads it."""
    ours, starters = (
        [step.label for step in load_package(folder).steps]
        for folder in (imported[0] / "packages/activitysim", STARTER)
    )
    assert set(starters) - set(ours) == {"accessibility_peak", "accessibility_offpeak", "trip_distances"}
    assert set(ours) - set(starters) == {"accessibility", "disaggregate_accessibility"}
    others = ({*ours} & {*starters}) - {"initialize_vehicles", "vehicle_type_choice"}
    assert [s for s in ours if s in others] == [s for s in starters if s in others]


def test_the_shadow_prices_are_the_starters(imported):
    """The settings of shadow_pricing.yaml. The starter has the zones' columns as they are in the input file."""
    blocks = {
        model: [spec["shadow_pricing"] for spec in (_model(imported, model), _starter(model))]
        for model in ("school_location", "workplace_location")
    }
    supply = [ours.pop("supply") for ours, _ in blocks.values()]
    for _, starters in blocks.values():
        starters.pop("supply")
    assert all(ours == starters for ours, starters in blocks.values())
    assert supply == [
        "where(chooser.school_segment == 3, dest.TOTENR_univ, "
        "where(chooser.school_segment == 2, dest.HSENROLL, dest.AGE0519))",
        "dest.TOTEMP_scaled",
    ]
    zones = _derived(imported, "zones")
    assert (zones["TOTENR_univ"], zones["TOTEMP_scaled"]) == ("COLLFTE + COLLPTE", "TOTEMP * (1 - ext_work_share)")


def test_the_disaggregate_accessibilities_are_the_starters_step(imported):
    """The settings of disaggregate_accessibility.yaml, and its templates in the project's columns. ActivitySim's DIST has
    no period, and the starter's draw for the value of time is 0 where the project's step draws one."""
    ours, starters = (
        yaml.safe_load(text.read_text())["with"]
        for text in (
            imported[0] / "packages/activitysim/models/disaggregate_accessibility.yaml",
            STARTER / "models/disaggregate_accessibility.yaml",
        )
    )
    assert starters["nearest"].pop("period") == "MD"
    assert ours == starters
    for name in ours["templates"].values():
        a, b = (
            pl.read_csv(f / name, comment_prefix="#")
            for f in (imported[0] / "packages/activitysim/models", STARTER / "models")
        )
        shared = [c for c in a.columns if c in b.columns]
        assert set(b.columns) - set(shared) <= {"vot_draw", "PNUM", "cdap_activity"}
        assert a.select(shared).equals(b.select(shared)), name
    assert set(ours["columns"]) <= set(
        yaml.safe_load((imported[0] / "packages/activitysim/entities.yaml").read_text())["entities"]["households"][
            "attrs"
        ]
    )


def test_accessibilities_that_the_step_cannot_make_are_a_line_of_the_report(tmp_path):
    extended, more = asim_configs("prototype_mtc_extended"), tmp_path / "more"
    more.mkdir()
    settings = yaml.safe_load((extended / "disaggregate_accessibility.yaml").read_text())
    (more / "disaggregate_accessibility.yaml").write_text(yaml.dump({**settings, "ORIGIN_SAMPLE_METHOD": "kmeans"}))
    (more / "settings.yaml").write_text("inherit_settings: True")
    report = import_project([more, extended, asim_configs("prototype_mtc")], tmp_path / "out")
    line = next(m for m in report.models if m.model == "compute_disaggregate_accessibility")
    assert line.note.startswith("not imported: disaggregate_accessibility.yaml: the zones are drawn by weight")
    (problem,) = describe(tmp_path / "out").problems  # check fails for the model, and the rest of the project is whole
    assert problem.startswith("entities.yaml: households: ") and "compute_disaggregate_accessibility: " in problem


def test_a_text_of_a_vehicle_type_is_the_columns_of_the_vehicle(imported):
    """ActivitySim's Car_3_Gas is body_type, age and fuel_type here: the households count and look them up."""
    households = _derived(imported, "households")
    assert households["num_hh_Van"] == "count(vehicles, body_type == 'Van')"
    assert households["num_hh_veh_owned"] == "count(vehicles, body_type != '')"
    assert households["age_2"] == "sum(vehicles, where(vehicle_num == 2, age, 0))"
    types = _model(imported, "vehicle_type_choice")
    assert types["sequence"]["rounds"] == "vehicle_num"
    assert types["sequence"]["keep"][:3] == ["body_type", "age", "fuel_type"]
    rows = pl.read_csv(imported[0] / "packages/activitysim/models/vehicle_type_data.csv")
    assert set(rows["body_type"]) == {"Car", "Van", "SUV", "Pickup", "Motorcycle"}
    assert (2018 - rows["vehicle_year"]).is_between(1, 20).all()


def test_an_hour_in_one_byte_overflows_as_in_activitysim_and_the_report_says_so(imported):
    out, report = imported
    text = (out / "packages/activitysim/models/school_escorting_outbound.yaml").read_text()
    assert "(pref_depart_time_school1 * c.mins_per_time_bin + 128) % 256 - 128" in text
    assert "pref_depart_time_school2 * c.mins_per_time_bin + 128" not in text  # some child 2 has no such tour: floats
    assert len([n for n in report.notes if "keeps a tour's hours in one byte" in n]) == 1


def test_a_rule_that_reads_a_school_tour_is_not_asked_of_a_child_without_one(imported):
    """ActivitySim's comparison with a blank is false, and choicegraph stops a run at a rule that a blank decides."""
    rules = _model(imported, "school_escorting_inbound")["availability"]
    assert any("not isnull(" in str(rule) for rule in (rules.values() if isinstance(rules, dict) else [rules]))


def test_the_escort_tours_start_the_chain_of_scheduled_tours_afresh(imported):
    """renumber_tours counts a tour with the person's others, but the end of the previous tour that a schedule reads is of
    the last one scheduled in the same model."""
    schedule = _model(imported, "non_mandatory_tour_scheduling")
    assert schedule["sequence"]["previous_by"] == "traveler" and schedule["prepare"]["derived"]["traveler"] == "person"


def test_a_destinations_logsum_has_no_escorted_children(imported):
    """The mode choice reads df.get('num_escortees', 0), and ActivitySim works out a destination's logsums for a person."""
    given = _model(imported, "non_mandatory_tour_destination")["logsum_inputs"]["tour_mode_choice"]
    assert given["num_escortees"] == 0
    assert "chooser.num_escortees" in (imported[0] / "packages/activitysim/models/tour_mode_choice.yaml").read_text()


def test_the_project_runs_every_step_on_the_slice(imported, tmp_path):
    """The made-up households live in three zones, for speed."""
    from choicegraph.cli import main as cli

    project = Path(shutil.copytree(imported[0], tmp_path / "extended"))
    settings = project / "packages/activitysim/models/disaggregate_accessibility.yaml"
    settings.write_text(settings.read_text().replace("size: 5000", "size: 3"))
    data = copy_slice(tmp_path / "data")
    assert cli(["run", str(project), "--inputs-dir", str(data), "--no-compile"]) in (0, None)
    assert pl.read_csv(project / "runs/base/steps.csv").height == 44
    made = project / "runs/base/outputs/activitysim"
    households = pl.read_parquet(made / "final_households.parquet")
    few = households.filter(pl.col("auto_ownership_input") <= 2)  # the made-up households have two cars at most
    assert few["workplace_location_accessibility"].null_count() == 0
    assert pl.read_parquet(made / "final_vehicles.parquet").height == households["auto_ownership"].sum()
