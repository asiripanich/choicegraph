"""Groups: what a scenario changes for a segment of the people alone (core.settings.groups, own_numbers)."""

import json
import re

import polars as pl
import pytest
import yaml

import choicegraph
from choicegraph.chat.answers import Chat
from choicegraph.cli import main
from choicegraph.core.check.graph import describe
from choicegraph.core.compare_results.results_screen import Board
from choicegraph.core.extra_runs import _said
from choicegraph.core.settings.extends import config_rows
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.errors import ChoicegraphError, SpecError
from toll_city import MODEL, edit, make, run

FEW = {"households": 60}
SEGMENTS = """
older: {persons: age >= 50}
everyone: {persons: age >= 0}
every_home: {households: income >= 0}
rich: {households: income >= 80000}
tours_to_work: {tours: purpose == 'work'}
"""


@pytest.fixture
def city(tmp_path):
    """The test city with its skims in a store, c.walk_limit in its mode spec, and segments to change things for."""
    city = make(tmp_path / "city")
    edit(city / MODEL, ("od.dist <= 3", "od.dist <= c.walk_limit"))
    edit(city / "constants.yaml", ("toll: 0\n", "toll: 0\nwalk_limit: 3\nfares: {train: 1.0, bus: 0.8}\n"))
    (city / "segments.yaml").write_text(SEGMENTS, encoding="utf-8")
    return city


CHANGE = {"skims": {"times": {"*_fare": 0.5, "car_time": 1.5}}, "constants": {"walk_limit": 0.5}}


def write(city, name, **body):
    (city / "scenarios").mkdir(exist_ok=True)
    (city / "scenarios" / f"{name}.yaml").write_text(yaml.safe_dump(body, sort_keys=False), encoding="utf-8")


def chances(city, scenario=None) -> pl.DataFrame:
    """The chance of each mode for each tour, with who makes it."""
    cg = choicegraph.open(city, scenario=scenario, options=FEW)
    cg.run_until("tour_mode")
    homes = cg.view("households").select("income", household="hh_id")
    persons = cg.view("persons").select("age", "household", person="person_id").join(homes, on="household")
    who = cg.view("tours").select("person", key="tour_id").join(persons, on="person")
    return cg.model("tour_mode").probabilities().join(who, on="key").sort("key", "alternative")


def as_in(got, wanted, who) -> None:
    mine, theirs = got.filter(who), wanted.filter(who)
    assert mine.height and mine["prob"].to_list() == pytest.approx(theirs["prob"].to_list(), abs=1e-6)


OLDER = pl.col("age") >= 50


# ------------------------------------------------------------------ who reads what
def test_the_group_chooses_as_in_a_scenario_for_all_and_the_others_as_in_the_project(city):
    write(city, "for_all", **CHANGE)
    write(city, "for_older", groups={"older": CHANGE})
    base, every, group = (chances(city, name) for name in (None, "for_all", "for_older"))
    assert not base["prob"].equals(every["prob"])
    as_in(group, every, OLDER)
    as_in(group, base, ~OLDER)


@pytest.mark.parametrize("segment", ["everyone", "every_home"])
def test_a_group_of_everybody_is_the_scenario_without_a_group(city, segment):
    write(city, "for_all", **CHANGE)
    write(city, "for_group", groups={segment: CHANGE})
    as_in(chances(city, "for_group"), chances(city, "for_all"), pl.lit(True))


def test_a_group_has_its_number_in_place_of_everybodys_and_the_first_group_counts(city):
    fares = {name: {"skims": {"times": {"*_fare": x}}} for name, x in {"none": 0, "half": 0.5, "dear": 1.2}.items()}
    for name, body in fares.items():
        write(city, name, **body)
    write(city, "both", **fares["dear"], groups={"older": fares["none"], "rich": fares["half"]})
    got, rich = chances(city, "both"), pl.col("income") >= 80000
    as_in(got, chances(city, "none"), OLDER)
    as_in(got, chances(city, "half"), ~OLDER & rich)
    as_in(got, chances(city, "dear"), ~OLDER & ~rich)


