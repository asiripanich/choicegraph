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

An unmarked test whose setup and call together take longer than ``QUICK_LIMIT`` seconds
fails, so the quick suite stays quick: speed it up or mark it ``slow``. A module fixture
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

QUICK_LIMIT = 2.0  # seconds, for the setup and call phases of an unmarked test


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


def _quick_limit(config) -> float:
    """The quick-suite limit; coverage tracing (CI's --cov run) roughly doubles run time."""
    return QUICK_LIMIT * (2 if getattr(config.option, "cov_source", None) else 1)


@pytest.fixture
def quick_limit(request) -> float:
    """The quick-suite limit in seconds, for a test that asserts its own time (it doubles under coverage)."""
    return _quick_limit(request.config)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if call.when == "setup":
        item.stash_setup_seconds = call.duration  # fixtures, module ones included, count against the limit
    if call.when == "call" and report.passed and "slow" not in item.keywords and "benchmark" not in item.keywords:
        took = call.duration + getattr(item, "stash_setup_seconds", 0.0)
        if took > _quick_limit(item.config):
            report.outcome = "failed"
            report.longrepr = (
                f"{item.nodeid} took {took:.1f} s (setup and call), over the quick-suite limit of "
                f"{_quick_limit(item.config):g} s: speed it up or mark it @pytest.mark.slow (tests/conftest.py)"
            )


@pytest.fixture(autouse=True)
def _numpy_logsums_in_quick_tests(request, monkeypatch):
    """Compiling a logsum kernel takes seconds, so only tests marked slow use one."""
    if "slow" not in request.keywords:
        from choicegraph import engine

        monkeypatch.setattr(engine, "KERNEL_MIN_PAIRS", sys.maxsize)
