"""What stands beside what on the Results screen: core.compare_results.results_screen, and the rows of a panel (core.compare_results.rows)."""

import json
import math
import shutil
import threading
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest

import network_runs
from choicegraph.core.compare_results import network, range_over_runs, results_screen as boards
from choicegraph.core.compare_results.results_screen import Board
from choicegraph.core.compare_results.row_kinds import About
from choicegraph.core.compare_results.rows import MOST, Column, Shown, keys_for, made
from choicegraph.core.result_tables.index import Table
from choicegraph.core.result_tables.index_files import folder_of
from choicegraph.core.result_tables.tables_shown import Panel
from choicegraph.core.tables.summaries import Summary
from choicegraph.errors import SpecError
from dashboard_city import LIMITS, Side, drawn, edit_meta, make, seeds_of, set_modes, shares, study_of, tables_of, tours

LOW = {"households": "income < 60000"}


@pytest.fixture(scope="module")
def two_runs(tmp_path_factory):
    return make(tmp_path_factory.mktemp("board") / "city")


@pytest.fixture()
def city(two_runs, tmp_path):
    return shutil.copytree(two_runs, tmp_path / "city")


def panel(view: dict, name: str) -> dict:
    return next(p for p in view["panels"] + view["heads"] if p["name"] == name)


def rows(view: dict, name: str, part: str = "alternatives") -> dict[str, dict]:
    return {a["label"]: a for a in panel(view, name)[part]}


# --------------------------------------------------------------------------- the numbers
def test_the_shares_and_changes_are_those_that_polars_counts(two_runs):
    """Every mode and every nest, of the tours of households under $60,000."""
    view = Board(two_runs).view("base", ["short_walks"], LOW)
    low = [tours(two_runs / "runs" / name).filter(pl.col("income") < 60000) for name in ("base", "short_walks")]
    was, now = (shares(df, "mode") for df in low)
    assert was != now and "walk" in was
    found = rows(view, "tour_mode")
    assert set(found) == set(was) | set(now)
    for mode, row in found.items():
        assert row["values"] == pytest.approx({"": was.get(mode, 0), "short_walks": now.get(mode, 0)})
        assert row["changes"]["short_walks"]["change"] == pytest.approx(now.get(mode, 0) - was.get(mode, 0))
        said = row["changes"]["short_walks"]
        assert said["low"] <= said["change"] <= said["high"]
        assert said["clear"] == (said["low"] > 0 or said["high"] < 0)
    nests = {"auto": ("drive_alone", "shared_ride"), "pt": ("train", "bus", "ferry"), "walk": ("walk",)}
    for nest, modes in nests.items():
        change = rows(view, "tour_mode", "groups")[nest]["changes"]["short_walks"]["change"]
        assert change == pytest.approx(sum(now.get(m, 0) - was.get(m, 0) for m in modes))
        assert all(found[m]["group"] == nest for m in modes if m in found)
    assert panel(view, "tour_mode")["rows"] == low[0].height and panel(view, "tour_mode")["few"]
    json.dumps(view, allow_nan=False)


def test_the_levels_say_how_many_rows_are_kept_in_the_base_and_in_each_run(two_runs):
    filters = {"tours": "mode == 'walk'", "persons": "age > 30"}
    view = Board(two_runs).view("base", ["short_walks"], filters)
    each = [
        tours(two_runs / "runs" / name).filter(pl.col("mode") == "walk", pl.col("age") > 30).height
        for name in ("base", "short_walks")
    ]
    level = {v["table"]: v for v in view["levels"]}
    assert each[0] != each[1] and level["tours"]["kept"] == each[0]
    assert level["tours"]["values"] == {"": each[0], "short_walks": each[1]}
    assert level["tours"]["changes"]["short_walks"]["change"] == each[1] - each[0]
    assert level["tours"]["filter"] == "mode == 'walk'" and level["tours"]["narrowed_by"] == ["persons"]
    assert level["households"]["kept"] == level["households"]["rows"] == 80 and not level["households"]["narrowed_by"]


def test_heads_are_figures_and_not_the_rows_of_a_level(two_runs):
    view = Board(two_runs).view("base", ["short_walks"], {"persons": "age > 30"})
    assert [p["name"] for p in view["heads"]] == ["tours_each", "oldest"]  # tour_count and people stand in the levels
    assert not {"tour_count", "people"} & {p["name"] for p in view["panels"]}
    of = tours(two_runs / "runs" / "base").filter(pl.col("age") > 30).height
    old = pl.read_parquet(two_runs / "runs" / "base" / "state" / "world" / "entity" / "persons.parquet")
    each = panel(view, "tours_each")
    assert each["alternatives"][0]["values"][""] == pytest.approx(of / old.filter(pl.col("age") > 30).height)
    assert each["narrowed"] and each["not_narrowed_by"] == []
    # one that reads a table itself is everyone's, and says so
    assert not panel(view, "oldest")["narrowed"] and panel(view, "oldest")["not_narrowed_by"] == ["persons"]
    # one that divides says of what it is, whether that is enough, and which filters reach only what it divides
    assert (each["table"], each["rows"], each["few"], each["divided_by"]["not_narrowed_by"]) == ("tours", of, True, [])
    mornings = Board(two_runs).view("base", ["short_walks"], {"persons": "age > 30", "tours": "period == 'AM'"})
    assert panel(mornings, "tours_each")["divided_by"] == {"table": "persons", "not_narrowed_by": ["tours"]}
    # nor does a filter on persons reach the households
    assert panel(view, "cars")["not_narrowed_by"] == ["persons"]


