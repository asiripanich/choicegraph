"""examples/mtc_region: builds a copy of examples/mtc_small for the whole region from data it is
given. These tests make the data up; the real download is never part of a test."""

import importlib.util
import sys
from pathlib import Path

import polars as pl
import pytest
import yaml

from choicegraph.core import extends
from choicegraph.core.expected import Solve
from choicegraph.core.graph import describe
from choicegraph.core.project_decl import ProjectDecl

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(path.parent))
    return module


build = _load("mtc_region_build", ROOT / "examples" / "mtc_region" / "build.py")
region = _load("mtc_region_sample", ROOT / "benchmarks" / "aequilibrae" / "region.py")


def _project(tmp_path: Path, scale: float = 57.5) -> Path:
    return build.make_project(
        tmp_path / "project", tmp_path / "data", tmp_path / "links.parquet", tmp_path / "skims", scale
    )


def test_project_reads_the_given_folders_and_scales_the_trips(tmp_path):
    project = _project(tmp_path)
    top = yaml.safe_load((project / "project.yaml").read_text())
    assert top["name"] == "mtc_region" and top["chunk_mb"] == 256 and top["log"] == {"reasons": "none"}
    assert top["extends"] == str(ROOT / "examples" / "mtc_small")
    assert top["options"]["data_dir"] == str(tmp_path / "data")
    assert top["options"]["links"] == str(tmp_path / "links.parquet")
    assert top["options"]["skim_store"] == str(tmp_path / "skims")
    assert top["options"]["transit_segments"] == str(tmp_path / "transit_segments.parquet")
    assert top["options"]["walk_links"] == str(tmp_path / "walk_links.parquet")
    steps = yaml.safe_load((project / "packages" / "aequilibrae" / "package.yaml").read_text())["steps"]
    assigned = [s for s in steps if s.get("use") in ("aequilibrae.assign", "aequilibrae.transit_assign")]
    assert [s["with"]["scale"] for s in assigned] == [57.5]


def test_transit_is_left_out_unless_asked_for(tmp_path):
    def made(transit: bool):
        project = build.make_project(
            tmp_path / str(transit),
            tmp_path / "data",
            tmp_path / "links.parquet",
            tmp_path / "skims",
            57.5,
            transit=transit,
        )
        steps = yaml.safe_load((project / "packages" / "aequilibrae" / "package.yaml").read_text())["steps"]
        return yaml.safe_load((project / "project.yaml").read_text())["run"], steps

    run, steps = made(False)
    assert "aequilibrae.transit" not in run and "activitysim.outputs" in run
    assert [s.get("stage") for s in steps if "stage" in s] == ["free_flow", "assign"]
    assert not any("transit" in s.get("with", {}) for s in steps)  # the roads skim no lines
    assert not any(s.get("use") == "aequilibrae.transit_assign" for s in steps)
    run, steps = made(True)
    assert "aequilibrae.transit" in run
    assigned = [s for s in steps if s.get("use") in ("aequilibrae.assign", "aequilibrae.transit_assign")]
    assert [s["with"]["scale"] for s in assigned] == [57.5, 57.5]
    assert all("transit" in s["with"] for s in steps if s.get("use") in ("aequilibrae.assign", "aequilibrae.free_flow"))


def _priced(tmp_path: Path, method: str | None) -> Path:
    where = tmp_path / "data", tmp_path / "links.parquet", tmp_path / "skims"
    return build.make_project(tmp_path / str(method), *where, 57.5, shadow_pricing=method)


def test_shadow_pricing_is_left_out_unless_a_method_is_asked_for(tmp_path):
    read = lambda project: yaml.safe_load((project / "project.yaml").read_text())  # noqa: E731
    assert "steps" not in read(_priced(tmp_path, None))
    for method in build.SHADOW_PRICING:
        steps = read(_priced(tmp_path, method))["steps"]
        assert sorted(steps) == ["activitysim.school_location", "activitysim.workplace_location"]
        assert {s["with"]["shadow_pricing"]["method"] for s in steps.values()} == {method}
    with pytest.raises(SystemExit, match="'ctramp': choose one of expected, simulation, daysim"):
        _priced(tmp_path, "ctramp")


@pytest.mark.parametrize("method", [None, *build.SHADOW_PRICING])
def test_the_location_steps_take_the_settings_of_the_method(tmp_path, method):
    """The settings the starter's method has and this one hasn't are taken out, so the step takes the rest."""
    packages = ProjectDecl.load(_priced(tmp_path, method)).declarations().packages
    steps = {s.label: s for s in packages["activitysim"].steps}
    for name in ("school_location", "workplace_location"):
        given = (steps[name].options.get("with") or {}).get("shadow_pricing")
        if method is None:
            assert given is None
        elif method == "expected":
            assert Solve.parse(given, name).max_iterations > 10
        else:
            assert given == {"method": method, "max_iterations": 10, "fail_threshold": 1}


