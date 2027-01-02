"""What people could choose beside what they chose (core.result_tables.choice_sets, core.compare_results.could_choose): the shares are those that polars
counts from the run's tables and skims, by the rules of the spec."""

import math
import shutil
from pathlib import Path

import numpy as np
import polars as pl
import pytest

import day_project
from choicegraph.cli import main
from choicegraph.core.compare_results.results_screen import Board
from choicegraph.core.project import Project
from choicegraph.core.result_tables import choice_sets
from choicegraph.core.result_tables.choice_sets import Group, grouped
from choicegraph.errors import SpecError
from choicegraph.spec import parse_spec
from citydata import copy_city
from dashboard_city import OPT, edit_meta, make, seeds_of, tours

CARS = ("households", "cars")


@pytest.fixture(scope="module")
def city(tmp_path_factory) -> Path:
    return make(tmp_path_factory.mktemp("sets") / "city")


@pytest.fixture(scope="module")
def board(city) -> Board:
    return Board(city)


@pytest.fixture(scope="module")
def day(tmp_path_factory) -> Path:
    return day_project.run(day_project.make(tmp_path_factory.mktemp("sets_of_a_day") / "project"))


def had(city: Path, name: str, limit: float) -> pl.DataFrame:
    """The run's tours, and by the rules of tour_mode.yaml whether each could drive alone, walk or cycle."""
    run = city / "runs" / name
    zones = pl.concat([tours(run)["home_zone"], tours(run)["work_zone"]])
    assert zones.null_count() == 0
    skims = Project.load(run).world.current_skims()
    df = tours(run)
    far = skims.lookup("dist", *(df[c].to_numpy() for c in ("home_zone", "work_zone", "period")))
    return df.with_columns(
        drive_alone=(pl.col("age") >= 17) & pl.col("has_licence").cast(pl.Boolean) & (pl.col("cars") > 0),
        walk=pl.Series(far <= limit),
        bike=pl.Series(far <= 12),
    )


def of(answer: dict, name: str, part: str = "options") -> dict:
    return next(o for o in answer[part] if o["value"] == name)


# --------------------------------------------------------------------------- the shares
@pytest.mark.parametrize(
    ("name", "limit", "filters"),
    [("base", 9, {}), ("short_walks", 0.5, {"persons": "age > 30", "tours": "period == 'AM'"})],
)
def test_the_shares_are_those_that_the_rules_of_the_spec_give(city, board, name, limit, filters):
    df, got = had(city, name, limit), board.could(name, "tour_mode", filters, CARS)
    if filters:
        df = df.filter(pl.col("age") > 30, pl.col("period") == "AM")
    values = [g["value"] for g in got["groups"][1:]]
    assert got["why"] == "" and got["notes"] == [] and values == [0, 1, 2, 3] and got["homes"] == [80, 80]
    assert got["groups"][2]["label"] == "one car"  # by the codes of entities.yaml
    for k, rows in enumerate([df, *(df.filter(pl.col("cars") == value) for value in values)]):
        assert got["groups"][k]["rows"] == rows.height > 0
        for mode in ("drive_alone", "walk", "bike"):
            could, its = rows.filter(mode), of(got, mode)
            both = could.filter(pl.col("mode") == mode).height
            assert its["available"][k] == pytest.approx(could.height / rows.height, abs=1e-4)
            assert its["chosen"][k] == pytest.approx((rows["mode"] == mode).sum() / rows.height, abs=1e-4)
            assert its["took"][k] == (pytest.approx(both / could.height, abs=1e-4) if could.height else None)


def test_a_nest_is_there_for_who_has_any_of_its_options(board):
    got = board.could("base", "tour_mode")
    auto, pt = (of(got, name, "nests") for name in ("auto", "pt"))
    assert [got["options"][k]["value"] for k in pt["holds"]] == ["train", "bus", "ferry"]
    assert auto["available"][0] == 1 > of(got, "drive_alone")["available"][0]
    assert pt["chosen"][0] == pytest.approx(sum(got["options"][k]["chosen"][0] for k in pt["holds"]), abs=1e-4)


