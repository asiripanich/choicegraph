"""Moving, replacing and deleting files that are open (machine.files, the skim stores, the kernel sources), and whether a
process is going (machine.start_process.alive)."""

import contextlib
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from choicegraph import DataError
from choicegraph.cli import main
from choicegraph.core.saved import run_state, study_runs
from choicegraph.kernels import runtime
from choicegraph.machine import files
from choicegraph.machine.shared_log import open_shared
from choicegraph.machine.start_process import alive
from choicegraph.skimstore import SkimStore, SkimStoreWriter, sync_store
from choicegraph.two_zone_skims import SmallZones, SmallZonesWriter
from choicegraph.ui.answers import Answers
from choicegraph.ui.project_view import Workspace
from citydata import copy_city, copy_loop


@pytest.fixture
def store(tmp_path):
    with SkimStoreWriter(tmp_path / "run" / "skims", [1, 2]) as w:
        w.add("TIME", "AM", np.ones((2, 2)))
    return SkimStore(tmp_path / "run" / "skims")


def test_windows_moves_a_folder_once_the_stores_open_in_it_are_closed(tmp_path, store, monkeypatch):
    def act():  # as Windows does
        if store._map is not None:
            raise PermissionError(13, "Access is denied")
        return "moved"

    monkeypatch.setattr(files, "sys", SimpleNamespace(platform="win32"))
    assert files.insist(act, tmp_path / "run") == "moved"
    assert (store.matrix("TIME", "AM") == 1).all()  # it opens again
    monkeypatch.setattr(files, "_WAITS", (0.0, 0.0))
    with pytest.raises(PermissionError):
        files.insist(act, tmp_path / "another run")  # the store in the way is not in this folder


def test_the_app_reads_a_file_again_that_windows_replaces_at_that_moment(tmp_path, monkeypatch):
    spec, read = copy_city(tmp_path / "city") / "packages/travel/models/tour_mode.yaml", Path.read_bytes
    refused = []

    def as_windows(path):
        if path.name == spec.name and not refused:
            refused.append(path)
            raise PermissionError(13, "Permission denied")
        return read(path)

    answers = Answers(Workspace(tmp_path / "city"))
    answers.to_question("steps", {})  # it has read the project
    monkeypatch.setattr(Path, "read_bytes", as_windows)
    monkeypatch.setattr(files, "sys", SimpleNamespace(platform="win32"))
    status, text = answers.to_question("step", {"id": "travel.tour_mode"})
    assert refused and status == 200, text


@pytest.mark.parametrize("error", [PermissionError(13, "Permission denied"), FileNotFoundError(2, "No such file")])
def test_a_question_is_answered_when_a_file_changes_under_it(tmp_path, monkeypatch, error):
    """However it reads the file: an undo, an edit or a fit may replace it or take it out at that moment."""
    answers, asked = Answers(Workspace(copy_city(tmp_path / "city"))), []

    def runs():
        asked.append(1)
        if len(asked) == 1:
            raise error
        return {"runs": []}

    monkeypatch.setattr(answers.workspace, "runs", runs)
    monkeypatch.setattr(files, "sys", SimpleNamespace(platform="win32"))
    assert answers.to_question("runs", {})[0] == 200


def test_a_question_about_a_file_that_stays_away_says_so(tmp_path, monkeypatch):
    answers = Answers(Workspace(copy_city(tmp_path / "city")))
    monkeypatch.setattr(answers.workspace, "runs", (tmp_path / "gone.csv").read_bytes)
    status, text = answers.to_question("runs", {})
    assert status == 500 and "gone.csv" in text


@pytest.mark.skipif(sys.platform == "win32", reason="Windows also says so of a file that is open, and tries again")
def test_no_right_to_a_file_is_an_error_at_once(tmp_path, store):
    tries = []

    def act():
        tries.append(1)
        raise PermissionError(13, "Permission denied")

    with pytest.raises(PermissionError):
        files.insist(act, tmp_path)
    assert len(tries) == 1 and store._map is not None


