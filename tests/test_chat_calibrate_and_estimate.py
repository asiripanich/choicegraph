"""The calibrations and estimations of a project from an AI chat: what it is told of them, and what it is not."""

import re
import threading

import pytest

import calibration_city
import specifications_city
from choicegraph.chat import calibrate_and_estimate
from choicegraph.chat.answers import Chat
from choicegraph.cli import main
from choicegraph.errors import ChoicegraphError
from choicegraph.ui.plain_names import Words

pytestmark = pytest.mark.xdist_group("chat_fits")  # so that the cities are made once


@pytest.fixture(scope="module")
def calibrated(tmp_path_factory) -> Chat:
    """A chat about a city whose calibration `tight` has a result, and whose `modes` has none."""
    return Chat(calibration_city.reported(tmp_path_factory.mktemp("chat") / "secret", run=("tight",)), wait=60)


@pytest.fixture(scope="module")
def estimated(tmp_path_factory) -> Chat:
    """A chat about a city whose estimation has a result, for the project's own model and for three specifications."""
    return Chat(specifications_city.make(tmp_path_factory.mktemp("chat") / "secret") / "city", wait=60)


@pytest.mark.slow
def test_a_result_that_is_there_is_told_and_not_made_again(calibrated):
    assert (
        "- tight: mode shares to invented targets: has a result, 4 of 7 target rows met" in calibrated.about_project()
    )
    said = calibrated.calibrate("tight")
    assert not calibrated.workspace.runner.jobs  # nothing ran
    assert (
        "4 of 7 target rows are met, 4 before it" in said and "- Train: 26.0% before, 28.3% now; target 40.5%" in said
    )
    assert "tour_mode/asc[*, walk] from 0.9 to 1: Constant · Walk, as far as it may move" in said
    assert "- The targets say little about these" in said and "Its runs were of all households" in said
    assert "only reported and not aimed at" in said
    assert (
        "what is left would say so: 3 more, 1 of them NOT met" in said
        and "few happened to do: asc: Walk" in said
        and "Bus" not in said.split("Coefficients")[0]
    )
    assert "Only the person can make them its own" in said and str(calibrated.workspace.root) not in said


def told_to_the_app(chat, monkeypatch):
    """What the mascot of the app hears, once nothing is followed any more."""
    words = []
    monkeypatch.setattr(chat.fits, "tell", lambda word, tool="": words.append(f"{word} {tool}".strip()))

    def over():
        for thread in threading.enumerate():
            if thread.name == "choicegraph-follows":
                thread.join(30)
        return words

    return over


@pytest.mark.slow
def test_a_calibration_is_started_followed_and_read_as_a_run(calibrated, monkeypatch):
    words = told_to_the_app(calibrated, monkeypatch)
    said = calibrated.calibrate("modes")
    assert words() == ["runs", "done"]
    assert "7 of 7 target rows are met" in said and "wait in the scenario modes" in said
    assert calibrated.run_status("modes") == said  # what is over is told again
    assert "3,000 households" in calibrated.results("modes").text  # the run with the new values
    assert "has a result, 7 of 7" in calibrated.about_project()


@pytest.mark.slow
def test_one_that_goes_is_waited_for_and_stopped(calibrated, monkeypatch):
    monkeypatch.setattr(calibrated.fits, "wait", 0)
    words = told_to_the_app(calibrated, monkeypatch)
    before = calibrated.calibrate("tight")
    said = calibrated.calibrate("tight", again=True)
    assert "The calibration tight is running: pass 1" in said and "run_status" in said
    with pytest.raises(ChoicegraphError, match="tight is still going, and one goes at a time"):
        calibrated.run_scenario("")
    assert "Asked the calibration tight to stop" in calibrated.stop_run("tight")
    monkeypatch.setattr(calibrated.fits, "wait", 60)
    assert "was stopped. The result that it had before is there as it was." in calibrated.run_status("tight")
    assert words()[-1] == "runs"  # one that was stopped is no news
    assert calibrated.calibrate("tight") == before


@pytest.mark.slow
def test_what_was_estimated_is_told_with_how_sure_it_is(estimated):
    said = estimated.estimate("modes")
    assert re.search(r"tour_mode: 13 of 16 coefficients fitted to [\d,]+ choices. Log-likelihood -1,", said)
    assert re.search(r"- tour_mode/b_cost from -0.15 to -0.3\d* \(standard error 0.0\d+\): B cost", said)
    assert "- Train: 26.9%, 35.1%, 26.9%" in said and "would say so: 2 more" in said  # with the next one
    assert "modes_estimated" in said and "--accept" in said
    rich = estimated.estimate("modes", "rich")
    assert "specification rich" in rich and "16 of 22 coefficients" in rich and "--specification rich --accept" in rich


@pytest.mark.slow
def test_an_estimation_is_made_again_only_when_asked(estimated):
    fit = estimated.fits._file("modes", "")
    estimated.estimate("modes", again=True)  # the city was made without the warnings of a command
    was = fit.stat().st_mtime_ns
    told = estimated.estimate("modes")
    assert fit.stat().st_mtime_ns == was
    assert estimated.estimate("modes", again=True) == told and fit.stat().st_mtime_ns > was
    assert estimated.run_status("modes") == told


