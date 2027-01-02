"""tests/crashed_page.py: only a test whose page crashed is run again, and only once."""

import os
import subprocess
import sys
from pathlib import Path

TESTS = """
import pytest
from crashed_page import CRASHED

ran = []


@pytest.fixture
def opened(request):
    ran.append(request.node.name)
    return lambda: request.node.stash.__setitem__(CRASHED, True)


def test_crashes_once(opened):
    if ran.count("test_crashes_once") == 1:
        opened()
        raise RuntimeError("Page crashed")


def test_crashes_each_time(opened):
    opened()
    raise RuntimeError("Page crashed")


def test_fails_in_another_way(opened):
    raise RuntimeError("another fault")


def test_how_often_each_ran():
    assert [ran.count(f"test_{name}") for name in ("crashes_once", "crashes_each_time", "fails_in_another_way")] == [2, 2, 1]
"""


def test_a_crashed_page_is_tried_once_more_and_no_other_failure(tmp_path):
    (tmp_path / "test_pages.py").write_text(TESTS, encoding="utf-8")
    said = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "crashed_page",
            "-p",
            "no:cacheprovider",
            f"--confcutdir={tmp_path}",
            ".",
        ],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).parent), "PYTEST_ADDOPTS": ""},
        capture_output=True,
        encoding="utf-8",
    ).stdout
    assert "2 failed, 2 passed, 2 warnings" in said, said
    assert said.count("so the test was run once more. The first time: RuntimeError: Page crashed") == 2, said
