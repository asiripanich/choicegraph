"""The open-file limit is raised at run start, and a store that needs more than the hard limit stops early."""

import sys

import pytest

from choicegraph import _limits
from choicegraph.cli import main
from choicegraph.errors import DataError

resource = pytest.importorskip("resource")


@pytest.fixture
def low_soft_limit():
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if hard != resource.RLIM_INFINITY and hard < 512:
        pytest.skip("hard open-file limit too low to test")
    resource.setrlimit(resource.RLIMIT_NOFILE, (256, hard))
    yield hard
    resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))


def test_raise_lifts_a_low_soft_limit(low_soft_limit):
    hard = low_soft_limit
    soft = _limits.raise_open_file_limit()
    assert soft > 256
    if hard != resource.RLIM_INFINITY:
        assert soft == min(hard, 1 << 20)


def test_raise_never_lowers_the_limit(low_soft_limit):
    resource.setrlimit(resource.RLIMIT_NOFILE, (4096, low_soft_limit))
    assert _limits.raise_open_file_limit() >= 4096


def test_store_that_needs_more_than_the_hard_limit_stops_early(monkeypatch):
    monkeypatch.setattr(_limits, "raise_open_file_limit", lambda: 1024)
    monkeypatch.setattr(_limits, "_limits", lambda: (1024, 1024))
    with pytest.raises(DataError, match="needs about 2000 open files.*ulimit -n"):
        _limits.ensure_open_files(2000 - _limits._MARGIN, "the skim store x")


def test_store_within_the_limit_passes(monkeypatch):
    monkeypatch.setattr(_limits, "raise_open_file_limit", lambda: 4096)
    _limits.ensure_open_files(1000, "the skim store x")


def test_a_platform_without_the_resource_module_runs_commands(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "resource", None)  # as on Windows: the import fails
    assert _limits.raise_open_file_limit() is None
    _limits.ensure_open_files(10**9, "the skim store x")
    with pytest.raises(SystemExit) as stop:
        main(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out.startswith("choicegraph ")
