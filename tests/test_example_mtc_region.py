"""examples/mtc_region: builds a copy of examples/mtc_small for the whole region from data it is
given. These tests make the data up; the real download is never part of a test."""

import sys
from pathlib import Path

import polars as pl
import pytest
import yaml

from choicegraph.core.choices.capacity import Solve
from choicegraph.core.lint.graph import describe
from choicegraph.core.settings import extends
from choicegraph.core.settings.project_decl import ProjectDecl
from region_project import ROOT, build, load

region = load("mtc_region_sample", ROOT / "benchmarks" / "aequilibrae" / "region.py")


def _project(tmp_path: Path, scale: float = 57.5) -> Path:
    return build.make_project(
        tmp_path / "project", tmp_path / "data", tmp_path / "links.parquet", tmp_path / "skims", scale
    )


def test_project_reads_the_given_folders_and_scales_the_trips(tmp_path):
    project = _project(tmp_path)
    top = yaml.safe_load((project / "project.yaml").read_text(encoding="utf-8"))
    assert top["name"] == "mtc_region" and top["save"] == {"reasons": "none"}
    assert top["extends"] == str(ROOT / "examples" / "mtc_small")
    here = yaml.safe_load((project / "local.yaml").read_text(encoding="utf-8"))
    assert here == {
        "inputs_dir": str(tmp_path / "data"),
        "skims_dir": str(tmp_path),
    }  # skims.omx's store is skims/ there
    files = {name: entry["file"] for name, entry in top["inputs"].items()}
    assert files == {n: str(tmp_path / f"{n}.parquet") for n in ("links", "transit_segments", "walk_links")}
    assert top["steps"]["aequilibrae.assign"]["with"]["scale"] == 57.5


def test_the_map_names_the_shapes_beside_the_data(tmp_path):
    zone_map = ProjectDecl.load(_project(tmp_path)).zone_map
    assert zone_map.places[0] == tmp_path / "data" / f"{build.ZONES}.shp" and zone_map.id == "TAZ1454"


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
        steps = ProjectDecl.load(project).declarations(["aequilibrae"]).packages["aequilibrae"].steps
        return yaml.safe_load((project / "project.yaml").read_text(encoding="utf-8"))["run"], {
            s.label: s for s in steps
        }

    run, steps = made(False)
    assert "aequilibrae.transit" not in run and "activitysim.outputs" in run
    assert list(steps) == ["free_flow", "od_matrices.road_trips", "assign"]
    assert not any("transit" in s.options.get("with", {}) for s in steps.values())  # the roads skim no lines
    assert steps["assign"].options["with"]["scale"] == 57.5
    run, steps = made(True)
    assert "aequilibrae.transit" in run
    assert [steps[s].options["with"]["scale"] for s in ("assign", "transit_assign")] == [57.5, 57.5]
    assert all("transit" in steps[s].options["with"] for s in ("assign", "free_flow"))


def _priced(tmp_path: Path, method: str | None) -> Path:
    where = tmp_path / "data", tmp_path / "links.parquet", tmp_path / "skims"
    return build.make_project(tmp_path / str(method), *where, 57.5, shadow_pricing=method)


def test_shadow_pricing_is_left_out_unless_a_method_is_asked_for(tmp_path):
    def steps(method):
        made = yaml.safe_load((_priced(tmp_path, method) / "project.yaml").read_text(encoding="utf-8"))["steps"]
        return {k: v for k, v in made.items() if k.startswith("activitysim.")}

    assert steps(None) == {}
    for method in build.SHADOW_PRICING:
        assert sorted(steps(method)) == ["activitysim.school_location", "activitysim.workplace_location"]
        assert {s["shadow_pricing"]["method"] for s in steps(method).values()} == {method}
    with pytest.raises(SystemExit, match="'ctramp': choose one of expected, simulation, daysim"):
        _priced(tmp_path, "ctramp")


