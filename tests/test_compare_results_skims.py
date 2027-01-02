"""Panels, columns and filters that read skims, of a run whose skims changed or went away since (core.result_tables.run_columns.SkimsOfRun)."""

import json
import shutil
from pathlib import Path

import numpy as np
import pytest
from polars.testing import assert_frame_equal

import choicegraph
from choicegraph import omx
from choicegraph.cli import main
from choicegraph.core.compare_results.results_screen import Board
from choicegraph.core.compare_results.run_to_count import opened
from choicegraph.core.result_tables import index_files
from choicegraph.core.result_tables.index import Index
from choicegraph.core.saved.compare_two_runs import told_differently
from choicegraph.core.saved.results import Results
from choicegraph.errors import DataError
from choicegraph.machine.files import discard
from choicegraph.skimstore import SkimStore, SkimStoreWriter
from citydata import copy_city, copy_loop

DRIVE = "skim('car_time', 'AM', home_zone, dest_zone)"
SUMMARIES = f"""  drive_time: {{from: tours, value: "{DRIVE}", bins: [0, 5, 10, 20, .inf]}}
  mean_drive: {{from: tours, value: drive, stat: mean}}
  people: {{from: persons, stat: count}}
"""
CHANGED = "the skims changed after this run, so what reads them can't be worked out: run it again"


def write_skims(city: Path, cells, times: float) -> None:
    """The project's store, with these times on the road."""
    held, zones = cells
    with SkimStoreWriter(city / "inputs" / "skims", zones, overwrite=True) as w:
        for (name, period), matrix in held.items():
            w.add(name, period, matrix * (times if name == "car_time" else 1))


def run(city: Path, name: str) -> Path:
    assert main(["run", str(city), "--name", name, "--option", "households=80", "-q", "--no-compile"]) == 0
    return city / "runs" / name


def never(*_, **__):
    raise AssertionError("not when a run is opened")


@pytest.fixture(scope="module")
def cells(tmp_path_factory):
    """The skims of the test city, {(name, period): matrix}, and its zones."""
    skims = choicegraph.open(copy_city(tmp_path_factory.mktemp("cells") / "city"), options={"households": 1})
    held = skims.world.current_skims()
    return {k: np.asarray(m, np.float32) for k, m in held._m.items()}, held.zone_ids


@pytest.fixture(scope="module")
def made(tmp_path_factory, cells):
    """The city with a store of skims and summaries that read it, and a run."""
    city = copy_city(tmp_path_factory.mktemp("skims") / "city")
    travel = city / "packages" / "travel"
    with (travel / "models" / "summaries.yaml").open("a") as f:
        f.write(SUMMARIES)
    entities = (travel / "entities.yaml").read_text()
    (travel / "entities.yaml").write_text(entities.rstrip("\n") + f'\n      drive: "{DRIVE}"\n')
    with (city / "project.yaml").open("a") as f:
        f.write("skims: skims\n")
    write_skims(city, cells, 1)
    run(city, "base")
    return city


@pytest.fixture()
def city(made, tmp_path):
    """A copy of it: a run knows its project's folder."""
    city = shutil.copytree(made, tmp_path / "city")
    path = city / "runs" / "base" / "run.json"
    path.write_text(path.read_text().replace(str(made), str(city)))
    return city


def test_skims_that_changed_since_are_never_read(city, cells):
    whole = opened(shutil.copytree(city / "runs" / "base", city / "runs" / "whole")).tables({})
    shutil.copytree(city / "inputs" / "skims", city / "before")
    write_skims(city, cells, 3)
    board = Board(city)
    view = board.view("base", [])
    assert {n: why for n, why in view["left_out"].items() if "skims" in why} == dict.fromkeys(
        ("drive_time", "mean_drive"), CHANGED
    )
    assert view["warned"]["base"] == f"no drive_time, mean_drive: {CHANGED}"
    index = opened(city / "runs" / "base")
    for name, table in index.tables({}).items():
        assert_frame_equal(table.frame, whole[name].frame)
    assert set(whole) - set(index.tables({})) == {"drive_time", "mean_drive"}
    assert {c["name"]: c["cannot"] for c in board.columns("base", "tours") if c["cannot"]} == {"drive": CHANGED}
    for text in ("drive > 5", f"{DRIVE} > 5"):
        with pytest.raises(DataError, match="the skims changed after this run"):
            board.rows("base", "tours", {"tours": text})
    with pytest.raises(DataError, match="the skims changed after this run"):
        board.values("base", "tours", "drive")
    # they are back: the same page has the panels again
    shutil.rmtree(city / "inputs" / "skims")
    (city / "before").rename(city / "inputs" / "skims")
    view = board.view("base", [])
    assert "drive_time" not in view["left_out"] and not view["warned"]
    assert board.rows("base", "tours", {"tours": "drive > 5"})[0]
    assert_frame_equal(opened(city / "runs" / "base").tables({})["drive_time"].frame, whole["drive_time"].frame)


