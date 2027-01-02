"""The progress log: a row per step, printed as it ends and kept for steps.csv."""

import json
import logging
import re
import subprocess
import sys
import time
from datetime import datetime

import numpy as np
import polars as pl
import pytest
from polars.testing import assert_frame_equal

import choicegraph
from choicegraph.core.packages.declarations import PackageDecl
from choicegraph.core.parallel.join_block_saves import read_steps
from choicegraph.core.reporting import progress
from choicegraph.core.reporting.progress import Progress, logger, rows_to
from choicegraph.core.steps.steps import PythonStep
from choicegraph.machine.memory import Memory, memory
from citydata import copy_loop


def project(tmp_path):
    """The test city's travel loop, with a loop of two iterations."""
    proj = copy_loop(tmp_path / "loop")
    project_yaml = proj / "project.yaml"
    project_yaml.write_text(re.sub(r"max_iterations: \d+", "max_iterations: 2", project_yaml.read_text()))
    return choicegraph.open(proj, run_dir=tmp_path / "run", options={"households": 50})


def package():
    return PackageDecl("travel", [], {}, {}, [PythonStep("travel", "steps.slow")])


def messages(caplog):
    return [r.getMessage() for r in caplog.records]


def test_a_run_logs_each_step_and_pass(tmp_path, caplog):
    cg = project(tmp_path)
    with caplog.at_level(logging.INFO, logger="choicegraph.run"):
        cg.run_package("travel")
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


def test_the_steps_of_blocks_are_put_together_as_a_run_in_one_piece_has_them(tmp_path):
    """The columns' types and the milliseconds too, also of a column that is blank in a block or in all of them."""
    row = {"name": "slow", "ended": datetime(2026, 1, 2, 3, 4, 5, 6000), "seconds": 2.5, "rows": 7}
    one, two, no_steps = (tmp_path / name for name in ("one", "two", "no_steps"))
    for save, block in ((one, row), (two, {**row, "seconds": 1.5, "rows": None})):
        save.mkdir()
        pl.DataFrame([block], schema=progress.SCHEMA).write_csv(save / "steps.csv")
    assert_frame_equal(read_steps([one, two, no_steps]), pl.DataFrame([row], schema=progress.SCHEMA))
    assert_frame_equal(read_steps([no_steps]), pl.DataFrame(schema=progress.SCHEMA))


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
        until = time.perf_counter() + 30
        while not caplog.records and time.perf_counter() < until:
            time.sleep(0.005)
    running, done = messages(caplog)
    assert running.endswith("slow  running") and "running" not in done


def test_nothing_is_printed_until_asked(capsys):
    p = Progress()
    with p.step(package(), 0):
        pass
    assert capsys.readouterr() == ("", "") and len(p.rows) == 1  # kept all the same
    with rows_to(sys.stdout), p.step(package(), 0):
        pass
    assert " slow " in capsys.readouterr().out
    assert not logger.handlers and logger.propagate


@pytest.mark.skipif(sys.platform == "darwin", reason="macOS also counts memory that was freed and is kept for reuse")
def test_memory_that_was_asked_for_and_never_touched_is_not_counted():
    before = memory()
    asked = np.zeros(200_000_000, dtype=np.uint8)
    untouched = memory()
    asked[:] = 1
    after = memory()
    if before.own is None or untouched.own is None or after.own is None or after.peak is None:
        pytest.skip("the system does not say")
    assert untouched.own - before.own < 100e6 < after.own - untouched.own
    assert after.peak >= after.own


def test_mapped_files_are_not_own_memory(tmp_path):
    size = 200_000_000
    with open(tmp_path / "skim", "wb") as f:
        f.truncate(size)  # a sparse file: no 200 MB is written, reading it still maps every page
    # in a process of its own: in a test worker, macOS can take back memory that earlier tests freed while this one
    # maps the file, and the total holds that memory too
    code = (
        "import json, mmap, sys\n"
        "import numpy as np\n"
        "from choicegraph.machine.memory import memory\n"
        "before = memory()\n"
        "mapped = np.memmap(sys.argv[1], dtype=np.uint8, mode='r')\n"
        "assert mapped[:: mmap.PAGESIZE].sum() == 0\n"  # touch every page
        "print(json.dumps([before, memory()]))\n"
    )
    ran = subprocess.run([sys.executable, "-c", code, tmp_path / "skim"], capture_output=True, text=True, check=True)
    before, after = (Memory(*held) for held in json.loads(ran.stdout))
    assert all(10e6 < n < 1e12 for n in before)  # in bytes
    assert after.total - before.total > 0.8 * size
    assert after.own - before.own < 0.2 * size


def test_the_heartbeat_is_seconds_from_zero():
    from choicegraph.errors import SpecError

    assert progress.parse_heartbeat(None, "x") is None
    assert progress.parse_heartbeat("30", "--heartbeat") == 30.0 and progress.parse_heartbeat(0, "x") == 0.0
    for bad in (-1, "soon", True, float("nan"), float("inf")):
        with pytest.raises(SpecError, match="heartbeat"):
            progress.parse_heartbeat(bad, "project.yaml")


def test_a_step_says_the_chunk_it_is_in_and_how_many_it_took(capsys):
    """Chunks inside a chunk are not counted, and a step with one chunk has none."""
    told = []
    p = Progress()
    with rows_to(sys.stdout), progress.working("block 1", told.append):
        progress._now["told"] = 0.0
        with p.step(package(), 0):
            for _ in progress.counted(range(3)):
                progress._now["told"] = 0.0  # as if a while passed: the chunks after are told too
                assert list(progress.counted(range(5))) == [0, 1, 2, 3, 4]
        with p.step(package(), 0):
            assert list(progress.counted("a")) == ["a"]
    assert [at and at.chunked for at in told] == ["", *(f"chunk {k} of 3" for k in (1, 2, 3)), "", None, "", None]
    assert [row["chunks"] for row in p.rows] == [3, None]
    first, second = capsys.readouterr().out.splitlines()
    assert first.endswith(" 3") and not second.endswith(" 3")
    assert list(progress.counted(range(2))) == [0, 1]  # outside a step


def test_a_long_step_says_its_chunk(caplog, monkeypatch):
    monkeypatch.setattr(progress, "WAIT", 0.01)
    with caplog.at_level(logging.INFO, logger="choicegraph.run"), Progress().step(package(), 0):
        for _ in progress.counted(range(2)):
            until = time.perf_counter() + 30
            while not caplog.records and time.perf_counter() < until:
                time.sleep(0.005)
    assert messages(caplog)[0].endswith("running, chunk 1 of 2")


def test_a_step_put_together_from_blocks_has_the_engine_and_the_pairs_of_all(tmp_path):
    """One block had too few pairs for a kernel."""
    saves = []
    for i, (engine, kernel, numpy, note) in enumerate([("numpy", 0, 10, None), ("kernel", 50, 2, "x: given")]):
        saves.append(tmp_path / str(i))
        saves[-1].mkdir()
        block = {"name": "slow", "engine": engine, "kernel_pairs": kernel, "numpy_pairs": numpy, "kernel_note": note}
        pl.DataFrame([block], schema=progress.SCHEMA).write_csv(saves[-1] / "steps.csv")
    (row,) = read_steps(saves).select("engine", "kernel_pairs", "numpy_pairs", "kernel_note").rows()
    assert row == ("kernel", 50, 12, "x: given")
