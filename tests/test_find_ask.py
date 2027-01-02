"""What `choicegraph find` is asked, read against a project (core.find_ask)."""

import polars as pl
import pytest

from choicegraph.core.find_ask import (
    COUNT,
    SHARE,
    Knob,
    knob,
    number,
    show,
    show_change,
    split_watched,
    wanted,
    watched,
)
from choicegraph.core.result_tables.tables_shown import Panel
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.tables.summaries import Summary
from choicegraph.errors import SpecError
from citydata import copy_city

SKIMS = ["SOV_FAR", "WLK_FAR", "SOV_TIME"]


@pytest.fixture(scope="module")
def decl(tmp_path_factory) -> ProjectDecl:
    city = copy_city(tmp_path_factory.mktemp("find") / "city")
    (city / "constants.yaml").write_text("costPerMile: 18.29\nfare_factor: {bus: 1.0, train: 1.5}\n", encoding="utf-8")
    with (city / "project.yaml").open("a", encoding="utf-8") as f:
        f.write("skims: {store: skims, times: {SOV_TIME: 1.1, WLK_FAR: 0.9}}\n")
    return ProjectDecl.load(city)


@pytest.mark.parametrize(
    "text, said",
    [
        ("25", ("", 25.0, False)),
        ("-5%", ("-", -0.05, True)),
        ("+1,200.5", ("+", 1200.5, False)),
        ("−.5", ("-", -0.5, False)),
    ],
)
def test_a_number_as_it_is_typed(text, said):
    assert number(text, "--is") == said


def test_a_word_is_no_number():
    with pytest.raises(SpecError, match="--is: a number such as 25"):
        number("fewer", "--is")


# --------------------------------------------------------------------------- the number to change
def test_a_constant_and_one_number_of_a_table_of_them(decl):
    one, bus = knob(decl, "costPerMile", []), knob(decl, "constants/fare_factor[bus]", [])
    assert (one.id, one.own, one.changes(25.0)) == (
        "constants/costPerMile",
        18.29,
        {"constants": {"costPerMile": 25.0}},
    )
    assert (bus.id, bus.own) == ("constants/fare_factor[bus]", 1.0)
    assert bus.changes(2.0) == {"constants": {"fare_factor": {"bus": 2.0}}}


def test_skims_start_from_what_the_project_reads_them_times(decl):
    fares = knob(decl, "SOV_FAR", SKIMS)
    assert fares.own == 1.0 and fares.changes(0.5) == {"skims": {"times": {"SOV_FAR": 0.5}}}
    assert [knob(decl, name, SKIMS).own for name in ("skims/SOV_TIME", "*_TIME", "WLK*")] == [1.1, 1.1, 0.9]
    with pytest.raises(SpecError, match="reads SOV_FAR times 1 and WLK_FAR times 0.9: name skims"):
        knob(decl, "*_FAR", SKIMS)


@pytest.mark.parametrize(
    "asked, says",
    [
        ("costPerMil", "no constant and no skim of this name; closest: costPerMile"),
        ("constants/toll", "constants.yaml has no toll"),
        ("fare_factor", r"is a table: name one number of it, as fare_factor\[bus\]"),
        ("fare_factor[tram]", "has no tram"),
        ("costPerMile[a]", "is one number"),
        ("*_FARE", "no such skim"),
    ],
)
def test_a_number_that_the_project_lacks(decl, asked, says):
    with pytest.raises(SpecError, match=says):
        knob(decl, asked, SKIMS)


def test_a_limit_is_a_value_or_a_change():
    toll, skim = Knob("constants", "toll", 20.0), Knob("skims", "*_FAR", 1.0)
    assert [toll.value(t, "--between") for t in ("25", "-10%", "+50%", "-3")] == [25.0, 18.0, 30.0, -3.0]
    for of, text, says in (
        (toll, "50%", r"say \+50% or -50%"),
        (skim, "-0.5", "0 or more"),
        (Knob("constants", "a", 0.0), "+5%", "is 0"),
    ):
        with pytest.raises(SpecError, match=says):
            of.value(text, "--between")


# --------------------------------------------------------------------------- the result to watch
MODES = Panel(
    "mode",
    "travel",
    Summary("mode", "share_of", table="trips", share_of="mode"),
    "mode",
    groups={"SOV": "auto", "HOV": "auto", "BUS": "transit"},
)
SHARES = pl.DataFrame(
    {"mode": ["SOV", "HOV", "BUS", "WALK"], "count": [50.0, 20.0, 20.0, 10.0], "share": [0.5, 0.2, 0.2, 0.1]}
)


