"""The progress log: a line when a step starts and one when it ends."""

import logging
import mmap
import re
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

import choicegraph
from choicegraph.cli import _show_steps
from choicegraph.core.progress import logger, memory, timed

LOOP = Path(__file__).resolve().parents[1] / "examples" / "travel_loop"


def project(tmp_path):
    """The travel loop example, with a loop of two iterations."""
    ignore = shutil.ignore_patterns("__pycache__", "runs")
    for name in ("travel_loop", "urban"):  # the loop example borrows urban's data
        shutil.copytree(LOOP.parent / name, tmp_path / name, ignore=ignore)
    proj = tmp_path / "travel_loop"
    package = proj / "packages" / "travel" / "package.yaml"
    package.write_text(re.sub(r"max_iterations: \d+", "max_iterations: 2", package.read_text()))
    return choicegraph.open(proj, households=50, run_dir=tmp_path / "run")


def test_a_run_logs_each_step_and_iteration(tmp_path, caplog):
    cg = project(tmp_path)
    with caplog.at_level(logging.INFO, logger="choicegraph.run"):
        cg.run("travel", 2025)
    lines = [r.getMessage() for r in caplog.records]
    steps = cg.declarations.packages["travel"].steps
    loop = cg.declarations.packages["travel"].loops[0]
    runs = len(steps) + (loop.last - loop.first + 1)  # the loop's steps run twice
    assert sum(" step " in x and x.endswith(": start") for x in lines) == runs
    assert sum(" step " in x and ": done in " in x for x in lines) == runs
    i = next(i for i, s in enumerate(steps) if s.label == "tour_mode")
    where = f"2025 travel step {i + 1}/{len(steps)} tour_mode (iteration 2)"
    tours = cg.view("tours", 2025).height
    assert f"{where}: start" in lines
    assert any(x.startswith(f"{where}: done in ") and f" s, {tours:,} choice rows" in x for x in lines)
    (end,) = [x for x in lines if x.startswith(f"2025 travel {loop.name} iteration 2 of at most 2: done")]
    assert f"demand changed {cg.log.loops['demand_change'][1]:.2%}" in end


def test_a_step_that_fails_says_so(caplog):
    with caplog.at_level(logging.INFO, logger="choicegraph.run"), pytest.raises(ValueError):
        with timed("a step"):
            raise ValueError
    assert [r.getMessage().split(" after")[0] for r in caplog.records] == ["a step: start", "a step: stopped"]


def test_nothing_is_printed_until_asked(capsys):
    with timed("quiet"):
        pass
    with _show_steps(), timed("shown"):
        pass
    with timed("quiet again"):
        pass
    said = capsys.readouterr()
    assert "shown: start" in said.out and "shown: done in" in said.out
    assert "quiet" not in said.out + said.err
    assert not logger.handlers and logger.propagate


@pytest.mark.skipif(sys.platform not in ("darwin", "linux"), reason="memory is read on macOS and Linux")
def test_memory_is_in_bytes():
    m = memory()
    assert all(10e6 < n < 1e12 for n in m)


@pytest.mark.skipif(sys.platform not in ("darwin", "linux"), reason="memory is read on macOS and Linux")
def test_mapped_files_are_not_own_memory(tmp_path):
    size = 200_000_000
    with open(tmp_path / "skim", "wb") as f:
        f.write(bytes(size))
    before = memory()
    mapped = np.memmap(tmp_path / "skim", dtype=np.uint8, mode="r")
    assert mapped[:: mmap.PAGESIZE].sum() == 0  # touch every page
    after = memory()
    assert after.total - before.total > 0.8 * size
    assert after.own - before.own < 0.2 * size