def test_a_filter_that_keeps_nobody_has_no_shares_and_no_changes(two_runs):
    view = Board(two_runs).view("base", ["short_walks"], {"households": "income < 0"})
    json.dumps(view, allow_nan=False)
    for name in ("tour_mode", "household_income"):
        assert all(x is None for a in panel(view, name)["alternatives"] for x in a["values"].values())
        assert panel(view, name)["biggest"] == {} and panel(view, name)["rows"] == 0
    assert panel(view, "tours_each")["alternatives"][0]["values"] == {"": None, "short_walks": None}  # NaN
    assert view["levels"][0]["kept"] == 0


def test_no_run_beside_the_base(two_runs):
    view = Board(two_runs).view("base", [])
    assert view["columns"] == [] and view["command"] is None and view["segment"] is None
    assert rows(view, "tour_mode")["walk"]["changes"] == {}
    was = shares(tours(two_runs / "runs" / "base"), "mode")
    assert rows(view, "tour_mode")["walk"]["values"] == pytest.approx({"": was["walk"]})


# --------------------------------------------------------------------------- which runs
def test_a_run_that_is_not_there_says_why_and_the_others_are_shown(city):
    view = Board(city).view("base", ["nope", "short_walks", "base", "../base"])
    assert [c["name"] for c in view["columns"]] == ["short_walks"]
    assert view["cannot"]["nope"] == "there is no saved run 'nope'" and "../base" in view["cannot"]
    with pytest.raises(SpecError, match="no saved run 'nope'"):
        Board(city).view("nope", ["base"])


def test_a_mistake_in_the_segments_does_not_stop_a_question(city):
    board = Board(city)
    view = board.view("base", ["short_walks"], {"households": "income<60000"})
    assert view["segment"] == "low_income" and view["command"].endswith("--segment low_income")  # however it is spaced
    assert [s["name"] for s in view["segments"]] == ["low_income", "morning"]
    (city / "segments.yaml").write_text("low:\n  households: income < 1 & cars > 0\n")
    view = board.view("base", ["short_walks"])
    assert view["segments"] == [] and len(view["columns"]) == 1
    assert "segments.yaml:2: low: households: write and, not &" in view["warned"]["base"]
    assert board.view("base", ["short_walks"], LOW)["command"] is None  # filters without a name


def test_other_people_are_refused_or_shown_with_a_warning_that_stays(city):
    edit_meta(city / "runs" / "short_walks", sample_rates={"households": 0.2})
    board = Board(city)
    why = "base ran all households and short_walks 20% of households, so the change between them is mostly the sample's"
    view = board.view("base", ["short_walks"])
    assert view["refused"] == {"short_walks": why} and view["columns"] == [] and view["warned"] == {}
    view = board.view("base", ["short_walks"], {}, anyway=["short_walks"])
    assert view["refused"] == {} and view["warned"]["short_walks"].startswith(why)
    assert view["command"] == "choicegraph compare short_walks --base base --models --anyway"
    assert view["columns"][0]["about"] == "20% of households, seed 42"


def test_households_that_any_run_skipped_are_left_out_of_all(city):
    runs = city / "runs"
    shutil.copytree(runs / "short_walks", runs / "third")
    ids = tours(runs / "base").filter(pl.col("mode") == "walk")["household"].unique().sort().to_list()[:2]
    for name, one in zip(("short_walks", "third"), ids, strict=True):
        skipped = pl.DataFrame({"household": [one], "model": ["tour_mode"]}, schema_overrides={"household": pl.Int64})
        skipped.write_parquet(runs / name / "outputs" / "skipped_households.parquet")
    view = Board(city).view("base", ["short_walks", "third"])
    was = shares(tours(runs / "base").filter(~pl.col("household").is_in(ids)), "mode")
    now = shares(tours(runs / "short_walks").filter(~pl.col("household").is_in(ids)), "mode")
    walk = rows(view, "tour_mode")["walk"]["values"]
    assert walk == pytest.approx({"": was["walk"], "short_walks": now.get("walk", 0), "third": now.get("walk", 0)})
    assert "the households that a run skipped are left out of all (1 by short_walks)" in view["warned"]["short_walks"]
    assert view["levels"][0]["kept"] == 78


def test_a_project_edited_between_the_runs_is_said(city):
    run = city / "runs" / "short_walks"
    spec = run / "config" / "packages" / "travel" / "models" / "tour_mode.csv"
    spec.write_text(spec.read_text().replace("-0.35", "-0.3"))
    meta = json.loads((run / "run.json").read_text())
    meta["state"]["reads"]["travel.tour_mode"]["packages/travel/models/tour_mode.csv"] = "another"
    edit_meta(run, state=meta["state"])
    view = Board(city).view("base", ["short_walks"])
    assert view["warned"]["short_walks"] == "the project was edited between the two runs: tour_mode.csv"


def test_a_table_that_only_one_run_has_or_works_out_in_another_way(city):
    """Runs of a project whose summaries were edited between them, and which now has none of these."""
    now = city / "packages" / "travel" / "models" / "summaries.yaml"
    now.write_text(now.read_text().replace("  cars: {from: households, share_of: cars}\n", ""))
    summaries = city / "runs" / "short_walks" / "config" / "packages" / "travel" / "models" / "summaries.yaml"
    text = summaries.read_text().replace(
        "cars: {from: households, share_of: cars}", "cars: {from: persons, stat: count}"
    )
    summaries.write_text(text + "  ages: {from: persons, value: age, bins: [0, 40, .inf]}\n")
    view = Board(city).view("base", ["short_walks"])
    ages = rows(view, "ages")
    assert set(ages) == {"0 to 40", ">40"} and ages["0 to 40"]["changes"] == {}
    assert ages["0 to 40"]["values"][""] is None and 0 < ages["0 to 40"]["values"]["short_walks"] < 1
    assert "it works out cars in another way than base, so it is not beside it" in view["warned"]["short_walks"]
    assert list(rows(view, "cars")["no car"]["values"]) == [""]
    back = Board(city).view("short_walks", ["base"])  # the other way around
    assert rows(back, "ages")["0 to 40"]["values"] == {"": ages["0 to 40"]["values"]["short_walks"]}


