"""A run that fails says where: the block or phase, the step, and the line of the project's own Python (core.failure)."""

import json
import os
import re

import pytest
from citydata import copy_city, copy_loop

from choicegraph.cli import main
from choicegraph.core import failure
from choicegraph.core.project import Project
from choicegraph.core.team import PLACE, Job, TeamError, run_alone

OPT = ["--option", "households=30", "--no-compile"]


@pytest.fixture()
def city(tmp_path):
    return copy_city(tmp_path / "city")


def break_step(project, step, line):
    """Put `line` first in the travel package's `step`; its line number."""
    file = project / "packages" / "travel" / "steps.py"
    text = re.sub(rf"(def {step}\(.*?\).*?:\n)", rf"\1    {line}\n", file.read_text(), count=1, flags=re.S)
    file.write_text(text)
    return text.splitlines().index(f"    {line}") + 1


def test_an_error_in_the_projects_own_step_names_the_step_the_file_and_the_line(city, capsys):
    n = break_step(city, "accessibility", '{}["zone"]')
    assert main(["run", str(city), *OPT]) == 1
    out = capsys.readouterr().out
    said = out[out.index("FAILED") :].splitlines()
    assert re.fullmatch(r"FAILED in step \d+ of \d+: travel.accessibility", said[0])
    file = os.path.join("packages", "travel", "steps.py")
    assert said[1:4] == [f"  {file}, line {n}, in accessibility", '    {}["zone"]', "  KeyError: 'zone'"]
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
    assert "travel.accessibility" in said.out and "full traceback" not in said.out
    assert said.err.startswith("Traceback") and said.err.endswith("KeyError: 'zone'\n")


def test_ctrl_c_ends_a_run_with_one_line(city, capsys, monkeypatch):
    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(Project, "simulate", interrupted)
    assert main(["run", str(city), *OPT]) == 130
    assert capsys.readouterr().err == "choicegraph run: interrupted\n"
    assert json.loads((city / "runs" / "base" / "run.json").read_text())["status"] == "stopped"


def _dies(rank, size, job, team):
    from choicegraph.core import progress

    progress._working["tell"](("travel.accessibility", 2, 9))
    os._exit(3)


def test_a_process_that_dies_names_the_step_it_was_in(tmp_path):
    job = Job("p", None, "run", "micro", {}, str(tmp_path), "", extra={PLACE: "shared phase"})
    with pytest.raises(TeamError, match="died") as caught:
        run_alone(job, _dies)
    assert failure.report(caught.value).splitlines() == [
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
    said = failure.report(failure.unpacked(found, sent))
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
def test_a_run_in_blocks_names_the_block_and_the_step(city, capsys, line, why):
    n = break_step(in_blocks(city), "make_tours", line)
    assert main(["run", str(city), "--blocks", "2", *OPT]) == 1
    out = capsys.readouterr().out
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
    assert "FAILED in pass 1, once, step 4 of 4: travel.assign\n" in capsys.readouterr().out
    log = (loop / "runs" / "base" / "run.log").read_text()
    for place, step in (("before the loop", "make_tours"), ("pass 1, block 2", "tour_mode")):
        assert re.search(rf"^{place} \|.* {step} ", log, re.M), place
