"""A run that fails says where: the block or phase, the step, and the line of the project's own Python
(core.reporting.failure)."""

import contextlib
import json
import os
import re
import signal
import sys
import time

import polars as pl
import pytest

from blockdata import empty_job
from choicegraph.cli import main
from choicegraph.core.parallel.processes import run_alone
from choicegraph.core.project import Project
from choicegraph.core.reporting import failure
from choicegraph.core.reporting.colour import bare
from choicegraph.errors import TeamError
from choicegraph.machine import interrupt
from citydata import copy_loop

OPT = ["--option", "households=30", "--no-compile"]


@pytest.fixture()
def ctrl_c():
    """Python's own answer to Ctrl-C, which a shell turns off for a command it starts in the background."""
    before = interrupt.answer()
    signal.signal(signal.SIGINT, signal.default_int_handler)
    yield
    signal.signal(signal.SIGINT, before)


def break_step(project, step, line):
    """Put `line` first in the travel package's `step`; its line number."""
    file = project / "packages" / "travel" / "steps.py"
    text = re.sub(rf"(def {step}\(.*?\).*?:\n)", rf"\1    {line}\n", file.read_text(), count=1, flags=re.S)
    file.write_text(text)
    return text.splitlines().index(f"    {line}") + 1


def test_an_error_in_the_projects_own_step_names_the_step_the_file_and_the_line(city, capsys):
    n = break_step(city, "accessibility", '{}["zone"]')
    assert main(["run", str(city), *OPT]) == 1
    said = capsys.readouterr().err.splitlines()
    assert re.fullmatch(r"FAILED in step \d+ of \d+: travel.accessibility", said[0])
    assert said[1:4] == [
        f"  packages/travel/steps.py, line {n}, in accessibility",
        '    {}["zone"]',
        "  KeyError: 'zone'",
    ]
    base = city / "runs" / "base"
    assert said[4:] == [f"full traceback: {base / 'run.log'}"]  # and not on the console
    assert "Traceback" in (base / "run.log").read_text()
    meta = json.loads((base / "run.json").read_text())
    assert meta["status"] == "failed" and re.fullmatch(
        r"travel.accessibility \(step \d+ of \d+\): KeyError: 'zone'", meta["message"]
    )


def test_a_run_that_is_not_saved_prints_the_traceback(city, capsys):
    break_step(city, "accessibility", '{}["zone"]')
    assert main(["run", str(city), "--no-save", *OPT]) == 1
    said = capsys.readouterr()
    assert "travel.accessibility" in said.err and "full traceback" not in said.err
    assert "\nTraceback" in said.err and said.err.endswith("KeyError: 'zone'\n")


@pytest.mark.parametrize("pressed, code, status", [(True, 130, "stopped"), (False, 1, "failed")])
def test_a_panic_of_polars_is_a_failure_and_after_ctrl_c_the_interrupt(
    city, ctrl_c, monkeypatch, capsys, pressed, code, status
):
    """Polars can raise its PanicException, no Exception, in place of the KeyboardInterrupt."""

    def panics(*args, **kwargs):
        with contextlib.suppress(KeyboardInterrupt):
            if pressed:
                signal.raise_signal(signal.SIGINT)
        raise pl.exceptions.PanicException("Python function failed")

    monkeypatch.setattr(Project, "simulate", panics)
    assert main(["run", str(city), *OPT]) == code
    assert json.loads((city / "runs" / "base" / "run.json").read_text())["status"] == status
    err = capsys.readouterr().err
    assert err == "choicegraph run: interrupted\n" if pressed else "Python function failed" in err


def test_a_ctrl_c_that_a_library_loses_stops_the_run_at_the_next_step(city, ctrl_c):
    break_step(
        city,
        "make_tours",
        "with __import__('contextlib').suppress(KeyboardInterrupt): __import__('signal').raise_signal(2)",
    )
    before = signal.getsignal(signal.SIGINT)
    assert main(["run", str(city), *OPT]) == 130
    folder = city / "runs" / "base"
    assert json.loads((folder / "run.json").read_text())["status"] == "stopped"
    log = (folder / "run.log").read_text()
    assert "make_tours" in log and "tour_mode" not in log[log.index("make_tours") :]
    assert signal.getsignal(signal.SIGINT) is before and not interrupt.asked()


def of_cysignals(number, frame):
    """The answer to Ctrl-C of the library that AequilibraE brings along, once another was put in its place."""


of_cysignals.__module__ = "cysignals.signals"


def test_a_library_that_answers_ctrl_c_itself_keeps_nobody_from_stopping(ctrl_c):
    signal.signal(signal.SIGINT, of_cysignals)  # imported before the command
    with pytest.raises(KeyboardInterrupt), interrupt.noted():
        signal.raise_signal(signal.SIGINT)
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler
    with interrupt.noted():
        signal.signal(signal.SIGINT, of_cysignals)  # by a step
        interrupt.check()  # the next one
        with pytest.raises(KeyboardInterrupt):
            signal.raise_signal(signal.SIGINT)
        assert interrupt.asked()


