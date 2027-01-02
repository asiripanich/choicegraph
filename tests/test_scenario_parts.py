"""What a scenario changes, taken apart (core.settings.scenario_parts), and how much each part did (core.compare_results.effect_of_each_change)."""

import itertools
import random

import pytest
import yaml

from choicegraph.core.compare_results import effect_of_each_change
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.settings.scenario_parts import Parts
from choicegraph.errors import SpecError
from choicegraph.ui.change_by_part import several
from citydata import copy_city


# --------------------------------------------------------------------------- the arithmetic
def shapley(value, k: int) -> list[float]:
    """The mean over every order of the parts, written as the definition has it."""
    orders = list(itertools.permutations(range(k)))
    out = [0.0] * k
    for order in orders:
        for n, i in enumerate(order):
            out[i] += value(frozenset(order[: n + 1])) - value(frozenset(order[:n]))
    return [x / len(orders) for x in out]


def worked_out(value, weights: effect_of_each_change.Weights) -> float:
    return sum(x * value(those) for those, x in weights.items())


@pytest.mark.parametrize("k", [2, 3, 4, 5, 6])
def test_a_share_is_the_mean_over_every_order_of_the_parts(k):
    """Of up to three parts whatever they do to each other, of more when they act on each other two by two."""
    r = random.Random(k)
    size = k if k <= effect_of_each_change.ALL else 2
    effect = {those: r.uniform(-1, 1) for n in range(1, size + 1) for those in itertools.combinations(range(k), n)}

    def value(those: frozenset) -> float:
        return sum(x for part, x in effect.items() if those.issuperset(part))

    found = [worked_out(value, of) for of in effect_of_each_change.weights(k)]
    assert found == pytest.approx(shapley(value, k))
    assert sum(found) == pytest.approx(value(frozenset(range(k))))
    assert {those for of in effect_of_each_change.weights(k) for those in of} <= set(effect_of_each_change.runs(k))
    rest = effect_of_each_change.rest(k)
    assert rest is None if k <= effect_of_each_change.ALL else worked_out(value, rest) == pytest.approx(0)


def test_what_more_than_two_parts_do_to_each_other_is_said_and_not_shared_out():
    def value(those: frozenset) -> float:
        return len(those) + (10.0 if len(those) == 4 else 0.0)

    found = [worked_out(value, of) for of in effect_of_each_change.weights(4)]
    assert found == pytest.approx([6.0] * 4)  # one alone, eleven as the last
    assert worked_out(value, effect_of_each_change.rest(4)) == pytest.approx(14 - 24)


def test_the_runs_that_it_takes():
    assert [len(effect_of_each_change.runs(k)) for k in (2, 3, 4, 5, 6)] == [4, 8, 10, 12, 14]
    assert all(
        of[0] == frozenset() and of[-1] == frozenset(range(k))
        for k in (2, 3, 4)
        for of in [effect_of_each_change.runs(k)]
    )


def test_the_example_of_the_docs():
    """Car trips of 50,000 Bay Area households: dearer driving, free transit, faster transit."""
    changes = {
        (0,): -10584,
        (1,): -16895,
        (2,): -2320,
        (0, 1): -28855,
        (0, 2): -13104,
        (1, 2): -20238,
        (0, 1, 2): -32417,
    }
    value = {frozenset(): 0, **{frozenset(those): x for those, x in changes.items()}}.__getitem__
    assert [round(worked_out(value, of)) for of in effect_of_each_change.weights(3)] == [-11378, -18101, -2938]
    assert worked_out(value, effect_of_each_change.alone(3)) == -29799


# --------------------------------------------------------------------------- the parts of a scenario
@pytest.fixture()
def city(tmp_path):
    city = copy_city(tmp_path / "city")
    (city / "constants.yaml").write_text("walk_limit: 3\nfares: {train: 1.0, bus: 0.8}\nrate: 0.1\n")
    (city / "scenarios").mkdir()
    with (city / "project.yaml").open("a") as f:
        f.write("skims: {store: skims}\n")  # which is never opened here
    return city


