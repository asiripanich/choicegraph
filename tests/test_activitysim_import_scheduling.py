"""The importer's tour scheduling models: a step for each spec that ActivitySim picks by the tour's segment, in the
order it schedules a person's tours, with the mode choice logsum of the tour's own purpose."""

import pytest
import yaml

from choicegraph.extensions.activitysim.importer.project import import_project
from mtcdata import asim_configs

SETTINGS = "inherit_settings: true\nmodels: [mandatory_tour_scheduling, non_mandatory_tour_scheduling]\n"


@pytest.fixture(scope="module")
def models(tmp_path_factory):
    """MWCOG's two scheduling models, the second with SEMCOG's settings (a logsum, and a SPEC that ActivitySim does not
    read beside TOUR_SPEC_SEGMENTS): name -> spec, in the order of the steps."""
    folder = tmp_path_factory.mktemp("mwcog")
    (folder / "configs").mkdir()
    (folder / "configs" / "settings.yaml").write_text(SETTINGS)
    theirs = (asim_configs("prototype_mwcog") / "non_mandatory_tour_scheduling.yaml").read_text()
    more = "\nLOGSUM_SETTINGS: tour_mode_choice.yaml\nSPEC: tour_scheduling_work.csv\n"
    (folder / "configs" / "non_mandatory_tour_scheduling.yaml").write_text(theirs + more)
    import_project([folder / "configs", asim_configs("prototype_mwcog")], folder / "out")
    package = folder / "out" / "packages" / "activitysim"
    steps = yaml.safe_load((package / "package.yaml").read_text())["steps"]["models"]
    return {s: list(yaml.safe_load_all((package / "models" / f"{s}.yaml").read_text()))[-1] for s in steps[:9]}


def test_university_students_have_a_spec_of_their_own_where_the_configs_give_one(models):
    assert {name.rpartition("_")[2]: spec["filter"] for name, spec in list(models.items())[:3]} == {
        "work": "chooser.tour_type == 'work'",
        "school": "chooser.tour_type == 'school' and not person.is_university",
        "univ": "chooser.tour_type == 'school' and person.is_university",
    }


def test_a_mandatory_tours_logsum_has_the_coefficients_of_its_purpose(models):
    purpose = "where(tour_type == 'school' and person.is_university, 'univ', tour_type)"
    for name in list(models)[:3]:
        assert models[name]["prepare"]["derived"]["tour_purpose"] == purpose
        assert "logsum.tour_mode_choice" in str(models[name]["utilities"])
    assert models["mandatory_tour_scheduling_univ"]["logsum_inputs"]["tour_mode_choice"]["duration"] == (
        "alt.ls_duration_univ"
    )


def test_a_persons_tours_are_scheduled_in_the_order_of_their_numbers(models):
    """ActivitySim numbers them by the columns of non_mandatory_tour_frequency_alternatives.csv."""
    order = ["escort", "shopping", "othmaint", "othdiscr", "eatout", "social"]
    assert list(models)[3:] == [f"non_mandatory_tour_scheduling_{t}" for t in order]


def test_a_non_mandatory_tours_logsum_is_worked_out_for_each_hour(models):
    spec = models["non_mandatory_tour_scheduling_escort"]
    assert spec["filter"] == "(chooser.tour_category == 'non_mandatory') and chooser.tour_type == 'escort'"
    assert spec["logsums"] == {"tour_mode_choice": "tour_mode_choice.yaml"}
    assert spec["logsum_inputs"]["tour_mode_choice"]["out_period"] == "alt.out_period"
    made = spec["prepare"]["derived"]
    assert made["tour_purpose"] == "tour_type" and made["is_mandatory"] == "False"
