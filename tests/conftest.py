"""Test tiers.

The default run is the quick development suite: every test should finish in well
under a second. Two markers hold the rest back:

- ``slow``: takes seconds, such as compiling the Numba kernels (about 5 s each the
  first time, before the on-disk cache is warm) or every spec of a large example.
  Run with ``--runslow``; CI always does. Only these tests compute a location model's
  logsums with the compiled kernel; quick tests compute them with NumPy, which gives
  the same numbers (tests/test_logsum_kernel.py).
- ``benchmark``: needs data from outside the repository, such as the ActivitySim
  parity check. Run with ``--runbenchmark``.
- ``browser``: opens `choicegraph ui` in a real browser and clicks. Run with ``--browser chromium`` (or firefox, webkit,
  chrome, msedge), after ``uv sync --group browser``; CI does in a workflow of its own, browser.yml.

An unmarked test whose setup and call together use more than ``QUICK_LIMIT`` seconds of
CPU time (this process and the child processes it waited for, not wall-clock time, so a
busy machine does not fail a test) fails, so the quick suite stays quick: speed it up or mark it ``slow``. A module fixture
that runs a whole simulation counts against the first test that uses it, so the tests
of such a fixture are marked slow once it takes that long. The limit sits above the
"about a second" rule to leave room for slower CI machines.

Python's full garbage collections are left out of that count. One starts whenever enough objects have
piled up, in whichever test happens to be running, and takes as long as walking the worker's whole heap
takes, which has nothing to do with that test (seconds, once slow tests have held millions of objects).
For the same reason the specs and expressions choicegraph keeps parsed are forgotten when a test module
ends, so a worker's heap does not grow with every module it runs.

Tests run on every core (pytest-xdist, ``-n auto`` in pyproject.toml); ``-n 0`` runs
them in one process.
"""

import contextlib
import gc
import os
import pickle
import shutil
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

# compiled kernels of the tests go in a folder of their own, kept from one run to the next
os.environ.setdefault("CHOICEGRAPH_CACHE", str(Path(tempfile.gettempdir()) / "choicegraph-test-cache"))
# One BLAS thread per test process. OpenBLAS otherwise starts a thread per core in every pytest-xdist worker, and
# after each matrix product those threads keep spinning for a while; that CPU counts against whichever test runs
# next, which then fails the quick-suite limit on a machine with many cores. Set before numpy is imported, and
# inherited by the workers.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
# A text file that choicegraph reads or writes with no encoding= is read in the machine's own on Windows, so it is an
# error here (filterwarnings in pyproject.toml). Python looks for this as it starts: the workers have it, -n 0 has not.
os.environ.setdefault("PYTHONWARNDEFAULTENCODING", "1")

# the asserts of the helper modules say what differed too
pytest.register_assert_rewrite("citydata", "kerneldata", "pnr_capacity_project")

import forked  # after the environment above, which numpy and choicegraph read as they are imported

forked.use()

QUICK_LIMIT = 3.0  # CPU seconds, for the setup and call phases of an unmarked test


def _part(text: str) -> tuple[int, int]:
    """`2/3` as (2, 3)."""
    part, parts = map(int, text.split("/"))
    if not 1 <= part <= parts:
        raise ValueError(text)
    return part, parts


def pytest_addoption(parser):
    parser.addoption(
        "--runslow",
        action="store_true",
        default=False,
        help="also run tests marked slow (Numba compilation, large examples)",
    )
    parser.addoption(
        "--runbenchmark",
        action="store_true",
        default=False,
        help="also run tests marked benchmark (need external data)",
    )
    parser.addoption(
        "--part",
        metavar="I/N",
        type=_part,
        default=(1, 1),
        help="run part I of N of the tests, such as 2/3, as CI does on several machines at once",
    )
    parser.addoption(
        "--browser",
        metavar="NAME",
        choices=["chromium", "firefox", "webkit", "chrome", "msedge"],
        help="also run tests marked browser, in chromium, firefox, webkit, chrome or msedge (needs uv sync --group browser)",
    )


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "slow: takes seconds (Numba compilation, large examples); skipped unless --runslow"
    )
    config.addinivalue_line("markers", "benchmark: needs external data; skipped unless --runbenchmark")
    config.addinivalue_line("markers", "browser: opens the app in a real browser; skipped unless --browser NAME")


