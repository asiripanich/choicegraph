"""The importer's tour scheduling models: a step for each spec that ActivitySim picks by the tour's segment, in the
order it schedules a person's tours, with the mode choice logsum of the tour's own purpose."""

from pathlib import Path

import pytest
import yaml

from choicegraph.extensions.activitysim.importer import scheduling
from choicegraph.extensions.activitysim.importer.configs import Configs, load_yaml_file
from choicegraph.extensions.activitysim.importer.project import import_project
from choicegraph.extensions.activitysim.importer.translate_expressions import ImportError_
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


@pytest.mark.slow
@pytest.mark.slow  # `models` imports two of MWCOG's models, 3 s on a slow machine
def test_university_students_have_a_spec_of_their_own_where_the_configs_give_one(models):
    assert {name.rpartition("_")[2]: spec["filter"] for name, spec in list(models.items())[:3]} == {
        "work": "chooser.tour_type == 'work'",
        "school": "chooser.tour_type == 'school' and not person.is_university",
        "univ": "chooser.tour_type == 'school' and person.is_university",
    }


@pytest.mark.slow  # `models` imports two of MWCOG's models, 3 s on a slow machine
def test_a_mandatory_tours_logsum_has_the_coefficients_of_its_purpose(models):
    purpose = "where(tour_type == 'school' and person.is_university, 'univ', tour_type)"
    for name in list(models)[:3]:
        assert models[name]["prepare"]["derived"]["tour_purpose"] == purpose
        assert "logsum.tour_mode_choice" in str(models[name]["utilities"])
    assert models["mandatory_tour_scheduling_univ"]["logsum_inputs"]["tour_mode_choice"]["duration"] == (
        "alt.ls_duration_univ"
    )


@pytest.mark.slow  # `models` imports two of MWCOG's models, 3 s on a slow machine
def test_a_persons_tours_are_scheduled_in_the_order_of_their_numbers(models):
    """ActivitySim numbers them by the columns of non_mandatory_tour_frequency_alternatives.csv."""
    order = ["escort", "shopping", "othmaint", "othdiscr", "eatout", "social"]
    assert list(models)[3:] == [f"non_mandatory_tour_scheduling_{t}" for t in order]


@pytest.mark.slow  # `models` imports two of MWCOG's models, 3 s on a slow machine
def test_a_non_mandatory_tours_logsum_is_worked_out_for_each_hour(models):
    spec = models["non_mandatory_tour_scheduling_escort"]
    assert spec["filter"] == "(chooser.tour_category == 'non_mandatory') and chooser.tour_type == 'escort'"
    assert spec["logsums"] == {"tour_mode_choice": "tour_mode_choice.yaml"}
    assert spec["logsum_inputs"]["tour_mode_choice"]["out_period"] == "alt.out_period"
    made = spec["prepare"]["derived"]
    assert made["tour_purpose"] == "tour_type" and made["is_mandatory"] == "False"


WIRED = load_yaml_file(Path(scheduling.__file__).with_name("wiring.yaml"))["models"]
FILES = {"SPEC": "x.csv", "COEFFICIENTS": "x_coefficients.csv"}


def _parts(folder, model: str, segments: dict, specs: list, **more):
    """(name -> (its spec, the tours it picks), the notes) of a model whose configs hold these two settings."""
    (folder / "non_mandatory_tour_frequency_alternatives.csv").write_text(
        "escort,shopping,maint,eatout,tot_tours\n0,0,0,0,0\n"
    )
    yml = {"TOUR_SPEC_SEGMENTS": segments, "SPEC_SEGMENTS": dict.fromkeys(specs, FILES), **more}
    parts, notes = scheduling.parts(WIRED[f"{model}_tour_scheduling"], yml, Configs([folder]))
    return {
        p.name: (p.spec, p.filter.removeprefix("(chooser.tour_category == 'non_mandatory') and ")) for p in parts
    }, notes


