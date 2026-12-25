"""The import of configs that are not quite one of ActivitySim's examples, as a real region's are: what it cannot convert
rightly is in the report."""

from pathlib import Path

import yaml

from choicegraph.core.lint.graph import describe
from choicegraph.extensions.activitysim.importer.project import import_project
from choicegraph.extensions.activitysim.importer.report import Report
from mtcdata import asim_configs

EXTENDED = ("prototype_mtc_extended", "prototype_mtc")


def variant(folder: Path, examples: tuple[str, ...], models: list[str], files: dict[str, str]) -> Report:
    """The import of the examples' configs with these files in place of theirs, for these models alone, to folder/out."""
    mine = folder / "configs"
    mine.mkdir()
    for name, text in {"settings.yaml": yaml.dump({"inherit_settings": True, "models": models}), **files}.items():
        (mine / name).write_text(text, encoding="utf-8")
    return import_project([mine, *map(asim_configs, examples)], folder / "out")


def model(folder: Path, name: str) -> dict:
    """A model's file in the project, the step's settings and the spec in one."""
    text = (folder / "out/packages/activitysim/models" / f"{name}.yaml").read_text(encoding="utf-8")
    return {k: v for part in yaml.safe_load_all(text) for k, v in part.items()}


def theirs(example: str, name: str) -> str:
    return (asim_configs(example) / name).read_text(encoding="utf-8")


def test_who_escorts_whom_to_school_is_as_the_yaml_says(tmp_path):
    more = "GENDER_WEIGHT: 50.0\nCHAPERONE_AGE_CUTOFF: 21\nESCORTEE_AGE_CUTOFF: 16\nAGE_COLUMN: years\n"
    yml = theirs("prototype_mtc_extended", "school_escorting.yaml").replace("NUM_CHAPERONES: 2", "NUM_CHAPERONES: 1")
    report = variant(tmp_path, EXTENDED, ["school_escorting"], {"school_escorting.yaml": yml + more})
    assert model(tmp_path, "school_escort_participants") == {
        "with": {"gender_weight": 50.0, "chaperone_age_cutoff": 21}  # 16 is what the step has
    }
    assert "school_escorting: the import does not read `NUM_CHAPERONES: 1`, `AGE_COLUMN: years`" in report.notes


def test_lint_names_the_rows_left_in_every_kind_of_file(tmp_path):
    bad = ",{0},persons.age.rank()\n"
    names = {
        "annotate_persons.csv": "prototype_mtc",
        "cdap_indiv_and_hhsize1.csv": "prototype_mtc",
        "annotate_proto_households.csv": "prototype_mtc_extended",
    }
    files = {name: theirs(example, name).rstrip("\n") + "\n" for name, example in names.items()}
    files["annotate_persons.csv"] += bad.format("left_a")
    files["annotate_proto_households.csv"] += bad.format("left_b").replace("persons.age", "households.income")
    files["cdap_indiv_and_hhsize1.csv"] += "left_c,persons.age.rank(),coef_full_time_worker_asc_M,,\n"
    models = ["initialize_households", "compute_disaggregate_accessibility", "school_location", "cdap"]
    report = variant(tmp_path, EXTENDED, models, files)
    assert len(report.rows) == 3
    problems = "\n".join(describe(tmp_path / "out").problems)
    for left in ("persons: the ActivitySim import could not convert left_a of annotate_persons", "left_b of", "left_c"):
        assert left in problems


def test_a_row_or_a_file_that_cannot_be_read_does_not_end_the_import(tmp_path):
    """A made-up household is in no zone yet, one file is not there, and one has another header."""
    proto = theirs("prototype_mtc_extended", "annotate_proto_households.csv").rstrip("\n") + "\n"
    zone = '"reindex(land_use.area_type, households.home_zone_id) < 4"'
    files = {
        "annotate_proto_households.csv": proto + f",urban,{zone}\n,rich,households.income > 90000\n",
        "annotate_landuse.csv": "Description,target,Expression\n,x,land_use.TOTHH\n",
        "school_location.yaml": theirs("prototype_mtc", "school_location.yaml").replace("_school\n", "_pupils\n"),
        "school_escorting.yaml": "ALTS: ways.csv\n",
    }
    models = ["initialize_landuse", "compute_disaggregate_accessibility", "school_location", "school_escorting"]
    report = variant(tmp_path, EXTENDED, models, files)
    assert {(row.model, row.label) for row in report.rows} == {
        ("annotate_proto_households", "urban"),
        ("annotate_landuse", "all of it"),
        ("annotate_persons_pupils", "all of it"),
        ("school_escorting", "all of it"),
    }
    problems = "\n".join(describe(tmp_path / "out").problems)
    for why in (
        "urban of annotate_proto_households: it reads home_zone_id.area_type, which a made-up row has only once it is",
        "annotate_landuse: annotate_landuse.csv has no column Target",
        "annotate_persons_pupils: annotate_persons_pupils not found in the configs folders",
        "school_escorting: ways.csv not found in the configs folders",
    ):
        assert why in problems


def test_a_file_that_excel_saved_reads_the_same(tmp_path):
    """Excel puts a byte order mark before the first name."""
    alts = "non_mandatory_tour_frequency_alternatives.csv"
    variant(tmp_path, EXTENDED, ["non_mandatory_tour_frequency"], {alts: "\ufeff" + theirs("prototype_mtc", alts)})
    spec = str(model(tmp_path, "non_mandatory_tour_frequency"))
    assert "alt.escort" in spec and "chooser.escort " not in spec
