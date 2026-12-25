"""The import of configs that are not quite one of ActivitySim's examples, as a real region's are: what it cannot convert
rightly is in the report."""

from pathlib import Path

import yaml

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