def test_the_run_keeps_the_reasons_of_the_household_to_explain(tmp_path):
    project = build.make_project(
        tmp_path / "project", tmp_path / "data", tmp_path / "links.parquet", tmp_path / "skims", 57.5, explain=41
    )
    assert yaml.safe_load((project / "project.yaml").read_text())["log"] == {"reasons": {"households": [41]}}
    data = tmp_path / "data"
    data.mkdir()
    pl.DataFrame({"HHID": [3, 7, 9, 12], "PERSONS": [2, 3, 4, 3], "workers": [1, 0, 2, 1]}).write_parquet(
        data / "households.parquet"
    )
    assert build.example_household(data) == 9  # the first of 3 or more people with a worker
    pl.DataFrame({"HHID": [3], "PERSONS": [1], "workers": [1]}).write_parquet(data / "households.parquet")
    assert build.example_household(data) is None


def test_the_loop_stops_at_the_passes_asked_for(tmp_path):
    project = build.make_project(
        tmp_path / "project", tmp_path / "data", tmp_path / "links.parquet", tmp_path / "skims", 57.5, passes=6
    )
    run = yaml.safe_load((project / "project.yaml").read_text())["run"]
    (loop,) = [e["loop"] for e in run if isinstance(e, dict)]
    assert loop["max_iterations"] == 6 and loop["name"] == "demand_supply"
    assert (
        yaml.safe_load((ROOT / "examples" / "mtc_small" / "project.yaml").read_text())["run"][1]["loop"][
            "max_iterations"
        ]
        == 10
    )  # the example's own is unchanged


def test_project_holds_only_what_it_changes_of_the_loop(tmp_path):
    project = _project(tmp_path)
    files = sorted(str(p.relative_to(project)) for p in project.rglob("*") if p.is_file())
    assert files == [str(Path("packages", "aequilibrae", "package.yaml")), "project.yaml"]
    chain = extends.resolve(project).chain
    assert [layer.folder.name for layer in chain] == ["project", "mtc_small", "mtc"]


@pytest.mark.slow  # reading 33 specs takes several seconds
@pytest.mark.parametrize("transit", [False, True])
def test_project_lints_clean(tmp_path, transit):
    d = describe(
        build.make_project(
            tmp_path / "project",
            tmp_path / "data",
            tmp_path / "links.parquet",
            tmp_path / "skims",
            57.5,
            transit=transit,
        )
    )
    assert not d.problems, d.problems


def test_sample_draws_households_and_their_people(tmp_path):
    files = {}
    for name, df in {
        "households.csv": pl.DataFrame(
            {"household_id": range(1, 21), "hhsize": 2, "num_workers": 1, "auto_ownership": 1, "TAZ": 1}
        ),
        "persons.csv": pl.DataFrame({"person_id": range(1, 41), "household_id": [i // 2 + 1 for i in range(40)]}),
        "land_use.csv": pl.DataFrame({"zone_id": [1], "TOTHH": [20]}),
    }.items():
        files[name] = tmp_path / name
        df.write_csv(files[name])
    files["skims.omx"] = tmp_path / "skims.omx"
    files["skims.omx"].write_bytes(b"")
    assert region.count_households(files) == 20
    out = tmp_path / "data"
    assert region.sample(files, out, 5, seed=1) == (5, 10)
    hh = pl.read_parquet(out / "households.parquet")
    persons = pl.read_parquet(out / "persons.parquet")
    assert hh.columns[:4] == ["HHID", "PERSONS", "workers", "VEHICL"] and "PERID" in persons.columns
    assert set(persons["household_id"]) == set(hh["HHID"])
    assert (out / "skims.omx").is_symlink()
    assert region.sample(files, out, 5, seed=1) == (5, 10)  # again, over the first
    assert region.sample(files, out, None)[0] == 20  # everyone


def test_a_downloaded_file_that_fails_its_check_is_downloaded_again(tmp_path):
    import hashlib

    import pytest

    network = sys.modules["network"]  # loaded by region.py's `from network import fetch`
    source = tmp_path / "source"
    source.mkdir()
    (source / "a.bin").write_bytes(b"the right bytes")
    want = {"a.bin": hashlib.sha256(b"the right bytes").hexdigest()}
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "a.bin").write_bytes(b"left by a download that went wrong")
    (cache / "a.bin.part").write_bytes(b"half")
    got = network.fetch(cache, source.as_uri(), want)
    assert got["a.bin"].read_bytes() == b"the right bytes"
    (source / "a.bin").write_bytes(b"changed on the way, every time")  # what no retry can fix
    (cache / "a.bin").unlink()
    with pytest.raises(SystemExit, match="Downloaded twice"):
        network.fetch(cache, source.as_uri(), want)