def test_a_formula_of_a_table_reads_each_persons_number(city):
    entities = city / "packages" / "travel" / "entities.yaml"
    more = "      income_group: person.household.income_group\n      reach: 2 * c.walk_limit\n"
    entities.write_text(
        entities.read_text(encoding="utf-8").replace(more[: more.index("      reach")], more), encoding="utf-8"
    )
    write(city, "for_older", groups={"older": {"constants": {"walk_limit": 0.5}}})
    cg = choicegraph.open(city, scenario="for_older", options=FEW)
    cg.run_until("tour_mode")
    persons = cg.view("persons").select("age", person="person_id")
    tours = cg.view("tours").join(persons, on="person")
    assert set(tours.filter(OLDER)["reach"]) == {1.0} and set(tours.filter(~OLDER)["reach"]) == {6.0}


def test_a_scenario_that_starts_from_another_has_its_groups_too(city):
    write(city, "first", groups={"older": {"skims": {"times": {"*_fare": 0}}, "constants": {"walk_limit": 1}}})
    write(
        city,
        "second",
        extends="first",
        groups={"rich": {"constants": {"walk_limit": 2}}, "older": {"constants": {"walk_limit": 0}}},
    )
    groups = ProjectDecl.load(city, scenario="second").scenario.groups
    assert list(groups) == ["rich", "older"]
    assert groups["older"].constants == {"walk_limit": 0} and groups["older"].patterns == ("*_fare",)
    rows = {key: (value, by) for key, value, by in config_rows(ProjectDecl.load(city, scenario="second"))}
    assert rows["groups.older.constants.walk_limit"] == ("0", "scenarios/second.yaml")
    assert rows["groups.older.skims.times.*_fare"] == ("0.0", "scenarios/first.yaml")


# ------------------------------------------------------------------ what check says
def problems(city, segment, **change) -> str:
    write(city, "tried", groups={segment: change})
    return "\n".join(describe(city, scenario="tried").problems)


FREE = {"skims": {"times": {"*_fare": 0}}}


def test_a_group_that_can_not_be_is_refused_at_its_line(city):
    at = "scenarios/tried.yaml:"
    assert problems(city, "older", **FREE) == ""
    assert f"{at}2: groups: old: segments.yaml of the project has no segment 'old'" in problems(city, "old", **FREE)
    assert "a group is of people or of households" in problems(city, "tours_to_work", **FREE)
    assert "no constant 'walk_limits'; did you mean c.walk_limit?" in problems(
        city, "older", constants={"walk_limits": 1}
    )
    assert "c.fares is a table" in problems(city, "older", constants={"fares": 1})
    with (city / "segments.yaml").open("a", encoding="utf-8") as f:
        f.write("slip: {persons: ages > 5}\n")
    assert f"{at}2: groups: slip: " in (said := problems(city, "slip", **FREE)) and "did you mean 'age'" in said


@pytest.mark.parametrize(
    "body, says",
    [
        ({"options": {"households": 5}}, "options: can't change for a group: an option is the same for everybody"),
        ({"coefficients": {"tour_mode": {"b_cost": 1}}}, "coefficients: can't change for a group"),
        ({"constant": {"walk_limit": 1}}, "no key 'constant'; did you mean 'constants'?"),
        ({"constants": {"walk_limit": {"a": 1}}}, "walk_limit: is one number for a group"),
        ({"skims": {"store": "other"}}, "holds times: alone for a group"),
        ({}, "holds constants: and skims:"),
    ],
)
def test_what_a_group_may_not_change(city, body, says):
    write(city, "tried", groups={"older": body})
    with pytest.raises(SpecError, match="scenarios/tried.yaml:") as error:
        ProjectDecl.load(city, scenario="tried")
    assert says in str(error.value)


