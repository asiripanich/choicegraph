"""The app inside a browser tab (scripts/ui_tab), as far as it runs without a browser: the files that its two sides send each other, a run
that is started, watched and stopped from the app, and the tables as they are there. tests/test_browser_tab.py opens the page."""

import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import zipfile
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from polars.testing import assert_frame_equal

import day_project
from choicegraph.cli import main
from choicegraph.core import several_runs
from choicegraph.core.reporting import progress
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.settings.zone_files import parts
from choicegraph.errors import SpecError
from choicegraph.omx import convert_omx, write_omx
from choicegraph.skimstore import SkimStore

TAB = Path(__file__).resolve().parents[1] / "scripts" / "ui_tab"
sys.path.insert(0, str(TAB))
import agencies
import app_in_tab
import browser_replacements  # these six are found on the path set above
import build
import packed_skims
import roads


# ---------------------------------------------------------------------------- the files that go from one side to the other
def test_a_mirror_sends_what_changed_and_takes_it_on_the_other_side(tmp_path):
    here, there = tmp_path / "here", tmp_path / "there"
    (here / "runs").mkdir(parents=True)
    (here / "a.yaml").write_text("a: 1")
    (here / "runs" / "old.txt").write_text("old")
    shutil.copytree(here, there)
    mine, theirs = app_in_tab.Mirror(here), app_in_tab.Mirror(there)
    assert mine.changed() == {"files": {}, "gone": []}

    (here / "a.yaml").write_text("a: 2, and more")
    shutil.rmtree(here / "runs")
    (here / "new").mkdir()
    (here / "new" / "b.txt").write_bytes(b"b")
    said = mine.changed()
    assert sorted(said["files"]) == ["a.yaml", os.path.join("new", "b.txt")] and len(said["gone"]) == 1
    theirs.take(**said)
    assert (there / "a.yaml").read_text() == "a: 2, and more" and (there / "new" / "b.txt").read_bytes() == b"b"
    assert not (there / "runs").exists()
    assert (there / "a.yaml").stat().st_mtime_ns == (here / "a.yaml").stat().st_mtime_ns
    assert theirs.changed() == {"files": {}, "gone": []}  # what it took is not sent back
    assert mine.changed() == {"files": {}, "gone": []}


def test_a_run_gets_the_files_that_it_needs_and_of_the_saved_runs_only_its_own(tmp_path):
    here, there = tmp_path / "here", tmp_path / "there"
    for name in ("a.yaml", "b.yaml", "runs/base/run.json", "runs/other/run.json"):
        (here / name).parent.mkdir(parents=True, exist_ok=True)
        (here / name).write_text("as the page came")
    stored = io.BytesIO()
    with tarfile.open(fileobj=stored, mode="w:gz") as whole:
        whole.add(here, ".")
    app_in_tab.unpack(stored.getvalue(), str(there), runs=False)
    assert sorted(p.name for p in there.iterdir()) == ["a.yaml", "b.yaml"]
    app_in_tab.unpack(stored.getvalue(), str(tmp_path / "app"), runs=True)
    assert (tmp_path / "app" / "runs" / "other" / "run.json").exists()

    mine = app_in_tab.Mirror(here)
    (here / "a.yaml").write_text("changed on the page")
    (here / "b.yaml").unlink()
    (here / "runs" / "run-2").mkdir()
    (here / "runs" / "run-2" / "run.json").write_text("of an earlier run")
    said = mine.for_a_run("run-3")
    assert list(said["files"]) == ["a.yaml"] and said["gone"] == ["b.yaml"]
    said = mine.for_a_run("base")  # which it replaces
    assert set(said["files"]) == {"a.yaml", os.path.join("runs", "base", "run.json")}
    theirs = app_in_tab.Mirror(there)
    theirs.take(**said)
    assert (there / "runs" / "base" / "run.json").exists() and not (there / "b.yaml").exists()
    assert mine.changed() == theirs.changed() == {"files": {}, "gone": []}


