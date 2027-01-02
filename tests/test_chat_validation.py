"""What an AI chat is told of a validation, and where it can take the person in the app to see it."""

import shutil

import pytest

from choicegraph import ChoicegraphError
from choicegraph.chat import app_pages
from choicegraph.chat.answers import Chat
from choicegraph.cli import main
from citydata import copy_city

MEASURES = """measures:
  cars: {summary: {from: households, share_of: cars}, file: cars.csv, tolerance: 0.01, source: a census}
  homes: {summary: {from: households, share_of: home_zone}, file: homes.csv, tolerance: 1, source: a census}
  periods: {summary: {from: tours, share_of: period}, file: periods.csv, tolerance: 1, source: a survey, used: true}
  broken: {summary: {from: households, by: cars}, file: cars.csv, tolerance: 1, source: a census}
"""
FILES = {
    "cars": "cars,target\n0,0.9\n1,0.05\n2,0.05\n",
    "homes": "home_zone,target\n1,0.5\n2,0.5\n",
    "periods": "period,target\nAM,0.5\nIP,0.5\n",
}


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    city = copy_city(tmp_path_factory.mktemp("validated") / "city")
    assert main(["run", str(city)]) == 0
    return city


@pytest.fixture(scope="module")
def compared(made, tmp_path_factory):
    city = shutil.copytree(made, tmp_path_factory.mktemp("compared") / "city")
    set_up(city)
    main(["validate", str(city)])
    return city


def set_up(city):
    (city / "validation").mkdir()
    for name, text in FILES.items():
        (city / "validation" / f"{name}.csv").write_text(text)
    (city / "validation" / "validation.yaml").write_text(MEASURES)


def test_before_a_comparison_the_chat_hears_what_is_missing_and_no_number(made, tmp_path):
    city = shutil.copytree(made, tmp_path / "city")
    chat = Chat(city)
    assert "none set up" in chat.about_project()
    assert "before they know how near it is" in chat.validation()
    set_up(city)
    told = Chat(city).validation()
    assert told.startswith("Nothing is compared yet") and "each share within 1 point" in told
    assert "presses Compare" in told and "model " not in told.replace("no model", "")
    with pytest.raises(ChoicegraphError, match="nothing is compared yet"):
        Chat(city).validation("cars")
    (city / "validation" / "validation.yaml").write_text("measures: {cars: {file: 7 people of Smith Street}}\n")
    told = Chat(city).validation()
    assert "has a mistake" in told and "Smith" not in told


def test_a_comparison_is_told_with_what_is_outside_and_which_way(compared):
    chat = Chat(compared)
    told = chat.validation()
    assert "1 independent measure" in told or "2 independent measures" in told
    assert "OUTSIDE" in told and "Cars 0: model" in told and "too low" in told
    assert "moved towards" in told.partition("periods")[0], "what was used stands apart"
    assert "inside the person's limits" in chat.about_project()
    rows = chat.validation("cars")
    assert "Cars 0: model" in rows and "limit 1.0 points" in rows and "never call the model validated" in rows
    assert "broken could not be compared" in chat.validation("broken")
    with pytest.raises(ChoicegraphError, match="no measure of the validation 'incomes'"):
        chat.validation("incomes")


def test_rows_of_one_zone_are_not_told(compared):
    told = Chat(compared).validation("homes")
    assert "single places or roads, which are not told here" in told and ": model" not in told


def test_a_share_that_a_handful_of_the_run_have_is_left_out_with_the_next(compared, monkeypatch):
    chat = Chat(compared)
    everything = chat.validation("cars").count(": model")
    monkeypatch.setattr("choicegraph.chat.validation_in_words._of_run", lambda r, m: 7 if r["key"] == ["0"] else 400)
    told = chat.validation("cars")
    assert "Cars 0:" not in told and "what is left would say so: 2 more" in told
    assert told.count(": model") == everything - 2


def test_the_app_opens_at_a_measure_and_the_chat_knows_which_is_open(compared):
    chat = Chat(compared)
    board = chat.dashboard
    assert app_pages.run_of(board, "validation", "") == "base" and not app_pages.run_of(board, "results", "")
    address, says = app_pages.find(board, "validation", named="cars", run="base")
    assert address.endswith("&measure=cars") and says.endswith("at cars")
    chat.app.front = lambda: {"place": address[1:], "at": "results/validation", "shown": True, "writes": False}
    told = chat.current_page()
    assert "The measure that was opened last: cars" in told and "validation, with the measure" in told
    page = {"place": "results?base=base&measure=x y"}
    chat.app.front = lambda: {**page, "at": "results/validation", "shown": True, "writes": False}
    assert "x y" not in chat.current_page()


def test_the_app_opens_at_a_tab_of_an_estimation(made, tmp_path):
    city = shutil.copytree(made, tmp_path / "city")
    (city / "estimations" / "modes").mkdir(parents=True)
    (city / "estimations" / "modes" / "estimation.yaml").write_text("survey: ../survey\nmodels: {tour_mode: {}}\n")
    board = Chat(city).dashboard
    for page, part, tab in (("estimate", "", ""), ("set_up_estimation", "result", "?tab=result")):
        assert app_pages.find(board, page, named="modes", part=part)[0] == f"#estimation/modes{tab}"
    with pytest.raises(ChoicegraphError, match="in part one of setup, specifications, result"):
        app_pages.find(board, "set_up_estimation", named="modes", part="nests")