def test_an_option_counts_from_the_chance_that_is_asked_for(city, board):
    chances = Project.load(city / "runs" / "base").model("tour_mode").probabilities()
    for least in choice_sets.LEASTS:
        got = board.could("base", "tour_mode", likely=least)
        enough = chances.filter(pl.col("prob") >= least / 100).group_by("alternative").len()
        expected = dict(enough.iter_rows())
        for option in got["options"]:
            assert option["available"][0] == pytest.approx(expected.get(option["value"], 0) / 79, abs=1e-4)
    five = board.could("base", "tour_mode", likely=5)
    assert of(five, "ferry")["available"][0] < of(board.could("base", "tour_mode"), "ferry")["available"][0]
    with pytest.raises(SpecError, match="one of 1, 5, 10, 20"):
        board.could("base", "tour_mode", likely=7)


def test_a_schedule_is_by_the_hour_it_starts(day):
    """Each start is there while any window with it is: the hours that the tours before it left free."""
    board = Board(day.parent.parent)
    got = board.could("base", "tour_scheduling", by=("tours", "tour_num"))
    starts = [o["value"] for o in got["options"]]
    assert got["clock"] and starts == sorted(set(starts)) and got["why"] == ""
    first, second = ([o["available"][k] for o in got["options"]] for k in (1, 2))
    assert min(second) < min(first)  # an hour goes with the first tour
    assert sum(o["chosen"][0] for o in got["options"]) == pytest.approx(1, abs=1e-3)


LIKE_ANOTHER = {  # models of a kind that another model of the starter has too, and that is asked
    "mandatory_tour_scheduling_school",
    "joint_tour_scheduling",
    "non_mandatory_tour_scheduling",
    "atwork_subtour_scheduling",
    "school_escorting_inbound",
    "school_escorting_outbound_cond",
    "joint_tour_frequency",
    "joint_tour_composition",
    "non_mandatory_tour_frequency",
    "atwork_subtour_frequency",
    "atwork_subtour_mode_choice",
}


@pytest.mark.slow  # runs the whole MTC starter
def test_models_of_every_kind_give_what_the_run_chose(starter_run):
    """The models of the MTC starter: those of people who choose together, in rounds, one row several times, or from a table."""
    board = Board(starter_run)
    [run] = [r["name"] for r in board.runs()]
    log, told = Project.load(starter_run / "runs" / run).log, {}
    for panel, why in board.could(run)["panels"].items():
        if not why and panel not in LIKE_ANOTHER:
            got = board.could(run, panel)
            told[panel] = got["why"]
            if not got["why"]:
                rows = log.choices(panel).unique("key", keep="last").height
                gone = sum(
                    int(note.split()[0].replace(",", "")) for note in got["notes"] if "are not available" in note
                )
                assert got["groups"][0]["rows"] == rows, panel
                assert sum(o["chosen"][0] for o in got["options"]) == pytest.approx(1, abs=1e-3), panel
                assert gone <= 0.02 * rows, (panel, got["notes"])
    assert {"cdap", "tour_mode_choice", "mandatory_tour_scheduling_work", "trip_scheduling", "stop_frequency"} <= set(
        told
    )
    assert not any(told.values()), told  # the screen has a tab for each of these, so it must have something to show


# --------------------------------------------------------------------------- the groups
def test_the_groups_are_of_what_the_options_differ_by_most(board):
    got = board.could("base")
    assert got["panel"] == "tour_mode" and got["by"] == {"table": "persons", "column": "has_licence", "unit": ""}
    assert [g.get("value") for g in got["groups"]] == [None, False, True]
    assert of(got, "drive_alone")["available"][1] == 0
    tables = list(dict.fromkeys(c["table"] for c in got["can_by"]))
    assert tables == ["tours", "persons", "households"]


