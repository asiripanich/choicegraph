"""choicegraph compare SCENARIO --parts: what each part of a scenario did (core.change_by_part, core.change_by_part_printout), and what the Results screen of
the app asks for it (ui.change_by_part)."""

import json

import pytest

from choicegraph.cli import main
from choicegraph.core import several_runs
from choicegraph.core.compare_results.results_screen import Board
from choicegraph.errors import SpecError
from choicegraph.ui.commands import asked
from choicegraph.ui.compare_results import Dashboard, ask
from choicegraph.ui.project_view import Workspace
from dashboard_city import make

PRICING = """\
constants: {walk_limit: 0.5}
coefficients:
  tour_mode: {b_cost: -1}
parts:
  dearer: b_cost
"""


@pytest.fixture(scope="module", autouse=True)
def made():
    """The runs of a batch, made in this process one after another, as a process of its own takes seconds to start: their names."""
    names: list[str] = []

    def run_all(todo, machine, *, began, ended, **_):
        for run in todo:
            began(run)
            names.append(run.what)
            run.code = main(run.argv)
            ended(run)

    with pytest.MonkeyPatch.context() as m:
        m.setattr(several_runs, "run_all", run_all)
        yield names


@pytest.fixture(scope="module")
def city(tmp_path_factory, made):
    city = make(tmp_path_factory.mktemp("split") / "city")
    (city / "scenarios" / "pricing.yaml").write_text(PRICING)
    assert main(["run", str(city), "--scenario", "pricing", "--option", "households=80", "-q", "--no-compile"]) == 0
    assert main(["compare", "pricing", str(city), "--parts"]) == 0
    return city


@pytest.fixture(scope="module")
def app(city):
    return Dashboard(Workspace(city))


def rows(view: dict, name: str = "tour_mode") -> dict[str, dict]:
    found = next(p for p in view["panels"] + view["heads"] if p["name"] == name)
    return {row["label"]: row for row in found["alternatives"]}


def parts(app, run: str = "pricing", filters: dict | None = None, base: str = "base") -> dict:
    return ask(app, "parts", {"base": base, "run": run, "filters": json.dumps(filters or {})})


def test_only_the_runs_that_are_missing_are_made(city, made, capsys):
    assert made == ["only_dearer"]  # the other part alone is the scenario short_walks, and both are the scenario itself
    assert main(["compare", "pricing", str(city), "--parts"]) == 0
    out = capsys.readouterr().out
    assert made == ["only_dearer"] and "tell them apart" not in out
    assert "  dearer      b_cost: -1\n" in out and "effect of each change: pricing beside base\n" in out
    head = next(line for line in out.splitlines() if line.split() == ["base", "all", "dearer", "walk_limit"])
    assert head and "a share is what a part changes on average" in out and "tour_mode (share): 79 tours" in out


def test_the_shares_add_up_and_are_the_mean_of_first_and_last(city, app):
    found = parts(app)
    assert (found["why"], found["needs"], found["there"], found["cannot"]) == ("", 4, 4, "")
    assert found["parts"] == ["dearer", "walk_limit"]
    assert found["lines"][0] == {"name": "coefficients.tour_mode.b_cost", "says": "b_cost: -1", "part": "dearer"}
    folder = city / "runs"
    board = Board(city, {"only_dearer": folder / "pricing-parts" / "runs" / "only_dearer"})
    apart = rows(board.look("base", ["pricing", "short_walks", "only_dearer"], counts=True).said)
    moved = 0
    for label, row in rows(found["view"]).items():
        both, walks, dearer = (apart[label]["changes"][n]["change"] for n in ("pricing", "short_walks", "only_dearer"))
        got = {name: c["change"] for name, c in row["changes"].items()}
        assert got == pytest.approx(
            {
                "all": both,
                "dearer": (dearer + both - walks) / 2,
                "walk_limit": (walks + both - dearer) / 2,
                "alone:dearer": dearer,
                "alone:walk_limit": walks,
                "last:dearer": both - walks,
                "last:walk_limit": both - dearer,
                "alone:": dearer + walks,
            }
        )
        c = row["changes"]["walk_limit"]
        assert c["low"] <= c["change"] <= c["high"]
        moved += abs(both)
    assert moved > 0
    assert found["view"]["command"] == "choicegraph compare pricing --parts --base base"


