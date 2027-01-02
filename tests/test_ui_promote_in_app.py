"""Make it the project… in the app (ui/promote_in_app.py): what the question says before it, the press, and the one Undo in the bar."""

import json
import shutil
from pathlib import Path

import pytest

from choicegraph.ui.answers import Answers
from choicegraph.ui.project_view import Workspace
from scenarios_city import contents, ran as with_runs


class App:
    """The app on a project."""

    def __init__(self, root: Path) -> None:
        self.root, self.answers = root, Answers(Workspace(root))

    def ask(self, route: str, **query: str) -> dict:
        status, text = self.answers.to_question(route, query)
        assert status == 200, text
        return json.loads(text)

    def do(self, route: str, **body: object) -> dict:
        status, text = self.answers.to_order(route, body)
        assert status == 200, text
        return json.loads(text)

    def no(self, route: str, **body: object) -> str:
        """Why the app won't."""
        status, text = self.answers.to_order(route, body)
        assert status == 409, text
        return json.loads(text)["error"]

    def set(self, scenario: str, row: str, value: str) -> dict:
        """A cell of the Scenarios sheet."""
        return self.do("edit", op="set_cell", column=f"scenario/{scenario}", row=row, value=value)

    @property
    def bar(self) -> dict | None:
        """What the bar says of the promotion that can be taken back."""
        return self.ask("changes")["changes"]["turned"]


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    root = with_runs(tmp_path_factory.mktemp("promotion") / "loop")
    (root / "scenarios" / "dearer.yaml").write_text("constants: {fares: {train: 3}}\n")
    shutil.rmtree(
        root / "history"
    )  # the change log begins with dearer in the project: one added later goes with Undo all
    return root


@pytest.fixture()
def app(made, tmp_path):
    """The city with the runs base, 2050 and rail, and dearer, a scenario of today."""
    return App(shutil.copytree(made, tmp_path / "loop"))


def tree(out: dict) -> list[str]:
    return ["  " * (row["depth"] - 1) + row["name"] + (" *" if row["was"] else "") for row in out["tree"]]


# ------------------------------------------------------------------ the question
def test_the_question_shows_the_scenarios_and_the_runs_as_they_would_be(app):
    was = contents(app.root)
    out = app.ask("scenarios/promotion", name="2050")
    assert (out["keep"], out["unfit"], out["others"], out["again"]) == ("today", "", ["dearer"], [])
    assert tree(out) == ["today *", "  dearer", "toll", "  rail"]
    assert out["runs"] == {"along": 3, "names": {"2050": "base", "base": "today"}, "old": [], "studies": []}
    out = app.ask("scenarios/promotion", name="2050", keep="today", others="follow")
    assert tree(out) == ["dearer", "today *", "toll", "  rail"] and out["again"] == ["dearer"]
    out = app.ask("scenarios/promotion", name="rail", keep="2024")
    assert tree(out) == ["toll", "  2050", "    2024 *", "      dearer"]
    assert out["runs"]["names"] == {"rail": "base", "base": "2024"}
    assert contents(app.root) == was


@pytest.mark.parametrize(
    ("keep", "why"),
    [
        ("", ""),
        ("to day", "letters, digits"),
        ("today.yaml", "letters, digits"),
        ("Rail", "has a scenario Rail already"),
        ("base", "runs/base is a run of the project already"),
        ("half", "runs/half is a run of the project already"),
    ],
)
def test_a_name_that_can_not_be_is_said_at_once(app, keep, why):
    (app.root / "runs" / "half").mkdir()
    out = app.ask("scenarios/promotion", name="2050", keep=keep)
    assert why in out["unfit"] and bool(why) == bool(out["unfit"]) and "… *" in tree(out)
    assert app.no("promote", name="2050", keep=keep)