def test_ctrl_c_waits_until_what_must_not_be_cut_short_is_done(ctrl_c):
    done = []
    with interrupt.noted(), pytest.raises(KeyboardInterrupt):
        with interrupt.held():
            with interrupt.held():  # one inside another: the inner one's goes to the outer one
                signal.raise_signal(signal.SIGINT)
                done.append("inner")
            done.append("outer")
        done.append("after")
    assert done == ["inner", "outer"]
    with interrupt.held():
        pass
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler


def test_a_command_can_run_in_another_one(ctrl_c):
    """Each listens on Windows for another process that asks it to stop, and stops to listen as it ends."""
    with interrupt.noted():
        with interrupt.noted():
            pass
        with pytest.raises(KeyboardInterrupt):
            signal.raise_signal(signal.SIGINT)
        assert interrupt.asked()


def _dies(rank, size, job, team):
    from choicegraph.core.reporting import progress

    progress._working["tell"](progress.At("travel", "accessibility", 2, 9, 0.0))
    os._exit(3)


def test_a_process_that_dies_names_the_step_it_was_in(tmp_path):
    with pytest.raises(TeamError, match="died") as caught:
        run_alone(empty_job(tmp_path, place="shared phase"), _dies)
    assert bare(failure.report(caught.value)).splitlines() == [
        "FAILED in shared phase, step 2 of 9: travel.accessibility",
        "  the process died (exit code 3); it may have run out of memory",
    ]


class Unpicklable(Exception):
    def __init__(self, a, b):
        super().__init__(f"{a} and {b}")


def test_an_error_that_cannot_cross_the_pipe_keeps_its_text_and_line():
    try:
        raise Unpicklable("this", "that")
    except Unpicklable as exc:
        failure.mark(exc, place="block 2")
        found, sent = failure.packed(exc)
    assert isinstance(sent, TeamError)
    said = bare(failure.report(failure.unpacked(found, sent)))
    assert said.startswith("FAILED in block 2\n") and "test_failure.py, line " in said
    assert said.endswith("Unpicklable: this and that") and "Traceback" in failure.trace(sent)


def in_blocks(city):
    """The city without the step that blocks cannot split."""
    file = city / "packages" / "travel" / "package.yaml"
    text = file.read_text()
    text = text[: text.index("  - python: steps.accessibility")]
    file.write_text(re.sub(r"publishes:\n.*\n", "", text))
    return city


@pytest.mark.slow
@pytest.mark.parametrize(
    ("line", "why"),
    [
        ('{}["zone"]', "KeyError: 'zone'"),
        ("__import__('os')._exit(3)", "block 1 died (exit code 3); it may have run out of memory"),
    ],
)
def test_a_run_in_blocks_names_the_block_and_the_step(city, capsys, spawned, line, why):
    n = break_step(in_blocks(city), "make_tours", line)
    assert main(["run", str(city), "--blocks", "2", *OPT]) == 1
    out = capsys.readouterr().err
    said = out[out.index("FAILED") :].splitlines()
    assert said[0] == "FAILED in block 1, step 1 of 2: travel.make_tours" and f"  {why}" in said
    assert (f"steps.py, line {n}, in make_tours" in out) == ("KeyError" in why)
    log = (city / "runs" / "base" / "run.log").read_text()
    assert log.count("Traceback") == 1 and ("in make_tours" in log) == ("KeyError" in why)


@pytest.mark.slow
def test_a_loop_in_blocks_names_the_pass(tmp_path, capsys):
    loop = copy_loop(tmp_path / "loop")
    break_step(loop, "assign", '{}["zone"]')
    assert main(["run", str(loop), "--blocks", "2", *OPT]) == 1
    assert "FAILED in pass 1, once, step 4 of 4: travel.assign\n" in capsys.readouterr().err
    log = (loop / "runs" / "base" / "run.log").read_text()
    for place, step in (("before the loop", "make_tours"), ("pass 1, block 2", "tour_mode")):
        assert re.search(rf"^{place} \|.* {step} ", log, re.M), place


def test_ctrl_c_is_not_lost_as_python_clears_an_object_away(ctrl_c):
    """Python ignores what is raised there: the run went on until the step was over."""

    class Pressed:
        def __del__(self):
            signal.raise_signal(signal.SIGINT)
            sum(range(3))  # the answer to Ctrl-C runs here at the latest

    was, start = sys.unraisablehook, time.monotonic()
    with pytest.raises(KeyboardInterrupt), interrupt.noted():
        gone = Pressed()
        del gone
        time.sleep(20)
    assert time.monotonic() - start < 10 and sys.unraisablehook is was
