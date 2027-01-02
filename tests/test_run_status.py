"""What a run in blocks says on the console (core.reporting.run_status): short, the rest in its log."""

import io
import re
import time

import polars as pl
import pytest

from blockdata import city_project
from choicegraph.cli import main
from choicegraph.core.packages.declarations import PackageDecl
from choicegraph.core.parallel.processes import _left
from choicegraph.core.reporting import run_log, run_status as boards
from choicegraph.core.reporting.progress import At
from choicegraph.core.reporting.run_status import Board, Lines
from choicegraph.core.steps.steps import PythonStep
from choicegraph.ui.run_queue import summarise
from citydata import copy_loop

STEPS = [PythonStep("p", f"steps.{n}") for n in ("a", "slow_one")]
PKG = PackageDecl("p", [], {}, {}, STEPS)


def test_a_process_says_a_long_step_and_with_verbose_every_step():
    def said(verbose):
        out = io.StringIO()
        lines = Lines(out, "b2", 12, verbose)
        lines.ended(PKG, STEPS[0].label, 0.2, None, None)
        lines.ended(PKG, STEPS[1].label, 96.3, 3.55, 123)
        lines.stopped(PKG, STEPS[0].label, 1.0)
        return out.getvalue().splitlines()

    (line,) = said(False)
    assert re.fullmatch(r"\d\d:\d\d:\d\d  b2    2/12  \S*slow_one +96.3 s +3.55 GB  123 chunks", line)
    assert [x.split()[2] for x in said(True)] == ["1/12", "2/12", "3/12"] and "stopped after 1.0 s" in said(True)[2]


def test_the_heartbeat_says_the_blocks_done_and_the_step_and_chunk_of_each_that_runs(capsys):
    board = Board()
    board.phase("blocks", 42)
    board.phase_now.blocks = (4, 16)
    at = At("p", "trip_mode_choice", 30, 46, time.time() - 93)
    board.tell("b10", at._replace(name="a", began=time.time()))
    for _ in range(23):
        board.tell("b6", at)
        board.tell("b6", None)
    board.tell("b6", at)
    board.tell("b6", at._replace(chunk=118, chunks=123))
    board.tell("b7", at)
    board.gone("b7")
    capsys.readouterr()
    board.beat()
    head, *rows = capsys.readouterr().out.splitlines()
    assert re.fullmatch(r"\d\d:\d\d:\d\d  blocks, 0s: 4 of 16 done", head)
    assert [r.split() for r in rows] == [
        ["b6", "24/42", "trip_mode_choice", "1m", "33s", "chunk", "118", "of", "123"],
        ["b10", "1/42", "a", "0s"],
    ]


def test_the_heartbeat_comes_every_so_many_seconds_and_never_with_zero_or_quiet(capsys):
    for show, every, said in ((True, 0.02, True), (True, 0, False), (False, 0.02, False)):
        board = Board(show=show, every=every)
        with board:
            board.phase("blocks")
            capsys.readouterr()
            out, until = "", time.monotonic() + (30 if said else 0.15)  # a busy machine is late
            while not out and time.monotonic() < until:
                time.sleep(0.01)
                out = capsys.readouterr().out
        assert bool(out + capsys.readouterr().out) == said


def test_a_detail_goes_to_the_log_alone_also_before_the_log_is_open(tmp_path, capsys):
    run_log.forget()
    run_log.say("early", show=False)
    with run_log.logged(tmp_path / "run.log"):
        for board in (Board(), Board(verbose=True), Board(show=False, verbose=True)):
            board.say("a line")
            board.say("a detail", detail=True)
    assert capsys.readouterr().out.split("\n") == ["a line", "a line", "a detail", ""]
    assert (tmp_path / "run.log").read_text().splitlines() == ["early", *["a line", "a detail"] * 3]


def test_the_time_left_counts_the_blocks_that_wait_and_what_is_left_of_those_that_run():
    assert _left([120.0], 4, [60.0, 60.0], 2) == 300  # 4 x 2 min and 2 x 1 min, over 2 at once
    assert _left([120.0], 0, [0.0, 110.0], 4) == 120  # no sooner than the slowest that runs
    assert _left([120.0], 0, [130.0], 2) == 0 and _left([120.0], 0, [], 2) == 0


def lines_of_steps(said: str) -> list[tuple[str, ...]]:
    return re.findall(r"^\d\d:\d\d:\d\d  (b\d|\S+( \d+, \w+| the loop)?)  +(\d+)/(\d+)  ", said, re.M)


@pytest.mark.slow
def test_a_loop_in_blocks_prints_its_passes_and_its_log_has_the_rest(tmp_path, capfd):
    project = copy_loop(tmp_path / "loop")
    assert main(["run", str(project), "--blocks", "2", "--no-compile"]) == 0
    said = capfd.readouterr().out  # what the blocks print, too
    assert "-> pass 1, blocks" in said and "pass 1, block 2 of 2 done" in said and "peak memory by phase" in said
    assert "pass 1 done in" in said and "the demand has settled" in said and "in 2 blocks, 2 at once" not in said
    log = (project / "runs" / "base" / "run.log").read_text()
    for detail in ("block 1 of 2 started", "was set by"):
        assert detail in log and detail not in said
    assert not lines_of_steps(said) and boards.LONG == 10
    went = summarise(
        project / "runs" / "base" / "progress.jsonl", going=False
    )  # what a program that follows it is told
    keys = ("iteration", "demand_change", "converged")
    loop = pl.read_parquet(project / "runs" / "base" / "outputs" / "loop.parquet").select(keys).to_dicts()
    assert [{k: p[k] for k in keys} for p in went["passes"]] == loop and len(loop) > 1
    mode = next(s for s in went["steps"] if s["name"] == "tour_mode" and s["iteration"] == 1)
    assert [(p["block"], p["status"]) for p in mode["parts"]] == [(1, "done"), (2, "done")] and mode["blocks"] == 2


@pytest.mark.slow
def test_a_run_in_blocks_with_verbose_prints_every_step(tmp_path, capfd):
    assert main(["run", str(city_project(tmp_path)), "--blocks", "2", "--no-compile", "--verbose"]) == 0
    said = capfd.readouterr().out
    steps = lines_of_steps(said)
    assert steps and all(int(n) <= int(of) for *_, n, of in steps)
    assert "block 1 of 2 started" in said and "was set by" in said