def parts_of(city, body: str, csv: str = "") -> Parts:
    (city / "scenarios" / "all.yaml").write_text(body)
    (city / "scenarios" / "dear.csv").write_text(csv)
    scenario = ProjectDecl.load(city, scenario="all").scenario
    assert scenario is not None
    return Parts.of(scenario, ProjectDecl.load(city))


def said(parts: Parts, *those: str) -> dict:
    """What the file with these parts says, without its description."""
    files = parts.files("one", those)
    out = yaml.safe_load(files["one.yaml"])
    del out["description"]
    return out


BODY = """
constants:
  walk_limit: 0.5
  fares: {bus: 0}
  rate: 0.1
coefficients:
  tour_mode: {b_time: -0.2, file: dear.csv}
skims:
  times: {time: 1.5, dist: 0}
"""
NAMES = ["walk_limit", "fares", "b_time", "tour_mode", "time", "dist"]


def test_each_thing_that_a_scenario_changes_is_a_part(city):
    parts = parts_of(city, BODY, "name,index,value\nb_cost,,-0.7\n")
    assert [p.name for p in parts.parts] == NAMES  # rate: is the project's own
    assert [p.says for p in parts.parts][:2] == ["walk_limit: 0.5", "fares: bus 0"]
    assert said(parts, "fares", "time") == {
        "constants": {"fares": {"bus": 0}, "rate": 0.1},
        "skims": {"times": {"time": 1.5}},
    }
    files = parts.files("one", ["tour_mode"])
    assert files["one.tour_mode.csv"].startswith("name,index,value")
    assert yaml.safe_load(files["one.yaml"])["coefficients"] == {"tour_mode": {"file": "one.tour_mode.csv"}}
    whole = yaml.safe_load(BODY)
    whole["coefficients"]["tour_mode"]["file"] = "one.tour_mode.csv"
    assert said(parts, *NAMES) == whole
    assert said(parts) == {"constants": {"rate": 0.1}}


def test_a_file_with_some_of_the_parts_is_a_scenario_of_the_project(city):
    parts = parts_of(city, BODY, "name,index,value\nb_cost,,-0.7\n")
    for name, text in parts.files("some", ["walk_limit", "tour_mode", "dist"]).items():
        (city / "scenarios" / name).write_text(text)
    decl = ProjectDecl.load(city, scenario="some")
    assert decl.constants.values["walk_limit"] == 0.5 and decl.constants.values["fares"] == {"train": 1.0, "bus": 0.8}
    assert decl.scaling is not None and decl.scaling.factors == {"dist": 0.0}
    assert decl.scenario is not None and [row.file.name for row in decl.scenario.rows] == ["some.tour_mode.csv"]


def test_parts_are_named_and_put_together_by_hand(city):
    more = "parts:\n  transit: [fares, skims.times]\n  driving: tour_mode\n"
    parts = parts_of(city, BODY + more, "name,index,value\nb_cost,,-0.7\n")
    assert [(p.name, [line.short for line in p.lines]) for p in parts.parts] == [
        ("transit", ["fares", "time", "dist"]),
        ("driving", ["b_time", "tour_mode"]),
        ("walk_limit", ["walk_limit"]),
    ]
    assert (
        "parts" not in said(parts, "transit") and said(parts, "driving")["coefficients"]["tour_mode"]["b_time"] == -0.2
    )