def test_a_zip_has_the_project_without_what_a_run_makes_again(tmp_path):
    root = tmp_path / "myregion"
    files = {"project.yaml", "scenarios/a.yaml", "inputs/skims.omx", "inputs/zones.csv", "inputs/own/manifest.json"}
    again = {"runs/base/run.json", "inputs/skims/manifest.json", "inputs/skims/skims.bin", ".choicegraph/kept"}
    files.add(".choicegraph/taken_out.json")  # which steps the app took out, so that they can be put back there
    for name in files | again:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(name)
    with zipfile.ZipFile(io.BytesIO(app_in_tab.zipped(root))) as whole:
        assert set(whole.namelist()) == {
            f"myregion/{name}" for name in files
        }  # own: no OMX file makes that store again
        assert whole.read("myregion/scenarios/a.yaml") == b"scenarios/a.yaml"


def test_what_a_worker_is_told_and_says_goes_through_files_whole(tmp_path):
    at = 1_798_610_107_123_456_789  # more digits than a number of the page has
    said = {"run": 3, "argv": ["run", "é"], "gone": [], "files": {"a/b.txt": (b"\0\xff", at), "c": (b"", at + 1)}}
    app_in_tab.leave(said, tmp_path)
    assert app_in_tab.given(tmp_path) == said
    assert [p.name for p in tmp_path.iterdir()] == ["said.json"]  # a file is taken away once it was read
    (tmp_path / "said.json").write_text('{"run": 3, "files": {}}')  # as the page writes it
    assert app_in_tab.given(tmp_path) == {"run": 3}


# ---------------------------------------------------------------------------- packed travel times
@pytest.fixture
def tight(tmp_path, monkeypatch):
    """(a store as it was, the same one in a project with its cells in the packed file alone), read as a tab reads them."""
    rng = np.random.default_rng(1)
    far = np.add.outer(np.arange(60), np.arange(60)).astype(np.float32) / 10  # differences along a row pack better
    tables = {"CAR_TIME__AM": far, "CAR_TIME__MD": far * 2, "BOARDS": rng.integers(0, 4, (60, 60)).astype(np.float32)}
    omx = write_omx(tmp_path / "skims.omx", np.arange(1, 61), tables.items())
    whole = convert_omx(omx, tmp_path / "whole")
    store = tmp_path / "city" / "inputs" / "skims"
    shutil.copytree(whole, store)
    packed_skims.pack(whole, packed_skims.beside(store))
    (store / "skims.bin").unlink()
    for name in ("_mapped", "_view"):  # put back after the test
        monkeypatch.setattr(SkimStore, name, getattr(SkimStore, name))
    packed_skims.install()
    return whole, store


def test_a_packed_store_has_every_number_of_the_store_that_it_was_made_from(tight):
    whole, store = map(SkimStore, tight)
    assert store._map is None and store.coding == whole.coding == {"BOARDS": "uint8", "CAR_TIME": "uint8"}
    for name, period in whole._entries:
        np.testing.assert_array_equal(np.asarray(store.matrix(name, period)), np.asarray(whole.matrix(name, period)))
    np.testing.assert_array_equal(
        np.asarray(store.transposed("BOARDS", "AM")), np.asarray(whole.matrix("BOARDS", "AM")).T
    )


def test_two_runs_that_are_compared_share_the_tables_that_were_unpacked(tight):
    _, folder = tight
    base, twice = SkimStore(folder), SkimStore(folder, times={"BOARDS": 2.0})
    one, other = base.matrix("BOARDS", "AM"), twice.matrix("BOARDS", "AM")
    assert np.shares_memory(one.codes, other.codes)
    np.testing.assert_array_equal(np.asarray(other), np.asarray(one) * 2)


def test_a_packed_store_leaves_the_tab_as_a_computer_reads_it(tight):
    whole, store = tight
    with zipfile.ZipFile(io.BytesIO(app_in_tab.zipped(store.parents[1]))) as leaves:
        assert sorted(leaves.namelist()) == [
            f"city/inputs/skims/{n}" for n in ("manifest.json", "skims.bin", "zones.npy")
        ]
        assert leaves.read("city/inputs/skims/skims.bin") == (whole / "skims.bin").read_bytes()


def test_half_a_packed_file_is_refused(tight):
    _, store = tight
    file = packed_skims.beside(store)
    file.write_bytes(file.read_bytes()[:-30])
    with pytest.raises(ValueError, match="not all of it"):
        SkimStore(store)


