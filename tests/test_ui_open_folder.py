"""The button that opens the project's folder (ui/open_folder.py): what each system is asked, and when the path is shown instead."""

import os
import subprocess
import sys

import pytest

from choicegraph.errors import SpecError
from choicegraph.ui import open_folder
from choicegraph.ui.answers import Answers
from choicegraph.ui.project_view import Workspace
from citydata import copy_city


@pytest.fixture
def asked(monkeypatch):
    """What the system was asked to open, on a Mac unless the test says another; nothing is opened."""
    out: list = []
    for name in ("SSH_CONNECTION", "WAYLAND_DISPLAY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(open_folder, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(open_folder, "_tell", lambda command: out.append(command) or 0)
    monkeypatch.setattr(os, "startfile", out.append, raising=False)
    return out


def test_each_system_opens_the_folder_its_own_way(asked, monkeypatch, tmp_path):
    for system, command in {
        "darwin": ["open", "-a", "Finder", str(tmp_path)],
        "linux": ["xdg-open", str(tmp_path)],
        "win32": f"{tmp_path}{os.sep}",
    }.items():
        monkeypatch.setattr(sys, "platform", system)
        assert open_folder.opened(tmp_path)["why"] == ""
        assert asked.pop() == command, system


def test_the_page_opens_only_the_folder_of_its_project(asked, tmp_path):
    ws = Workspace(copy_city(tmp_path / "city"))
    status, _ = Answers(ws).to_order("folder", {"folder": str(tmp_path), "path": "/"})
    assert (status, asked) == (200, [["open", "-a", "Finder", str(ws.root)]])
    assert ws.project()["folder"]["path"] == str(ws.root)


def test_where_it_cannot_open_it_says_why_and_asks_nothing(asked, monkeypatch, tmp_path):
    with pytest.raises(SpecError, match="not there any more"):
        open_folder.opened(tmp_path / "gone")
    with monkeypatch.context() as other:
        other.setenv("SSH_CONNECTION", "10.0.0.2 50000 10.0.0.1 22")
        assert "another computer" in open_folder.said(tmp_path)["why"]
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY")
    with pytest.raises(SpecError, match="can't be opened from here"):
        open_folder.opened(tmp_path)
    assert asked == []


def test_a_program_that_fails_is_told_and_one_that_goes_on_is_not_waited_for(monkeypatch):
    going: list[subprocess.Popen] = []
    start = subprocess.Popen
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: going.append(start(*a, **k)) or going[-1])
    monkeypatch.setattr(open_folder, "SOON", 20)
    assert open_folder._tell([sys.executable, "-S", "-c", "raise SystemExit(3)"]) == 3
    monkeypatch.setattr(open_folder, "SOON", 0.05)
    assert open_folder._tell([sys.executable, "-S", "-c", "import time; time.sleep(60)"]) == 0
    going[-1].kill()
    going[-1].wait()
