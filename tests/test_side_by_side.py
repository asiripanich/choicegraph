"""Several runs at once under one memory budget (core.side_by_side)."""

import json
import signal
import time
from types import SimpleNamespace

import pytest

from choicegraph.core import side_by_side
from choicegraph.core.parallel import budget
from choicegraph.core.side_by_side import Machine, Run, fit, run_all
from choicegraph.machine import interrupt


def test_how_many_runs_fit():
    assert fit(1.0, 16.0, 8, 10) == 8  # as many as the cores
    assert fit(1.0, 16.0, 8, 3) == 3  # as many as there are
    assert fit(4.0, 16.0, 8, 10) == 3  # 10% of the budget stays spare
    assert fit(9.0, 16.0, 8, 10) == 1
    assert fit(None, 16.0, 8, 10) == fit(1.0, None, 8, 10) == 1


def test_scenario_names_a_file_or_a_list_of_any_length(tmp_path):
    file = tmp_path / "one,two.yaml"
    file.write_text("constants: {}")
    assert side_by_side.listed(str(file)) == [str(file)]
    assert side_by_side.listed("one, two") == ["one", "two"]
    assert len(side_by_side.listed(",".join(["policy"] * 60))) == 60


def test_a_run_gets_its_share_and_one_alone_gets_everything():
    m = Machine(budget_gb=12.0, cores=8, estimate_gb=1.0)
    assert m.share(1) == []
    assert m.share(3) == ["--cores", "2", "--memory", "4.00"]
    assert Machine(12.0, 2, 5.0).share(4) == ["--cores", "1", "--memory", "5.25"]  # never under its own estimate
    assert Machine(12.0, 8, 1.0, in_one_piece=True).share(3) == ["--cores", "2"]


def test_a_loop_adds_what_its_assignment_holds():
    assert budget.one_piece_gb(5000, loop=True) > budget.one_piece_gb(5000) + 0.9


class Process:
    """A run that ends after a few polls, and writes its peak."""

    def __init__(self, machine, argv, console, code):
        self.machine, self.left, self.returncode = machine, 3, None
        self.argv, self.code = argv, code
        if console is not None:
            console.write("\n".join(f"line {k}" for k in range(40)))

    def poll(self):
        self.left -= 1
        if self.left <= 0 and self.returncode is None:
            self.returncode = self.code
            self.machine.going -= 1
        return self.returncode

    def wait(self):
        return self.returncode

    def terminate(self):
        self.machine.told.append(self.argv[1])


@pytest.fixture()
def fake(monkeypatch):
    class Fake:
        going = most = 0
        started: list = []
        told: list = []  # the runs told to end

    state = Fake()
    state.started, state.told = [], []

    def start(argv, console):
        state.going += 1
        state.most = max(state.most, state.going)
        state.started.append((argv, console is not None))
        return Process(state, argv, console, 3 if "bad" in argv else 0)

    monkeypatch.setattr(side_by_side, "start", start)
    # not time's own: a thread of choicegraph's waits with it on Windows
    monkeypatch.setattr(side_by_side, "time", SimpleNamespace(perf_counter=time.perf_counter, sleep=lambda s: None))
    return state


def runs_of(tmp_path, n, peak):
    out = []
    for k in range(n):
        folder = tmp_path / f"r{k}"
        folder.mkdir()
        (folder / "run.json").write_text(json.dumps({"peak_gb": peak}))
        out.append(Run(f"r{k}", ["run", f"r{k}"], folder))
    return out


def test_runs_go_side_by_side_and_a_failure_does_not_stop_the_others(tmp_path, fake):
    todo, lines, ends = runs_of(tmp_path, 5, 1.0), [], []
    todo[1].argv.append("bad")
    run_all(todo, Machine(8.0, 2, 1.0), ended=lambda r: ends.append(r.what), say=lines.append)
    assert fake.most == 2 and sorted(ends) == [f"r{k}" for k in range(5)]
    assert [r.code for r in todo] == [0, 3, 0, 0, 0]
    assert "2 runs at once (1.0 GB each estimated, in 8.0 GB), 1 of 2 cores each; 5 to go" in lines
    assert "     line 39" in lines and "     line 0" not in lines  # the end of the failed run's console


