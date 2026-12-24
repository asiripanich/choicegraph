"""Spec errors name the file and line they point at."""

import shutil
from pathlib import Path

import pytest

from choicegraph.core.lint.graph import describe
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.errors import SpecError
from choicegraph.spec_files import load_spec
from choicegraph.yaml_lines import at_file, key_lines, locate

CITY = Path(__file__).resolve().parent / "data" / "city"

TEXT = """\
name: m
nests:
  auto: [a, b]
steps:
  - python: a
  - model: b
    loop:
      steps:
        - model: c
"""


def test_key_lines_give_every_key_and_item_its_line():
    lines = key_lines(TEXT)
    assert lines[("name",)] == 1
    assert lines[("nests", "auto")] == 3
    assert lines[("steps", 1)] == 6
    assert lines[("steps", 1, "loop", "steps", 0, "model")] == 9
    assert key_lines("a: [unclosed") == {}


def test_locate_finds_the_deepest_key_the_message_names():
    lines = key_lines(TEXT)
    assert locate("m.nests.auto: give the nest's members", lines) == (2, 3)
    assert locate("travel.steps[1] b: reads x", lines) == (2, 6)
    assert locate("steps[1].loop.steps[0].model: bad", lines) == (6, 9)
    assert locate("nothing here: at all", lines) is None


def test_at_file_puts_file_and_line_in_front(tmp_path):
    f = tmp_path / "m.yaml"
    f.write_text(TEXT)
    with pytest.raises(SpecError, match=r"m\.yaml:3: m\.nests\.auto: bad") as info:
        with at_file(f):
            raise SpecError("m.nests.auto: bad")
    assert info.value.line == 3 and info.value.file == str(f)


def test_a_message_with_no_key_gets_the_file_alone(tmp_path):
    f = tmp_path / "m.yaml"
    f.write_text(TEXT)
    with pytest.raises(SpecError, match=r"m\.yaml: something is off$") as info:
        with at_file(f):
            raise SpecError("something is off")
    assert info.value.line is None


def test_a_subclass_stays_itself_and_a_located_error_is_left_alone(tmp_path):
    class Odd(SpecError):
        pass

    f, g = tmp_path / "m.yaml", tmp_path / "other.yaml"
    f.write_text(TEXT)
    g.write_text("x: 1\n")
    with pytest.raises(Odd):
        with at_file(f):
            raise Odd("m.nests.auto: bad")
    with pytest.raises(SpecError, match=r"^\S*m\.yaml:3: m\.nests\.auto: bad$"):
        with at_file(g):
            with at_file(f):
                raise SpecError("m.nests.auto: bad")


def _copy(tmp_path) -> Path:
    root = tmp_path / "city"
    shutil.copytree(CITY, root, ignore=shutil.ignore_patterns("output*", "__pycache__"))
    return root


def test_a_model_spec_error_names_its_line(tmp_path, monkeypatch):
    root = _copy(tmp_path)
    monkeypatch.chdir(root)
    spec = root / "packages" / "travel" / "models" / "tour_mode.yaml"
    text = spec.read_text().replace("  auto: auto", "  auto: 0.5")
    spec.write_text(text)
    line = text.splitlines().index("  auto: 0.5") + 1
    with pytest.raises(SpecError, match=rf"^packages/travel/models/tour_mode\.yaml:{line}: tour_mode\.nests\.auto: "):
        load_spec(spec)
    problems = describe(root).problems
    assert any(p.startswith(f"packages/travel/models/tour_mode.yaml:{line}: travel.steps[1]") for p in problems), (
        problems
    )


def test_a_package_step_problem_names_its_line_in_package_yaml(tmp_path, monkeypatch):
    root = _copy(tmp_path)
    monkeypatch.chdir(root)
    pkg = root / "packages" / "travel" / "package.yaml"
    text = pkg.read_text().replace("reads: [log, tours, zones]", "reads: [log, tours, zonez]")
    pkg.write_text(text)
    line = next(i for i, s in enumerate(text.splitlines(), 1) if "steps.accessibility" in s)
    problems = describe(root).problems
    assert any(p.startswith(f"packages/travel/package.yaml:{line}: travel.steps[2]") for p in problems), problems


def test_a_loop_in_a_package_names_its_line(tmp_path):
    from choicegraph.core.steps.package_files import load_package

    root = _copy(tmp_path)
    pkg = root / "packages" / "travel" / "package.yaml"
    text = pkg.read_text().replace(
        "  - model: models/tour_mode.yaml\n",
        "  - loop:\n      name: feedback\n      max_iterations: 2\n      steps:\n        - model: models/tour_mode.yaml\n",
    )
    pkg.write_text(text)
    line = text.splitlines().index("  - loop:") + 1
    with pytest.raises(SpecError, match=rf"package\.yaml:{line}: .*loop: is not part of a package"):
        load_package(root / "packages" / "travel")


def test_a_project_yaml_error_names_its_line(tmp_path):
    root = _copy(tmp_path)
    path = root / "project.yaml"
    text = path.read_text().replace("run: [travel, landuse, housing]", "run:\n  base: [travel]")
    path.write_text(text)
    line = next(i for i, t in enumerate(text.splitlines(), 1) if t.startswith("run:"))
    with pytest.raises(SpecError, match=rf"project\.yaml:{line}: run: a run is a list of packages, stages and loops"):
        ProjectDecl.load(root)