def test_nobody_is_in_a_group_by_what_a_step_makes(city):
    steps = city / "packages" / "travel" / "steps.py"
    more = '\n\ndef passes(step):\n    p = step.table("persons")\n    step.world.attach("persons", p.select("person_id", pass_kind=pl.lit(1)))\n'
    steps.write_text(steps.read_text(encoding="utf-8") + more, encoding="utf-8")
    package = city / "packages" / "travel" / "package.yaml"
    step = "  - {python: steps.passes, reads: [persons], writes: [persons.pass_kind]}\n"
    at = "  - model: models/tour_mode.yaml\n"
    package.write_text(package.read_text(encoding="utf-8").replace(at, step + at), encoding="utf-8")
    (city / "segments.yaml").write_text("holders: {persons: pass_kind == 1}\n", encoding="utf-8")
    said = problems(city, "holders", **FREE)
    assert "must be known before the run, and the segment reads persons.pass_kind, which the step passes makes" in said
    chat = Chat(city)
    assert "pass_kind" not in chat.about_project().split("name_group")[1]
    with pytest.raises(ChoicegraphError, match="it reads persons.pass_kind, which a step of the run makes"):
        chat.name_group("riders", "Who has a pass", persons="pass_kind == 1")
    with pytest.raises(ChoicegraphError, match="holders can't be the group of a change: it reads persons.pass_kind"):
        chat.write_scenario("x", "x", [{"id": "constants/toll", "value": "1", "group": "holders"}])


def test_what_the_others_have_times_0_can_not_come_back_for_a_group(city):
    write(city, "tried", skims={"times": {"*_fare": 0}}, groups={"older": {"skims": {"times": {"*_fare": 1}}}})
    assert "give the 0 to a segment of the others" in "\n".join(describe(city, scenario="tried").problems)


def test_a_change_that_nobody_reads_is_a_note(city):
    write(city, "tried", groups={"older": {"skims": {"times": {"*_nothing": 2, "*_fare": 0}}}})
    notes = describe(city, scenario="tried").notes
    assert [n for n in notes if "groups" in n] == [
        "scenarios/tried.yaml:2: groups: older: *_nothing: no step of the run reads it for a person, so it changes nothing"
    ]


# ------------------------------------------------------------------ a run, and what it keeps
def test_a_saved_run_has_its_group_and_no_column_of_it(city, capsys):
    write(city, "for_older", groups={"older": CHANGE})
    args = [str(city), "--scenario", "for_older"]
    assert main(["run", *args, "--option", "households=60", "-q", "--no-compile"]) in (0, None)
    folder = city / "runs" / "for_older"
    for table in (folder / "outputs").rglob("*.parquet"):
        assert not [c for c in pl.read_parquet_schema(table) if c.startswith(("own_", "in_"))], table
    assert json.loads((folder / "run.json").read_text(encoding="utf-8"))["scenario_groups"] == ["older"]
    (city / "segments.yaml").write_text("other: {persons: age >= 1}\n", encoding="utf-8")  # it keeps its own
    cg = choicegraph.load(folder)
    assert not [c for c in cg.view("persons").columns if c.startswith(("own_", "in_"))]
    offered = [c["name"] for c in Board(city).columns("for_older", "persons")]
    assert "age" in offered and not [c for c in offered if c.startswith(("own_", "in_"))]
    logged = cg.log.choices("tour_mode").select("key", "prob")
    chances = cg.model("tour_mode").probabilities().group_by("key").agg(pl.col("prob").alias("each"))
    both = logged.join(chances, on="key")
    near = [min(abs(x - p) for x in each) for p, each in both.select("prob", "each").rows()]
    assert both.height == logged.height > 20 and max(near) < 1e-4


@pytest.mark.slow  # up to 6 s of CPU time on a slow machine
def test_the_blocks_of_a_run_know_who_is_in_the_group(city):
    package = city / "packages" / "travel" / "package.yaml"
    text = package.read_text(encoding="utf-8")
    text = text[: text.index("  - python: steps.accessibility")]  # it reads every household's choices
    package.write_text(text.replace("publishes:\n  logsum: {key: zones, by: [purpose]}\n", ""), encoding="utf-8")
    write(city, "for_older", groups={"older": CHANGE})
    args = ["run", str(city), "--scenario", "for_older", "--option", "households=60", "-q", "--no-compile"]
    assert main([*args, "--name", "whole", "--blocks", "1"]) in (0, None)
    assert main([*args, "--name", "blocks", "--blocks", "2", "--workers", "1"]) in (0, None)
    whole, blocks = (
        choicegraph.load(city / "runs" / name).log.choices("tour_mode").sort("key") for name in ("whole", "blocks")
    )
    assert whole.height and whole.drop("run").equals(blocks.drop("run"))


