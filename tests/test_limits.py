"""The open-file limit is raised at run start, and a store that needs more than the hard limit stops early."""

from types import SimpleNamespace

import pytest

from choicegraph.cli import main
from choicegraph.errors import DataError
from choicegraph.machine import system_limits

resource = pytest.importorskip("resource", reason="Windows has no limit on open files")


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
    soft = system_limits.raise_open_file_limit()
    assert soft > 256
    if hard != resource.RLIM_INFINITY:
        assert soft == min(hard, 1 << 20)


def test_raise_never_lowers_the_limit(low_soft_limit):
    resource.setrlimit(resource.RLIMIT_NOFILE, (4096, low_soft_limit))
    assert system_limits.raise_open_file_limit() >= 4096


def test_only_a_store_that_needs_more_than_the_hard_limit_stops_early(monkeypatch):
    monkeypatch.setattr(system_limits, "raise_open_file_limit", lambda: 1024)
    with pytest.raises(DataError, match="needs about 2000 open files.*ulimit -n"):
        system_limits.ensure_open_files(2000 - system_limits._MARGIN, "the skim store x")
    system_limits.ensure_open_files(1024 - system_limits._MARGIN, "the skim store x")


def test_a_platform_without_the_limit_runs_commands(monkeypatch, capsys):
    monkeypatch.setattr(
        system_limits, "sys", SimpleNamespace(platform="win32")
    )  # not for a thread that another test left
    assert system_limits.raise_open_file_limit() is None
    system_limits.ensure_open_files(10**9, "the skim store x")
    with pytest.raises(SystemExit) as stop:
        main(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out.startswith("choicegraph ")
