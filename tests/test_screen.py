"""The live screen of a run on a terminal (core.reporting.screen), drawn from its board."""

import contextlib
import io
import re
import subprocess
import sys
import time

import pytest

from choicegraph.cli import main
from choicegraph.core.reporting import screen
from choicegraph.core.reporting.board import Board
from choicegraph.core.reporting.colour import bare
from choicegraph.core.reporting.progress import At
from citydata import copy_city, copy_loop

OPT = ["--option", "households=30", "--no-compile"]


class Terminal(io.StringIO):
    encoding = "utf-8"

    def isatty(self):
        return True


@pytest.fixture()
def terminal(monkeypatch):
    monkeypatch.setenv("TERM", "xterm")
    monkeypatch.setenv("COLUMNS", "80")
    monkeypatch.setenv("LINES", "24")
    return Terminal()


def run(out, *args):
    """`choicegraph run` with the terminal as its standard output (set here: pytest sets its own as a test begins)."""
    with contextlib.redirect_stdout(out):
        code = main(["run", *args])
        assert sys.stdout is out
    return code


def drawn(board, width=80, height=24, encoding="utf-8"):
    """The screen as text."""
    from rich.console import Console

    file = Terminal()
    file.encoding = encoding
    made = object.__new__(screen.Screen)  # without the thread that redraws it
    made.set_up(board, Console(file=file, width=width, height=height, force_terminal=True, color_system=None))
    made.console.print(made.draw())
    return file.getvalue()


def shown(out):
    """All that the terminal was given, one screen after another, without its control codes."""
    return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", out.getvalue())


def in_blocks(at_once=2, blocks=16):
    board = Board(title="mtc", about="base, 16 blocks", budget=13.6, ahead=("shared", "blocks", "combine"))
    board.phase("shared", 4, ", on 2 processes")
    board.phase("blocks", 42)
    board.phase_now.blocks = (4, blocks)
    at = At("p", "trip_mode_choice", 30, 46, time.time() - 93)
    for k in range(at_once):
        board.tell(f"b{k + 5}", at)
        board.tell(f"b{k + 5}", None)
        board.tell(f"b{k + 5}", at._replace(chunk=118, chunks=123))
    return board


def test_the_screen_has_the_phases_the_blocks_done_and_the_step_and_chunk_of_each_that_runs(monkeypatch):
    now, tick = (
        time.time(),
        time.perf_counter(),
    )  # both stand still, or a slow machine is a second on by the time it draws
    monkeypatch.setattr(time, "time", lambda: now)
    monkeypatch.setattr(time, "perf_counter", lambda: tick)
    board = in_blocks()
    board.phase_now.due = time.perf_counter() + 250
    lines = [line.split() for line in drawn(board).splitlines()]
    assert ["mtc", "base,", "16", "blocks", "0s"] in lines
    assert ["✓", "shared", "4", "steps,", "on", "2", "processes", "0s"] in lines
    (now,) = [x for x in lines if "blocks" in x[1:2]]
    assert (
        now[2:6] == ["4", "of", "16", "done"]
        and now[-4:] == ["about", "4m", "left"]
        or now[-3:] == ["about", "4m", "left"]
    )
    assert ["b6", "2/42", "trip_mode_choice", "chunk", "118", "of", "123", "1m", "33s"] in lines
    assert ["·", "combine"] in lines
    assert "of 13.6 GB   slowest so far: trip_mode_choice 93" in drawn(board)


@pytest.mark.parametrize("width, height", [(60, 12), (200, 60)])
def test_the_screen_fits_the_terminal(width, height):
    board = in_blocks(at_once=16)
    for k in range(30):
        board.loop_pass(f"pass {k}")
        board.phase(f"pass {k}, blocks", 42)
        board.loop_pass(f"pass {k}", "demand changed 3.10%")
    for more in (0, 16):
        for k in range(more):
            board.tell(f"b{k}", At("p", "a_step_with_a_name_that_is_longer_than_most", 1, 46, time.time(), 1, 123))
        lines = drawn(board, width, height).splitlines()
        assert len(lines) < height and max(map(len, lines)) <= width
        assert any("pass 29" in line for line in lines)  # the latest are the ones that stay


def test_a_terminal_that_is_not_utf_8_gets_plain_marks():
    text = drawn(in_blocks(), encoding="cp1252")
    assert text.encode("cp1252") and "+  shared" in text


def test_a_run_on_a_terminal_draws_the_screen_and_keeps_the_table_in_its_log(tmp_path, terminal):
    city = copy_city(tmp_path / "city")
    steps = city / "packages" / "travel" / "steps.py"
    steps.write_text(
        re.sub(r"(def make_tours\(.*?\).*?:\n)", r"\1    print('hello there')\n", steps.read_text(), flags=re.S)
    )
    assert run(terminal, str(city), *OPT) == 0
    assert re.search(r"✓  travel  3 steps +\d+s", shown(terminal))
    log = (city / "runs" / "base" / "run.log").read_text()
    assert re.search(r"  1  \S+ +\d+\.\d", log) and "\x1b" not in log and "✓" not in log
    assert log.count("hello there\n") == 1 and "hello there" in terminal.getvalue()


def test_a_loop_has_a_line_a_pass(tmp_path, terminal):
    assert run(terminal, str(copy_loop(tmp_path / "loop")), *OPT) == 0
    assert re.search(r"✓  pass 2  demand changed \d", shown(terminal))


def test_a_run_that_fails_leaves_the_screen_with_where_it_was_and_then_says_why(tmp_path, terminal, capsys):
    city = copy_city(tmp_path / "city")
    steps = city / "packages" / "travel" / "steps.py"
    steps.write_text(re.sub(r"(def make_tours\(.*?\).*?:\n)", r"\1    {}['zone']\n", steps.read_text(), flags=re.S))
    assert run(terminal, str(city), *OPT) == 1
    assert re.search(r"✗  travel  \d of 3 steps", shown(terminal))
    assert "FAILED in step" in capsys.readouterr().err


@pytest.mark.parametrize("why", ["-q", "--verbose", "dumb"])
def test_no_screen_when_quiet_or_verbose_or_the_terminal_cannot(tmp_path, terminal, monkeypatch, why):
    if why == "dumb":
        monkeypatch.setenv("TERM", why)
    city = copy_city(tmp_path / "city")
    assert run(terminal, str(city), *OPT, *([] if why == "dumb" else [why])) == 0
    said = terminal.getvalue()
    assert "\x1b[?25l" not in said and "✓" not in said
    assert ("\x1b[1;32mdone in " in said) == (why != "dumb")  # lines in colour
    assert ("make_tours" in said) == (why != "-q")
    log = (city / "runs" / "base" / "run.log").read_text(encoding="utf-8")
    assert "done in " in log and bare(log) == log and "\x1b" not in log


@pytest.mark.slow
def test_blocks_send_what_they_print_to_the_screen(tmp_path, terminal):
    project = copy_loop(tmp_path / "loop", passes=2)
    steps = project / "packages" / "travel" / "steps.py"
    text = re.sub(r"(def \w+\(.*?\).*?:\n)", r"\1    print('hello there')\n", steps.read_text(), flags=re.S)
    steps.write_text(text)
    assert run(terminal, str(project), "--blocks", "2", *OPT) == 0
    assert "hello there" in terminal.getvalue() and "✓  combine" in shown(terminal)
    assert "hello there\n" in (project / "runs" / "base" / "run.log").read_text()


def test_the_command_starts_without_rich():
    code = "import sys, choicegraph.cli, choicegraph.core.reporting.screen; print('rich' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout == "False\n"