def test_what_was_worked_out_while_they_were_the_same_stays(city, cells):
    base = city / "runs" / "base"
    was = opened(base).tables({})
    before = (index_files.folder_of(base) / index_files.INDEX).stat().st_mtime_ns
    write_skims(city, cells, 3)
    index = opened(base)
    assert (index_files.folder_of(base) / index_files.INDEX).stat().st_mtime_ns == before and not index.no_skims
    for name, table in index.tables({}).items():
        assert_frame_equal(table.frame, was[name].frame)
    assert not any(c["cannot"] for c in index.columns("tours")) and index.values("tours", "drive", {})["high"]
    with pytest.raises(DataError, match="the skims changed after this run"):  # a formula that nobody asked for before
        index.masks({"tours": "skim('dist', 'AM', home_zone, dest_zone) > 2"})
    # what the run was told is said wherever two runs stand beside each other
    after, note = run(city, "after"), "the skims changed between the two runs, so part of the change is theirs"
    results = [Results.of(folder, "a test") for folder in (base, after)]
    assert note in told_differently(*results) and note not in told_differently(results[0], results[0])
    assert note in Board(city).view("base", ["after"])["warned"]["after"]


def test_a_scenario_that_reads_several_files_of_skims_times_a_number_reads_the_same_files(city):
    base, scenario = (Results.of(city / "runs" / "base", "a test") for _ in range(2))
    base.meta["state"]["skims"] = "aaa+bbb"
    said = "the skims changed between the two runs, so part of the change is theirs"
    for second, changed in (("bbb", False), ("ccc", True)):
        scenario.meta["state"]["skims"] = f'aaa times {{"ride": 0.8}}+{second} times {{"ride": 0.8}}'
        assert (said in told_differently(base, scenario)) == changed


@pytest.mark.parametrize("omx_file", [False, True], ids=["a store", "an OMX file"])
def test_a_run_is_opened_where_its_skims_are_not(city, monkeypatch, omx_file):
    """Nothing is converted, and no store is opened unless something reads it."""
    if omx_file:
        for path in (city / "project.yaml", *city.glob("runs/base/config/project.yaml")):
            path.write_text(path.read_text().replace("skims: skims\n", "skims: skims.omx\n"))
        (city / "inputs" / "skims.omx").write_bytes(b"an OMX file")
    shutil.rmtree(city / "inputs" / "skims")
    monkeypatch.setattr(omx, "make_store", never)
    monkeypatch.setattr(SkimStore, "__init__", never)
    index = opened(city / "runs" / "base")
    assert {n for n, why in index.shown.left_out.items() if "are not there" in why} == {"drive_time", "mean_drive"}
    assert index.tables(index.masks({"persons": "age > 30"}))["people"].rows
    with pytest.raises(DataError, match="put them there, or run it again"):
        index.masks({"tours": "drive > 5"})


def test_what_was_worked_out_is_read_without_opening_the_store_and_in_a_copy_elsewhere(city, tmp_path, monkeypatch):
    base = city / "runs" / "base"
    opened(base)
    monkeypatch.setattr(Index, "_work_out", never)
    monkeypatch.setattr(SkimStore, "__init__", never)
    index = opened(base)
    assert index.tables(index.masks({"persons": "age > 30"}))["drive_time"].rows
    there = shutil.copytree(base, tmp_path / "elsewhere" / "base")
    discard(city / "inputs")
    assert opened(there).tables({})["drive_time"].rows


def test_a_run_without_the_digest_reads_the_skims_there_are(city, cells):
    """One of skims held in memory: the project makes them again."""
    path = city / "runs" / "base" / "run.json"
    meta = json.loads(path.read_text())
    path.write_text(json.dumps({**meta, "state": {**meta["state"], "skims": None}}))
    assert not opened(path.parent).no_skims


def test_a_loop_that_writes_skims_is_read_with_its_own(tmp_path):
    city = copy_loop(tmp_path / "city")
    with (city / "packages" / "travel" / "models" / "summaries.yaml").open("a") as f:
        f.write(SUMMARIES.splitlines(keepends=True)[0])
    folder = run(city, "base")
    index = opened(folder)
    project = choicegraph.load(folder)
    want = project.view("tours").select("home_zone", "dest_zone")
    times = project.world.current_skims().lookup("car_time", want["home_zone"], want["dest_zone"], "AM")
    drive = index.tables({})["drive_time"].frame
    assert drive["count"].to_list() == np.histogram(times[times >= 0], [0, 5, 10, 20, np.inf])[0].tolist()
    shutil.rmtree(index_files.folder_of(folder))
    for manifest in folder.rglob("manifest.json"):
        manifest.write_text(manifest.read_text() + " ")
    with pytest.warns(UserWarning, match="the skims this run wrote are not all there"):  # said as any run is loaded
        assert "that this run wrote are not all there" in opened(folder).no_skims
