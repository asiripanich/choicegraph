"""Every choice of one model (core.explain.whole_model, .everyone): why a group chose an alternative more often, and the shares if only one
thing about everybody were another. Both are worked out by hand here, for a model of two terms."""

import contextlib
from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph
import day_project
from choicegraph.core.explain import why_group_differs
from choicegraph.errors import SpecError
from day_project import FAMILY, answer

INCOME, ACCESS = 1.2, -0.4  # the coefficients of day_project's auto_ownership
REACH = {"households.home_zone.access": "access", "households.income": "income"}


@pytest.fixture(scope="module")
def folder(tmp_path_factory) -> Path:
    return day_project.run(day_project.make(tmp_path_factory.mktemp("whole") / "project"))


@pytest.fixture(scope="module")
def screen(folder):
    return day_project.screen(folder.parent.parent)


def asked(screen, route: str, **query: object) -> dict:
    return answer(screen, route, **{"run": "base", "model": "auto_ownership", **query})


@pytest.fixture(scope="module")
def homes(folder) -> pl.DataFrame:
    """The households that chose, each with what the model goes by, and the cars it chose."""
    world = folder / "state" / "world" / "entity"
    zones = pl.read_parquet(world / "zones.parquet").select(home_zone="zone_id", access="access")
    took = choicegraph.load(folder).log.view("auto_ownership").select(household_id="key", took="auto_ownership")
    return pl.read_parquet(world / "households.parquet").join(zones, on="home_zone").join(took, on="household_id")


def utilities(income, access) -> np.ndarray:
    n = np.arange(3)
    return np.stack([n * INCOME * np.asarray(income)[:, None] / 100_000, n * ACCESS * np.asarray(access)[:, None]])


def probabilities(U: np.ndarray, has: np.ndarray) -> np.ndarray:
    up = np.where((has[:, None] < 0) | (np.arange(3) == np.maximum(has, 0)[:, None]), np.exp(U), 0.0)
    return up / up.sum(axis=1, keepdims=True)


@pytest.mark.parametrize("by", REACH)
def test_if_only_one_thing_were_another_everybody_has_it_and_all_else_stays(screen, homes, by):
    got = asked(screen, "model/curve", by=by)
    assert got["x"] == sorted(got["x"]) and len(got["x"]) >= 3
    has = homes["has"].to_numpy()
    for x, shares in zip(got["x"], got["shares"], strict=True):
        its = homes.with_columns(pl.lit(x).alias(REACH[by]))
        by_hand = probabilities(utilities(its["income"], its["access"]).sum(axis=0), has).mean(axis=0)
        assert shares == pytest.approx(by_hand, abs=1e-6)


def test_the_parts_add_up_to_what_sets_a_group_apart(screen, homes):
    top = asked(screen, "model")
    split = next(g for g in top["groups"] if g["by"] == "households.home_zone.access")
    low = homes["access"].to_numpy() == 0.5
    at = [g["says"] for g in split["groups"]].index("0.5")
    parts, has = utilities(homes["income"], homes["access"]), homes["has"].to_numpy()
    U = parts.sum(axis=0)
    there = probabilities(U, has) > 0
    gaps = np.where(there, parts - np.where(there, parts, 0).sum(axis=1, keepdims=True) / there.sum(axis=0), 0.0)

    for line, option in enumerate(top["lines"]):
        got = asked(screen, "model/why", option=option["key"], by=split["by"], group=at)
        took = homes["took"].to_numpy() == line
        assert (got["all"], got["share"]) == (pytest.approx(took.mean()), pytest.approx(took[low].mean()))
        adds = np.zeros((2, len(homes)))  # from every part at its average to one's own, in small steps
        for x in (np.arange(400) + 0.5) / 400:
            P = probabilities(U - (1 - x) * gaps.sum(axis=0), has)
            steep = P * ((np.arange(3) == line) - P[:, [line]])
            adds += (steep * gaps).sum(axis=2) / 400
        start = probabilities(U - gaps.sum(axis=0), has)[:, line]
        income, access, available = (float(v[low].mean() - v.mean()) for v in (*adds, start))
        shown = {p["says"]: p["adds"] for p in got["parts"]}
        assert shown["What is in reach"] == pytest.approx(access, abs=1e-4)
        for says, by_hand in (("Income", income), ("What was available", available)):
            assert shown.get(says, 0.0) == pytest.approx(by_hand, abs=2e-3)  # a smaller one is in the rest
        assert sum(shown.values()) + got["rest"] == pytest.approx(got["share"] - got["all"])


