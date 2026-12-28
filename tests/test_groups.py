"""How the tests are shared out over cores and machines (tests/conftest.py): each runs once, whatever the number of parts."""

import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

import conftest


class Test:
    """As much of a test as pytest_collection_modifyitems reads."""

    __test__ = False

    def __init__(self, nodeid: str, *marks: str, together: str | None = None):
        self.nodeid, self.keywords = nodeid, set(marks)
        self.marks = [pytest.mark.xdist_group(together)] if together else []

    def get_closest_marker(self, name):
        return next((mark for mark in reversed(self.marks) if mark.name == name), None)

    def add_marker(self, mark):
        self.marks.append(mark)


def _run(tests: list[Test], part: int, parts: int) -> tuple[list[list[str]], list[str]]:
    """The groups of tests that part `part` of `parts` runs, in their order, and the tests that it says it left out."""
    items, left_out = list(tests), []

    class Config:
        class hook:
            @staticmethod
            def pytest_deselected(items):
                left_out.extend(item.nodeid for item in items)

        @staticmethod
        def getoption(name):
            return (part, parts) if name == "--part" else True

    conftest.pytest_collection_modifyitems(Config, items)
    groups: dict[str, list[str]] = {}
    for item in items:
        groups.setdefault(item.get_closest_marker("xdist_group").args[0], []).append(item.nodeid)
    assert [name for group in groups.values() for name in group] == [item.nodeid for item in items]  # none is split
    return list(groups.values()), left_out


def _suite() -> list[Test]:
    """Two files that mix quick and slow tests, some of which share a run, and one of the browser's."""
    tests = []
    for file in ("a.py", "b.py"):
        for n in range(5 * conftest.QUICK_TOGETHER + 1):
            tests.append(Test(f"{file}::test_quick[{n}]"))
            if n % 4 == 0:
                tests.append(Test(f"{file}::test_slow[{n}]", "slow", together="a run" if n % 3 == 0 else None))
    return [*tests, Test("c.py::test_browser", "browser")]


@pytest.mark.parametrize("parts", [1, 2, 3, 4, 7, 50])
def test_every_test_is_in_one_part(parts):
    everything = Counter(test.nodeid for test in _suite())
    ran = Counter[str]()
    for part in range(1, parts + 1):
        groups, left_out = _run(_suite(), part, parts)
        mine = Counter(name for group in groups for name in group)
        assert mine + Counter(left_out) == everything
        ran += mine
    assert ran == everything


def test_tests_that_share_a_run_come_first_together_then_the_slow_ones_then_the_quick_ones():
    few = conftest.QUICK_TOGETHER
    tests = [Test(f"a.py::test_quick[{n}]") for n in range(few + 1)]
    tests += [Test("a.py::test_slow", "slow"), Test("b.py::test_quick")]
    tests += [Test(f"b.py::test_shares[{n}]", "slow", together="a run") for n in range(2)]
    shared, slow = ["b.py::test_shares[0]", "b.py::test_shares[1]"], ["a.py::test_slow"]
    first, last = [f"a.py::test_quick[{n}]" for n in range(few)], [f"a.py::test_quick[{few}]"]
    assert _run(tests, 1, 1)[0] == [shared, slow, first, last, ["b.py::test_quick"]]


def test_the_run_stops_when_a_test_would_be_left_out(monkeypatch):
    """pytest-xdist knows a test by its name: of two in a group that have the same one, it runs only the first."""
    with pytest.raises(AssertionError, match=r"not run.*: a\.py::test_pair\[a-b-c\]"):
        _run([Test("a.py::test_pair[a-b-c]"), Test("a.py::test_pair[a-b-c]")], 1, 1)
    monkeypatch.setattr(conftest, "_groups", lambda items: [items[:-1]])
    with pytest.raises(AssertionError, match=r"not run.*: a\.py::test_two"):
        _run([Test("a.py::test_one"), Test("a.py::test_two")], 1, 1)


def test_processes_that_end_together_take_no_other_test_with_them():
    """The tests of the first are offered to the second, which has ended too, though the scheduler is yet to hear of it."""

    class Process:
        """As much of a process of pytest-xdist as its scheduler uses."""

        shutting_down = ended = False
        gateway = SimpleNamespace(id="gw")

        def __init__(self):
            self.given = []

        def send_runtest_some(self, tests):
            if self.ended:
                raise OSError("cannot send (already closed?)")
            self.given += tests

        def shutdown(self):
            self.shutting_down = True

    config = SimpleNamespace(
        getoption={"dist": "loadgroup"}.get,
        getvalue={"tx": ["2*popen"]}.get,
        option=SimpleNamespace(loadscopereorder=False),
    )
    scheduler = conftest.pytest_xdist_make_scheduler(config, None)
    tests = [f"a.py::test_{n}" for n in range(9)]

    def start(*processes):
        for process in processes:
            scheduler.add_node(process)
        for process in processes:
            scheduler.add_node_collection(process, tests, [str(n) for n in range(9)])
        scheduler.schedule()

    two = Process(), Process()
    start(*two)
    for process in two:
        process.ended = True
    assert [scheduler.remove_node(process) for process in two] == tests[:2]  # the test that each was at
    another = Process()
    start(another)
    for test in another.given:  # which grows as it is given more
        scheduler.mark_test_complete(another, test)
    assert sorted(another.given) == list(range(2, 9))


TESTS = """import os
from pathlib import Path

import pytest


@pytest.mark.slow
@pytest.mark.parametrize("n", range(30))
def test_one(n):
    Path(__file__).with_name(f"{n} {os.getpid()}").touch()
    if n == 7:
        os._exit(1)


@pytest.mark.parametrize("n", range(30, 60))
def test_quick(n):
    Path(__file__).with_name(f"{n} {os.getpid()}").touch()
"""


@pytest.mark.slow
def test_a_test_that_ends_its_process_fails_once_and_every_other_runs(tmp_path):
    """With the options of pyproject.toml and the hooks of conftest.py, on two cores. The word of -k is in the name of the
    mark that every test gets, and in none of a test."""
    (tmp_path / "test_some.py").write_text(TESTS, encoding="utf-8")
    here = Path(conftest.__file__).parent
    options = ["-c", str(here.parent / "pyproject.toml"), "-pconftest", "-pno:cacheprovider", "-n2", "--runslow"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")} | {"PYTHONPATH": str(here)}
    # Without confcutdir pytest lists every folder above tmp_path, and stops when a file of another program goes from one of them.
    command = [sys.executable, "-m", "pytest", *options, "-k", "not group", f"--confcutdir={tmp_path}", str(tmp_path)]
    done = subprocess.run(command, env=env, capture_output=True, encoding="utf-8")
    assert re.search(r"\b1 failed, 59 passed\b", done.stdout), done.stdout + done.stderr
    assert re.search(r"crashed while running '[^']*test_one\[7\]'", done.stdout), done.stdout
    ran = [tuple(map(int, p.name.split())) for p in tmp_path.glob("[0-9]* [0-9]*")]  # each test and its process
    assert sorted(n for n, _ in ran) == list(range(60))
    groups = {((n - 30) // conftest.QUICK_TOGETHER, process) for n, process in ran if n >= 30}
    assert len(groups) == len({group for group, _ in groups})  # one process ran all of a group