def test_a_model_with_many_rules_comes_before_one_with_many_options():
    def model(rules: dict[str, str]):
        spec = {"model": "m", "unit": "tours", "alternatives": list(rules), "coefficients": "m.csv"}
        return parse_spec({**spec, "utilities": ["p.asc[alt]"], "availability": rules})

    stops = model({f"stops_{n}": "chooser.alone" for n in range(9)})
    modes = model({"car": "chooser.cars > 0", "bike": "chooser.bikes > 0", "walk": "chooser.km < 3"})
    assert choice_sets.telling({"stops": stops, "modes": modes}) == "modes"


def test_everyone_stands_alone_where_all_can_choose_the_same(day):
    got = Board(day.parent.parent).could("base", "tour_mode_choice")
    assert got["by"] is None and len(got["groups"]) == 1 and {o["available"][0] for o in got["options"]} == {1.0}


def test_few_values_are_a_group_each_and_an_empty_one_is_its_own():
    groups, at = grouped(pl.Series("v", [2, None, 0, 2]))
    assert groups == [Group(0), Group(2), Group(empty=True)] and at.tolist() == [1, 2, 0, 1]


def test_many_numbers_fall_in_bands_with_round_ends():
    ages = pl.Series("v", list(range(90)))
    groups, at = grouped(ages)
    ends = [g.high for g in groups[:-1]]
    assert ends == [20, 40, 55, 70] or all(end % 5 == 0 for end in ends)
    assert [g.low for g in groups] == [None, *ends] and all(g.whole for g in groups)
    for g, mine in ((g, ages.filter(pl.Series(at == k))) for k, g in enumerate(groups)):
        assert (g.low is None or mine.min() >= g.low) and (g.high is None or mine.max() < g.high)
    miles = grouped(pl.Series("v", np.linspace(0, 1, 500)))[0]
    assert len(miles) == choice_sets.BANDS and not miles[0].whole
    groups, at = grouped(pl.Series("v", [*map(float, range(40)), *[math.inf] * 20]))
    assert groups[-1].high is None and (at[-20:] == len(groups) - 1).all()


def test_of_many_names_the_most_common_are_a_group_each():
    names = pl.Series("v", [name for k, name in enumerate("abcdefghijk") for _ in range(20 - k)])
    groups, at = grouped(names)
    assert [g.value for g in groups] == [*"abcdefg", None] and groups[-1].others == 4
    assert (at == 7).sum() == sum(20 - k for k in range(7, 11))
    codes = pl.Series("v", [code for code in range(12) for _ in range(20 - code)])  # numbers that stand for names
    groups, _ = grouped(codes, dict.fromkeys(range(12), "a name"))
    assert [g.value for g in groups] == [*range(7), None] and groups[-1].others == 5


def test_one_number_for_nearly_all_is_a_group_of_its_own():
    groups, at = grouped(pl.Series("v", [0.0] * 1000 + [k + 0.5 for k in range(1, 30)]))
    assert groups == [Group(0.0), Group(low=1.5)] and np.bincount(at).tolist() == [1000, 29]
    groups, at = grouped(pl.Series("v", [*range(-9, 0), *[0] * 1000, *range(1, 10)]))
    assert groups == [Group(high=0.0, whole=True), Group(0), Group(low=1.0, whole=True)]
    assert np.bincount(at).tolist() == [9, 1000, 9]


def test_options_come_before_nests_where_there_is_no_room_for_both(city, monkeypatch):
    monkeypatch.setattr(choice_sets, "MOST", 7)
    got = Board(city).could("base", "tour_mode")
    assert len(got["options"]) == 7 and got["nests"] == []
    monkeypatch.setattr(choice_sets, "MOST", 6)
    assert (
        Board(city).could("base", "tour_mode")["panels"]["tour_mode"]
        == "it has 7 options, and at most 6 are shown here"
    )


