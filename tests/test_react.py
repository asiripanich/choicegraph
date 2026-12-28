"""`choicegraph react` (core.react): the runs of reactions.yaml, the elasticities and what is said of a published range."""

import math
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
import yaml

from choicegraph.cli import main
from choicegraph.core import react, side_by_side
from choicegraph.core.dashboard.rows import Measured
from choicegraph.core.lint.graph import describe
from choicegraph.core.react import Strength, answer, changes
from choicegraph.core.settings import reactions
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.core.settings.reactions import FILE
from choicegraph.core.world.catalog import Scaling
from choicegraph.errors import SpecError
from dashboard_city import make

TESTS = """\
shorter_walks:
  description: People walk a fifth as far
  by: 0.2
  constants: [walk_limit]
  reacts:
    walk_tours: {summary: tour_mode, rows: [walk], range: [0.1, 5], source: a book}
    walks_and_drives: {summary: tour_mode, rows: [walk, drive_alone], range: [-9, -8]}
    all_tours: {summary: tour_count}
slower_cars:
  skims: [car_time]
  reacts:
    car_tours: {summary: tour_mode, rows: {mode: [drive_alone]}}
"""


@pytest.fixture(scope="module")
def city(tmp_path_factory) -> Path:
    city = make(tmp_path_factory.mktemp("react") / "city")
    (city / FILE).write_text(TESTS)
    return city


@pytest.fixture(autouse=True)
def in_process(monkeypatch):
    def run_all(todo, machine, *, began, ended, **_):
        for run in todo:
            began(run)
            run.code = main(run.argv)
            ended(run)

    monkeypatch.setattr(side_by_side, "run_all", run_all)


def said_of(answered: dict) -> dict:
    return {(t["name"], one["name"]): one for t in answered["tests"] for one in t["reacts"]}


def test_the_command_makes_the_runs_and_the_table(city, capsys):
    before = answer(city)
    assert [t["made"] for t in before["tests"]] == [False, False] and not before["cannot"]
    assert main(["react", str(city), "--plan"]) == 0
    assert "People walk a fifth as far; its run is to be made" in capsys.readouterr().out
    assert main(["react", str(city)]) == 1  # one of the tests is of a skim, and the city has no store
    out = capsys.readouterr().out
    after = answer(city)
    assert [t["made"] for t in after["tests"]] == [True, False] and after["folder"] == "base-reactions"
    said = said_of(after)
    walk = said["shorter_walks", "walk_tours"]
    assert walk["elasticity"] == pytest.approx(math.log(walk["after"] / walk["before"]) / math.log(0.2))
    assert walk["low"] < walk["elasticity"] < walk["high"] and walk["verdict"] == "inside"
    assert said["shorter_walks", "walks_and_drives"]["verdict"] == "outside"
    still = said["shorter_walks", "all_tours"]
    assert (still["elasticity"], still["low"], still["high"], still["verdict"]) == (0, 0, 0, None)
    why = "skims: times: goes with a store, and skims: of project.yaml names none"
    assert after["tests"][1]["why"] == why and f"slower_cars: no run can be made: {why}" in out
    row = next(line for line in out.splitlines() if "walk tours" in line)
    assert row.startswith("People walk a fifth as far") and row.endswith("inside") and "+0.10 to +5.00" in row
    assert "tour_mode" in after["chosen_again"] and "walk tours: a book" in out
    assert main(["react", str(city), "--test", "shorter_walks", "--segment", "low_income"]) == 0
    out = capsys.readouterr().out
    assert "for low_income" in out and "car tours" not in out and "finished in" not in out  # its run is there


def test_a_range_is_for_what_the_project_says_of_it(city, tmp_path):
    """Read as the file is now: no run is made for another range."""
    file = city / FILE
    raw = yaml.safe_load(TESTS)
    one = raw["shorter_walks"]["reacts"]["walk_tours"]
    try:
        assert main(["react", str(city), "--test", "shorter_walks"]) == 0
        one["range_for"] = "short legs"
        file.write_text(yaml.safe_dump(raw))
        walk = said_of(answer(city))["shorter_walks", "walk_tours"]
        assert (
            walk["elasticity"] is not None and walk["verdict"] is None
        )  # which part of the constant that is, nobody said
        assert any("share: 0.6" in line for line in react.lines(answer(city)))
        raw["shorter_walks"]["share"] = 0.5
        file.write_text(yaml.safe_dump(raw))
        test = next(t for t in answer(city)["tests"] if t["name"] == "shorter_walks")
        assert test["of"] == [["walk_limit", 9.0, pytest.approx(9 * 0.6)]] and not test["made"]  # another run
    finally:
        file.write_text(TESTS)


def test_an_elasticity_moves_as_its_parts_do():
    """Its range of chance is that of the elasticity worked out again without each lot, to the first order."""
    rng = np.random.default_rng(3)
    before = rng.gamma(9.0, 10.0, 100)
    after = before * rng.normal(0.98, 0.01, 100)
    m = Measured(before.sum(), after.sum(), before - before.mean(), after - after.mean())
    found = Strength.of(m, 1.1)
    draws = rng.integers(0, 100, (4000, 100))
    again = np.log(after[draws].sum(1) / before[draws].sum(1)) / math.log(1.1)
    assert found.elasticity == pytest.approx(math.log(m.value / m.base) / math.log(1.1))
    assert found.high - found.low == pytest.approx(2 * 1.98 * again.std(), rel=0.06)
    assert Strength.of(Measured(5.0, 5.0), 1.1) == Strength(0.0, None, None)
    with pytest.raises(SpecError, match="is 0 before or after"):
        Strength.of(Measured(5.0, 0.0), 1.1)


