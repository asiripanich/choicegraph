"""The progress log: a row per step, printed as it ends and kept for steps.csv."""

import logging
import mmap
import re
import sys
import time

import numpy as np
import polars as pl
import pytest

import choicegraph
from citydata import copy_loop
from choicegraph.cli import _show_steps
from choicegraph.core import progress
from choicegraph.core.decl import PackageDecl, StepDecl
from choicegraph.core.progress import Progress, logger, memory


def project(tmp_path):
    """The test city's travel loop, with a loop of two iterations."""
    proj = copy_loop(tmp_path / "loop")
    project_yaml = proj / "project.yaml"
    project_yaml.write_text(re.sub(r"max_iterations: \d+", "max_iterations: 2", project_yaml.read_text()))
    return choicegraph.open(proj, households=50, run_dir=tmp_path / "run")


def package():
    return PackageDecl("travel", [], {}, {}, [StepDecl("travel", "python", "steps.slow")])


def messages(caplog):
    return [r.getMessage() for r in caplog.records]


def test_a_run_logs_each_step_and_pass(tmp_path, caplog):
    cg = project(tmp_path)
    with caplog.at_level(logging.INFO, logger="choicegraph.run"):
        cg.run("travel")
    lines = messages(caplog)
    pkg = cg.declarations.packages["travel"]
    loop = cg.plan.loops[0]
    runs = len(pkg.steps) + (loop.last - loop.first + 1)  # the loop's steps run twice
    assert lines[0] == f"travel, {len(pkg.steps)} steps"
    table = [x for x in lines[1:] if x.startswith("    ")]
    assert len(table) == runs + 1 and len({len(x) for x in table}) == 1  # the header and the rows line up
    assert f"  {loop.name}, pass 2 of at most 2" in lines
    (end,) = [x for x in lines if x.startswith("  pass 2 done in ")]
    assert end.endswith(f"demand changed {cg.log.loops['demand_change'][1]:.2%}")

    # the same rows are kept, and saved with the run
    steps = cg.progress.frame()
    assert steps.height == runs
    tour_mode = steps.filter(name="tour_mode")
    assert tour_mode["iteration"].to_list() == [1, 2] and tour_mode["loop"].to_list() == [loop.name] * 2
    assert tour_mode["rows"].to_list() == [cg.view("tours").height] * 2
    assert steps.filter(name="make_tours")["iteration"].to_list() == [None]
    out = cg.save(tmp_path / "out")
    assert pl.read_csv(out / "steps.csv").height == runs
    assert cg.progress.slowest(1).split()[0] in steps["name"].to_list()


def test_a_step_that_fails_says_so(caplog):
    p = Progress()
    with caplog.at_level(logging.INFO, logger="choicegraph.run"), pytest.raises(ValueError):
        with p.step(package(), 0):
            raise ValueError
    (line,) = messages(caplog)
    assert "slow  stopped after " in line and not p.rows


def test_a_long_step_says_it_is_running(caplog, monkeypatch):
    monkeypatch.setattr(progress, "WAIT", 0.01)
    with caplog.at_level(logging.INFO, logger="choicegraph.run"), Progress().step(package(), 0):
        until = time.perf_counter() + 1
        while not caplog.records and time.perf_counter() < until:
            time.sleep(0.005)
    running, done = messages(caplog)
    assert running.endswith("slow  running") and "running" not in done


def test_nothing_is_printed_until_asked(capsys):
    p = Progress()
    with p.step(package(), 0):
        pass
    assert capsys.readouterr() == ("", "") and len(p.rows) == 1  # kept all the same
    with _show_steps(), p.step(package(), 0):
        pass
    assert " slow " in capsys.readouterr().out
    assert not logger.handlers and logger.propagate


@pytest.mark.skipif(sys.platform not in ("darwin", "linux"), reason="memory is read on macOS and Linux")
def test_memory_is_in_bytes():
    m = memory()
    assert all(10e6 < n < 1e12 for n in m)


@pytest.mark.skipif(sys.platform not in ("darwin", "linux"), reason="memory is read on macOS and Linux")
def test_mapped_files_are_not_own_memory(tmp_path):
    size = 200_000_000
    with open(tmp_path / "skim", "wb") as f:
        f.truncate(size)  # a sparse file: no 200 MB is written, reading it still maps every page
    before = memory()
    mapped = np.memmap(tmp_path / "skim", dtype=np.uint8, mode="r")
    assert mapped[:: mmap.PAGESIZE].sum() == 0  # touch every page
    after = memory()
    assert after.total - before.total > 0.8 * size
    assert after.own - before.own < 0.2 * size


def test_a_block_says_a_short_line_a_step_and_a_heartbeat(caplog, monkeypatch):
    """A block's console: one line when a step ends (block label, step n of N, seconds, memory, time in the block), one
    every HEARTBEAT seconds while it runs; the table of the step stays with the logger of the run."""
    from choicegraph.core.blocks import block_label

    assert [block_label(r, 12) for r in (0, 1, 11)] == ["b1 ", "b2 ", "b12"]
    monkeypatch.setattr(progress, "HEARTBEAT", 0.01)
    p = Progress()
    p.compact = progress.Compact("b2", expected=600)
    with (
        caplog.at_level(logging.INFO, logger="choicegraph.console"),
        caplog.at_level(logging.INFO, logger="choicegraph.run"),
        p.step(package(), 0),
    ):
        until = time.perf_counter() + 1
        while not caplog.records and time.perf_counter() < until:
            time.sleep(0.005)
    beat, done = [r.getMessage() for r in caplog.records if r.name == "choicegraph.console"][-2:] or ["", ""]
    assert re.fullmatch(r"\d\d:\d\d:\d\d  b2  1/1  slow  \.\.\.running \d+s  block +\d+s   eta ~10m", beat)
    assert re.fullmatch(r"\d\d:\d\d:\d\d  b2  1/1  slow +\d+\.\d s  +(\d+\.\d\d GB)?  block +\d+s   eta ~10m", done)
    assert [r for r in caplog.records if r.name == "choicegraph.run"]  # the table row is still logged for steps.log
    assert progress.Compact("b1").expected is None and progress._span(252) == "4m 12s" and progress._span(41) == "41s"


def test_the_heartbeat_is_seconds_from_zero():
    from choicegraph.spec import SpecError

    assert progress.parse_heartbeat(None, "x") is None
    assert progress.parse_heartbeat("30", "--heartbeat") == 30.0 and progress.parse_heartbeat(0, "x") == 0.0
    for bad in (-1, "soon", True, float("nan"), float("inf")):
        with pytest.raises(SpecError, match="heartbeat"):
            progress.parse_heartbeat(bad, "project.yaml")


def test_a_heartbeat_of_zero_says_nothing_while_a_step_runs(caplog, monkeypatch):
    monkeypatch.setattr(progress, "HEARTBEAT", 0.01)
    p = Progress()
    p.compact = progress.Compact("b1", heartbeat=0)
    with caplog.at_level(logging.INFO, logger="choicegraph.console"), p.step(package(), 0):
        time.sleep(0.1)
    assert [r.getMessage() for r in caplog.records if "running" in r.getMessage()] == []
