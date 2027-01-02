"""`choicegraph calibrate NAME --resume`: a calibration that was stopped, or used up its passes, carries on from its last
pass (docs/calibration.md)."""

import json
import shutil

import polars as pl
import pytest

import calibration_city
from choicegraph.cli import main
from choicegraph.core.calibration import calibrate
from choicegraph.core.settings import calibration
from choicegraph.core.settings.project_settings import ProjectDecl

TABLES = ("shifts.csv", "cells.csv", "targets.csv", "sensitivity.csv")
OPT = ["--option", "households=600"]


@pytest.fixture()
def city(tmp_path):
    return calibration_city.make(tmp_path / "city")


def _files(city):
    folder = city / "runs" / "modes" / "calibration"
    return {name: (folder / name).read_bytes() for name in TABLES if (folder / name).exists()}


def _passes(city):
    df = pl.read_csv(city / "runs" / "modes" / "calibration" / "passes.csv")
    return df.select("pass", "rows_inside", "furthest_gap_in_tolerances").rows()


def _tighter(city):
    """A tolerance that no two passes meet."""
    path = city / "packages" / "travel" / "models" / "summaries.yaml"
    path.write_text(path.read_text().replace("tolerance: 0.005", "tolerance: 0.000001"))


def _stop_after(monkeypatch, passes):
    """Ctrl-C as the pass after these starts."""
    made = calibrate.Pass.__init__

    def init(self, project, at, values, number=1):
        if number > passes:
            raise KeyboardInterrupt
        made(self, project, at, values, number)

    monkeypatch.setattr(calibrate.Pass, "__init__", init)


def _stopped(city):
    decl = ProjectDecl.load(city)
    return calibrate.stopped(decl, "modes", city / "runs" / "modes")


SHORT = {  # a method whose solves are cut short, so that several passes are needed
    "newton": "method: {use: newton, newton: {max_calls: 5}}\n",
    "spsa": "method: {use: spsa, spsa: {iterations: 6}}\n",
    "log_ratio": "method: {use: log_ratio, log_ratio: {iterations: 2}}\n",
    "counted": "",  # a target counted from each rerun, whose shift learns from the passes
}


@pytest.mark.slow  # three calibrations: about 3 s of CPU, and more on a slow machine
@pytest.mark.parametrize("method", list(SHORT))
def test_a_calibration_that_carries_on_ends_where_one_that_never_stopped_does(city, capsys, monkeypatch, method):
    file = city / "calibrations" / "modes" / "calibration.yaml"
    if method == "counted":
        calibration_city.counted(city, 0.3)
        file.write_text(file.read_text().replace("tolerance: 0.02", "tolerance: 0.001"))
    else:
        _tighter(city)
        link = "    name: asc\n" + ("    link: mode_shares\n" if method == "log_ratio" else "")
        file.write_text(file.read_text().replace("    name: asc\n", link) + SHORT[method])
    whole = ["calibrate", "modes", str(city), "--passes", "3"]
    assert main([*whole, *OPT]) == 0
    files, passes = _files(city), _passes(city)
    assert len(passes) > 2
    with monkeypatch.context() as patch:
        _stop_after(patch, 2)
        capsys.readouterr()
        assert main([*whole, *OPT]) == 130
    out = capsys.readouterr().out
    assert "its 2 passes are kept: choicegraph calibrate modes --resume carries on from there" in out
    assert _files(city) == files  # the last result is back, with what the stopped one did beside it
    now = _stopped(city)
    assert (now.passes, now.reason, now.refused, now.changed) == (2, None, None, [])
    assert main([*whole, "--resume"]) == 0  # the households are remembered
    out = capsys.readouterr().out
    assert "carries on after pass 2, which is run once more" in out and "pass 1:" not in out
    assert (_files(city), _passes(city)) == (files, passes)