def test_a_tour_gets_the_spec_that_tour_spec_segments_names(tmp_path):
    """SEMCOG's with the spec under another name than its tours, and with one for both kinds of students beside an unused."""
    student, pupil = (
        "chooser.tour_type == 'school' and person.is_university",
        "chooser.tour_type == 'school' and not person.is_university",
    )
    got, notes = _parts(
        tmp_path,
        "mandatory",
        {"work": "work", "school": "school", "univ": "university"},
        ["work", "school", "university"],
    )
    assert got == {
        "work": ("work", "chooser.tour_type == 'work'"),
        "school": ("school", pupil),
        "university": ("university", student),
    }
    assert notes == []
    got, notes = _parts(
        tmp_path, "mandatory", {"work": "work", "school": "school", "univ": "school"}, ["work", "school", "univ"]
    )
    assert got["school"] == ("school", "chooser.tour_type == 'school'") and list(got) == ["work", "school"]
    assert notes == [
        "SPEC_SEGMENTS has univ, which TOUR_SPEC_SEGMENTS gives to no tour of the model, so nothing uses it"
    ]


def test_tour_types_with_one_spec_share_a_step_where_they_are_scheduled_one_after_the_other(tmp_path):
    """A person's tours are scheduled by their number, which follows the types: escort, shopping, maint, eatout."""
    segments = {"eatout": "fun", "shopping": "buy", "maint": "buy", "escort": "fun"}
    got, notes = _parts(tmp_path, "non_mandatory", segments, ["buy", "fun"])
    assert list(got.items()) == [
        ("fun_escort", ("fun", "chooser.tour_type == 'escort'")),
        ("buy", ("buy", "(chooser.tour_type == 'shopping' or chooser.tour_type == 'maint')")),
        ("fun_eatout", ("fun", "chooser.tour_type == 'eatout'")),
    ]
    assert notes == []


def test_types_whose_logsum_is_for_other_hours_have_a_step_each(tmp_path):
    (tmp_path / scheduling.SEGMENTS_FILE).write_text("tour_purpose,time_period,start,end\n,AM,6,8\nmaint,AM,7,9\n")
    segments = {"escort": "one", "shopping": "one", "maint": "one", "eatout": "one"}
    assert list(_parts(tmp_path, "non_mandatory", segments, ["one"])[0]) == ["one"]
    got, _ = _parts(tmp_path, "non_mandatory", segments, ["one"], LOGSUM_SETTINGS="tour_mode_choice.yaml")
    assert list(got) == ["one_escort", "one_maint", "one_eatout"]


def test_a_tour_type_or_a_spec_left_over_is_reported(tmp_path):
    _, notes = _parts(tmp_path, "non_mandatory", {"escort": "a", "shopping": "a", "maint": "a", "fishing": "a"}, ["a"])
    assert notes == [
        "TOUR_SPEC_SEGMENTS gives no spec for the eatout tours, so ActivitySim gives them no hours, nor does the project",
        "TOUR_SPEC_SEGMENTS has fishing, which is no type of the model's tours, so its spec a is not used for it",
    ]
    with pytest.raises(ImportError_, match="names b, which SPEC_SEGMENTS does not have"):
        _parts(tmp_path, "mandatory", {"work": "b"}, ["work"])
    with pytest.raises(ImportError_, match="SPEC_SEGMENTS without TOUR_SPEC_SEGMENTS"):
        _parts(tmp_path, "mandatory", {}, ["work"])


def test_a_spec_that_the_segments_do_not_have_is_a_step_not_imported(tmp_path):
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "settings.yaml").write_text("inherit_settings: true\nmodels: [mandatory_tour_scheduling]\n")
    text = (asim_configs("prototype_mwcog") / "mandatory_tour_scheduling.yaml").read_text()
    (tmp_path / "configs" / "mandatory_tour_scheduling.yaml").write_text(text.replace("univ: univ", "univ: college"))
    report = import_project([tmp_path / "configs", asim_configs("prototype_mwcog")], tmp_path / "out")
    assert report.not_imported == ["mandatory_tour_scheduling"]