def test_each_panel_says_whether_it_has_choice_sets_a_map_and_shadow_prices(city, day):
    tabs = Board(city).view("base", [], {})["tabs"]
    none = "no run has shadow prices of it"
    assert tabs["tour_mode"] == {"could": "", "map": "", "shadow": none}
    assert tabs["tour_periods"] == {"could": "it is a summary, and no model", "map": "", "shadow": none}
    board = Board(day.parents[1])
    whys = {name: t["could"] for name, t in board.view(day.name, [], {})["tabs"].items()}
    offered = [name for name, why in whys.items() if not why]
    assert "tour_scheduling" in offered
    for name in offered:
        assert not board.could(day.name, name)["why"], name


def test_a_run_whose_index_is_gone_is_opened_again(city, tmp_path):
    copy = shutil.copytree(city, tmp_path / "city")
    board = Board(copy)
    was = board.could("base", "tour_mode")
    shutil.rmtree(copy / "runs" / "base" / "state" / "dashboard")
    assert board.could("base", "tour_mode", by=CARS)["why"] == ""
    assert board.could("base", "tour_mode")["options"] == was["options"]


def test_a_chunk_of_choosers_at_a_time_gives_the_same(city, monkeypatch):
    from choicegraph.core.steps.call_model import ModelCall

    was = Board(city).could("base", "tour_mode")
    asked: list[int] = []
    monkeypatch.setattr(ModelCall, "_pieces", lambda self, rows: asked.append(1) or rows.partition_by("tour_id")[::-1])
    assert Board(city).could("base", "tour_mode") == was and asked


# --------------------------------------------------------------------------- a run with more households, and what can't be told
def test_of_a_large_run_some_households_are_read(city, monkeypatch):
    monkeypatch.setattr(choice_sets, "HOMES", 30)
    got = Board(city).could("base", "tour_mode", by=CARS)
    assert got["homes"] == [30, 80] and 0 < got["groups"][0]["rows"] < 60
    keys = np.sort(tours(city / "runs" / "base")["household"].unique().to_numpy())
    assert len(keys) > 30


def test_of_several_seeds_the_first_is_shown(city, tmp_path):
    copy = shutil.copytree(city, tmp_path / "city")
    seeds_of(copy, "luck", {1: copy / "runs" / "short_walks", 2: copy / "runs" / "base"})
    board = Board(copy)
    assert board.could("luck", "tour_mode")["options"] == board.could("short_walks", "tour_mode")["options"]


def test_why_it_cannot_be_told(city, day, tmp_path):
    board = Board(city)
    with pytest.raises(SpecError, match="there is no decision 'fly'"):
        board.could("base", "fly")
    with pytest.raises(SpecError, match="can be grouped by their own columns"):
        board.could("base", "tour_mode", by=("trips", "purpose"))
    assert "no column 'height'" in board.could("base", "tour_mode", by=("persons", "height"))["why"]
    copy = shutil.copytree(city, tmp_path / "city")
    edit_meta(copy / "runs" / "base", saved_run=False)
    with pytest.raises(SpecError, match="save.state=true"):
        Board(copy).could("base")


def test_a_fractional_run_says_why_not(tmp_path):
    copy = copy_city(tmp_path / "city")
    assert main(["run", str(copy), "--mode", "fractional", "--name", "shares", *OPT]) == 0
    with pytest.raises(SpecError, match="fractional run"):
        Board(copy).could("shares")


def test_what_a_later_step_changed_is_said(city, tmp_path):
    """Tours whose drivers have no licence any more: their choice is not among what they have now."""
    copy = shutil.copytree(city, tmp_path / "city")
    path = copy / "runs" / "base" / "state" / "world" / "entity" / "persons.parquet"
    df = pl.read_parquet(path)
    df.with_columns(pl.lit(0).cast(df["has_licence"].dtype).alias("has_licence")).write_parquet(path)
    edit_meta(copy / "runs" / "base", key="another")
    notes = Board(copy).could("base", "tour_mode")["notes"]
    assert any("are not available when they are worked out again" in note for note in notes)