def test_one_stopped_past_the_passes_of_its_file_says_how_many_to_allow(city, capsys, monkeypatch):
    _tighter(city)
    file = city / "calibrations" / "modes" / "calibration.yaml"
    file.write_text(file.read_text() + SHORT["newton"] + "passes: 1\n")
    _stop_after(monkeypatch, 2)
    assert main(["calibrate", "modes", str(city), "--passes", "3", *OPT]) == 130
    assert "choicegraph calibrate modes --resume --passes 3 carries on from there" in capsys.readouterr().out


@pytest.fixture(scope="module")
def stopped_after_two(tmp_path_factory):
    city = calibration_city.make(tmp_path_factory.mktemp("two") / "city")
    _tighter(city)
    file = city / "calibrations" / "modes" / "calibration.yaml"
    file.write_text(file.read_text() + SHORT["newton"])
    assert main(["calibrate", "modes", str(city), "--passes", "2", *OPT]) == 0
    assert _stopped(city).reason == "passes"
    return city


@pytest.fixture()
def two(stopped_after_two, tmp_path):
    """A calibration that used up the two passes it was allowed."""
    return shutil.copytree(stopped_after_two, tmp_path / "city")


def _refused(city, capsys, *more):
    capsys.readouterr()
    assert main(["calibrate", "modes", str(city), "--resume", *more]) == 2
    return capsys.readouterr().err


@pytest.mark.slow
def test_more_passes_than_the_first_time(two, capsys):
    files = _files(two)
    assert "it has done 2 passes and is allowed 2; --passes 7 gives it five more" in _refused(two, capsys, "--passes=2")
    assert _files(two) == files  # refused before anything is set aside
    assert main(["calibrate", "modes", str(two), "--resume", "--passes", "3"]) == 0
    assert [p[0] for p in _passes(two)] == [1, 2, 3]
    notes = pl.read_csv(two / "runs" / "modes" / "calibration" / "passes.csv")["note"]
    assert "carried on from" in notes[1]


@pytest.mark.slow  # starts a calibration three times: over 3 s of CPU on a slow machine
def test_a_killed_calibration_is_carried_on(two, capsys, monkeypatch):
    """kill -9, twice: once as a pass runs, and once before the first pass of the one that carries on has ended."""
    with monkeypatch.context() as patch:
        patch.setattr(calibrate.Previous, "restore", lambda self: None)
        _stop_after(patch, 2)
        assert main(["calibrate", "modes", str(two), "--passes", "3", *OPT]) == 130
        _stop_after(patch, 0)
        assert main(["calibrate", "modes", str(two), "--passes", "3", "--resume"]) == 130
    assert _stopped(two).passes == 2
    capsys.readouterr()
    assert main(["calibrate", "modes", str(two), "--passes", "3", "--resume"]) == 0
    assert "carries on after pass 2" in capsys.readouterr().out
    assert sorted(p.name for p in (two / "runs").iterdir()) == ["modes"]


def test_a_changed_target_starts_from_the_shifts_there_were(two, capsys):
    path = two / "packages" / "travel" / "models" / "summaries.yaml"
    path.write_text(path.read_text().replace("tolerance: 0.000001", "tolerance: 0.01"))
    assert _stopped(two).changed == ["the targets of mode_shares"]
    before = pl.read_csv(two / "runs" / "modes" / "calibration" / "targets.csv")["before"].to_list()
    assert main(["calibrate", "modes", str(two), "--resume"]) == 0
    out = capsys.readouterr().out
    assert "changed since: the targets of mode_shares" in out
    assert "goes to the shifts there were" in out and "solved in" not in out
    assert len(_passes(two)) == 2  # the second is inside at once
    # and with no solve of its own it still says how far off each shift could be
    shifts = pl.read_csv(two / "runs" / "modes" / "calibration" / "shifts.csv")
    assert shifts["could_be_off"].null_count() == 0 and "the targets barely hold" in out
    assert pl.read_csv(two / "runs" / "modes" / "calibration" / "targets.csv")["before"].to_list() == before
    assert "it is done, every calibrated target row is inside its tolerance" in _refused(two, capsys)
    assert _stopped(two) is None


