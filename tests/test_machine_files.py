"""Moving and deleting files that are open (machine.files), and whether a process is going (machine.spawn.alive)."""

import os
import subprocess
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from choicegraph.machine import files
from choicegraph.machine.spawn import alive
from choicegraph.skimstore import SkimStore, SkimStoreWriter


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