def test_runs_already_made_have_the_summaries_that_the_project_has_got_since(city):
    board = Board(city)
    was = rows(board.view("base", ["short_walks"]), "cars")
    assert set(was) == {"no car", "one car", "two cars", "three cars"}
    summaries = city / "packages" / "travel" / "models" / "summaries.yaml"
    text = summaries.read_text()
    changed = text.replace(
        "cars: {from: households, share_of: cars}", "cars: {from: households, share_of: cars, where: cars > 0}"
    )
    summaries.write_text(
        changed
        + "  ages: {from: persons, value: age, bins: [0, 40, .inf]}\n  no_such: {from: persons, share_of: hats}\n"
    )
    for one in (
        board,
        Board(city),
        Board(city, models=False),
    ):  # one that is open, a new one, and what `compare` prints
        view = one.view("base", ["short_walks"])
        ages, cars = rows(view, "ages"), rows(view, "cars")
        assert set(ages) == {"0 to 40", ">40"} and set(ages["0 to 40"]["values"]) == {"", "short_walks"}
        assert set(cars) == {"one car", "two cars", "three cars"} and not view["warned"]
        assert "hats" in view["left_out"]["no_such"]
    people = rows(board.view("base", ["short_walks"], filters={"persons": "age < 40"}), "ages")
    assert people["0 to 40"]["values"][""] == 1
    summaries.write_text("summaries: [")  # being edited by hand: the runs show what they had
    assert rows(board.view("base", ["short_walks"]), "cars") == was
    summaries.write_text(text)
    assert rows(board.view("base", ["short_walks"]), "cars") == was


def test_a_run_that_is_replaced_or_vanishes_while_the_board_is_open(city):
    board, runs = Board(city), city / "runs"
    first = rows(board.view("base", ["short_walks"]), "tour_mode")["walk"]
    assert first["changes"]["short_walks"]["change"] != 0
    shutil.rmtree(runs / "short_walks")
    shutil.copytree(runs / "base", runs / "short_walks")
    edit_meta(runs / "short_walks", key="another")
    again = rows(board.view("base", ["short_walks"]), "tour_mode")["walk"]
    assert again["changes"]["short_walks"]["change"] == 0 and again["values"][""] == first["values"][""]
    shutil.rmtree(runs / "short_walks")
    gone = board.view("base", ["short_walks"])
    assert gone["cannot"] == {"short_walks": "there is no saved run 'short_walks'"} and gone["columns"] == []
    assert "short_walks" not in [r["name"] for r in board.runs()]


def test_an_index_that_is_deleted_or_cut_while_the_board_is_open_is_made_again(city):
    board, folder = Board(city), folder_of(city / "runs" / "base")
    first = board.view("base", ["short_walks"], LOW)
    for spoil in (shutil.rmtree, lambda at: [array.write_bytes(b"") for array in at.glob("*.npy")]):
        spoil(folder)
        board._seen.clear()
        assert board.view("base", ["short_walks"], LOW) == first
        spoil(folder)
        assert board.values("base", "persons", "age", LOW)["high"] and board.rows("base", "persons", LOW)[0]
    assert board.columns("base", "tours")


def test_a_filter_for_what_no_row_has_is_told_and_so_is_a_summary_that_stops(city):
    board = Board(city)
    wrong = {"tours": "mode == 'Walk'"}
    assert board.notes("base", wrong) == ["no tours have mode 'Walk'; did you mean 'walk'?"]
    assert board.view("base", ["short_walks"], wrong)["warned"] == {"base": board.notes("base", wrong)[0]}
    steps = city / "runs" / "base" / "config" / "packages" / "travel" / "steps.py"
    steps.write_text(steps.read_text().replace('/ n if n else float("nan")', "/ n"))
    nobody = {"persons": "age > 30 and age < 20"}
    view = Board(city).view("base", ["short_walks"], nobody)
    assert panel(view, "tours_each")["alternatives"][0]["values"][""] is None  # and not the number of everyone
    assert view["warned"]["base"].startswith(
        "no tours_each: its Python code stops for the rows that the filters keep: "
    )
    assert "division by zero" in Board(city).view("base", [], nobody)["left_out"]["tours_each"]


