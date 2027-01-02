"""Runs that each stand beside the run of the scenario that they start from, as a policy in 2050 beside 2050 does, on one screen
(core.compare_results.results_screen, `bases`), and what is said of runs that have other households (core.saved.compare_two_runs)."""

import shutil

import pytest

from choicegraph.core.compare_results.results_screen import Board
from choicegraph.core.saved.compare_two_runs import other_households, said_of_households, same_households
from choicegraph.core.saved.results import Results
from choicegraph.errors import SpecError
from dashboard_city import drawn, edit_meta, make, seeds_of, shares, study_of, tours, years

POLICY, OWN = "2050_walks", {"2050_walks": "2050"}
TOTALS = "Totals hold that difference; shares and numbers per household or person do not"


@pytest.fixture(scope="module")
def four(tmp_path_factory):
    return years(make(tmp_path_factory.mktemp("bases") / "city"))


@pytest.fixture()
def city(four, tmp_path):
    return shutil.copytree(four, tmp_path / "city")


def numbers(view: dict, run: str) -> dict[tuple, float]:
    """What every row of the screen says of a run, where it has a value: (panel, row, "value" or one of its change) -> number."""
    out = {}
    for panel in view["levels"] + view["panels"] + view["heads"]:
        rows = [panel] if "values" in panel else panel["groups"] + panel["alternatives"]
        for row in rows:
            its = {"value": row["values"].get(run), **(row["changes"].get(run) or {})}
            if its["value"]:
                at = panel.get("name", panel["table"]), row.get("label", "")
                out |= {(*at, k): v for k, v in its.items() if isinstance(v, float | int)}
    return out


def test_a_change_is_the_one_from_the_run_that_it_stands_beside(four):
    """The four runs on one screen have the numbers that each pair has on its own."""
    board = Board(four)
    view = board.view("base", ["2050", POLICY, "short_walks"], bases=OWN)
    assert {c["name"]: c["beside"] for c in view["columns"]} == {"2050": "base", POLICY: "2050", "short_walks": "base"}
    for run, base in (("2050", "base"), (POLICY, "2050"), ("short_walks", "base")):
        alone = numbers(board.view(base, [run]), run)
        assert numbers(view, run) == pytest.approx(alone) and any(v for (*_, k), v in alone.items() if k == "change")
    beside_base = numbers(board.view("base", [POLICY]), POLICY)
    assert numbers(view, POLICY) != pytest.approx(beside_base)


def test_a_run_that_is_no_column_lends_its_values(four):
    board = Board(four)
    view = board.view("base", [POLICY, "short_walks"], bases=OWN)
    assert [c["name"] for c in view["columns"]] == [POLICY, "short_walks"]
    alone = numbers(board.view("base", ["2050"]), "2050")
    assert numbers(view, "2050") == pytest.approx({at: v for at, v in alone.items() if at[-1] == "value"})


def test_other_households_are_said_once_for_each_run_that_they_are_beside(four):
    view = lambda runs, bases=None: Board(four).view("base", runs, bases=bases)["other_households"]
    more = "120 instead of 80"
    assert view(["2050", POLICY, "short_walks"], OWN) == {
        "runs": ["2050"],
        "says": f"2050 has other households than base, {more}. {TOTALS}",
    }
    assert view(["2050", POLICY]) == {
        "runs": ["2050", POLICY],
        "says": f"2050 and {POLICY} have other households than base, {more}. {TOTALS}",
    }
    assert view(["short_walks"]) == {"runs": [], "says": ""}
    assert Board(four).households("2050", "base").startswith("base has other households than 2050, 80 instead of 120.")
    assert Board(four).households("2050", POLICY) == ""


def test_as_many_households_may_be_others(city):
    """Those of a scenario that names its own file of them: there are as many, and yet the same number is another household."""
    runs = city / "runs"
    base, other = Results.of(runs / "base", "a test"), Results.of(runs / "short_walks", "a test")
    assert not other_households(base, other) and said_of_households([]) == ""
    kept = other.folder / "config" / "scenarios" / "short_walks.yaml"
    kept.write_text("constants: {walk_limit: 0.5}\ninputs: {households: households_2050.csv}\n")
    for run, digest in ((base, "a"), (other, "b")):
        state = run.meta["state"]
        edit_meta(run.folder, state={**state, "project": {**state["project"], "inputs: households": digest}})
    base, other = Results.of(runs / "base", "a test"), Results.of(runs / "short_walks", "a test")
    assert other_households(base, other)
    assert said_of_households([(base, other)]) == "short_walks has other households than base, 80 in both"
    assert same_households(other) is None and same_households(Results.of(runs / POLICY, "a test")) == "2050"