# ---------------------------------------------------------------------------- the app and a run
@pytest.fixture
def two_sides(tmp_path, monkeypatch):
    """(the app, what it asked for, a function that does the run it asked for in another copy of the project, or says a part of it)."""
    root = day_project.make(tmp_path / "app")
    day_project.run(root)
    other = shutil.copytree(root, tmp_path / "worker")
    asked: list[dict] = []
    app = app_in_tab.App(str(root), lambda **more: asked.append(more))
    for name, was in (("stdout", sys.stdout), ("stderr", sys.stderr)):
        monkeypatch.setattr(sys, name, was)  # which a run changes, as it does this one
    monkeypatch.setattr(progress, "_note", progress._note)
    monkeypatch.chdir(tmp_path)

    def go(part: bool = False) -> None:
        order = asked[-1]
        heard: list[dict] = []
        argv = [str(other) if a == str(app.runner.root) else a for a in order["argv"]]
        app_in_tab.run(
            str(other), [*argv, "--no-compile"], order["gone"], lambda **more: heard.append(more), order["files"]
        )
        for said in heard:
            app.runner.heard(order["run"], said)
            if part and said.get("files"):  # with run.json: its first step has begun
                break

    return app, asked, go


def ask(app: app_in_tab.App, route: str, body: dict | None = None, **query: str) -> dict:
    status, text = app.answer(route, query, None if body is None else json.dumps(body))
    assert status == 200, text
    return json.loads(text)


def test_a_project_made_from_a_scenario_leaves_the_tab_as_a_zip(two_sides):
    app, _, _ = two_sides
    root = app.runner.root
    (root / "scenarios").mkdir(exist_ok=True)
    (root / "scenarios" / "2050.yaml").write_text("description: a later year\n")
    made = ask(app, "own", {"name": "2050", "as": "app_2050", "along": True, "inputs": True})
    name, body = app.zip(made["folder"])
    with zipfile.ZipFile(io.BytesIO(body)) as whole:
        assert b"description: a later year" in whole.read("app_2050/project.yaml")
    assert name == "app_2050.zip" and not Path(made["folder"]).exists() and app.zip()[0] == "app.zip"


def test_a_run_from_the_tab_ends_as_one_of_the_app_does(two_sides):
    app, asked, go = two_sides
    began = ask(app, "run", {"name": "again"})
    assert began["running"] and began["progress"]["steps"] == []
    assert asked[0]["run"] == 1 and "--name" in asked[0]["argv"]
    go()
    now = ask(app, "runs")
    assert now["active"]["status"] == "finished" and not now["active"]["running"]
    assert {s["status"] for s in now["active"]["progress"]["steps"]} == {"done"}
    assert "saved the world" in "\n".join(now["active"]["console"])
    assert {r["name"]: r["status"] for r in now["runs"]} == {"base": "finished", "again": "finished"}
    beside = ask(app, "dashboard", base="base", runs="again", filters="{}")
    values = [r["values"] for p in beside["panels"] for r in p["alternatives"] if "again" in r["values"]]
    assert values and all(v["again"] == v[""] for v in values)


def test_the_data_check_goes_in_the_worker_of_a_run(two_sides):
    app, asked, _ = two_sides
    ask(app, "data/check", {})
    order = asked[-1]
    assert order["argv"][0] == "check" and ask(app, "data/check")["going"]["status"] == "running"
    other = app.runner.root.parent / "worker"
    argv = [str(other) if a == str(app.runner.root) else a for a in order["argv"]]
    app_in_tab.run(str(other), argv, order["gone"], lambda **said: app.runner.heard(order["run"], said), order["files"])
    now = ask(app, "data/check")
    assert now["going"]["status"] == "finished" and now["report"]["errors"] == [] == now["report"]["problems"]


def test_a_command_that_needs_a_process_says_that_a_tab_has_none(two_sides):
    app, _, _ = two_sides
    against = app.answers.workspace.against
    with pytest.raises(SpecError, match="the no-install version has one process: .* Once installed, choicegraph"):
        against.begin("", ["compare", "activitysim"], "")
    assert against.status()["status"] == "none"


def test_a_run_that_is_stopped_is_over_whatever_it_still_says(two_sides):
    app, asked, go = two_sides
    ask(app, "run", {"name": "again"})
    go(part=True)
    assert ask(app, "runs")["active"]["running"]
    assert ask(app, "stop", {})["status"] == "stopped" and asked[-1] == {"stop": 1}
    app.runner.heard(1, {"text": "late", "code": 0})
    now = ask(app, "runs")
    assert now["active"]["status"] == "stopped" and "late" not in "\n".join(now["active"]["console"])
    assert {r["name"]: r["status"] for r in now["runs"]}["again"] == "stopped"
    ask(app, "run", {"name": "third"})  # and the next can begin
    assert asked[-1]["run"] == 2
    with pytest.raises(SpecError, match="one process"):
        app.runner.plan({"name": "split", "workers": "2"})


