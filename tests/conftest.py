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

An unmarked test whose setup and call together use more than ``QUICK_LIMIT`` seconds of
CPU time (this process and the child processes it waited for, not wall-clock time, so a
busy machine does not fail a test) fails, so the quick suite stays quick: speed it up or mark it ``slow``. A module fixture
that runs a whole simulation counts against the first test that uses it, so the tests
of such a fixture are marked slow once it takes that long. The limit sits above the
"about a second" rule to leave room for slower CI machines.

Tests run on every core (pytest-xdist, ``-n auto`` in pyproject.toml); ``-n 0`` runs
them in one process.
"""

import os
import sys
import tempfile
from pathlib import Path

import pytest

# compiled kernels of the tests go in a folder of their own, kept from one run to the next
os.environ.setdefault("CHOICEGRAPH_CACHE", str(Path(tempfile.gettempdir()) / "choicegraph-test-cache"))
# One BLAS thread per test process. OpenBLAS otherwise starts a thread per core in every pytest-xdist worker, and
# after each matrix product those threads keep spinning for a while; that CPU counts against whichever test runs
# next, which then fails the quick-suite limit on a machine with many cores. Set before numpy is imported, and
# inherited by the workers.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

QUICK_LIMIT = 3.0  # CPU seconds, for the setup and call phases of an unmarked test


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


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "slow: takes seconds (Numba compilation, large examples); skipped unless --runslow"
    )
    config.addinivalue_line("markers", "benchmark: needs external data; skipped unless --runbenchmark")


def pytest_collection_modifyitems(config, items):
    skips = {
        "slow": None if config.getoption("--runslow") else pytest.mark.skip(reason="slow: use --runslow"),
        "benchmark": None
        if config.getoption("--runbenchmark")
        else pytest.mark.skip(reason="benchmark: use --runbenchmark"),
    }
    for item in items:
        for name, skip in skips.items():
            if skip is not None and name in item.keywords:
                item.add_marker(skip)


def _traced(config) -> bool:
    """Whether coverage traces this run (CI's --cov run)."""
    return bool(getattr(config.option, "cov_source", None))


def _quick_limit(config) -> float:
    """The quick-suite limit; tracing roughly doubles run time."""
    return QUICK_LIMIT * (2 if _traced(config) else 1)


@pytest.fixture
def quick_limit(request) -> float:
    """The quick-suite limit in CPU seconds, for a test that asserts its own time (it doubles when a run is traced)."""
    return _quick_limit(request.config)


def _cpu_seconds() -> float:
    """CPU time used so far by this process (all threads) and the child processes it waited for."""
    t = os.times()
    return t.user + t.system + t.children_user + t.children_system


# TEMPORARY diagnostics (CI CPU overruns): where each test's CPU time went
import gc as _gc  # noqa: E402
import time as _time  # noqa: E402

_GC = {"seconds": 0.0, "start": 0.0}


def _gc_watch(phase, info):
    if phase == "start":
        _GC["start"] = _time.perf_counter()
    else:
        _GC["seconds"] += _time.perf_counter() - _GC["start"]


_gc.callbacks.append(_gc_watch)


def _parts() -> dict:
    t = os.times()
    return {
        "process": t.user + t.system,
        "children": t.children_user + t.children_system,
        "thread": _time.thread_time(),
        "wall": _time.perf_counter(),
        "gc": _GC["seconds"],
    }


def _measure_cpu(item, phase):
    start = _cpu_seconds()
    before = _parts()
    yield
    setattr(item, f"stash_cpu_{phase}", _cpu_seconds() - start)
    after = _parts()
    setattr(item, f"stash_parts_{phase}", {k: after[k] - before[k] for k in after})


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_setup(item):
    # fixtures, module ones included, count against the limit
    yield from _measure_cpu(item, "setup")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item):
    yield from _measure_cpu(item, "call")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if call.when == "call" and report.passed and "slow" not in item.keywords and "benchmark" not in item.keywords:
        took = getattr(item, "stash_cpu_setup", 0.0) + getattr(item, "stash_cpu_call", 0.0)
        parts = {
            k: getattr(item, "stash_parts_setup", {}).get(k, 0.0) + getattr(item, "stash_parts_call", {}).get(k, 0.0)
            for k in ("process", "children", "thread", "wall", "gc")
        }
        if took > 0.5:
            report.user_properties.append(("cpu_diag", {k: round(v, 2) for k, v in parts.items()}))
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


def pytest_terminal_summary(terminalreporter):  # TEMPORARY diagnostics
    rows = []
    for reports in terminalreporter.stats.values():
        for r in reports:
            for name, value in getattr(r, "user_properties", []) or []:
                if name == "cpu_diag":
                    rows.append((r.nodeid, value))
    terminalreporter.write_sep("=", "cpu diag: quick tests over 0.5 s CPU (process, thread, children, wall, gc)")
    rows.sort(key=lambda r: -(r[1]["process"] + r[1]["children"]))
    for nodeid, v in rows[:40]:
        terminalreporter.write_line(
            f"{v['process']:6.2f} {v['thread']:6.2f} {v['children']:6.2f} {v['wall']:6.2f} {v['gc']:5.2f}  {nodeid}"
        )
    try:
        terminalreporter.write_line("proc/stat cpu: " + Path("/proc/stat").read_text().splitlines()[0])
        terminalreporter.write_line(f"cpu_count {os.cpu_count()} affinity {len(os.sched_getaffinity(0))}")
        for f in ("/sys/fs/cgroup/cpu.max", "/sys/fs/cgroup/cpu.stat"):
            if Path(f).exists():
                terminalreporter.write_line(f"{f}: " + Path(f).read_text().replace(chr(10), " | "))
        terminalreporter.write_line("uname " + " ".join(os.uname()))
    except Exception as exc:
        terminalreporter.write_line(f"diag env failed: {exc}")