def test_a_project_goes_over_the_tests_of_the_one_it_extends(city, tmp_path):
    child = tmp_path / "child"
    child.mkdir()
    (child / "project.yaml").write_text(f"extends: {city}\n")
    more = "shorter_walks: {share: 0.5, reacts: {all_tours: null, walk_tours: {range: null}}}\nslower_cars: null\n"
    (child / FILE).write_text(more)
    decl = ProjectDecl.load(child)
    tests = reactions.read(decl.chain)
    assert list(tests) == ["shorter_walks"]
    one = tests["shorter_walks"]
    assert (one.share, one.by, [r.name for r in one.reacts]) == (0.5, 0.2, ["walk_tours", "walks_and_drives"])
    assert one.reacts[0].range is None and one.reacts[0].rows == ["walk"]
    assert changes(one, decl) == {"constants": {"walk_limit": pytest.approx(5.4)}}
    assert yaml.safe_load(reactions.dump(decl.chain))["shorter_walks"]["share"] == 0.5


def test_a_skim_that_the_project_scales_is_read_times_both(city, monkeypatch):
    decl = ProjectDecl.load(city)
    test = reactions.read(decl.chain)["slower_cars"]
    assert changes(test, decl) == {"skims": {"times": {"car_time": 1.1}}}
    decl = replace(decl, scaling=Scaling({"*_time": 2.0}, "project.yaml"))
    monkeypatch.setattr(react, "held", lambda decl: {"car_time", "bus_time", "bus_fare"})
    assert changes(test, decl) == {"skims": {"times": {"bus_time": 2.0, "car_time": pytest.approx(2.2)}}}
    monkeypatch.setattr(react, "held", lambda decl: None)
    with pytest.raises(SpecError, match="run the project first"):
        changes(test, decl)


@pytest.mark.parametrize(
    "said, why",
    [
        ("a: {constants: [walk_limit], reacts: {b: {}}}", "a: reacts: b: summary: names the table"),
        ("a: {reacts: {b: {summary: tour_mode}}}", "a: a test changes something"),
        ("a: {constants: [walk_limits], reacts: {b: {summary: tour_mode}}}", "no constant 'walk_limits'; did you mean"),
        ("a: {constants: [walk_limit], reacts: {b: {summary: tour_modes}}}", "no summary or decision 'tour_modes'"),
        ("a: {constants: [walk_limit], by: 1, reacts: {b: {summary: tour_mode}}}", "by: is what"),
        ("a: {constants: [walk_limit], share: 2, reacts: {b: {summary: tour_mode}}}", "share: is the part"),
        ("a: {skims: [car_time], share: 0.5, reacts: {b: {summary: tour_mode}}}", "the test changes skims only"),
        ("a: {constants: [walk_limit], reacts: {b: {summary: tour_mode, range: [2, 1]}}}", "the lower end"),
        ("a: {constant: [walk_limit], reacts: {b: {summary: tour_mode}}}", "constant"),
        ("a: {constants: [walk_limit]}", "a: reacts: names no result"),
    ],
)
def test_what_is_wrong_with_a_test_is_told_with_its_line(city, said, why):
    file = city / FILE
    file.write_text(f"# first\n{said}\n")
    try:
        found = [str(p) for p in describe(city).problems]
        assert any(why in p and f"{FILE}:2" in p for p in found), found
    finally:
        file.write_text(TESTS)


def test_what_a_run_cannot_answer_is_told_in_the_row(city):
    file = city / FILE
    raw = yaml.safe_load(TESTS)
    raw["shorter_walks"]["reacts"] = {
        "rockets": {"summary": "tour_mode", "rows": ["rocket"]},
        "by_place": {"summary": "tour_mode", "rows": {"place": ["x"]}},
        "one": {"summary": "tour_count", "rows": ["x"]},
    }
    try:
        assert main(["react", str(city), "--test", "shorter_walks"]) == 0
        file.write_text(yaml.safe_dump(raw))
        said = {name: one["why"] for (_, name), one in said_of(answer(city)).items()}
        assert said["rockets"] == "tour_mode has no such row: rocket"
        assert said["by_place"] == "tour_mode has no column 'place'; its rows are by mode"
        assert said["one"] == "tour_count is one number: leave out rows:"
        assert answer(city, "short_walks")["cannot"].startswith("the run short_walks is of the scenario")
    finally:
        file.write_text(TESTS)


def test_a_project_without_a_model_that_a_starters_test_looks_at_is_right(city, tmp_path):
    (tmp_path / FILE).write_text("cars: {skims: [car_time], reacts: {tours: {summary: gone}}}\n")
    decl = ProjectDecl.load(city)
    starter = replace(decl.chain[0], folder=tmp_path)
    assert reactions.lint([decl.chain[0], starter], decl.declarations()) == []
    (wrong,) = reactions.lint([starter, decl.chain[0]], decl.declarations())
    assert "cars: reacts: tours: no summary or decision 'gone'" in wrong


def test_the_starters_tests_are_right():
    for name in ("mtc", "sandag"):
        decl = ProjectDecl.load(Path(react.__file__).parents[1] / "extensions" / "activitysim" / "projects" / name)
        tests = reactions.read(decl.chain)
        assert reactions.lint(decl.chain, decl.declarations()) == []
        assert all(one.link.startswith("https://") for t in tests.values() for one in t.reacts if one.range)