def test_the_coefficients_under_a_part_are_told_once_each(screen):
    got = asked(screen, "model/why", option="1", by="households.home_zone.access", group=5)
    part = next(p for p in got["parts"] if p["says"] == "What is in reach")
    term = {"name": "access", "value": "-0.4", "of": "orig.access", "others": 1, "in": ["1", "2"], "in_others": 0}
    assert part["terms"] == [term]  # twice as much for 2 cars


def test_one_household_s_curve_goes_through_what_it_chose_with(screen, homes):
    choice = f"auto_ownership:{day_project.MADE_UP}"
    got = asked(screen, "choice/curve", id=day_project.MADE_UP, choice=choice, by="households.income")
    one = homes.filter(pl.col("household_id") == day_project.MADE_UP)
    assert got["now"] == one["income"].item() and got["now"] in got["x"]
    by_hand = probabilities(utilities(one["income"], one["access"]).sum(axis=0), one["has"].to_numpy())[0]
    assert got["shares"][got["x"].index(got["now"])] == pytest.approx(by_hand, abs=1e-6)
    only = asked(screen, "choice/curve", id=FAMILY, choice=f"auto_ownership:{FAMILY}", by="households.income")
    assert all(shares == [0.0, 0.0, 1.0] for shares in only["shares"])  # nothing else was available to it


def test_if_only_one_s_own_value_were_another_the_others_keep_theirs(folder, monkeypatch):
    # the car counts by how old the others of the home are, so their ages must stay
    older = ("is_car * p.car,", "is_car * p.car * chooser.others / 10,")
    home, tour = "links: {home_zone: {to: zones, missing: ok}}", "parent_tour: {to: tours, missing: ok}"
    of_home = (home, f"{home}\n    derived: {{ages: 'sum(members, age)'}}")
    of_tour = (tour, f"{tour}\n    derived: {{others: person.household.ages - person.age}}")
    run = day_project.another(folder, "ages", entities=(*of_home, *of_tour), **{"models/tour_mode_choice": older})
    one = {
        "run": run.name,
        "model": "tour_mode_choice",
        "id": FAMILY,
        "choice": "tour_mode_choice:720",
        "by": "persons.age",
    }
    screen = day_project.screen(folder.parent.parent)
    got = answer(screen, "choice/curve", **one)
    assert got["now"] == 38 and 38 in got["x"]
    monkeypatch.setattr(why_group_differs, "holding", lambda *args: contextlib.nullcontext())
    as_it_is = answer(screen, "choice/curve", **one)["shares"][0]
    assert got["shares"][got["x"].index(38)] == pytest.approx(as_it_is, abs=1e-6)
    assert 43.0 in why_group_differs.points(np.arange(5.0, 80.0), 43.0)  # one's own value is a point, among many too


def test_the_tables_hold_what_they_held(screen, homes):
    before = asked(screen, "choice", id=FAMILY, choice=f"workplace_location:{71}")
    for by in asked(screen, "model/curve", by="households.income")["columns"]:
        asked(screen, "choice/curve", id=FAMILY, choice=f"auto_ownership:{FAMILY}", by=by["by"])
    assert asked(screen, "choice", id=FAMILY, choice=f"workplace_location:{71}") == before


def test_a_model_that_goes_by_no_number_has_no_curve(screen):
    with pytest.raises(SpecError, match="no number of its choosers"):
        asked(screen, "model/curve", model="tour_mode_choice")
    top = asked(screen, "model", model="tour_mode_choice")
    assert top["groups"] == [] and [line["says"] for line in top["lines"]] == ["On foot", "By car", "By bus"]


def test_hours_and_zones_are_few_lines_that_hold_everybody(screen):
    for model in ("tour_scheduling", "workplace_location"):
        top = asked(screen, "model", model=model)
        assert sum(line["chosen"] for line in top["lines"]) == top["of"] and len(top["lines"]) <= 9
        assert sum(line["share"] for line in top["lines"]) == pytest.approx(1)


def test_of_many_choosers_some_are_asked(folder, monkeypatch):
    """The shares that the log has are of everybody; what the model is asked again is about a sample of them."""
    monkeypatch.setattr(why_group_differs, "CHOOSERS", 20)
    monkeypatch.setattr(why_group_differs, "MOVED", 10)
    fresh = day_project.screen(folder.parent.parent)
    top = asked(fresh, "model")
    assert sum(g["of"] for g in top["groups"][0]["groups"]) == top["of"] == 45
    got = asked(fresh, "model/why", option="1", by=top["groups"][0]["by"], group=0)
    assert sum(p["adds"] for p in got["parts"]) + got["rest"] == pytest.approx(got["share"] - got["all"])
    assert all(
        sum(shares) == pytest.approx(1) for shares in asked(fresh, "model/curve", by="households.income")["shares"]
    )