def pytest_collection_modifyitems(config, items):
    skips = {
        "slow": None if config.getoption("--runslow") else pytest.mark.skip(reason="slow: use --runslow"),
        "benchmark": None
        if config.getoption("--runbenchmark")
        else pytest.mark.skip(reason="benchmark: use --runbenchmark"),
        "browser": None if config.getoption("--browser") else pytest.mark.skip(reason="browser: use --browser NAME"),
    }
    for item in items:
        for name, skip in skips.items():
            if skip is not None and name in item.keywords:
                item.add_marker(skip)
    # Slow tests first, so that no core starts a long one when the others are done. A part takes every N-th slow test and
    # every N-th quick one, so that the parts take about as long; together they are all the tests, each once.
    part, parts = config.getoption("--part")
    slow = [item for item in items if "slow" in item.keywords]
    quick = [item for item in items if "slow" not in item.keywords]
    mine = slow[part - 1 :: parts] + quick[part - 1 :: parts]
    if parts > 1:
        kept = set(mine)
        config.hook.pytest_deselected(items=[item for item in items if item not in kept])
    items[:] = mine


def _traced(config) -> bool:
    """Whether coverage traces this run (CI's --cov run)."""
    return bool(getattr(config.option, "cov_source", None))


def _quick_limit(config) -> float:
    """The quick-suite limit; tracing roughly doubles run time. A test that takes 1 s of CPU on GitHub's Linux machines
    takes up to 4 s on its Windows ones and 2 s on a busy Mac, so the limit that keeps the suite quick is Linux's and the
    others have twice that."""
    return QUICK_LIMIT * (2 if _traced(config) or sys.platform in ("win32", "darwin") else 1)


@pytest.fixture
def spawned(monkeypatch) -> None:
    """The processes of a run in blocks start as a user's do, with nothing imported (tests/forked.py)."""
    monkeypatch.setattr(forked.spawn._Context, "Process", forked.spawn._Process)


@pytest.fixture
def quick_limit(request) -> float:
    """The quick-suite limit in CPU seconds, for a test that asserts its own time (it doubles when a run is traced, on Windows and on macOS)."""
    return _quick_limit(request.config)


def _mapped_files() -> set[int]:
    """The inodes of the files that this process has mapped into memory, where the system lists them (Linux)."""
    maps = Path("/proc/self/maps")
    return {int(line.split()[4]) for line in maps.read_text(encoding="utf-8").splitlines()} if maps.exists() else set()


@pytest.fixture
def as_windows(monkeypatch):
    """choicegraph takes the system for Windows, and Linux refuses what Windows does: to rename, replace or delete a file
    that this process has mapped."""
    from choicegraph.machine import files

    def refusing(act):
        def one(*paths, **at):
            for path in paths:
                with contextlib.suppress(FileNotFoundError):
                    if os.lstat(path, **at).st_ino in _mapped_files():
                        raise PermissionError(13, "Access is denied", str(path))
            return act(*paths, **at)

        return one

    for name in ("rename", "replace", "unlink"):
        monkeypatch.setattr(os, name, refusing(getattr(os, name)))
    monkeypatch.setattr(files, "sys", SimpleNamespace(platform="win32"))


_FULL_COLLECTIONS = {"cpu": 0.0, "start": 0.0}  # CPU seconds spent in full garbage collections so far


def _time_full_collections(phase: str, info: dict) -> None:
    # a collection runs in the thread that set it off and holds the GIL throughout, so its thread's CPU is its cost
    if info["generation"] != 2:
        return
    if phase == "start":
        _FULL_COLLECTIONS["start"] = time.thread_time()
    else:
        _FULL_COLLECTIONS["cpu"] += time.thread_time() - _FULL_COLLECTIONS["start"]


gc.callbacks.append(_time_full_collections)


def _cpu_seconds() -> float:
    """CPU time used so far by this process (all threads) and the child processes it waited for, less the
    full garbage collections (their cost is the worker's heap, not the test that happened to set one off)."""
    t = os.times()
    return t.user + t.system + t.children_user + t.children_system - _FULL_COLLECTIONS["cpu"]