@pytest.mark.slow
def test_an_estimation_that_failed_keeps_the_reason_here(estimated, tmp_path, monkeypatch):
    chat = Chat(specifications_city.copy(estimated.workspace.root.parent, tmp_path / "it"), wait=60)
    (tmp_path / "it" / "survey" / "inputs" / "tours.parquet").write_text("household 7 told us")
    words = told_to_the_app(chat, monkeypatch)
    said = chat.estimate("modes", again=True)
    assert words() == ["runs estimate", "failed"]
    assert "The estimation modes failed. The reason is not sent here" in said and "household 7" not in said


@pytest.mark.parametrize(
    "tool, name, why",
    [
        ("calibrate", "nothing", "no calibration 'nothing': modes, tight"),
        (
            "estimate",
            "modes",
            "no estimation 'modes': the project has none. write_calibration and write_estimation make one",
        ),
    ],
)
def test_what_is_not_set_up_is_not_started(tmp_path, tool, name, why):
    chat = Chat(calibration_city.reported(tmp_path / "city", run=()))
    with pytest.raises(ChoicegraphError, match=re.escape(why)):
        getattr(chat, tool)(name)


def test_a_target_by_place_or_of_a_handful_is_not_told():
    row = {"said": ["A"], "met": True, "before": 30.0, "after": 31.0, "target": 32.0, "tolerance": 1.0, "sample": None}
    target = {"name": "t", "calibrated": True, "share": False, "value": "vehicles", "source": None}
    few = {**row, "said": ["B"], "after": 19.0}
    said = "\n".join(calibrate_and_estimate._target({**target, "rows": [row, few]}, {"by": ["screenline"]}))
    assert "- A: 30 before, 31 now; target 32" in said and "B" not in said and "1 more" in said
    for place in ("home_zone", "link_id", "taz"):
        said = "\n".join(calibrate_and_estimate._target({**target, "rows": [row]}, {"by": [place]}))
        assert "1 of 1 rows met. Its rows are places" in said and "A:" not in said
    target["rows"] = [row]
    assert "A:" not in "\n".join(calibrate_and_estimate._target(target, {"by": ["household"]}, {"household"}))


def test_what_is_told_does_not_give_a_handful_away_by_what_is_left():
    assert calibrate_and_estimate._hidden([300, 40, 7, 90]) == {1, 2}  # 7 alone would be what the others leave
    assert calibrate_and_estimate._hidden([300, 40, 7, 6, 90]) == {1, 2, 3}  # the two are 13 together
    assert (
        calibrate_and_estimate._hidden([300, 15, 12]) == {1, 2} and calibrate_and_estimate._hidden([300, 40]) == set()
    )


def test_a_mistake_in_a_file_is_told_without_what_the_file_holds(tmp_path):
    chat = Chat(calibration_city.reported(tmp_path / "city", run=()))
    file = chat.workspace.root / "calibrations" / "modes" / "calibration.yaml"
    file.write_text(file.read_text() + "household_7: {}\n")
    assert "- modes: its file has a mistake" in chat.about_project()
    with pytest.raises(ChoicegraphError) as told:
        chat.calibrate("modes")
    assert "does not read" in str(told.value) and "household_7" not in str(told.value)


@pytest.mark.slow
def test_a_run_that_has_the_name_of_a_calibration_is_not_replaced(tmp_path):
    city = calibration_city.reported(tmp_path / "city", run=())
    assert main(["run", str(city), "--name", "modes", "--option", "households=600"]) == 0
    with pytest.raises(ChoicegraphError, match="runs/modes holds a saved run"):
        Chat(city).calibrate("modes", again=True)


@pytest.mark.slow
def test_a_first_calibration_that_was_stopped_can_start_again(tmp_path):
    chat = Chat(calibration_city.reported(tmp_path / "city", run=()), wait=0)
    chat.calibrate("modes")
    chat.stop_run("modes")
    chat.fits.wait = 60
    assert "The calibration modes was stopped." in chat.run_status("modes")
    assert "7 of 7 target rows are met" in chat.calibrate("modes")


def test_numbers_that_moved_alike_are_one_line_and_a_pattern_is_told_in_words():
    def cell(mode: str, after: float) -> dict:
        said = f"No car · Work · {mode.title()}"
        return {"model": "m", "name": f"asc[work, {mode}]", "before": 1.0, "after": after, "said": said}

    cells = [cell("walk", 2.0), cell("bike", 2.0), cell("bus", 3.0), cell("train", 1.0)]
    assert calibrate_and_estimate._moved({"cells": cells, "at_limit": False}) == [
        "- m/asc[work, walk] and 1 more from 1 to 2: No car · Work · Walk / Bike",
        "- m/asc[work, bus] from 1 to 3: No car · Work · Bus",
    ]
    row = {"model": "m", "name": "m: asc[work|school/walk|bike] {school}", "cells": 2, "said": ""}
    words = Words(terms={"asc": "Constant"})
    assert calibrate_and_estimate._plain(row, words) == ("asc[school/walk|bike]", "Constant · School · Walk / Bike")