@pytest.mark.parametrize(
    "rows, keys", [("SOV", "SOV"), ("*OV", "SOV HOV"), ("BUS|WALK", "BUS WALK"), ("auto", "SOV HOV")]
)
def test_the_rows_that_are_added_up(rows, keys):
    out = watched(MODES, SHARES, ["mode"], rows, None)
    assert (out.keys, out.value, out.said) == (tuple((k,) for k in keys.split()), COUNT, f"mode[{rows}]")


def test_rows_with_two_names():
    by = SHARES.with_columns(purpose=pl.Series(["work", "work", "shop", "shop"])).select("purpose", "mode", "count")
    assert watched(MODES, by, ["purpose", "mode"], "work/*", None).keys == (("work", "SOV"), ("work", "HOV"))
    assert watched(MODES, by, ["purpose", "mode"], "work/auto", None).keys == (("work", "SOV"), ("work", "HOV"))
    with pytest.raises(SpecError, match="named by purpose/mode, so give 2"):
        watched(MODES, by, ["purpose", "mode"], "work", None)


def test_a_table_of_one_row_needs_no_rows():
    mean = Panel("miles", "travel", Summary("miles", "stat", table="trips", stat="mean", value="miles"))
    assert watched(mean, pl.DataFrame({"mean": [4.2]}), [], "", None).keys == ((),)
    with pytest.raises(SpecError, match="has 4 rows: say which in brackets"):
        watched(MODES, SHARES, ["mode"], "", None)


@pytest.mark.parametrize(
    "rows, value, says",
    [("CAR", None, "no row CAR.*auto, transit, SOV"), ("SOV", "mean", "no mean; it has count, share")],
)
def test_rows_and_values_that_the_table_lacks(rows, value, says):
    with pytest.raises(SpecError, match=says):
        watched(MODES, SHARES, ["mode"], rows, value)


def test_means_are_not_added_up():
    means = pl.DataFrame({"mode": ["SOV", "HOV"], "mean": [3.0, 4.0]})
    with pytest.raises(SpecError, match="fits 2 rows, and their means can't be added up"):
        watched(MODES, means, ["mode"], "*OV", None)


def test_the_table_and_its_rows_apart():
    assert split_watched("trip_mode[DRIVE*|a/b]") == ("trip_mode", "DRIVE*|a/b")
    assert split_watched("miles") == ("miles", "")
    with pytest.raises(SpecError, match="--until mode"):
        split_watched("mode[a")


# --------------------------------------------------------------------------- the goal
@pytest.mark.parametrize(
    "text, value, goal", [("-5%", COUNT, 950.0), ("+20", COUNT, 1020.0), ("1,100", COUNT, 1100.0), ("12%", SHARE, 0.12)]
)
def test_the_goal(text, value, goal):
    assert wanted(text, value).of(1000.0) == pytest.approx(goal)


@pytest.mark.parametrize(
    "text, says",
    [("5%", r"say \+5% or -5%"), ("-100%", "nothing falls by"), ("+0", "that is the base itself"), ("few", "a number")],
)
def test_a_goal_that_says_too_little(text, says):
    with pytest.raises(SpecError, match=says):
        wanted(text, COUNT)


def test_how_near_is_near_enough():
    fewer, share = wanted("-5%", COUNT), wanted("12%", SHARE)
    assert fewer.within(None, 1000.0, 0.01) == pytest.approx(0.5)  # a hundredth of the way
    assert fewer.within("0.1%", 1000.0, 0.01) == pytest.approx(1.0)  # of the base
    assert share.within("0.5%", 0.1, 0.01) == pytest.approx(0.005)  # points of a share
    with pytest.raises(SpecError, match="above 0"):
        fewer.within("-1", 1000.0, 0.01)


def test_results_in_words():
    assert show(120345.0, COUNT) == "120,345" and show(0.1234, SHARE) == "12.34%"
    assert show(12.0, COUNT) == "12" and show(4.2, "mean") == "4.2"
    assert show_change(950.0, 1000.0, wanted("-5%", COUNT), COUNT) == "-5.00%"
    assert show_change(0.13, 0.1, wanted("13%", SHARE), SHARE) == "+3.00 points"