def test_the_command_says_which_run_each_stands_beside(four):
    command = lambda runs, bases=None, **more: Board(four).view("base", runs, bases=bases, **more)["command"]
    every = ["2050", POLICY, "short_walks"]
    assert command(every, OWN) == f"choicegraph compare 2050,{POLICY},short_walks"  # which picks the same by itself
    assert command(every) == f"choicegraph compare 2050,{POLICY},short_walks --base base"
    assert command([POLICY]) == f"choicegraph compare {POLICY} --base base --models"
    # one that it would not pick: a line for each run that others stand beside
    assert command(every, {**OWN, "short_walks": POLICY}).splitlines() == [
        "choicegraph compare 2050 --base base --models",
        f"choicegraph compare {POLICY} --base 2050 --models",
        f"choicegraph compare short_walks --base {POLICY} --models",
    ]
    assert command(every, OWN, filters={"households": "income < 60000"}).endswith("short_walks --segment low_income")


def test_who_gains_is_told_only_of_the_same_people(four):
    """The city has no model that says what a dollar is, which is asked after the people."""
    gains = lambda run, bases=None: Board(four).gains("base", ["2050", POLICY], run=run, bases=bases)
    why = "this follows each person from one run to the other, and {} has other households than base"
    assert gains("2050") == {"run": "2050", "base": "base", "why": why.format("2050")}
    parent = ": put it beside 2050, the scenario that it starts from"
    assert gains(POLICY)["why"] == why.format(POLICY) + parent
    its = gains(POLICY, OWN)
    assert its["base"] == "2050" and "households" not in its["why"] and "what a dollar" in its["why"]


def test_a_map_is_of_the_run_that_it_stands_beside_and_needs_the_same_zones(city, monkeypatch):
    on_map = lambda run, bases=None: Board(city).where("base", ["2050", POLICY], run=run, bases=bases)
    its = on_map(POLICY, OWN)
    assert its["base"] == "2050" and its["total"] == Board(city).where("2050", [POLICY], run=POLICY)["total"]
    assert its["total"] != on_map(POLICY)["total"]
    of = "choicegraph.core.compare_results.where_it_changed.zones"
    monkeypatch.setattr(of, lambda index: frozenset({1, 2, 3} if index._folder.name == "base" else {1, 2}))
    its, why = on_map("2050"), "2050 has other zones than base, so there is nothing to compare zone by zone"
    assert (its["base"], its["why"], set(its["panels"].values())) == ("base", why, {why})
    assert not on_map(POLICY, OWN)["why"]


def test_a_run_of_seeds_stands_beside_the_seeds_that_it_starts_from(city):
    runs = city / "runs"
    seeds_of(city, "future", dict.fromkeys((42, 43, 44), runs / "2050"))
    seeds_of(city, "walks", dict.fromkeys((42, 43), runs / POLICY))
    view = Board(city).view("base", ["short_walks", "walks"], bases={"walks": "future"})
    column = next(c for c in view["columns"] if c["name"] == "walks")
    assert (column["beside"], column["n"]) == ("future", 2)
    assert view["warned"]["walks"].startswith("only seeds 42, 43 are in both future and walks")


def test_a_scenario_of_a_study_stands_beside_the_one_that_it_starts_from(city):
    """Draw by draw: in 2050 more of them go by bike in some draws, and in the policy nothing depends on the draw."""
    folder = drawn(city, draws=3, scenarios=["2050", POLICY], moved=["base", "2050"])
    future, policy = "limits: 2050", f"limits: {POLICY}"
    board = Board(city)
    view = board.view("base", ["limits"])
    assert {c["name"]: c["beside"] for c in view["columns"]} == {"limits": "base", future: "base", policy: future}
    walk = {
        s: [shares(tours(folder / "runs" / f"{s}_{k:03d}"), "mode").get("walk", 0) for k in range(4)]
        for s in ("base", "2050", POLICY)
    }
    [modes] = [p for p in view["panels"] if p["name"] == "tour_mode"]
    [row] = [r for r in modes["alternatives"] if r["key"] == ["walk"]]
    points = board.spread("base", ["limits"], {}, (), "tour_mode", row["key"])["columns"]
    for column, own, base in ((future, "2050", "base"), (policy, POLICY, "2050")):
        first, *each = [now - was for now, was in zip(walk[own], walk[base], strict=True)]
        said = row["changes"][column]
        assert [said["change"], said["low"], said["high"]] == pytest.approx([first, min(each), max(each)])
        assert [p["change"] for p in points[column]["points"]] == pytest.approx(each) and len(set(each)) > 1
    says = f"{future} has other households than limits, 120 instead of 80. {TOTALS}"
    assert view["other_households"] == {"runs": [future], "says": says}


def test_what_can_not_be_a_base_is_said_of_the_run_beside_it(city):
    study_of(city)
    board = Board(city)
    said = board.view("base", ["2050", POLICY], bases={POLICY: "how_sure", "2050": "nowhere"})
    assert "how_sure is a study, which can't be the base" in said["cannot"][POLICY]
    assert "nowhere" in said["cannot"]["2050"] and not said["columns"]
    with pytest.raises(SpecError, match="is a study"):
        board.view("how_sure", ["2050"])
