"""`choicegraph ui`: the summaries of a project, made, changed and taken away in the app, with no file opened."""

import json
import shutil

import pytest

import dashboard_city
from choicegraph._yaml import load_yaml
from choicegraph.ui.answers import Answers
from choicegraph.ui.project_view import Workspace

FILE = "packages/travel/models/summaries.yaml"
AGES = {"from": "persons", "value": "age", "bins": [0, 40, ".inf"]}


class App:
    """The app's answers, as the page gets them."""

    def __init__(self, root):
        self.root, self.answers = root, Answers(Workspace(root))

    def ask(self, route, **query):
        return self._read(self.answers.to_question(route, query))

    def shown(self, summary, **query):
        return self.ask("summary/shown", summary=json.dumps(summary), **query)

    def do(self, op, name, **body):
        return self._read(self.answers.to_order("summary", {"op": op, "name": name, **body}))

    def text(self):
        return (self.root / FILE).read_text(encoding="utf-8")

    def there(self):
        return {s["name"]: s for s in self.ask("summary/start")["summaries"]}

    @staticmethod
    def _read(answer):
        status, text = answer
        said = json.loads(text, parse_constant=pytest.fail)  # no Infinity, which a browser can't read
        return said if status == 200 else said["error"]


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    return dashboard_city.make(tmp_path_factory.mktemp("summary") / "city")


@pytest.fixture
def app(ran, tmp_path):
    return App(shutil.copytree(ran, tmp_path / "city"))


@pytest.fixture
def child(app):
    """A project that extends the city, with a run of its own copied from there."""
    root = app.root.parent / "kid"
    root.mkdir()
    (root / "project.yaml").write_text("name: kid\nextends: ../city\n", encoding="utf-8")
    return App(root)


def test_what_a_new_one_can_count(app):
    start = app.ask("summary/start")
    tables = {t["name"]: [c["name"] for c in t["columns"]] for t in start["tables"]}
    assert start["run"] in ("base", "short_walks") and {"households", "persons", "tours"} <= tables.keys()
    assert next(iter(tables)) == "households"  # and not the zones, which come first in the files
    assert "age" in tables["persons"] and "purpose" in tables["tours"]
    cars = app.there()["cars"]
    assert cars["summary"] == {"from": "households", "share_of": "cars"} and cars["own"] and not cars["theirs"]


def test_one_that_is_being_written_is_counted_in_a_run(app):
    ages = app.shown(AGES, run="base")
    assert ages["run"] == "base" and len(ages["rows"]) == 2 and ages["share"]
    assert sum(r["value"] for r in ages["rows"]) == pytest.approx(1)
    one = app.shown({"from": "tours", "stat": "count", "where": "", "by": []}, run="base")
    assert [r["value"] for r in one["rows"]] == [
        app.ask("dashboard/rows", run="base", table="tours", filters="{}")["rows"]
    ]
    assert "hats" in app.shown({"from": "persons", "share_of": "hats"})
    assert "two or more edges" in app.shown({**AGES, "bins": [0]})
    assert app.shown({**AGES, "colour": "red"}) == "a summary has no colour"


def test_a_new_one_is_written_on_a_line_of_its_own_and_shows_in_the_runs_there_are(app):
    was = app.text()
    app.do("save", "ages", summary={**AGES, "description": "how old: all of them"}, new=True)
    line = "  ages: {description: 'how old: all of them', from: persons, value: age, bins: [0, 40, .inf]}\n"
    assert app.text().replace(line, "") == was and line in app.text()
    view = app.ask("dashboard", base="base", runs="", filters="{}", anyway="", asked="1")
    assert {p["name"]: p["said"] for p in view["panels"]}["ages"] == "How old: all of them."
    app.do("save", "ages", summary={**AGES, "description": "ages"})  # what it says is new, and what it counts is not
    view = app.ask("dashboard", base="base", runs="", filters="{}", anyway="", asked="2")
    assert {p["name"]: p["said"] for p in view["panels"]}["ages"] == "Ages."
    assert "already" in app.do("save", "ages", summary=AGES, new=True)
    app.do("delete", "ages")
    assert app.text() == was


def test_a_changed_one_keeps_its_comments_and_its_other_keys(app):
    file = app.root / FILE
    file.write_text(app.text().replace("share_of: cars}", "share_of: cars}  # how many", 1), encoding="utf-8")
    was = app.text()
    app.do("save", "cars", summary={"from": "households", "share_of": "cars", "where": "cars > 0"})
    assert app.text() == was.replace("share_of: cars}", "share_of: cars, where: cars > 0}", 1)
    app.do("save", "cars", summary={"from": "households", "stat": "count"})  # another kind of table
    assert load_yaml(app.text())["summaries"]["cars"] == {"from": "households", "stat": "count"}
    assert "# how many" in app.text()


@pytest.mark.parametrize(
    "name, summary, why",
    [
        ("hats", {"from": "persons", "share_of": "hats"}, "reads persons.hats"),
        ("a b", AGES, "letters, digits and _"),
        ("", AGES, "a name"),
        ("ages", {"from": "persons"}, "exactly one of"),
        ("ages", {"from": "nobody", "stat": "count"}, "nobody"),
        ("ages", {**AGES, "where": "age >"}, "age >"),
    ],
)
def test_one_that_would_not_load_is_refused_and_nothing_is_written(app, name, summary, why):
    was = app.text()
    assert why in app.do("save", name, summary=summary, new=True)
    assert app.text() == was


def test_one_of_a_parent_is_changed_and_taken_away_in_the_projects_own_file(child):
    parents = child.there()["cars"]
    assert parents["theirs"] and not parents["own"] and not (child.root / FILE).exists()
    child.do("save", "cars", summary={"from": "households", "share_of": "cars", "where": "cars > 0"})
    assert child.text() == "summaries:\n  cars: {from: households, where: cars > 0, share_of: cars}\n"
    assert child.there()["cars"]["own"] and child.there()["cars"]["theirs"]
    child.do("delete", "cars")  # the parent's is back
    assert not (child.root / FILE).exists() and child.there()["cars"]["summary"] == parents["summary"]
    child.do("delete", "cars")
    assert child.text() == "summaries:\n  cars: null\n" and "cars" not in child.there()
    child.do("save", "ages", summary=AGES, new=True)
    assert child.text().splitlines()[1:] == ["  cars: null", "  ages: {from: persons, value: age, bins: [0, 40, .inf]}"]


def test_one_that_a_calibration_meets_is_not_taken_from_under_it(app):
    folder = app.root / "calibrations" / "cars"
    folder.mkdir(parents=True)
    (folder / "cars.csv").write_text("cars,target\n0,0.2\n", encoding="utf-8")
    (folder / "calibration.yaml").write_text(
        "targets:\n  cars: {file: cars.csv, tolerance: 0.01}\nparameters:\n  rows: {tour_mode: asc}\n  group: each\n",
        encoding="utf-8",
    )
    print(app.answers.to_question("calibration/setup", {"name": "cars"}))
    was = app.text()
    said = app.do("delete", "cars")
    assert "the calibration cars needs it as it was" in said and app.text() == was