def _measure_cpu(item, phase):
    start = _cpu_seconds()
    yield
    setattr(item, f"stash_cpu_{phase}", _cpu_seconds() - start)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_setup(item):
    # fixtures, module ones included, count against the limit
    yield from _measure_cpu(item, "setup")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item):
    yield from _measure_cpu(item, "call")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_teardown(item, nextitem):
    yield
    if nextitem is None or nextitem.module is not item.module:  # the module's fixtures are gone too
        from choicegraph import spec_files

        spec_files.forget()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if call.when == "call" and report.passed and not {"slow", "benchmark", "browser"} & set(item.keywords):
        took = getattr(item, "stash_cpu_setup", 0.0) + getattr(item, "stash_cpu_call", 0.0)
        if took > _quick_limit(item.config):
            report.outcome = "failed"
            report.longrepr = (
                f"{item.nodeid} used {took:.1f} s of CPU time (setup and call), over the quick-suite limit of "
                f"{_quick_limit(item.config):g} s: speed it up or mark it @pytest.mark.slow (tests/conftest.py)"
            )


@pytest.fixture(autouse=True)
def _numpy_logsums_in_quick_tests(request, monkeypatch):
    """Compiling a logsum kernel takes seconds, so only tests marked slow use one."""
    if "slow" not in request.keywords:
        from choicegraph import engine

        monkeypatch.setattr(engine, "KERNEL_MIN_PAIRS", sys.maxsize)


@pytest.fixture
def plain_logsums(monkeypatch):
    """Logsum kernels run as plain Python, which needs no compiling, for any number of pairs."""
    from choicegraph import engine
    from choicegraph.kernels import runtime
    from kerneldata import run_plain

    monkeypatch.setattr(runtime, "_load", run_plain)
    monkeypatch.setattr(engine, "KERNEL_MIN_PAIRS", 0)


@pytest.fixture
def plain_utilities(monkeypatch):
    """Utility kernels run as plain Python, which needs no compiling, for any number of cells."""
    from choicegraph import engine
    from choicegraph.kernels import runtime
    from kerneldata import run_plain

    monkeypatch.setattr(runtime, "_load", run_plain)
    monkeypatch.setattr(engine, "UTILITY_KERNEL_MIN_CELLS", 1)


@pytest.fixture
def nan_is_compared(monkeypatch):
    """A blank (NaN) utility does not stop a bind, for tests that compare engines on such values too."""
    from choicegraph import no_alternative

    monkeypatch.setattr(no_alternative, "BLANK_STOPS", False)


@pytest.fixture(scope="session")
def once(tmp_path_factory):
    """once(name, make): the folder `name` that `make(folder)` fills, and what that gave back. The first test that asks has it
    made, and every test of every process of this test run reads the same one, so change nothing in it: copy it."""
    from choicegraph.machine.locks import lock_file

    base = tmp_path_factory.getbasetemp()
    shared = (base.parent if "PYTEST_XDIST_WORKER" in os.environ else base) / "once"
    shared.mkdir(exist_ok=True)

    def get(name: str, make: Callable[[Path], object]) -> tuple[Path, Any]:
        folder, gave = shared / name, shared / f"{name}.pickle"
        with lock_file(shared / f"{name}.lock"):
            if not gave.exists():
                shutil.rmtree(folder, ignore_errors=True)  # of one that failed
                folder.mkdir()
                gave.write_bytes(pickle.dumps(make(folder)))
        return folder, pickle.loads(gave.read_bytes())

    return get


@pytest.fixture(scope="session")
def starter_run(once) -> Path:
    """The MTC starter after a run of it in one piece on the slice (the run `base`), to read."""
    from mtcdata import run_starter

    return once("starter", run_starter)[0] / "mtc"


@pytest.fixture(scope="session")
def imported_example(once):
    """imported_example("prototype_mtc"): the project that ActivitySim's configs of this name become, to read, and the report."""
    from choicegraph.extensions.activitysim.importer.project import import_project
    from mtcdata import asim_configs

    return lambda example: once(example, lambda folder: import_project([asim_configs(example)], folder))


@pytest.fixture
def city(tmp_path) -> Path:
    """A copy of the test city's travel package, to edit and run."""
    from citydata import copy_city

    return copy_city(tmp_path / "city")


@pytest.fixture
def loop(tmp_path) -> Path:
    """A copy of the city's travel package with its steps in a demand and supply loop."""
    from citydata import copy_loop

    return copy_loop(tmp_path / "loop")


@pytest.fixture
def parent(tmp_path) -> Path:
    """A copy of the city for other projects of the test to extend."""
    from citydata import copy_city

    return copy_city(tmp_path / "parent")