def test_the_scenarios_of_a_tab_follow_the_project_as_it_is_one_by_one(two_sides):
    app, asked, go = two_sides
    (app.runner.root / "scenarios").mkdir()
    (app.runner.root / "scenarios" / "near.yaml").write_text("description: as it is\n")
    (app.runner.root / "scenarios" / "a_toll.yaml").write_text("extends: near\n")
    ask(app, "run", {"things": ["base", "scenario/a_toll", "scenario/near"], "replace": ["base"]})
    assert len(asked) == 1 and "--scenario" not in asked[0]["argv"]
    assert [r["state"] for r in ask(app, "runs")["active"]["asked"]] == ["running", "waiting", "waiting"]
    go()  # and the scenario begins by itself, with the run that it starts from
    assert asked[1]["run"] == 2 and asked[1]["argv"][-2:] == ["--scenario", "near"]
    base, near = (os.path.join("runs", name, "run.json") for name in ("base", "near"))
    assert base in asked[1]["files"]
    go()
    assert asked[2]["argv"][-2:] == ["--scenario", "a_toll"]
    assert near in asked[2]["files"] and base not in asked[2]["files"]
    go()
    assert [r["state"] for r in ask(app, "runs")["active"]["asked"]] == ["finished"] * 3
    ask(app, "run", {"things": ["base", "scenario/near"], "replace": ["base", "near"]})
    ask(app, "stop", {})
    assert [r["state"] for r in ask(app, "runs")["active"]["asked"]] == ["stopped", "left"]


def test_the_app_does_a_run_itself_where_there_is_memory_for_one_python(two_sides):
    app, asked, _ = two_sides
    was, note = (sys.stdout, sys.stderr, os.getcwd()), progress._note
    ask(app, "run", {"name": "again"})
    said: list[dict] = []
    app_in_tab.run_here(app, asked[0]["run"], [*asked[0]["argv"], "--no-compile"], lambda **more: said.append(more))
    assert (sys.stdout, sys.stderr, os.getcwd()) == was and progress._note is note
    assert {"doing": "trip_mode_choice"} in said and said[-1] == {"doing": ""}
    now = ask(app, "runs")
    assert now["active"]["status"] == "finished" and "saved the world" in "\n".join(now["active"]["console"])
    assert ask(app, "dashboard", base="base", runs="again", filters="{}")["panels"]
    with pytest.raises(SpecError, match="no run is going"):  # it is over when a Stop that waited for it is read
        app.runner.stop()


# ---------------------------------------------------------------------------- the tables
TABLE = pl.DataFrame(
    {"id": [1, 2, 3], "share": [0.5, None, 1e-9], "mode": ["walk", 'a "bus", or so', None], "on": [True, False, None]}
).with_columns(kind=pl.Series(["x", "y", "x"], dtype=pl.Enum(["x", "y"])))


def test_a_table_and_what_was_said_of_it_come_back_from_a_file(tmp_path):
    browser_replacements.write_table(TABLE, tmp_path / "a.parquet", compression="zstd", metadata={"tables": "é"})
    browser_replacements.write_table(TABLE, tmp_path / "b.parquet")
    assert_frame_equal(browser_replacements.read_table(tmp_path / "a.parquet"), TABLE)
    assert_frame_equal(
        browser_replacements.read_table(str(tmp_path / "*.parquet"), columns=["on", "id"]),
        pl.concat([TABLE[["on", "id"]]] * 2),
    )
    assert browser_replacements.schema_of(tmp_path / "a.parquet") == TABLE.schema
    assert browser_replacements.said_of((tmp_path / "a.parquet").read_bytes()) == {"tables": "é"}
    assert browser_replacements.said_of((tmp_path / "b.parquet").read_bytes()) == {}
    with pytest.raises(NotImplementedError, match="hive"):
        browser_replacements.read_table(tmp_path / "a.parquet", hive_partitioning=True)


def test_a_csv_is_written_as_polars_writes_it():
    assert browser_replacements.write_csv(TABLE) == TABLE.write_csv()
    out = io.BytesIO()
    browser_replacements.write_csv(TABLE, out)
    assert out.getvalue() == TABLE.write_csv().encode()


