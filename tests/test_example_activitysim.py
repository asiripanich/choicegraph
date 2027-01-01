"""examples/activitysim: the project that build.py makes of a model, the model files that model_files.py writes beside it, and
what the docs keep of each model's run."""

import importlib.util
import json
import os
import re
import sys
import urllib.error
from dataclasses import replace
from pathlib import Path
from unittest import mock

import h5py
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "activitysim"


def _script(name: str, as_name: str):
    spec = importlib.util.spec_from_file_location(as_name, EXAMPLE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[as_name] = module
    spec.loader.exec_module(module)
    return module


build = _script("build", "activitysim_example_build")
with mock.patch.dict(sys.modules, {"build": build}):  # as model_files.py imports it; other examples have a build.py too
    model_files = _script("model_files", "activitysim_example_model_files")


def test_a_model_is_imported_with_its_data_and_the_scenarios_of_the_docs(tmp_path, monkeypatch):
    examples, here, project = tmp_path / "examples", tmp_path / "here", tmp_path / "work" / "mtc-extended"
    for folder in ("prototype_mtc_extended/configs", "prototype_mtc/configs", "prototype_mtc/data"):
        (examples / folder).mkdir(parents=True)
    (examples / "prototype_mtc/data/land_use.csv").write_text("zone_id\n1\n", encoding="utf-8")
    (examples / "prototype_mtc/data/.gitignore").write_text("*\n", encoding="utf-8")
    (here / "mtc-extended" / "scenarios").mkdir(parents=True)
    (here / "mtc-extended" / "scenarios" / "dearer.yaml").write_text("constants: {}\n", encoding="utf-8")
    (here / "mtc-extended" / "model").mkdir()
    (here / "mtc-extended" / "model" / "project.yaml").write_text("name: to read\n", encoding="utf-8")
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


@pytest.mark.parametrize("name", model_files.NAMES)
def test_the_model_to_read_holds_no_data(name):
    folder = EXAMPLE / name / "model"
    files = [p.relative_to(folder) for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    assert {p.suffix for p in files} <= {".yaml", ".csv", ".md", ".py"}
    assert not {p.parts[0] for p in files} & {"inputs", "runs", "skims", "scenarios"}
    assert not [p for p in files if p.name.endswith(".parameters.yaml") or p.name == "vehicle_type_data.csv"]
    assert Path("packages/activitysim/package.yaml") in files and Path("import_report.md") in files


@pytest.mark.slow
def test_the_models_to_read_are_what_the_import_makes(tmp_path):
    """Downloads ActivitySim's source package (55 MB) unless model_files.source_cache() has it: CI keeps it from one run to
    the next."""
    try:
        examples = build.activitysim_examples(model_files.source_cache(), tmp_path / "source", model_files.NAMES)
    except (urllib.error.URLError, TimeoutError) as error:
        if os.environ.get("CI"):
            raise
        pytest.skip(f"ActivitySim's source package can't be downloaded: {error}")
    model_files.write(examples, tmp_path / "made")

    def files(folder: Path) -> dict[str, bytes]:
        return {
            p.relative_to(folder).as_posix(): p.read_bytes().replace(b"\r\n", b"\n")
            for p in folder.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts
        }

    differ = []
    for name in model_files.NAMES:
        made, kept = files(tmp_path / "made" / name / "model"), files(EXAMPLE / name / "model")
        differ += [f"{name}/model/{file}" for file in sorted(made.keys() | kept) if made.get(file) != kept.get(file)]
    assert not differ, (
        f"{len(differ)} files of examples/activitysim are not what the import makes now, such as {', '.join(differ[:5])}. "
        "Run `uv run python examples/activitysim/model_files.py` and commit what it writes."
    )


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


# ---------------------------------------------------------------------------- the maps
def _square(x: float, size: float = 0.01) -> list:
    return [[x, 0.0], [x + size, 0.0], [x + size, size], [x, size], [x, 0.0]]


@pytest.fixture
def three_zones(tmp_path):
    """The shapes of the zones 1 to 3, each 1.24 square kilometres, and the project of a model that has the first two."""
    shapes = [
        {"type": "Feature", "properties": {"n": f"{n}.0"}, "geometry": {"type": "Polygon", "coordinates": [_square(n)]}}
        for n in (1, 2, 3)
    ]
    file, project = tmp_path / "all.geojson", tmp_path / "project"
    file.write_text(json.dumps({"type": "FeatureCollection", "features": shapes}), encoding="utf-8")
    (project / "inputs").mkdir(parents=True)
    said = "inputs:\n  zones: {file: land_use, rename: {TAZ: zone_id}}\n"
    (project / "project.yaml").write_text(said, encoding="utf-8")
    (project / "inputs/land_use.csv").write_text("TAZ,acres\n2,306\n1,306\n", encoding="utf-8")
    return file, project


@pytest.mark.parametrize("id", ["n", ""])  # "": the number is the row
def test_a_project_gets_the_shapes_of_its_own_zones(three_zones, tmp_path, monkeypatch, id):
    file, project = three_zones
    maps = build.zone_maps
    monkeypatch.setitem(maps.SOURCES, "arc", maps.Source("", "Zones: the Bureau", id, size="acres"))
    monkeypatch.setattr(maps, "fetched", lambda *_: file)
    maps.add("arc", project, tmp_path)
    found = json.loads((project / "inputs/zones.geojson").read_text(encoding="utf-8"))["features"]
    assert {f["properties"]["zone_id"]: f["geometry"]["coordinates"] for f in found} == {
        n: [[_square(n)]] for n in (1, 2)
    }
    said = 'map:\n  zones: inputs/zones.geojson\n  id: zone_id\n  credit: "Zones: the Bureau"\n'
    assert (project / "project.yaml").read_text(encoding="utf-8").endswith(said)


def test_a_project_of_small_zones_gets_the_shapes_of_its_large_ones(three_zones, tmp_path, monkeypatch):
    file, project = three_zones
    maps = build.zone_maps
    (project / "inputs/land_use.csv").write_text("TAZ,big,acres\n11,1,100\n12,2,306\n13,1,206\n", encoding="utf-8")
    entities = project / "packages/activitysim/entities.yaml"
    entities.parent.mkdir(parents=True)
    entities.write_text("entities:\n  zones:\n    key: zone_id\n    attrs:\n    - acres\n", encoding="utf-8")
    monkeypatch.setitem(maps.SOURCES, "semcog", maps.Source("", "Zones: us", "n", size="acres", of="big"))
    monkeypatch.setattr(maps, "fetched", lambda *_: file)
    maps.add("semcog", project, tmp_path)
    found = json.loads((project / "inputs/zones.geojson").read_text(encoding="utf-8"))["features"]
    assert [f["properties"] for f in found] == [{"big": 1}, {"big": 2}]
    assert "  id: big\n" in (said := (project / "project.yaml").read_text(encoding="utf-8")) and "  of: big  #" in said
    assert entities.read_text(encoding="utf-8").endswith("    attrs:\n    - big\n    - acres\n")


def test_a_server_that_is_away_leaves_a_project_without_a_map(three_zones, tmp_path, monkeypatch, capsys):
    _, project = three_zones
    maps = build.zone_maps

    def away(*_):
        raise OSError("refused")

    monkeypatch.setattr(maps, "fetched", away)
    before = (project / "project.yaml").read_text(encoding="utf-8")
    maps.add("mwcog", project, tmp_path)
    assert (project / "project.yaml").read_text(encoding="utf-8") == before
    assert "mwcog gets no shapes of its zones: refused" in capsys.readouterr().err
    with pytest.raises(OSError, match="refused"):  # a file that stays as it is has to come
        maps.add("arc", project, tmp_path)


def test_zones_with_other_numbers_are_taken_in_the_order_of_their_county(tmp_path):
    named = [("0030", "1"), ("0010", "1"), ("0005", "2"), ("0020", "1")]  # the number and the county of each shape
    shapes = [
        {
            "type": "Feature",
            "properties": {"code": code, "COUNTYFP10": county},
            "geometry": {"type": "Polygon", "coordinates": [_square(x)]},
        }
        for x, (code, county) in enumerate(named)
    ]
    file = tmp_path / "all.geojson"
    file.write_text(json.dumps({"type": "FeatureCollection", "features": shapes}), encoding="utf-8")
    source = build.zone_maps.Source("", "", "code", county="1", first=7)
    assert build.zone_maps.cut(file, source, [7, 9]) == {7: [[_square(1)]], 9: [[_square(0)]]}


def test_shapes_of_other_zones_are_refused(three_zones):
    file, _ = three_zones
    maps = build.zone_maps
    shapes = maps.cut(file, maps.Source("", "", "n"), [1, 2])
    maps.check(shapes, {1: 1.24, 2: 1.24})
    with pytest.raises(SystemExit, match="other zones"):
        maps.check(shapes, {1: 1.24, 2: 5.0})
    with pytest.raises(SystemExit, match="no shape for 1 zones, such as .9.: it is not of this model's zones"):
        maps.cut(file, maps.Source("", "", "n"), [1, 9])


def test_shapes_on_a_flat_map_get_degrees(three_zones, monkeypatch):
    maps, metres = build.zone_maps, 111319.4908  # a degree at the equator
    flat = replace(maps.zone_files.read(three_zones[0]), system=maps.zone_files.System(False, metres, web=True))
    monkeypatch.setattr(maps.zone_files, "read", lambda _: flat)
    assert maps.cut(three_zones[0], maps.Source("", "", "n"), [1, 2]) == {n: [[_square(n)]] for n in (1, 2)}