def test_another_number_or_another_group_makes_the_steps_that_read_it_stale(city, capsys):
    write(city, "for_older", groups={"older": {"constants": {"walk_limit": 1}}})
    args = [str(city), "--scenario", "for_older", "--option", "households=60"]
    assert main(["run", *args, "-q", "--no-compile"]) in (0, None)

    def stale() -> str:
        capsys.readouterr()
        main(["status", str(city / "runs" / "for_older")])
        return capsys.readouterr().out

    assert "up to date" in stale()
    write(city, "for_older", groups={"older": {"constants": {"walk_limit": 2}}})
    assert "tour_mode" in (said := stale()) and "make_tours" not in said
    write(city, "for_older", groups={"older": {"constants": {"walk_limit": 1}}})
    assert "up to date" in stale()
    (city / "segments.yaml").write_text(SEGMENTS.replace("50", "55"), encoding="utf-8")
    assert "tour_mode" in stale()


def test_two_scenarios_that_differ_in_a_group_are_two(city):
    for name, x in {"a": 1, "b": 1, "c": 2}.items():
        write(city, name, description=name, groups={"older": {"constants": {"walk_limit": x}}})
    a, b, c = (_said(ProjectDecl.load(city, scenario=name).scenario) for name in "abc")
    assert a == b != c


@pytest.mark.slow  # up to 6 s of CPU time on a slow machine
def test_who_gains_is_told_for_a_group_as_for_all(city):
    write(city, "for_all", **CHANGE)
    write(city, "for_group", groups={"everyone": CHANGE})
    run(city, "base", homes=60)
    told = []
    for name in ("for_all", "for_group"):
        run(city, name, name, homes=60)
        assert main(["compare", name, str(city), "--benefits", "--by", "households.income"]) in (0, None)
        told.append(pl.read_csv(city / "runs" / name / "compare" / "benefits.csv"))
    assert told[0].height > 1 and told[0].equals(told[1])


@pytest.mark.slow  # up to 6 s of CPU time on a slow machine
def test_who_gains_starts_with_the_groups_of_the_scenario(city, capsys):
    people = {"older": {"persons": "age >= 50"}, "poor": {"households": "income < 40000"}}
    (city / "segments.yaml").write_text(yaml.safe_dump(people), encoding="utf-8")
    write(city, "for_two", groups={"older": CHANGE, "poor": {"constants": {"walk_limit": 2}}})
    run(city, "base", homes=200)
    run(city, "for_two", "for_two", homes=200)
    board = Board(city)
    said = board.gains("base", ["for_two"], run="for_two")
    assert said["by"]["table"] == "groups" and said["theirs"] and said["unit"] == "persons"
    assert [g.get("name", "the rest") for g in said["groups"]] == ["older", "poor", "the rest"]
    older, poor, rest = said["groups"]
    alone = board.gains("base", ["for_two"], people["older"], run="for_two")["total"]
    assert (older["rows"], older["money"]) == (alone["rows"], pytest.approx(alone["money"]))
    both = board.gains("base", ["for_two"], people["poor"], run="for_two")
    assert poor["rows"] < both["total"]["rows"] == sum(g["rows"] for g in both["groups"])  # who is in both is older
    assert [g["name"] for g in both["groups"]] == ["older", "poor"]  # nobody else is left
    assert sum(g["rows"] for g in said["groups"]) == said["total"]["rows"]
    assert (rest["money"]["value"], rest["minutes"]["value"]) == (0, 0) and older["money"]["value"] != 0
    capsys.readouterr()
    assert main(["compare", "for_two", str(city), "--benefits"]) in (0, None)
    assert re.search(r"changed for +persons.*\n +older .*\n +poor .*\n +everybody else ", capsys.readouterr().out)
    by_income = board.gains("base", ["for_two"], run="for_two", by=("households", "income"))
    assert by_income["unit"] == "households" and by_income["theirs"]
    (city / "segments.yaml").write_text("{}", encoding="utf-8")  # a run is read without them too
    assert not Board(city).gains("base", ["for_two"], run="for_two")["theirs"]