def test_a_run_gives_the_same_choices_with_what_a_tab_has(tmp_path):
    root = day_project.make(tmp_path)
    mine = day_project.run(root)
    code = "import polars as pl; read = pl.read_csv\n"  # Polars there reads no CSV of 1 MB by its name
    code += "def read_csv(source, **more): assert isinstance(source, bytes); return read(source, **more)\n"
    code += "pl.read_csv = read_csv\n"
    code += f"import sys; sys.modules['numba'] = None; sys.path.insert(0, {str(TAB)!r}); import browser_replacements; browser_replacements.install()\n"
    code += "import app_in_tab; app_in_tab.in_small_pieces(rows=50, mb=0.05)\n"  # which changes nothing
    code += "from choicegraph.cli import main; sys.exit(main(sys.argv[1:]))"
    done = subprocess.run(
        [sys.executable, "-c", code, "run", str(root), "--name", "tab"], capture_output=True, encoding="utf-8"
    )
    assert done.returncode == 0, done.stdout + done.stderr
    log = Path("state") / "log" / "choices"
    files = [f.relative_to(mine) for f in (mine / log).rglob("*.parquet")]
    assert files
    for file in files:
        there = browser_replacements.read_table(root / "runs" / "tab" / file).drop("run")
        assert_frame_equal(there, pl.read_parquet(mine / file).drop("run"), rel_tol=1e-6)


# ---------------------------------------------------------------------------- the project of the page
def test_the_project_has_the_shapes_that_its_map_names(tmp_path):
    (tmp_path / "inputs").mkdir()
    for name in (*build.INPUTS, *build.SHAPEFILE):
        (tmp_path / "inputs" / name).write_text("", encoding="utf-8")
    build.make_project(tmp_path / "project", tmp_path / "inputs")
    decl = ProjectDecl.load(tmp_path / "project")
    assert len(decl.chain) == 1 and list((tmp_path / "project").rglob("trip_mode_choice.csv"))  # the download has MTC's
    named = decl.zone_map.file
    assert named == tmp_path / "project" / "inputs" / build.SHAPEFILE[0] and all(p.is_file() for p in parts(named))


def test_data_of_brisbane_that_are_not_there_or_are_others_stop_the_build(tmp_path, monkeypatch):
    monkeypatch.setattr(build, "fetch", lambda address, file: file.write_bytes(b"another file"))
    with pytest.raises(SystemExit, match="SHA-256 checksum .* was expected.*small_brisbane.py"):
        build.small_brisbane(tmp_path / "data")

    def gone(address, file):
        raise OSError("HTTP Error 404: Not Found")

    monkeypatch.setattr(build, "fetch", gone)
    with pytest.raises(SystemExit, match="can't be fetched from https.*404.*small_brisbane.py"):
        build.small_brisbane(tmp_path / "data")


def test_data_with_an_address_of_their_own_are_not_in_what_the_page_has_of_the_project(tmp_path, monkeypatch):
    project = day_project.make(tmp_path / build.WHOLE)
    file = next(p for p in sorted((project / "inputs").rglob("*")) if p.is_file()).relative_to(project).as_posix()
    with tarfile.open(web := tmp_path / "web.tar.gz", "w:gz") as tar:
        tar.add(project / file, file)
    build.build(tmp_path / "page", project, web=web)
    (said,) = json.loads((tmp_path / "page" / "tab.json").read_text())["examples"]
    assert said["phone"] == "brisbane" and (tmp_path / "page" / said["data"]["url"]).read_bytes() == web.read_bytes()
    with tarfile.open(tmp_path / "page" / said["stored"]) as tar:
        assert f"./{file}" not in tar.getnames() and "./project.yaml" in tar.getnames()
    monkeypatch.setattr(build, "WEB_BRISBANE_SHA256", build.checksum(web))  # the published ones stay where they are
    build.build(tmp_path / "again", project, web=web)
    (said,) = json.loads((tmp_path / "again" / "tab.json").read_text())["examples"]
    assert said["data"]["url"] == build.WEB_BRISBANE and not (tmp_path / "again" / "brisbane-web.tar.gz").exists()