def test_what_a_run_really_took_replaces_the_estimate(tmp_path, fake):
    run_all(runs_of(tmp_path, 4, 5.0), Machine(8.0, 4, 1.0), say=lambda s: None)
    assert fake.most == 4  # all of them had started before one had ended

    fake.most, fake.started = 0, []
    (tmp_path / "b").mkdir()
    todo, lines = runs_of(tmp_path / "b", 4, 1.0), []
    run_all(todo, Machine(8.0, 4, None), say=lines.append)  # not known: the first goes alone, on this console
    assert [quiet for _, quiet in fake.started] == [False, True, True, True] and fake.most == 3
    assert fake.started[0][0] == ["run", "r0"]
    assert any(line.startswith("3 runs at once (1.0 GB each at most, so far") for line in lines)


def test_at_once_is_what_the_user_says(tmp_path, fake):
    run_all(runs_of(tmp_path, 4, 9.0), Machine(8.0, 4, 9.0, at_once=2), say=lambda s: None)
    assert fake.most == 2


@pytest.mark.parametrize(("number", "told"), [(signal.SIGTERM, ["r0", "r1", "r2"]), (signal.SIGINT, [])])
def test_a_run_that_starts_as_the_command_is_stopped_is_waited_for(tmp_path, fake, monkeypatch, number, told):
    """Left behind, it would write to its folder while the command that carries on makes it again."""
    start, waited = side_by_side.start, []
    monkeypatch.setattr(Process, "wait", lambda self: waited.append(self.argv[1]))

    def stopped_in_the_third(argv, console):
        process = start(argv, console)
        if len(fake.started) == 3:
            signal.raise_signal(number)
        return process

    monkeypatch.setattr(side_by_side, "start", stopped_in_the_third)
    with pytest.raises(KeyboardInterrupt), interrupt.when_ended():
        run_all(runs_of(tmp_path, 4, 1.0), Machine(8.0, 4, 1.0), say=lambda s: None)
    assert len(fake.started) == 3 and waited == ["r0", "r1", "r2"] and fake.told == told


@pytest.mark.parametrize(("again", "told"), [(signal.SIGINT, []), (signal.SIGTERM, ["r0", "r1"])])
def test_a_command_that_is_stopped_twice_still_waits_for_its_runs(tmp_path, fake, monkeypatch, again, told):
    """The app asks again when a run takes long to stop."""
    todo, waited = runs_of(tmp_path, 4, 1.0), []

    def wait(self):
        if not waited:
            waited.append("again")
            signal.raise_signal(again)
        waited.append(self.argv[1])

    monkeypatch.setattr(Process, "wait", wait)
    began = lambda run: signal.raise_signal(signal.SIGINT) if run is todo[2] else None
    with pytest.raises(KeyboardInterrupt), interrupt.when_ended():
        run_all(todo, Machine(8.0, 4, 1.0), began=began, say=lambda s: None)
    assert waited == ["again", "r0", "r1"] and fake.told == told


@pytest.mark.parametrize(("number", "told"), [(signal.SIGTERM, ["r0", "r1"]), (signal.SIGINT, [])])
def test_a_command_that_is_killed_ends_its_runs(tmp_path, fake, number, told):
    """`kill` reaches the command alone; Ctrl-C reaches its runs too."""
    before = signal.getsignal(signal.SIGTERM)
    todo = runs_of(tmp_path, 4, 1.0)
    began = lambda run: signal.raise_signal(number) if run is todo[2] else None
    with pytest.raises(KeyboardInterrupt), interrupt.when_ended():
        run_all(todo, Machine(8.0, 4, 1.0), began=began, say=lambda s: None)
    assert fake.told == told and signal.getsignal(signal.SIGTERM) is before