def test_a_segment_is_reached_and_another_filter_is_not(city, app, capsys):
    low = {"households": "income < 60000"}
    found = parts(app, filters=low)["view"]
    assert found["segment"] == "low_income" and found["command"].endswith("--segment low_income")
    assert main(["compare", "pricing", str(city), "--parts", "--segment", "low_income"]) == 0
    assert "effect of each change: pricing beside base, for low_income" in capsys.readouterr().out
    other = parts(app, filters={"households": "income < 50000"})
    assert other["view"] is None and "this filter is none of these" in other["cannot"]


def test_what_cannot_be_taken_apart(city, app, capsys):
    assert parts(app, "base")["why"] == "base is a run of no scenario"
    one = parts(app, "short_walks")
    assert "changes one thing, walk_limit" in one["why"] and one["needs"] == 0
    file = city / "scenarios" / "pricing.yaml"
    file.write_text(PRICING.replace("dearer: b_cost", "dearer: b_costs"))
    try:
        found = parts(app)
        assert "does not change 'b_costs'" in found["why"] and found["parts"] == ["walk_limit", "b_cost"]
    finally:
        file.write_text(PRICING)

    def refused(why: str, *argv: str) -> None:
        assert main(["compare", *argv[:1], str(city), *argv[1:]]) == 2
        assert why in " ".join(capsys.readouterr().err.split())

    refused("base is a run of no scenario", "base", "--parts")
    refused("changes one thing, walk_limit", "short_walks", "--parts")
    refused("one scenario at a time", "pricing,short_walks", "--parts")
    refused("the project has no scenarios/nope.yaml", "nope", "--parts")
    refused("--parts has no --models", "pricing", "--parts", "--models")
    refused("--memory goes with --parts", "pricing", "--memory", "2")


def test_the_app_offers_it_for_a_scenario_that_changes_several_things(city, app):
    def apart() -> dict[str, bool]:
        return {r["name"]: r["apart"] for r in app.runs()}

    file = city / "scenarios" / "pricing.yaml"
    assert apart() == {"base": False, "pricing": True, "short_walks": False}
    try:
        file.write_text(PRICING.replace("dearer: b_cost", "dearer: b_costs"))  # the page has it mended
        assert apart()["pricing"]
        file.unlink()
        assert not apart()["pricing"]
    finally:
        file.write_text(PRICING)


def test_a_base_that_no_run_can_stand_beside(city, app, capsys):
    assert main(["compare", "pricing", str(city), "--parts", "--base", "nope"]) == 2
    said = capsys.readouterr()
    assert "nope" in said.err and "made" not in said.out + said.err
    file = city / "constants.yaml"
    was = file.read_text()
    file.write_text(was.replace("walk_limit: 9", "walk_limit: 8"))
    try:
        found = parts(app)
        assert found["refused"].startswith("the project was edited since the run base") and "\n  - " in found["refused"]
        assert found["view"] is None and not found["why"]
    finally:
        file.write_text(was)
    assert parts(app)["view"] and not parts(app)["refused"]


def test_the_app_asks_for_the_runs_that_are_missing(city):
    def split(**more):
        (it,) = asked(city, {"split": {"run": "pricing", "base": "base", **more}})
        return it

    it = split()  # all of them are there
    assert it.typed == "choicegraph compare pricing --parts --base base"
    assert it.argv == ("compare", "pricing", str(city), "--parts", "--base", "base")
    assert it.makes == {"pricing-parts": "split/pricing"} and (it.count, it.kept, it.again) == (0, 3, False)
    it = split(again=True)
    assert it.typed.endswith("--base base --again") and (it.count, it.kept) == (3, 0)
    for of, why in (
        ("base", "base is a run of no scenario"),
        ("short_walks", "changes one thing"),
        ("--again", "not a value"),
    ):
        with pytest.raises(SpecError, match=why):
            split(run=of)
    with pytest.raises(SpecError, match="the no-install version has one process"):
        asked(city, {"split": {"run": "pricing", "base": "base"}}, several=False)


def test_other_names_for_the_parts_make_no_run_again(city, app, made):
    file = city / "scenarios" / "pricing.yaml"
    file.write_text(PRICING + "  no walking: walk_limit\n")
    try:
        found = parts(app)
        assert found["parts"] == ["dearer", "no walking"] and found["there"] == 4
        assert "no walking" in rows(found["view"])["walk"]["changes"]
        file.write_text(PRICING.replace("-1", "-2"))  # another scenario now, of which one part is the same
        assert (parts(app)["needs"], parts(app)["there"], parts(app)["view"]) == (4, 2, None)
    finally:
        file.write_text(PRICING)
    assert made == ["only_dearer"]