# ---------------------------------------------------------------------------- the example with road traffic
@pytest.fixture
def with_roads(tmp_path, monkeypatch):
    """The example with road traffic, with one link for its network."""

    def write(files, out: Path) -> None:
        out.parent.mkdir()
        pl.DataFrame({"link_id": [1], "distance": [1 / 3]}).write_parquet(out)
        pl.DataFrame({"node": [1]}).write_parquet(out.with_name("nodes.parquet"))

    monkeypatch.setattr(roads.network, "fetch", lambda *asked: {})
    monkeypatch.setattr(roads.network, "write", write)
    (tmp_path / "myregion" / "inputs").mkdir(parents=True)
    project = tmp_path / roads.NAME
    roads.make(project, tmp_path / "myregion", tmp_path)
    return project


def test_the_example_with_roads_has_no_transit_lines_and_its_network_as_csv(with_roads):
    project = with_roads
    assert len(ProjectDecl.load(project).chain) == 1  # it has the starter's files too, which the download needs
    assert sorted(f.name for f in (project / "inputs" / "network").iterdir()) == ["links.csv", "nodes.csv"]
    assert (project / "inputs" / "network" / "links.csv").read_text() == "link_id,distance\n1,0.33333333\n"
    own = [
        project / "project.yaml",
        *(project / "packages" / "aequilibrae").rglob("*.yaml"),
    ]  # the starter's say transit_ too
    settings = [f for f in own if f.name != "entities.yaml"]
    assert not [f for f in settings if "transit_" in f.read_text(encoding="utf-8")]
    assert "transit_segments" not in (project / "packages" / "aequilibrae" / "entities.yaml").read_text(
        encoding="utf-8"
    )


@pytest.mark.slow  # it reads every model of the MTC starter
def test_the_example_with_roads_can_run_without_its_transit_lines(with_roads, capsys):
    assert main(["check", str(with_roads)]) == 0
    assert "aequilibrae.assign] → aequilibrae.users → activitysim.outputs" in capsys.readouterr().out


def test_only_the_example_with_roads_says_what_assigns(tmp_path):
    made = tmp_path / "made.zip"
    made.write_bytes(b"compiled")
    projects = [day_project.make(tmp_path / name) for name in ("myregion", roads.NAME)]
    build.build(tmp_path / "page", *projects, aequilibrae=made)
    first, second = json.loads((tmp_path / "page" / "tab.json").read_text())["examples"]
    assert "assigns" not in first
    assert (tmp_path / "page" / second["assigns"]["zip"]).read_bytes() == b"compiled"


def test_what_aequilibrae_only_names_can_be_imported_and_not_used():
    pytest.importorskip("pandas")
    code = f"import sys; sys.path.insert(0, {str(TAB)!r}); import browser_replacements\n"
    code += "browser_replacements.ONLY_NAMED = frozenset({'maps'}); browser_replacements.roads()\n"
    code += "from maps.shapes import Point\n"
    code += "class Mine(Point): pass\n"
    code += "assert Point.origin\n"
    code += "try: Mine()\n"
    code += "except NotImplementedError as exc: print(exc)\n"
    code += "import nothing_like_it"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, encoding="utf-8")
    assert done.stdout == "__main__.Mine is not in a browser tab\n"
    assert "No module named 'nothing_like_it'" in done.stderr


# ---------------------------------------------------------------------------- ActivitySim's examples
def test_a_part_of_the_homes_is_kept_with_their_people(tmp_path):
    (tmp_path / "homes.csv").write_text("HHID,Unnamed: 0,cars\n" + "".join(f"{i},0,1\n" for i in range(1, 9)))
    (tmp_path / "people.csv").write_text("who,household_id\n" + "".join(f"{i},{i // 2}\n" for i in range(2, 14)))
    tables = {"households": {"file": "homes", "rename": {"HHID": "household_id"}}, "persons": {"file": "people"}}
    whole = {name: (tmp_path / f"{name}.csv").read_bytes() for name in ("homes", "people")}
    agencies._cut(tmp_path, tables, 3)
    homes, people = (pl.read_csv(tmp_path / f"{name}.csv") for name in ("homes", "people"))
    assert homes.columns == ["HHID", "cars"] and len(homes) == 3
    assert (
        people["household_id"].unique().sort().equals(homes["HHID"], check_names=False)
    )  # so 7 and 8, with nobody, are out
    for name, body in whole.items():
        (tmp_path / f"{name}.csv").write_bytes(body)
    agencies._cut(tmp_path, tables, 3)
    assert pl.read_csv(tmp_path / "homes.csv").equals(homes)  # the same ones each time