def test_requests_at_once_have_the_answers_they_have_one_by_one(city, monkeypatch):
    monkeypatch.setattr(boards, "KEPT", 3)  # so that they also make each other's answers go
    ask = [{}, LOW, {"persons": "age > 40"}, {"tours": "period == 'AM'"}]
    alone = [Board(city).view("base", ["short_walks"], f) for f in ask]
    board, found = Board(city), {}

    def one(k: int) -> None:
        found[k] = board.view("base", ["short_walks"], ask[k % len(ask)])

    threads = [threading.Thread(target=one, args=(k,)) for k in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert all(found[k] == alone[k % len(ask)] for k in range(12))
    assert len(board._seen) <= 3


def test_a_page_that_waits_hears_which_run_is_read_and_how_many_there_are(city, monkeypatch):
    board, heard = Board(city), []
    look = board._look
    monkeypatch.setattr(board, "_look", lambda *asked: (heard.append(board.reading()), look(*asked))[1])
    assert board.reading() == (None, 0, 0)
    board.view("base", ["short_walks"])
    assert sorted(run.name for run, _, _ in heard) == ["base", "short_walks"] and board.reading()[0] is None
    assert [(at, of) for _, at, of in heard] == [(1, 2), (2, 2)]
    board.view("base", ["short_walks"])
    assert len(heard) == 2  # both are kept


# --------------------------------------------------------------------------- several seeds
def test_seeds_are_paired_one_with_one(city):
    """Seed k of the run beside seed k of the base, whose tours are changed here so that every pair differs."""
    base, walks = city / "runs" / "base", city / "runs" / "short_walks"
    many = seeds_of(city, "many", dict.fromkeys((42, 43, 44, 45), base))
    less = seeds_of(city, "less", dict.fromkeys((44, 43, 42), walks))
    by_bike = tours(base).filter(pl.col("mode") == "bike")["tour_id"].to_list()
    for n, k in enumerate((42, 43, 44)):
        set_modes(many / f"seed_{k}", dict.fromkeys(by_bike[:n], "train"))
    set_modes(many / "seed_45", dict.fromkeys(by_bike, "train"))  # no run of `less` has this seed
    view = Board(city).view("many", ["less", "short_walks"])
    pairs = [
        [shares(tours(folder / f"seed_{k}"), "mode").get("train", 0) for folder in (many, less)] for k in (42, 43, 44)
    ]
    change = [b - a for a, b in pairs]
    mean = sum(change) / 3
    off = (
        4.303 * math.sqrt(sum((c - mean) ** 2 for c in change) / 2) / math.sqrt(3)
    )  # Student's t with 2 degrees of freedom
    row = rows(view, "tour_mode")["train"]
    assert row["changes"]["less"] == pytest.approx(
        {
            "change": mean,
            "low": mean - off,
            "high": mean + off,
            "clear": mean + off < 0 or mean - off > 0,
            "moved_by": None,
        }
    )
    assert row["values"]["less"] == pytest.approx(sum(b for _, b in pairs) / 3)
    assert row["values"][""] == pytest.approx(sum(a for a, _ in pairs) / 3)  # of the seeds that stand beside a run
    # one run beside several seeds: the base's run of its own seed, and the range that its households give
    walks_change = shares(tours(walks), "mode").get("train", 0) - pairs[0][0]
    assert row["changes"]["short_walks"]["change"] == pytest.approx(walks_change)
    assert row["changes"]["short_walks"]["low"] < walks_change < row["changes"]["short_walks"]["high"]
    assert view["warned"]["less"].startswith("only seeds 42, 43, 44 are in both many and less")
    assert view["warned"]["short_walks"].startswith("only seed 42 is in both")
    assert [(c["kind"], c["n"], c["range"]) for c in view["columns"]] == [
        ("seeds", 3, "its 3 seeds"),
        ("run", 1, "its households"),
    ]


def test_a_row_in_every_seed_is_what_the_screens_number_is_the_mean_of(city):
    walks = city / "runs" / "short_walks"
    many = seeds_of(city, "many", dict.fromkeys((42, 43, 44, 45), city / "runs" / "base"))
    less = seeds_of(city, "less", dict.fromkeys((44, 43, 42), walks))
    by_bike = tours(many / "seed_43").filter(pl.col("mode") == "bike")["tour_id"].to_list()
    set_modes(many / "seed_43", dict.fromkeys(by_bike, "train"))
    board = Board(city)
    row = rows(board.view("many", ["less", "short_walks"]), "tour_mode")["train"]
    got = board.spread("many", ["less", "short_walks"], {}, (), "tour_mode", row["key"])
    was, now = (
        {k: shares(tours(folder / f"seed_{k}"), "mode").get("train", 0) for k in (42, 43, 44)}
        for folder in (many, less)
    )
    points = {p["run"]: p for p in got["columns"]["less"]["points"]}
    assert set(points) == {f"less/seed_{k}" for k in now}
    for k, value in now.items():
        assert points[f"less/seed_{k}"] == pytest.approx(
            {"run": f"less/seed_{k}", "at": k, "value": value, "change": value - was[k]}
        )
    assert sum(p["change"] for p in points.values()) / 3 == pytest.approx(row["changes"]["less"]["change"])
    assert [p["at"] for p in got["base"]] == [42, 43, 44] and all(p["change"] is None for p in got["base"])
    assert row["values"][""] == pytest.approx(sum(p["value"] for p in got["base"]) / 3)
    low, high = row["spans"][""]  # of the mean of the seeds, as that of a change is
    assert low < row["values"][""] < high and {"less", "short_walks"} <= set(row["spans"])


def test_a_base_of_one_run_beside_several_seeds(city):
    seeds_of(city, "less", dict.fromkeys((42, 43), city / "runs" / "short_walks"))
    seeds_of(city, "far", dict.fromkeys((7, 8), city / "runs" / "short_walks"))
    view = Board(city).view("base", ["less", "less/seed_42", "far"])
    one, two = (rows(view, "tour_mode")["walk"]["changes"][n]["change"] for n in ("less", "less/seed_42"))
    assert one == two != 0 and view["columns"][0]["n"] == 1
    assert list(view["refused"]) == ["far"] and "base ran with seed 42 and far with seed 7" in view["refused"]["far"]


# --------------------------------------------------------------------------- columns that are sums of the runs' changes
def test_a_column_may_be_the_changes_of_several_runs_added_up(city):
    """With the range of the sum: from what each lot of households changed in all of them, as in one run."""
    trains = shutil.copytree(city / "runs" / "short_walks", city / "runs" / "trains")
    drivers = tours(trains).filter(pl.col("mode") == "drive_alone")["tour_id"].to_list()
    set_modes(trains, dict.fromkeys(drivers, "train"))
    board, runs = Board(city), ["short_walks", "trains"]
    sums = {
        "walks": {"short_walks": 1.0},
        "none": {"short_walks": 1.0, "trains": 0.0},
        "more": {"short_walks": -1.0, "trains": 1.0},
    }
    for filters in ({}, LOW):
        apart, view = board.view("base", runs, filters), board.look("base", runs, filters, sums=sums).said
        assert [(c["name"], c["range"]) for c in view["columns"]] == [(name, "its households") for name in sums]
        for part in ("alternatives", "groups"):
            for label, row in rows(view, "tour_mode", part).items():
                was = rows(apart, "tour_mode", part)[label]["changes"]
                got = row["changes"]
                assert got["walks"] == pytest.approx(was["short_walks"]) and got["none"] == got["walks"]
                assert got["more"]["change"] == pytest.approx(was["trains"]["change"] - was["short_walks"]["change"])
                assert got["more"]["low"] <= got["more"]["change"] <= got["more"]["high"]
                assert row["values"]["more"] == pytest.approx(row["values"][""] + got["more"]["change"])
        # the two runs are alike but for the tours that were moved, so the sum is surer than either
        train = rows(view, "tour_mode")["train"]["changes"]
        assert train["more"]["clear"] and train["more"]["change"] > 0
        assert [v["changes"]["walks"] for v in view["levels"]] == [v["changes"]["short_walks"] for v in apart["levels"]]
    # beside its own run it is what one run beside the other says, range and all
    beside = rows(board.view("short_walks", ["trains"]), "tour_mode")["train"]["changes"]["trains"]
    of = rows(board.look("base", runs, sums=sums).said, "tour_mode")["train"]["changes"]["more"]
    assert of["change"] == pytest.approx(beside["change"]) and of["low"] == pytest.approx(beside["low"])
    with pytest.raises(SpecError, match="nope: there is no saved run 'nope'"):
        board.look("base", ["short_walks", "nope"], sums={"walks": {"short_walks": 1.0}})


def test_the_days_totals_of_the_roads_and_lines_are_those_of_the_map(city):
    assert Board(city).view("base", ["short_walks"])["network"] == {"short_walks": {}}
    for name, scale, transit in (("base", 1, True), ("short_walks", 1.5, False)):
        network_runs.assigned(city / "runs" / name, scale, transit)
    board = Board(city)
    assert {r["name"]: r["network"] for r in board.runs()} == {"base": ["roads", "transit"], "short_walks": ["roads"]}
    said = board.view("base", ["short_walks"], LOW)["network"]["short_walks"]  # no filter reaches them
    totals = network.side_by_side(board.on_network("base", "short_walks")).totals
    assert said == {"roads": [totals[n]["vehicle_distance"]["all"] for n in ("base", "short_walks")]}
    assert said["roads"][1] == pytest.approx(1.5 * said["roads"][0])


# --------------------------------------------------------------------------- runs that keep no tables, and studies
def test_a_run_whose_state_is_gone_is_shown_for_what_it_kept(city, monkeypatch):
    short = "short_walks"
    run = city / "runs" / short
    have = SimpleNamespace(everyone=tables_of(run, {}), segments={"low": (LOW, tables_of(run, LOW))}, reached={})
    monkeypatch.setattr(boards.results_only_runs, "read", lambda folder: have)
    whole = [Board(city).view("base", ["short_walks"], f) for f in ({}, LOW)]
    edit_meta(run, saved_run=False)
    shutil.rmtree(run / "state")
    board = Board(city)
    for f, before in zip(({}, {"households": "income<60000"}), whole, strict=True):
        now = board.view("base", ["short_walks"], f)
        assert now["panels"] == before["panels"]
        assert all(short not in v["changes"] for v in now["levels"])  # its rows are gone, so the summaries say how many
        n = {v["table"]: v["changes"][short] for v in before["levels"]}
        assert [p["name"] for p in now["heads"]] == ["tour_count", "people", "tours_each", "oldest"]
        assert [p["alternatives"][0]["changes"][short] for p in now["heads"][:2]] == [n["tours"], n["persons"]]
        assert now["heads"][2:] == before["heads"]
    now = board.view("base", ["short_walks"], {"persons": "age > 30"})
    assert now["columns"] == [] and "keeps no tables (save: {state: false})" in now["cannot"]["short_walks"]
    assert rows(now, "tour_mode")["walk"]["values"][""] > 0  # the base is there all the same
    back = board.view("short_walks", ["base"], LOW)
    gone = dict.fromkeys(("could", "map"), "the run keeps no tables")
    assert back["tabs"]["tour_mode"] == {**gone, "shadow": "no run has shadow prices of it"}
    assert back["levels"] == [] and "the rows of each table are not known" in back["warned"]["short_walks"]
    reached = {p["name"]: p["not_narrowed_by"] == [] for p in back["heads"] + back["panels"]}
    assert [name for name, narrowed in reached.items() if not narrowed] == ["oldest"]
    walk = rows(back, "tour_mode")["walk"]
    assert walk["changes"]["base"]["change"] == -rows(whole[1], "tour_mode")["walk"]["changes"][short]["change"] != 0
    assert next(r for r in board.runs() if r["name"] == "short_walks")["filters"] is False
    skipped = pl.DataFrame({"household": [1], "model": ["x"]}, schema_overrides={"household": pl.Int64})
    skipped.write_parquet(city / "runs" / "base" / "outputs" / "skipped_households.parquet")
    assert "can't be shown without the 1 household" in board.view("base", ["short_walks"])["cannot"]["short_walks"]


def test_a_study_stands_in_a_column_for_its_project_and_for_each_scenario(city, monkeypatch):
    runs = city / "runs"
    study_of(city)
    was, now = tables_of(runs / "base", {}), tables_of(runs / "short_walks", {})
    ranges = [
        {
            "tour_mode": pl.DataFrame({"mode": ["walk", "bike"], "low": low, "high": high, "moved_by": ["fuel", None]}),
            "tour_mode/groups": pl.DataFrame({"group": ["auto"], "low": [-0.02], "high": [0.3], "moved_by": ["fares"]}),
        }
        for low, high in (([0.1, 0.0], [0.5, 1.0]), ([-0.4, -0.1], [-0.01, 0.2]))
    ]
    sides = [
        Side("how_sure", None, 2, was, ranges[0], note="2 draws are few"),
        Side("how_sure: short", "short", 100, now, ranges[1]),
    ]
    asked = []

    def of(folder: Path, filters: dict) -> list[Side]:
        asked.append((folder, filters))
        if filters:
            raise SpecError("how_sure has no tables for these filters")
        return sides

    monkeypatch.setattr(boards, "studies", SimpleNamespace(sides=of))
    board = Board(city)
    view = board.view("base", ["how_sure", "short_walks"])
    json.dumps(view, allow_nan=False)
    assert [(c["name"], c["run"], c["scenario"], c["n"]) for c in view["columns"]] == [
        ("how_sure", "how_sure", None, 2),
        ("how_sure: short", "how_sure", "short", 100),
        ("short_walks", "short_walks", "short_walks", 1),
    ]
    a, b = (shares(tours(runs / name), "mode").get("walk", 0) for name in ("base", "short_walks"))
    walk = rows(view, "tour_mode")["walk"]["changes"]
    # the project's own range is of its value, so what the change moves by is that less the base; the scenario's is of the change.
    # it is the same as the base, so nothing changed, wherever its draws lie
    assert walk["how_sure"] == pytest.approx(
        {"change": 0, "low": 0.1 - a, "high": 0.5 - a, "clear": False, "moved_by": "fuel"}
    )
    assert walk["how_sure: short"] == pytest.approx(
        {"change": b - a, "low": -0.4, "high": -0.01, "clear": True, "moved_by": "fuel"}
    )
    nests = rows(view, "tour_mode", "groups")
    assert nests["auto"]["changes"]["how_sure: short"]["moved_by"] == "fares"
    assert nests["walk"]["changes"]["how_sure: short"]["low"] == -0.4  # in no nest, so its own range is the group's
    assert [c["range"] for c in view["columns"]] == [
        "all 2 runs",
        "9 in 10 of its 100 runs",
        "its households",
    ]
    assert view["warned"]["how_sure"] == "2 draws are few"
    assert board.view("base", ["how_sure"], LOW)["cannot"] == {"how_sure": "how_sure has no tables for these filters"}
    assert asked[0] == (runs / "how_sure", {}) and {r["kind"] for r in board.runs()} == {"run", "study"}


@pytest.mark.slow
def test_a_row_in_every_draw_of_a_study_and_what_moves_it(city):
    folder, walks = drawn(city), "limits: short_walks"
    board = Board(city)
    view = board.view("base", ["limits"], LOW)
    low = lambda run: tours(folder / "runs" / run).filter(pl.col("income") < 60000)
    each = {
        name: [shares(low(f"{name}_{k:03d}"), "mode").get("walk", 0) for k in range(len(LIMITS))]
        for name in ("base", "short_walks")
    }
    row = rows(view, "tour_mode")["walk"]
    assert view["studies"] == [range_over_runs.inputs(folder)]
    # the values of the project and of the scenario, each with the range of its draws
    assert row["spans"]["limits"] == pytest.approx([min(each["base"][1:]), max(each["base"][1:])])
    train = rows(view, "tour_mode")["train"]
    assert train["spans"][walks] == [train["values"][walks]] * 2  # its own draws are all the same
    got = board.spread("base", ["limits"], LOW, (), "tour_mode", row["key"])
    own, short = got["columns"]["limits"], got["columns"][walks]
    assert [p["run"] for p in own["points"]] == [f"limits/base_{k:03d}" for k in range(1, 9)]
    assert [p["value"] for p in own["points"]] == pytest.approx(each["base"][1:])
    assert [p["change"] for p in own["points"]] == pytest.approx([v - each["base"][0] for v in each["base"][1:]])
    # a scenario's change is from the project's run with the same draw
    assert [p["change"] for p in short["points"]] == pytest.approx(
        [now - was for now, was in zip(each["short_walks"][1:], each["base"][1:], strict=True)]
    )
    assert [p["change"] for p in short["points"]] != pytest.approx([short["points"][0]["change"]] * 8)
    first, second = own["moved_by"]
    assert (first["input"], first["said"], first["among"]) == ("walk_limit", True, False) and first["effect"] > 0
    assert (second["input"], second["said"]) == ("luck", False) and first["share"] > 0.7
    # the change of the scenario goes the other way, and its value does not move at all
    assert short["moved_by"][0]["effect"] == pytest.approx(-first["effect"])
    assert short["of_value"]["moved_by"] == []
    # the nests of the model, and a panel of one number
    nest = rows(view, "tour_mode", "groups")["walk"]
    lone = board.spread("base", ["limits"], LOW, (), "tour_mode", nest["key"], nest=True)["columns"]["limits"]
    assert lone["points"] == own["points"]
    count = board.spread("base", ["limits"], LOW, (), "tour_count", [])["columns"]["limits"]["points"]
    assert {p["change"] for p in count} == {0}
    for what, why in ((("tour_modes", ["walk"]), "no panel 'tour_modes'"), (("tour_mode", ["fly"]), 'no row \\["fly"')):
        with pytest.raises(SpecError, match=why):
            board.spread("base", ["limits"], LOW, (), *what)


def test_what_a_study_takes_as_uncertain(city):
    folder = drawn(city)
    study = range_over_runs.inputs(folder)
    assert (study["name"], study["description"], study["scenarios"]) == (
        "limits",
        "how far do people walk?",
        ["short_walks"],
    )
    assert {r["name"]: r["scenarios"] for r in Board(city).runs() if not r["study"]} == {
        "base": [],
        "limits": ["short_walks"],  # what the list of runs shows of it before its numbers are there
        "short_walks": [],
    }
    limit, luck = study["inputs"]
    assert limit == pytest.approx(
        {"input": "walk_limit", "says": "9, from 4 to 12", "low": 4 / 9 - 1, "high": 12 / 9 - 1}
    )
    assert luck == {"input": "luck", "says": "0, from 0 to 1", "low": None, "high": None}  # no percent of 0
    (folder / "inputs.csv").unlink()  # nothing is drawn yet
    assert range_over_runs.inputs(folder)["inputs"][0]["low"] is None


def test_a_study_has_a_base_of_its_own(city, monkeypatch):
    """Its first run is the project as it is, and keeps its tables, so a project with nothing but a study can be looked at."""
    folder = study_of(city)
    shutil.rmtree(city / "runs" / "base")
    monkeypatch.setattr(
        boards,
        "studies",
        SimpleNamespace(
            sides=lambda f, asked: [Side("how_sure", None, 2, tables_of(folder / "runs" / "base_000", asked))]
        ),
    )
    board = Board(city)
    assert [(r["name"], r["study"], r["kind"]) for r in board.runs()] == [
        ("how_sure", None, "study"),
        ("how_sure/base_000", "how_sure", "run"),
        ("short_walks", None, "run"),
    ]
    view = board.view("how_sure/base_000", ["how_sure", "short_walks"], LOW)
    assert [c["name"] for c in view["columns"]] == ["how_sure", "short_walks"]
    assert view["command"].startswith("choicegraph compare how_sure,short_walks --base how_sure/base_000")
    with pytest.raises(
        SpecError, match="how_sure is a study, which can't be the base: .*how_sure/base_000, its run of"
    ):
        board.view("how_sure", ["short_walks"])
    shutil.rmtree(folder / "runs" / "base_000" / "state" / "world")  # a study that kept no tables has no base to give
    assert [r["name"] for r in Board(city).runs()] == ["how_sure", "short_walks"]


# --------------------------------------------------------------------------- the rows of a panel, from hand-made frames
def _shown(summary: Summary, base: list, columns: list, about: About, **panel: object) -> Shown:
    p = Panel(summary.name, "travel", summary, **panel)  # type: ignore[arg-type]
    tables = [*base, *(t for c in columns for pair in c.pairs for t in pair if t is not None)]
    return Shown(p, about, keys_for(p, tables), base, columns)


@pytest.fixture(scope="module")
def about(two_runs):
    from choicegraph.core.project import Project

    return About.of(Project.load(two_runs / "runs" / "base").declarations)


def _counts(keys: dict, count: list) -> Table:
    total = sum(count)
    return Table(pl.DataFrame({**keys, "count": count, "share": [c / total if total else None for c in count]}), total)


def test_the_labels_of_codes_bins_and_values_that_are_no_text(about):
    def labels(summary: Summary, frame: Table) -> list[str]:
        found = made(_shown(summary, [frame], [], about))
        return [a["label"] for a in found["alternatives"]]

    cars = Summary("cars", "share_of", table="households", share_of="cars")
    assert labels(cars, _counts({"cars": [2, 0, None, 1]}, [1.0, 2.0, 3.0, 4.0])) == [
        "no car",
        "one car",
        "two cars",
        "none",
    ]
    flag = Summary("licensed", "share_of", table="persons", share_of="has_licence")
    assert labels(flag, _counts({"has_licence": [True, None, False]}, [1.0, 2.0, 3.0])) == ["no", "yes", "none"]
    inf = float("inf")
    bins = Summary("ages", "bins", table="persons", value="age", bins=(0.0, 2.5, 5.0, inf), by=("worker",))
    frame = _counts({"worker": [True, True, False], "lo": [5.0, 0.0, 2.5], "hi": [inf, 2.5, 5.0]}, [1.0, 2.0, 1.0])
    assert labels(bins, frame) == ["no, 2.5 to 5", "yes, 0 to 2.5", "yes, >5"]
    json.dumps(made(_shown(bins, [frame], [], about)), allow_nan=False)


def test_a_row_that_a_run_lacks_is_zero_for_a_count_and_empty_for_a_mean(about):
    modes = Summary("modes", "share_of", table="tours", share_of="period")
    beside = Column("b", [(_counts({"period": ["AM"]}, [4.0]), _counts({"period": ["AM", "IP"]}, [1.0, 3.0]))])
    found = made(_shown(modes, [beside.pairs[0][0]], [beside], about))
    late = found["alternatives"][1]
    assert late["values"] == {"": 0, "b": 0.75} and late["changes"]["b"]["change"] == 0.75
    ages = Summary("ages", "stat", table="persons", stat="mean", value="age", by=("worker",))
    one, two = (
        Table(pl.DataFrame({"worker": w, "mean": m}), 5) for w, m in (([True], [40.0]), ([True, False], [41.0, 9.0]))
    )
    found = made(_shown(ages, [one], [Column("b", [(one, two)])], about))
    assert [a["changes"]["b"]["change"] for a in found["alternatives"]] == [None, 1.0]
    assert found["alternatives"][0]["values"] == {"": None, "b": 9.0}


def test_no_values_and_not_a_number_are_none(about):
    ages = Summary("ages", "stat", table="persons", stat="mean", value="age", by=("worker",))
    odd = Table(
        pl.DataFrame({"worker": [True, False], "mean": [float("nan"), None]}, schema_overrides={"mean": pl.Float64}), 2
    )
    well = Table(pl.DataFrame({"worker": [True, False], "mean": [1.0, float("inf")]}), 2)
    found = made(_shown(ages, [odd], [Column("b", [(odd, well)])], about))
    assert [a["values"] for a in found["alternatives"]] == [{"": None, "b": None}, {"": None, "b": 1.0}]
    assert all(
        a["changes"]["b"] == {"change": None, "low": None, "high": None, "clear": False, "moved_by": None}
        for a in found["alternatives"]
    )


def test_the_most_changed_of_many_rows_are_given_and_the_biggest_clear_change(about):
    zones = Summary("by_zone", "stat", table="tours", stat="count", by=("dest_zone",))
    n = 100
    base = [Table(pl.DataFrame({"dest_zone": range(n), "count": [10.0] * n}), 1000) for _ in range(3)]

    def seed(k: int) -> Table:
        # zone 7 goes up by 5 in every seed, and zone 9 by 30 more or less at random
        now = [10.0 + (z % 5) / 10 for z in range(n)]
        now[7], now[9] = 15.0 + k / 100, 10.0 + (60.0, -30.0, 60.0)[k]
        return Table(pl.DataFrame({"dest_zone": range(n), "count": now}), 1000)

    column = Column("b", [(b, seed(k)) for k, b in enumerate(base)])
    found = made(_shown(zones, base, [column], about))
    assert len(found["alternatives"]) == MOST and found["more"] == n - MOST
    assert {"7", "9"} <= {a["label"] for a in found["alternatives"]}
    assert not {a["label"] for a in found["alternatives"]} & {"0", "5"} and found["biggest"]["b"]["label"] == "7"
    assert found["biggest"]["b"]["change"] == pytest.approx(5.01) and found["biggest"]["b"]["clear"]
    nine = next(a for a in found["alternatives"] if a["label"] == "9")
    assert nine["changes"]["b"]["change"] == pytest.approx(30) and not nine["changes"]["b"]["clear"]


def test_the_biggest_change_may_be_of_a_nest_and_need_not_be_clear(about):
    modes = Summary("modes", "share_of", table="tours", share_of="mode")
    was, now = (_counts({"mode": ["bus", "train", "walk"]}, count) for count in ([1.0, 1.0, 8.0], [2.0, 3.0, 5.0]))
    nests = {"bus": "pt", "train": "pt"}
    found = made(_shown(modes, [was], [Column("b", [(was, now)])], about, step="mode", groups=nests))
    assert found["biggest"]["b"] == {
        "key": ["pt"],
        "label": "pt",
        "change": pytest.approx(0.3),
        "clear": False,
        "nest": True,
    }
    # a swap inside a nest is one too; and a clear change comes before a larger one that may be chance
    swap = _counts({"mode": ["bus", "train", "walk"]}, [2.0, 0.0, 8.0])
    found = made(_shown(modes, [was], [Column("b", [(was, swap)])], about, step="mode", groups=nests))
    assert found["biggest"]["b"]["label"] == "bus" and not found["biggest"]["b"]["nest"]
    ranges = pl.DataFrame({"mode": ["walk", "train"], "low": [-0.4, 0.1], "high": [0.1, 0.3], "moved_by": ["x", "y"]})
    found = made(_shown(modes, [was], [Column("b", [(was, now)], ranges, None, True)], about))
    assert found["biggest"]["b"]["label"] == "train" and found["biggest"]["b"]["clear"]
    same = made(_shown(modes, [was], [Column("b", [(was, was)])], about))
    assert same["biggest"] == {}
    # a study's project as it is does not change, and its draws do: how far they go
    found = made(_shown(modes, [was], [Column("b", [(was, was)], ranges, None, True)], about))
    assert (found["biggest"]["b"]["label"], found["biggest"]["b"]["change"]) == ("walk", -0.4)


def test_bins_stay_in_order_however_many_they_are(about):
    far = Summary("far", "bins", table="persons", value="age", bins=tuple(float(k) for k in range(101)))
    table = _counts({"lo": [float(k) for k in range(100)], "hi": [k + 1.0 for k in range(100)]}, list(range(100)))
    found = made(_shown(far, [table], [], about))
    assert len(found["alternatives"]) == MOST and found["more"] == 100 - MOST
    assert [a["key"][0] for a in found["alternatives"]] == list(range(100 - MOST, 100))


def test_what_the_rows_of_a_panel_are(about):
    """Zones, and those who have none; whole things; hours of the day, or not."""
    zones = Summary("zones", "stat", table="tours", stat="count", by=("dest_zone",))
    found = made(_shown(zones, [Table(pl.DataFrame({"dest_zone": [3, -1], "count": [2, 1]}), 3)], [], about))
    assert found["by_zone"] and found["whole"] and [a["label"] for a in found["alternatives"]] == ["no work zone", "3"]
    ranks = Summary("deciles", "python", function="steps.deciles")
    for n, many in ((10, False), (30, True)):  # a few rows by number may be the size of a household
        table = Table(pl.DataFrame({"rank": range(n), "miles": [0.5] * n}), None)
        assert made(_shown(ranks, [table], [], about))["by_zone"] is many
    hours = Summary("hours", "share_of", table="tours", share_of="depart", by=("mode",))
    frame = _counts({"mode": ["bus", "bus"], "depart": [7, 24]}, [1.0, 3.0])
    assert made(_shown(hours, [frame], [], about))["clock"] == {}  # no schedule says what its periods are
    found = made(_shown(hours, [frame], [], replace(about, clock=True)))
    assert found["clock"] == {1: {7: 7.0, 24: 24.0}} and not found["by_zone"] and not found["whole"]  # a share


def test_several_groups_of_shares_are_added_up_by_nest_in_each(about):
    summary = Summary("mode", "share_of", table="tours", share_of="mode", by=("purpose",))
    frame = _counts(
        {"purpose": ["shop", "work", "work", "work"], "mode": ["bus", "bus", "train", "walk"]}, [1.0, 2.0, 3.0, 4.0]
    )
    found = made(_shown(summary, [frame], [], about, step="mode", groups={"bus": "pt", "train": "pt"}))
    groups = {g["label"]: g["values"][""] for g in found["groups"]}
    assert groups == pytest.approx({"shop, pt": 0.1, "work, pt": 0.5, "work, walk": 0.4})
