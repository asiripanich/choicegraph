"""Every model spec shown in the docs loads with the real loader, and blocks to copy into a project pass lint there."""

import re
from pathlib import Path

import pytest
import yaml

from choicegraph._yaml import with_names
from choicegraph.core.choices.entity_choice import parse_entity_choice
from choicegraph.core.lint.graph import describe
from choicegraph.core.tables import matrices
from choicegraph.errors import SpecError
from choicegraph.extensions.activitysim.joint_spec import parse_joint_spec
from choicegraph.spec import parse_spec

DOCS = Path(__file__).resolve().parent.parent / "docs"
FENCE = re.compile(r"^```ya?ml\n(.*?)^```", re.S | re.M)
WHOLE = {
    "utilities",
    "utility",
    "probabilities",
    "interactions",
}  # a spec has one of these; without it, a block is a part


def _examples():
    for path in sorted(DOCS.rglob("*.md")):
        if {"_build", "_generated"} & set(path.parts):
            continue
        text = path.read_text(encoding="utf-8")
        for match in FENCE.finditer(text):
            raw = yaml.safe_load(match.group(1))
            if isinstance(raw, dict) and WHOLE & raw.keys() and "model" in (raw := with_names(raw, Path("shown.yaml"))):
                line = text[: match.start()].count("\n") + 1
                yield pytest.param(path, raw, id=f"{path.relative_to(DOCS)}:{line}")


@pytest.mark.parametrize(("path", "raw"), list(_examples()))
def test_docs_spec_loads(path: Path, raw: dict) -> None:
    if raw.get("type") == "activitysim.joint":
        parse_joint_spec(raw)
    elif "chooser" in raw:
        parse_entity_choice(raw)
    else:
        try:
            parse_spec(raw, find=lambda name: path.parent / name)
        except SpecError as error:
            # the CSV of a probabilities: table is not beside the docs page
            if not ("probabilities.table" in str(error) and str(error).endswith("not found")):
                raise


def _blocks(page: str) -> list[str]:
    return FENCE.findall((DOCS / page).read_text(encoding="utf-8"))


def _on_the_mtc_starter(root: Path, models: dict[str, str], entities: str = "", steps: str = "") -> list:
    """What lint says of a project that lays these files over the MTC starter's."""
    package = root / "packages" / "activitysim"
    (package / "models").mkdir(parents=True)
    (root / "project.yaml").write_text(f"extends: activitysim/mtc\n{steps}", encoding="utf-8")
    if entities:
        (package / "entities.yaml").write_text(entities, encoding="utf-8")
    for name, text in models.items():
        (package / "models" / name).write_text(text, encoding="utf-8")
    return describe(root).problems


@pytest.mark.slow  # lint of the MTC starter
def test_the_telework_models_pass_lint_when_copied(tmp_path: Path) -> None:
    _, arrangement, duration, entities = _blocks("extensions/activitysim/telework.md")
    steps = "steps:\n  telework_arrangement: {after: cdap}\n  telework_duration: {after: telework_arrangement}\n"
    models = {
        "telework_arrangement.yaml": arrangement,
        "telework_arrangement.csv": "name,index,value,has_in_home,no_in_home\ncoef_asc,,,-0.5,\ncoef_full_time,,,0.3,\n",
        "telework_duration.yaml": duration,
        "telework_duration_probs.csv": "ptype,short,long\n1,0.4,0.6\n",
    }
    assert _on_the_mtc_starter(tmp_path, models, entities, steps) == []


@pytest.mark.slow  # lint of the MTC starter
def test_the_file_of_final_tables_passes_lint_when_copied(tmp_path: Path) -> None:
    tables = _blocks("extensions/activitysim/final-tables.md")[1]
    assert _on_the_mtc_starter(tmp_path, {"write_tables.yaml": tables}) == []


def test_the_classes_of_od_matrices_load_from_the_file_they_are_shown_in(tmp_path: Path) -> None:
    """In a file that the assignment reads too, which takes its keys; the step's own file does not."""
    classes = next(b for b in _blocks("models/loops.md") if b.startswith("# models/classes.yaml"))
    (tmp_path / "classes.yaml").write_text(classes, encoding="utf-8")
    step = {"from": "tours", "mode": "tour_mode", "origin": "home", "destination": "dest"}
    step["classes"] = "classes.yaml#classes"
    _, found = matrices.settings({"od_matrices": step}, "demand", lambda name: tmp_path / name)
    assert list(found["classes"]) == ["car"]  # the others are for another step and for the assignment


def test_docs_have_examples() -> None:
    assert len(list(_examples())) >= 10