def test_one_that_starts_over_keeps_its_own_values_before(two):
    """And not those of the calibration that it carried on from: here of more households."""

    def before():
        watched = pl.read_csv(two / "runs" / "modes" / "calibration" / "watch" / "modes_by_income.csv")
        return watched.select("income_group", "tour_mode", "count_before").rows()

    resume = ["calibrate", "modes", str(two), "--resume", "--passes"]
    assert main([*resume, "1", "--option", "households=150"]) == 0  # other options, so it starts over
    of_150 = before()
    assert main([*resume, "2"]) == 0
    assert before() == of_150


def test_what_is_watched_since_has_its_values_before(city, capsys):
    """The first pass stopped after the models that the target needs, so it has none for a summary named only now."""
    _tighter(city)
    file = city / "calibrations" / "modes" / "calibration.yaml"
    file.write_text(file.read_text().replace("watch: [modes_by_income]\n", ""))
    assert main(["calibrate", "modes", str(city), "--passes", "1", *OPT]) == 0
    file.write_text(file.read_text() + "watch: [modes_by_income]\n")
    said = "what is only reported (modes_by_income)"
    assert _stopped(city).changed == [said]
    assert main(["calibrate", "modes", str(city), "--resume", "--passes", "2"]) == 0
    assert f"changed since: {said}" in capsys.readouterr().out
    watched = pl.read_csv(city / "runs" / "modes" / "calibration" / "watch" / "modes_by_income.csv")
    assert watched["count_before"].sum() == watched["count_after"].sum() > 0


def test_shifts_already_accepted_are_not_added_twice(two, capsys):
    assert main(["calibrate", "modes", str(two), "--accept"]) == 0
    said = "the coefficients its shifts move are not the ones it started from (accepted since, or edited)"
    assert said in _refused(two, capsys, "--passes=5") and said in _stopped(two).refused


def test_a_project_changed_since_is_seen_from_the_pass_that_is_run_again(two, capsys):
    rows = two / "packages" / "travel" / "models" / "tour_mode.csv"
    text = rows.read_text()
    line = next(x for x in text.splitlines() if x.startswith("b_cost"))
    rows.write_text(text.replace(line, line.replace("-0.", "-1.")))
    assert rows.read_text() != text
    assert main(["calibrate", "modes", str(two), "--resume", "--passes", "3"]) == 0
    out = capsys.readouterr().out
    assert "pass 2 gives other values than it did, so the project or its data has changed since" in out
    assert "goes to the shifts there were" in out and [p[0] for p in _passes(two)] == [1, 2, 3]


def test_nothing_to_carry_on_says_so(city, capsys):
    assert "holds no pass of a calibration to carry on from" in _refused(city, capsys)
    assert _stopped(city) is None
    (city / "runs" / "modes" / "calibration" / "progress").mkdir(parents=True)
    (city / "runs" / "modes" / "calibration" / "progress" / "progress.json").write_text("{")
    assert "cannot be read" in _refused(city, capsys)


def test_a_calibration_that_failed_keeps_its_passes(city, capsys, monkeypatch):
    """With no result before it: what failed stays in its folder."""
    _tighter(city)

    def full(*args, **kwargs):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(calibration, "write_scenario", full)
        assert main(["calibrate", "modes", str(city), *OPT]) == 1
    assert "its 1 pass is kept" in capsys.readouterr().out
    assert main(["calibrate", "modes", str(city), "--resume", "--passes", "2"]) == 0
    assert "carries on after pass 1, which is run once more" in capsys.readouterr().out
    assert main(["run", str(city), *OPT, "--scenario", "modes", "--name", "modes", "-q", "--no-compile"]) == 0
    assert "it is done" in _refused(city, capsys)  # a run of the scenario keeps what the calibration did


def test_what_is_kept_is_plain_json(two):
    kept = two / "runs" / "modes" / "calibration" / "progress"
    d = json.loads((kept / "progress.json").read_text())
    assert d["best"] in (1, 2) and len(d["x"]) == len(d["values"]) == 2 and d["reason"] == "passes"
    assert d["asked"]["options"] == {"households": 600}
    assert sorted(p.name for p in kept.iterdir()) == ["before", "progress.json"]