def test_a_name_that_stands_for_two_things_is_refused(city):
    body = "constants: {walk_limit: 1, rate: 0.2}\nskims: {times: {rate: 2}}\nparts: {a: rate}\n"
    with pytest.raises(SpecError, match=r"all.yaml:3: parts: a: 'rate' may be constants.rate or skims.times.rate"):
        parts_of(city, body)
    assert [p.name for p in parts_of(city, body.partition("parts")[0]).parts] == [
        "walk_limit", "constants.rate", "skims.times.rate",
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("body", "why"),
    [
        ("constants: {walk_limit: 1}\n", "changes one thing, walk_limit, so there is nothing to tell apart"),
        ("constants: {rate: 0.1}\n", "nothing that the project does not say already"),
        ("constants: {walk_limit: 1, rate: 2}\nparts: {a: [walk_limit, rate]}\n", "changes one thing, a, so"),
        (
            "constants: {walk_limit: 1, rate: 2}\nparts: {a: walk_limt}\n",
            "does not change 'walk_limt'; closest: walk_limit",
        ),
        (
            "constants: {walk_limit: 1, rate: 2}\nparts: {a: rate, b: rate}\n",
            "constants.rate is in the part 'a' already",
        ),
        ("constants: {walk_limit: 1, rate: 2}\nparts: {all: rate}\n", "a column of that name"),
        ("constants: {walk_limit: 1, rate: 2}\nparts: [rate]\n", "maps the name of a part"),
        ("groups: {old: {constants: {rate: 3}}}\n", "changes one thing, rate for old, so"),
        ("skims: {times: {a: 2, b: 2, c: 2, d: 2, e: 2, f: 2, g: 2}}\n", "changes 7 things .* at most 6"),
    ],
)
def test_what_cannot_be_taken_apart_says_why(city, body, why):
    with pytest.raises(SpecError, match=why):
        if wrong := parts_of(city, body).wrong:
            raise SpecError(wrong)


def test_what_changes_for_a_group_alone_is_a_change_of_its_own(city):
    body = (
        "constants: {rate: 2}\nskims: {times: {time: 1.2}}\n"
        "groups:\n  old:\n    skims: {times: {time: 0}}\n  poor:\n    skims: {times: {time: 0.5}}\n    constants: {rate: 1}\n"
    )
    parts = parts_of(city, body)
    assert [(p.name, p.says) for p in parts.parts] == [
        ("rate", "rate: 2"),
        ("time", "time: times 1.2"),
        ("time for old", "time for old: times 0"),
        ("rate for poor", "rate for poor: 1"),
        ("time for poor", "time for poor: times 0.5"),
    ]
    assert said(parts, "time", "time for poor") == {
        "skims": {"times": {"time": 1.2}},
        "groups": {"poor": {"skims": {"times": {"time": 0.5}}}},
    }
    assert said(parts, *(p.name for p in parts.parts)) == yaml.safe_load(body)
    assert said(parts) == {}
    together = parts_of(city, body + "parts: {poorer homes: poor, the old: groups.old, all pay: skims}\n")
    assert [(p.name, len(p.lines)) for p in together.parts] == [
        ("poorer homes", 2), ("the old", 1), ("all pay", 1), ("rate", 1),
    ]  # fmt: skip


def test_a_factor_left_out_is_the_projects_own(city):
    project = city / "project.yaml"
    project.write_text(project.read_text().replace("{store: skims}", "{store: skims, times: {time: 1.2}}"))
    parts = parts_of(city, "skims: {times: {time: 2, dist: 3}}\n")
    assert said(parts, "dist") == {"skims": {"times": {"dist": 3}}}
    assert said(parts, "time") == {"skims": {"times": {"time": 2}}} and said(parts) == {}
    same = parts_of(city, "constants: {walk_limit: 1}\nskims: {times: {time: 1.2, dist: 3}}\n")
    assert [p.name for p in same.parts] == ["walk_limit", "dist"]
    assert said(same, "walk_limit") == {"constants": {"walk_limit": 1}, "skims": {"times": {"time": 1.2}}}
    assert [p.name for p in parts_of(city, "skims: {times: {time: 1, dist: 1}}\n").parts] == ["time", "dist"]


def test_only_what_changes_in_the_project_itself_is_taken_apart(city):
    parts_of(city, "constants: {walk_limit: 1, rate: 2}\n")
    assert several(city, "all")
    (city / "scenarios" / "later.yaml").write_text("extends: all\nconstants: {walk_limit: 2, rate: 3}\n")
    later = ProjectDecl.load(city, scenario="later").scenario
    assert later is not None and "starts from all" in Parts.of(later, ProjectDecl.load(city)).wrong
    assert not several(city, "later")
