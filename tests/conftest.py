"""Test tiers.

The default run is the quick development suite: every test should finish in well
under a second. Two markers hold the rest back:

- ``slow``: takes seconds, such as compiling the Numba kernels (about 5 s each the
  first time, before the on-disk cache is warm) or every spec of a large example.
  Run with ``--runslow``; CI always does.
- ``benchmark``: needs data from outside the repository, such as the ActivitySim
  parity check. Run with ``--runbenchmark``.
"""
import pytest


def pytest_addoption(parser):
    parser.addoption("--runslow", action="store_true", default=False,
                     help="also run tests marked slow (Numba compilation, large examples)")
    parser.addoption("--runbenchmark", action="store_true", default=False,
                     help="also run tests marked benchmark (need external data)")


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: takes seconds (Numba compilation, large examples); skipped unless --runslow")
    config.addinivalue_line("markers", "benchmark: needs external data; skipped unless --runbenchmark")


def pytest_collection_modifyitems(config, items):
    skips = {
        "slow": None if config.getoption("--runslow") else pytest.mark.skip(reason="slow: use --runslow"),
        "benchmark": None if config.getoption("--runbenchmark")
        else pytest.mark.skip(reason="benchmark: use --runbenchmark"),
    }
    for item in items:
        for name, skip in skips.items():
            if skip is not None and name in item.keywords:
                item.add_marker(skip)