def test_the_zones_of_washington_are_around_the_national_mall(tmp_path):
    pytest.importorskip("pyproj")
    zones = tmp_path / "zones.csv"
    zones.write_text("TAZ,TAZXCRD,TAZYCRD\n1,1298543,446898\n")
    agencies._on_the_earth(zones)
    lon, lat = pl.read_csv(zones).select("lon", "lat").row(0)
    assert (lon, lat) == (pytest.approx(-77.036, abs=0.02), pytest.approx(38.893, abs=0.02))


def test_each_example_of_an_agency_has_a_name_and_says_that_it_is_a_small_part():
    assert set(agencies.HOMES) == set(agencies.EXAMPLES) and set(agencies.HOMES) <= set(build.EXAMPLES)
    assert all("say nothing about the region" in says for _, says in agencies.EXAMPLES.values())


SOURCE = Path(
    os.environ.get("CHOICEGRAPH_ACTIVITYSIM_SOURCE") or Path(tempfile.gettempdir()) / "choicegraph-activitysim-source"
)


@pytest.fixture(scope="module")
def examples(tmp_path_factory):
    """ActivitySim's source package (55 MB), which CI keeps from one run to the next (tests/test_example_activitysim.py)."""
    try:
        return agencies.source(SOURCE, tmp_path_factory.mktemp("source"))
    except (urllib.error.URLError, TimeoutError) as error:
        if os.environ.get("CI"):
            raise
        pytest.skip(f"ActivitySim's source package can't be downloaded: {error}")


@pytest.mark.slow
@pytest.mark.parametrize("name", agencies.HOMES)
def test_an_example_of_an_agency_is_ready_to_run_with_the_skim_store_alone(
    name, examples, tmp_path, capsys, monkeypatch
):
    # The shapes of the zones come from the agencies' own servers: test_example_activitysim.py tries what is done with them
    monkeypatch.setattr(agencies._builder().zone_maps, "SOURCES", {})
    project = tmp_path / name
    agencies.make(name, project, examples, SOURCE)
    left = {p.name for p in (project / "inputs").iterdir()}
    assert "skims" in left and not [file for file in left if file.endswith(".omx") or file.startswith("maz_to_maz")]
    assert (project / "LICENSE-ActivitySim.txt").is_file() and str(tmp_path) not in (
        project / "project.yaml"
    ).read_text()
    capsys.readouterr()
    assert main(["check", str(project)]) == 0
    assert f"{name}: no problems" in capsys.readouterr().out


def test_the_seeds_of_a_run_in_a_tab_go_one_after_the_other(two_sides, monkeypatch):
    app, asked, go = two_sides
    monkeypatch.setattr(several_runs, "start", several_runs.start)  # which a run in a tab changes
    plan = app.runner.plan({"name": "often", "seeds": "2"})
    assert plan["runs"] == 2 and plan["expected"]["seconds"] >= 0 and not plan["expected"]["at_most"]
    fewer = app.runner.plan({"name": "often", "sample": "10%"})["expected"]
    assert fewer["at_most"] and fewer["seconds"] <= plan["expected"]["seconds"]
    ask(app, "run", {"name": "often", "seeds": "2"})
    assert "--seeds" in asked[-1]["argv"]
    go()
    rows = {r["name"]: r["status"] for r in ask(app, "runs")["runs"]}
    assert rows["often"] == "2 seeds finished" and rows["often/seed_5"] == "finished"
    assert app.runner.took  # the next plan goes by the time that this one took
    ask(app, "run", {"seeds": "2", "replace": ["base"]})  # the run of the project as it is, which the estimates read
    go()
    assert app.runner.plan({"name": "more", "seeds": "2"})["expected"]["mb"] >= 0


def test_stopping_the_seeds_of_a_run_says_so_of_each(two_sides, monkeypatch):
    app, _, go = two_sides
    monkeypatch.setattr(several_runs, "start", several_runs.start)
    ask(app, "run", {"name": "often", "seeds": "2"})
    go(part=True)
    ask(app, "stop", {})
    folder = app.runner.root / "runs" / "often"
    said = [json.loads(p.read_text())["status"] for p in (folder / "seeds.json", folder / "seed_4" / "run.json")]
    assert said == ["stopped", "stopped"]
