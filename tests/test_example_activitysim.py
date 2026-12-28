"""examples/activitysim: the project that build.py makes of a model, with no download, and what the docs
keep of each model's run."""

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "activitysim_example_build", ROOT / "examples" / "activitysim" / "build.py"
)
build = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = build
_SPEC.loader.exec_module(build)


def test_a_model_is_imported_with_its_data_and_the_scenarios_of_the_docs(tmp_path, monkeypatch):
    examples, here, project = tmp_path / "examples", tmp_path / "here", tmp_path / "work" / "mtc-extended"
    for folder in ("prototype_mtc_extended/configs", "prototype_mtc/configs", "prototype_mtc/data"):
        (examples / folder).mkdir(parents=True)
    (examples / "prototype_mtc/data/land_use.csv").write_text("zone_id\n1\n", encoding="utf-8")
    (examples / "prototype_mtc/data/.gitignore").write_text("*\n", encoding="utf-8")
    (here / "mtc-extended" / "scenarios").mkdir(parents=True)
    (here / "mtc-extended" / "scenarios" / "dearer.yaml").write_text("constants: {}\n", encoding="utf-8")
    asked = []
    monkeypatch.setattr(build, "HERE", here)
    monkeypatch.setattr(build, "choicegraph", lambda argv: asked.append(argv) or project.mkdir(parents=True))
    build.make_project("mtc-extended", project, examples)
    own, base = str(examples / "prototype_mtc_extended/configs"), str(examples / "prototype_mtc/configs")
    line = ["import", "activitysim", own, str(project), "--name", "mtc-extended", "--configs-dir", base]
    assert asked == [line]
    files = sorted(p.relative_to(project).as_posix() for p in project.rglob("*") if p.is_file())
    assert files == ["inputs/land_use.csv", "scenarios/dearer.yaml"]
    with pytest.raises(SystemExit, match="is there already"):
        build.make_project("mtc-extended", project, examples)


def test_sandag_is_a_copy_of_the_starter(tmp_path):
    build.make_project("sandag", tmp_path / "sandag", tmp_path)
    assert (tmp_path / "sandag" / "packages/activitysim/models/av_ownership.yaml").exists()


@pytest.mark.parametrize("name", build.MODELS)
def test_the_docs_keep_a_run_of_each_model(name):
    kept = ROOT / "docs" / "activitysim_models_output"
    facts = json.loads((kept / f"{name}.json").read_text(encoding="utf-8"))
    printed = (kept / f"{name}.txt").read_text(encoding="utf-8")
    assert printed.startswith(f"$ choicegraph run WORK/{name} --sample 2000\n")
    assert f"activitysim, {facts['steps']} steps" in printed
    assert sum(mode["trips"] for mode in facts["modes"]) == facts["trips"]
    assert not re.search(r"/home/|/Users/", printed)
