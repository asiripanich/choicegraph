"""examples/activitysim: the project that build.py makes of a model, with no download, and what the docs
keep of each model's run."""

import importlib.util
import json
import re
import sys
from pathlib import Path

import h5py
import numpy as np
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


def test_the_larger_data_takes_the_place_of_the_small(tmp_path, monkeypatch):
    project, more = tmp_path / "work" / "mtc-larger", tmp_path / "persons.csv"
    more.write_text("person_id\n1\n", encoding="utf-8")
    renames = ["HHID: household_id", "PERSONS: hhsize", "workers: num_workers", "VEHICL: cars", "PERID: person_id"]

    def import_it(argv):
        project.mkdir(parents=True)
        lines = ["inputs:", *(f"      {line}" for line in renames)]
        (project / "project.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")

    monkeypatch.setattr(build, "choicegraph", import_it)
    build.make_project("mtc", project, tmp_path, {"persons.csv": more})
    assert [p.name for p in (project / "inputs").iterdir()] == ["persons.csv"]
    assert (project / "project.yaml").read_text(encoding="utf-8") == "inputs:\n      auto_ownership: cars\n"
    with pytest.raises(SystemExit, match="larger.yaml is out of date"):
        build._use_larger(project, build.LARGER["mtc"], {})


def test_the_larger_mwcog_skims_are_one_file_with_each_matrix_once(tmp_path):
    parts = {}
    for name, matrices in {"skims0.omx": {"A": 1.0, "B": 2.0}, "skims1.omx": {"B": 2.0, "C": 3.0}}.items():
        parts[name] = tmp_path / name
        with h5py.File(parts[name], "w") as part:
            for matrix, value in matrices.items():
                part[f"data/{matrix}"] = np.full((2, 2), value)
    with h5py.File(build._mwcog_skims(tmp_path, parts)) as one:
        assert {matrix: held[0, 1] for matrix, held in one["data"].items()} == {"A": 1.0, "B": 2.0, "C": 3.0}


def test_the_larger_semcog_data_gets_the_two_matrices_it_lacks(tmp_path):
    given = {"skims_offpeak.omx": tmp_path / "skims_offpeak.omx", "land_use.csv": tmp_path / "land_use.csv"}
    night = np.arange(9, dtype="float32").reshape(3, 3)
    with h5py.File(given["skims_offpeak.omx"], "w") as skims:
        skims["data/SOV_DIST__EA"] = night
    given["land_use.csv"].write_text("MAZ,TAZ,COUNTY\n7,1,5\n8,1,5\n9,3,2\n", encoding="utf-8")
    with h5py.File(build._semcog_skims(tmp_path, given)) as added:
        assert (added["data/DIST"][:] == night).all()
        assert added["data/COUNTY"][:].tolist() == [[5, 0, 2]] * 3


@pytest.mark.parametrize("name", build.MODELS)
def test_the_docs_keep_a_run_of_each_model(name):
    kept = ROOT / "docs" / "activitysim_models_output"
    facts = json.loads((kept / f"{name}.json").read_text(encoding="utf-8"))
    printed = (kept / f"{name}.txt").read_text(encoding="utf-8")
    assert printed.startswith(f"$ choicegraph run WORK/{name} --sample 2000\n")
    assert f"activitysim, {facts['steps']} steps" in printed
    assert sum(mode["trips"] for mode in facts["modes"]) == facts["trips"]
    assert not re.search(r"/home/|/Users/", printed)


@pytest.mark.parametrize("name", build.LARGER)
def test_the_docs_keep_what_a_run_of_100_000_households_took(name):
    kept = ROOT / "docs" / "activitysim_models_output" / f"{name}-larger.json"
    facts = json.loads(kept.read_text(encoding="utf-8"))
    assert facts["called"] == build.LARGER[name]["called"]
    assert facts["sample"] == 100_000 < facts["households"]
    assert facts["skipped"] < 0.01 * facts["sample"]
    assert facts["machine"]["cores"] == 4