@pytest.mark.parametrize("method", [None, *build.SHADOW_PRICING])
def test_the_location_steps_take_the_settings_of_the_method(tmp_path, method):
    """The settings the starter's method has and this one hasn't are taken out, so the step takes the rest."""
    packages = ProjectDecl.load(_priced(tmp_path, method)).declarations().packages
    steps = {s.label: s for s in packages["activitysim"].steps}
    for name in ("school_location", "workplace_location"):
        given = steps[name].options.get("shadow_pricing")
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
    assert yaml.safe_load((project / "project.yaml").read_text(encoding="utf-8"))["save"] == {
        "reasons": {"households": [41]}
    }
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
    run = yaml.safe_load((project / "project.yaml").read_text(encoding="utf-8"))["run"]
    (loop,) = [e["loop"] for e in run if isinstance(e, dict)]
    assert loop["max_iterations"] == 6 and loop["name"] == "demand_supply"
    assert (
        yaml.safe_load((ROOT / "examples" / "mtc_small" / "project.yaml").read_text(encoding="utf-8"))["run"][1][
            "loop"
        ]["max_iterations"]
        == 10
    )  # the example's own is unchanged


def test_project_holds_only_what_it_changes_of_the_loop(tmp_path):
    project = _project(tmp_path)
    files = sorted(str(p.relative_to(project)) for p in project.rglob("*") if p.is_file())
    assert files == ["local.yaml", "project.yaml"]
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


def test_sample_draws_households_and_their_people(tmp_path, monkeypatch):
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

    def refused(there, here):
        raise OSError(1314, "a required privilege is not held by the client")

    monkeypatch.setattr(region.os, "symlink", refused)  # as Windows does for most users
    region.sample(files, out, None)
    assert not (out / "skims.omx").is_symlink() and (out / "skims.omx").samefile(files["skims.omx"])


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


def test_a_busy_server_is_asked_again_and_a_missing_file_is_not(monkeypatch):
    import urllib.request
    from urllib.error import HTTPError

    import pytest

    network, waited, answers = sys.modules["network"], [], [503, 429, None, 404]

    def urlopen(request, timeout):
        code = answers.pop(0)
        if code is not None:
            raise HTTPError(request.full_url, code, "no", None, None)
        return "the file"

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(network.time, "sleep", waited.append)
    request = urllib.request.Request("https://example.org/a.bin")
    assert network._answer(request) == "the file" and waited == list(network.WAITS[:2])
    with pytest.raises(HTTPError):
        network._answer(request)
    assert len(waited) == 2


def test_other_traffic_joins_the_loops_own_classes(tmp_path):
    where = tmp_path / "data", tmp_path / "links.parquet", tmp_path / "skims"
    project = build.make_project(tmp_path / "project", *where, 57.5, other_traffic=True)
    assert yaml.safe_load((project / "project.yaml").read_text(encoding="utf-8"))["skims"] == [
        "skims.omx",
        "other_traffic.omx",
    ]
    package = ProjectDecl.load(project).declarations(["aequilibrae"]).packages["aequilibrae"]
    steps = {s.label: s.options for s in package.steps}
    classes, summed = steps["assign"]["with"]["classes"], steps["od_matrices.road_trips"]["classes"]
    assert sorted(set(classes) - set(summed)) == ["TRUCK", "TRUCK_LARGE"]  # a file's trips alone
    assert steps["assign"]["skims"][:3] == ["OUTSIDE_DA", "OUTSIDE_SR2", "OUTSIDE_SR3"]
    assert {"TAXI", "TNC_SINGLE", "TNC_SHARED"} < set(summed["SHARED2FREE"]["modes"])
    # but for the traffic they carry as well, the loop's classes are mtc_small's, whose file this one stands in for
    loop = yaml.safe_load((build.LOOP / "packages/aequilibrae/models/classes.yaml").read_text(encoding="utf-8"))[
        "classes"
    ]
    for name, own in loop.items():
        assert {k: classes[name][k] for k in ("cost", "closed", "skims")} == {
            k: own[k] for k in ("cost", "closed", "skims")
        }
        assert set(own["modes"]) <= set(classes[name]["modes"])
        assert own.get("occupancy", {}).items() <= classes[name].get("occupancy", {}).items()
    columns = package.entities["links"].attrs
    named = [c[k].replace("{period}", p) for c in classes.values() for k in ("cost", "closed") for p in ("EA", "AM")]
    assert set(named) <= set(columns)