def test_the_name_offered_is_what_the_project_is_said_to_be(app):
    project = app.root / "project.yaml"
    project.write_text("description: 2023\n" + project.read_text())
    assert app.ask("scenarios/promotion", name="2050")["keep"] == "2023"
    (app.root / "scenarios" / "2023.yaml").write_text("constants: {}\n")
    (app.root / "scenarios" / "today.yaml").write_text("constants: {}\n")
    assert app.ask("scenarios/promotion", name="2050")["keep"] == ""


def test_what_is_matched_with_counts_of_today_is_named_for_another_year(app):
    (app.root / "calibrations" / "modes").mkdir(parents=True)
    (app.root / "calibrations" / "modes" / "calibration.yaml").write_text("adjust: {}\n")
    assert app.ask("scenarios/promotion", name="2050")["observed"] == ["the calibration modes"]
    (app.root / "scenarios" / "tuned.yaml").write_text("coefficients: {tour_mode: {b_cost: -1}}\n")
    assert app.ask("scenarios/promotion", name="tuned")["observed"] == []  # the same people and the same roads


# ------------------------------------------------------------------ the press, and the Undo
@pytest.mark.slow
def test_the_press_turns_the_project_and_one_undo_puts_it_back(app):
    app.set("dearer", "constants/fares[train]", "4")
    was, before = contents(app.root), app.ask("changes")["changes"]
    for run in ("base", "2050"):  # a run that is open in Results and in Households: Windows keeps its folder's name
        app.ask("dashboard", base=run, runs="", filters="{}")
        app.ask("households", run=run, page="0")
    out = app.do("promote", name="2050", keep="today", others="keep")
    assert [column["name"] for column in out["sheet"]["columns"]] == ["today", "dearer", "toll", "rail"]
    said = {"name": "2050", "keep": "today", "others": [], "along": 3, "left": {}}
    assert out["changes"]["turned"] == app.bar == {**said, "names": {"2050": "base", "base": "today"}}
    assert not out["changes"]["back"] and not (app.root / "runs" / "2050").exists()
    assert app.ask("dashboard", base="today", runs="base", filters="{}")["base"] == "today"
    app.ask("households", run="today", page="0")
    back = app.do("undo", turned=True)["changes"]
    assert back["turned"] is None and contents(app.root) == was
    assert back["groups"] == before["groups"]
    app.do("undo", all=True, made_here=True)  # what was edited before it can be taken back still
    assert "train: 3" in (app.root / "scenarios" / "dearer.yaml").read_text()


@pytest.mark.slow
def test_the_undo_is_offered_until_something_is_changed_or_run(app):
    app.do("promote", name="2050", keep="today", others="follow")
    assert app.bar["others"] == ["dearer"]
    app.set("rail", "options/firms", "900")
    assert app.bar is None and "something was changed or run since" in app.no("undo", turned=True)
    app.set("rail", "options/firms", "1000")
    assert app.bar is not None  # as it was
    shutil.copytree(app.root / "runs" / "rail", app.root / "runs" / "rail-2")
    assert app.bar is None and app.no("undo", turned=True)


@pytest.mark.slow
def test_nothing_is_turned_while_a_run_goes(app, monkeypatch):
    was = contents(app.root)
    monkeypatch.setattr(app.answers.workspace.runner, "running", lambda: ["2050"])
    assert "a run is still going" in app.no("promote", name="2050", keep="today", others="keep")
    monkeypatch.undo()
    monkeypatch.setattr(app.answers.workspace.against, "running", lambda: True)
    why = "the comparison with ActivitySim is still going; stop it first"
    assert app.no("promote", name="2050", keep="today", others="keep") == why
    monkeypatch.undo()
    app.do("promote", name="2050", keep="today", others="keep")
    monkeypatch.setattr(app.answers.workspace.runner, "running", lambda: ["2050"])
    assert "a run is still going" in app.no("undo", turned=True)
    monkeypatch.undo()
    app.do("undo", turned=True)
    assert contents(app.root) == was
