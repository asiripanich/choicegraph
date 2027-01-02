"""A new project from each example (core/examples.yaml): its files, made from the repository's examples/ with no data."""

import ast
import re
from pathlib import Path

import pytest

from choicegraph.cli import main
from choicegraph.core import examples
from choicegraph.core.new import make
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.errors import SpecError

ROOT = Path(__file__).resolve().parents[1]


def test_setup_ships_every_folder_that_an_example_is_made_of():
    tree = ast.parse((ROOT / "setup.py").read_text(encoding="utf-8"))
    (shipped,) = (n.value for n in tree.body if isinstance(n, ast.Assign) and n.targets[0].id == "SHIPPED")
    shipped = [Path(one) for one in ast.literal_eval(shipped)]
    from choicegraph.example_data import SCRIPTS

    used = [*SCRIPTS.values(), "examples/mtc/loop", "examples/brisbane/project"]  # the last: what calibrated extends
    for one in examples.examples().values():
        used += [one.folder or f"examples/activitysim/{one.activitysim}/model", *one.also.values()]
    for path in map(Path, used):
        assert (ROOT / path).exists(), path
        assert any(path == part or part in path.parents for part in shipped), f"setup.py does not ship {path}"


@pytest.mark.parametrize("name", examples.examples())
def test_an_example_is_made_into_a_project_of_its_own_that_reads(name, tmp_path):
    folder = make(tmp_path / name, name)
    decl = ProjectDecl.load(folder)
    assert len(decl.chain) == 1 and decl.fetch, "it is whole, and says where its data come from"
    for path in decl.inputs.values():
        assert ".." not in path.file, "its data are in its own folder"
    text = (folder / "project.yaml").read_text(encoding="utf-8")
    assert "../project" not in text
    assert not list(folder.rglob("*.omx")) and not list(folder.rglob("*.parquet"))


@pytest.mark.slow
@pytest.mark.parametrize("name", examples.examples())
def test_a_project_of_an_example_passes_check_before_its_data_are_there(name, tmp_path, capsys):
    folder = make(tmp_path / name, name)
    for part in ("", *examples.examples()[name].write):
        part = Path(part).parent
        if main(["check", str(folder / part)]):  # but Brisbane's two tables of probabilities, which come with its data
            printed = capsys.readouterr()
            found = (printed.out + printed.err).partition(" problems\n")[2].splitlines()
            said = [line for line in found if line.startswith("  - ")]
            assert said and all(re.search(r"stop_(purposes|hours)\.csv not found$", line) for line in said), (
                f"{part}: {said}"
            )


def test_an_example_is_not_extended_and_the_command_says_how_to_bring_its_data(tmp_path, capsys):
    with pytest.raises(SpecError, match="copied whole"):
        make(tmp_path / "a", "arc", extend=True)
    assert main(["new", str(tmp_path / "b"), "--from", "arc"]) == 0
    assert "choicegraph fetch --all --run" in capsys.readouterr().out
    with pytest.raises(SpecError, match="examples: brisbane"):
        make(tmp_path / "c", "atlantis")