def test_a_scratch_folder_goes_with_the_store_open_in_it():
    with files.scratch("choicegraph-test-") as folder:
        with SkimStoreWriter(folder / "skims", [1, 2]) as w:
            w.add("TIME", "AM", np.ones((2, 2)))
        kept = SkimStore(folder / "skims")
    assert not folder.exists() and kept.names() == {"TIME"}


@pytest.fixture
def held(monkeypatch):
    """held(path): as on Windows while another program has the file open, it cannot be renamed, replaced or deleted, by
    this name or by another link to it."""
    files_open: set[tuple[int, int]] = set()

    def which(path, **at):
        said = os.stat(path, **at)
        return said.st_dev, said.st_ino

    def refusing(act):
        def one(*paths, **at):
            for path in paths:
                with contextlib.suppress(FileNotFoundError):
                    if which(path, **at) in files_open:
                        raise PermissionError(13, "Access is denied", str(path))
            return act(*paths, **at)

        return one

    for name in ("rename", "replace", "unlink"):
        monkeypatch.setattr(os, name, refusing(getattr(os, name)))
    monkeypatch.setattr(files, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(files, "_WAITS", (0.0,))
    return lambda path: files_open.add(which(path))


def _times(folder, value):
    with SkimStoreWriter(folder, [1, 2], overwrite=True) as w:
        w.add("TIME", "AM", np.full((2, 2), float(value)))
    return folder


REFUSED = "the skim store cannot be written again .*Access is denied"


def test_a_store_that_another_program_reads_is_refused_and_stays_whole(tmp_path, held):
    folder = _times(tmp_path / "skims", 1)
    held(folder / "skims.bin")
    with pytest.raises(DataError, match=REFUSED):
        _times(folder, 2)
    assert (SkimStore(folder).matrix("TIME", "AM") == 1).all()  # as a block that starts now opens it


def test_a_copy_of_a_store_that_another_program_reads_is_refused_and_stays_whole(tmp_path, held):
    copy = sync_store(_times(tmp_path / "share", 1), tmp_path / "local")
    _times(tmp_path / "share", 2)
    held(copy / "skims.bin")
    with pytest.raises(DataError, match=REFUSED):
        sync_store(tmp_path / "share", copy)
    assert (SkimStore(copy).matrix("TIME", "AM") == 1).all()
    assert not list(copy.glob("*.partial"))


def test_what_another_program_reads_stays_and_stops_nothing(tmp_path, held):
    """Taking the state out of a finished run, and the room that a run of a study takes."""
    for name, act in (("lean", run_state.drop), ("base_001", study_runs.thin)):
        times = _times(tmp_path / name / "state" / "skims" / "iter_02", 1) / "skims.bin"
        others = [tmp_path / name / "state" / f"world{n}" for n in range(20)]  # some are listed after the skims
        for other in others:
            other.mkdir()
        held(times)
        act(tmp_path / name)
        assert times.exists() and not any(other.exists() for other in others)


def test_a_scenario_leaves_the_road_times_of_the_base_that_another_run_reads(tmp_path, held):
    """Its loop starts from links to them, and drops them once it has two versions of its own."""
    loop = copy_loop(tmp_path / "loop")
    (loop / "scenarios").mkdir()
    (loop / "scenarios" / "one.yaml").write_text("coefficients: {tour_mode: one.csv}\n")
    (loop / "scenarios" / "one.csv").write_text("name,index,value\nb_cost,,-0.7\n")
    run = ["run", str(loop), "--option", "households=30", "-q", "--no-compile"]
    assert main(run) == 0
    [*_, last] = sorted((loop / "runs" / "base" / "state" / "skims").iterdir())
    held(last / "skims.bin")
    assert main([*run, "--scenario", "one"]) == 0
    skims = loop / "runs" / "one" / "state" / "skims"
    said = json.loads((loop / "runs" / "one" / "run.json").read_text())["state"]["skim_versions"]
    assert (skims / "iter_01" / "skims.bin").exists() and all("iter_01" not in v["folder"] for v in said)


def _walks(folder, value):
    with SmallZonesWriter(folder, [1, 2], [10, 20], overwrite=True) as w:
        w.add_pairs([1, 2], [2, 1], {"WALK": [value, value]})
    return folder


def test_small_zones_that_another_program_reads_are_refused_and_stay_whole(tmp_path, held):
    folder = _walks(tmp_path / "small", 1.0)
    held(folder / "WALK__ALL.npy")
    with pytest.raises(DataError, match=REFUSED):
        _walks(folder, 2.0)
    assert SmallZones.open(folder).pairs["WALK"].values.tolist() == [1, 1]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows refuses to write small zones again while they are open")
def test_small_zones_written_again_leave_a_reader_the_ones_it_has(tmp_path):
    before = SmallZones.open(_walks(tmp_path / "small", 1.0))
    after = SmallZones.open(_walks(tmp_path / "small", 2.0))
    assert before.pairs["WALK"].values.tolist() == [1, 1] and after.pairs["WALK"].values.tolist() == [2, 2]


def test_a_store_that_another_process_has_mapped(tmp_path):
    """What the tests above act out, with a real process: Windows refuses, and elsewhere the reader keeps the old skims."""
    folder = _times(tmp_path / "skims", 1)
    maps = (
        "import mmap, sys\n"
        "with open(sys.argv[1], 'rb') as f: held = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)\n"
        "print('open', flush=True)\n"
        "input()"
    )
    args = [sys.executable, "-c", maps, str(folder / "skims.bin")]
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as reader:
        assert reader.stdout is not None and reader.stdout.readline().strip() == b"open"
        if sys.platform == "win32":
            with pytest.raises(DataError, match="the skim store cannot be written again"):
                _times(folder, 2)
        else:
            _times(folder, 2)
        expected = 1 if sys.platform == "win32" else 2
        assert (SkimStore(folder).matrix("TIME", "AM") == expected).all()
        reader.communicate(b"\n")


def test_a_kernel_source_that_another_process_loads_is_left_when_it_is_the_same(tmp_path, held, monkeypatch):
    """Two scenarios started together on a cold cache both write the source, and the first loads it as the second does."""
    path, holds = tmp_path / "k.py", runtime._holds

    def and_then_the_other_writes_it(*args):
        found = holds(*args)
        if not path.exists():
            path.write_text("a = 1\n", encoding="utf-8")
            held(path)
        return found

    monkeypatch.setattr(runtime, "_holds", and_then_the_other_writes_it)
    runtime._write(path, "a = 1\n")
    with pytest.raises(PermissionError):
        runtime._write(path, "a = 2\n")
    assert [p.name for p in tmp_path.iterdir()] == ["k.py"] and path.read_text(encoding="utf-8") == "a = 1\n"


def test_a_path_too_long_for_windows_is_said_to_be(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # a path is counted with the folder it is in
    missing, deep = (FileNotFoundError(2, "No such file", name) for name in ("a.csv", "a" * 245))
    monkeypatch.setattr(files, "sys", SimpleNamespace(platform="linux"))
    assert files.too_long(deep) == ""
    monkeypatch.setattr(files, "sys", SimpleNamespace(platform="win32"))
    assert files.too_long(missing) == ""
    assert f"has {len(str(tmp_path / deep.filename))} characters" in files.too_long(deep)


def test_a_process_is_alive_until_it_ends():
    child = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    assert alive(os.getpid()) and alive(child.pid)
    child.communicate(b"\n")
    assert not alive(child.pid)


def test_lines_that_several_add_to_a_file_at_once_are_all_there(tmp_path):
    def add(who):
        with open_shared(tmp_path / "run.log") as log:
            for i in range(300):
                log.write(f"{who} {i}\n")

    with ThreadPoolExecutor(4) as four:
        list(four.map(add, "abcd"))
    lines = (tmp_path / "run.log").read_text(encoding="utf-8").splitlines()
    assert sorted(lines) == sorted(f"{who} {i}" for who in "abcd" for i in range(300))
