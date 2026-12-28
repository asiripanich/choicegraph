"""The parts of a spec beside its terms, and what the app says a name in an expression is."""

import ast

import pytest
import yaml

from choicegraph.ui.model import read_model, tokens
from choicegraph.ui.parts import given_by, nest_tree, read_parts
from choicegraph.ui.workspace import Workspace
from citydata import copy_city
from pnr_capacity_project import make as make_lots

SPEC = """\
model: m
unit: persons
alternatives: [car, bus, train]
sets: {pt: [bus, train]}
od: {orig: chooser.home, dest: chooser.work, period: AM}
sample:
  size: 30
prepare:
  derived:
    old: age >= 65
    age: age
  python: code.windows
  adds: [window]
attributes:
  cost: 0
  for alt in pt:
    time: >-
      od[alt].ivt
      + 1
  car: {time: od.car_time}
utilities:
  - p.b * time
availability:
  car: chooser.old and chooser.window > 0
  for alt in pt: od[alt].ivt < 999
nests:
  pt: pt
"""


@pytest.fixture(scope="module")
def ws(tmp_path_factory):
    return Workspace(copy_city(tmp_path_factory.mktemp("parts") / "city", "travel", "landuse", "housing"))


@pytest.fixture(scope="module")
def tour_mode(ws):
    return next(s for s in ws.steps()["steps"] if s["label"] == "tour_mode")["id"]


def test_every_entry_is_read_as_written_with_its_line_and_the_alternatives_it_holds_for():
    parts = read_parts(SPEC, yaml.safe_load(SPEC), "utilities", tokens)
    got = {(p.section, p.name, p.under): p for p in parts}
    time = got["attributes", "time", "for alt in pt"]
    assert time.text == "od[alt].ivt + 1" and time.alternatives == ["bus", "train"]
    assert SPEC.splitlines()[time.line - 1].strip() == "time: >-"
    assert got["attributes", "time", "car"].alternatives == ["car"] and got["attributes", "cost", ""].text == "0"
    assert got["availability", "", "for alt in pt"].text == "od[alt].ivt < 999"
    assert got["prepare", "old", ""].text == "age >= 65" and got["prepare", "adds:", ""].text == "[window]"
    assert got["settings", "sample.size", ""].text == "30"
    assert not [p for p in parts if p.name.startswith(("utilities", "nests"))]


def test_one_condition_for_every_alternative_is_one_entry():
    text = "unit: tours\nalternatives_from: zones\nutilities:\n  - 0\navailability: >\n  dest.jobs > 0\n"
    (part,) = [p for p in read_parts(text, yaml.safe_load(text), "utilities", tokens) if p.section == "availability"]
    assert (part.name, part.under, part.text, part.line) == ("", "", "dest.jobs > 0", 5)


def test_nests_are_a_tree_from_the_root_with_the_alternatives_in_no_nest():
    tree = nest_tree(yaml.safe_load(SPEC))
    assert [c["name"] for c in tree["children"]] == ["pt", "car"]
    assert [c["name"] for c in tree["children"][0]["children"]] == ["bus", "train"]
    loop = nest_tree({"alternatives": ["a"], "nests": {"root": ["x"], "x": ["y"], "y": ["x", "a"]}})
    assert loop["children"][0]["children"][0]["children"][0] == {"name": "x", "children": []}  # it ends
    assert nest_tree({"alternatives": ["a"]}) is None


def test_a_logsum_spec_is_given_the_steps_prepared_columns_and_its_logsum_inputs():
    own = {
        "prepare": {"derived": {"purpose": "'work'", "duration": 9}},
        "logsums": {"mode": "mode.yaml", "other": "other.yaml"},
        "logsum_inputs": {"mode": {"duration": 0}, "other": {"purpose": "x"}},
    }
    assert given_by(own, "mode.yaml") == {"purpose": "'work'", "duration": "0"}


def test_a_click_on_a_name_answers_with_its_definition(ws, tour_mode):
    model = ws.step(tour_mode)["model"]
    names, parts = model["names"], model["parts"]
    term = next(t for t in model["terms"] if "wtp_ivt" in t["coefficients"])
    refs = {t["text"]: t["ref"] for t in term["tokens"]}
    assert refs["ivt"] == "ivt" and refs["p.wtp_ivt"] is None  # a coefficient has its rows beside the terms
    ivt = names["ivt"]
    assert ivt["kind"] == "attribute" and "0 for drive_alone" in ivt["says"]
    assert [parts[i]["text"] for i in ivt["parts"]] == ["od[alt].ivt"]
    assert parts[ivt["parts"][0]]["alternatives"] == ["train", "bus", "ferry"]
    assert [parts[i]["text"] for i in names["income_group"]["parts"]] == ["hh.income_group"]
    assert "from chooser.home_zone to chooser.dest_zone, in period chooser.period" in names["od.dist"]["says"]
    assert "of households" in names["hh.cars"]["says"]


def test_a_column_answers_with_the_step_that_writes_it_or_its_formula(ws):
    names: dict = {}
    for s in ws.steps()["steps"]:
        names |= (ws.step(s["id"]).get("model") or {"names": {}})["names"]
    assert all(n["says"] or n["parts"] for n in names.values())  # every name that can be clicked has an answer
    assert names["travel.logsum"]["kind"] == "measure" and names["travel.logsum"]["steps"] == ["travel.accessibility"]
    assert names["chooser.period"]["rows"] == ["travel.make_tours"] and not names["chooser.period"]["steps"]
    assert "".join(t["text"] for t in names["hh.income_k"]["formula"]) == "clip(income / 1000, 10, 250)"


def test_a_new_term_is_offered_the_columns_that_are_filled_by_then(ws):
    from choicegraph.core.packages.decl import Declarations, EntityDecl, LinkDecl
    from choicegraph.ui.parts import Names

    offered = ws.step("travel.tour_mode")["model"]["offered"]
    assert {"chooser.purpose", "chooser.home_zone", "person.age", "person.licensed_adult"} <= set(offered)

    derived = {"busy": "count(tours) > 2", "far": "home.distance > 9"}
    declared = Declarations(
        entities={
            "persons": EntityDecl("persons", "person_id", {}, derived),
            "homes": EntityDecl("homes", "home_id", {}, {"distance": "2 * miles", "near": "miles < 1"}),
            "tours": EntityDecl("tours", "tour_id"),
        },
        links={
            "persons.home": LinkDecl("home", "persons", "homes"),
            "tours.person": LinkDecl("person", "tours", "persons", back="tours"),
        },
    )
    names = Names({}, [], tokens, declared, {}, {}, {}, "persons", None)

    def got(*later: str) -> set[str]:
        return {c for c in names.offered(set(later), ["persons", "homes"]) if not c.endswith(("_id", ".weight"))}

    assert got() == {"chooser.busy", "chooser.far", "home.distance", "home.near"}
    assert got("tours rows") == {"chooser.far", "home.distance", "home.near"}  # no tour to count yet
    assert got("homes.miles") == {"chooser.busy"}  # nor what is worked out from a column nobody has written
    assert got("persons.home") == {"chooser.busy"}
    assert got("homes rows") == got()  # the inputs have homes, whoever adds more


def test_a_prepared_column_of_the_same_name_reads_the_tables_own(tmp_path):
    from choicegraph.core.packages.decl import Declarations, EntityDecl
    from choicegraph.ui.parts import Names

    (tmp_path / "m.yaml").write_text(SPEC)
    view = read_model(tmp_path / "m.yaml", lambda name: None, "m.yaml")
    declared = Declarations(entities={"persons": EntityDecl("persons", "person_id", {}, {"age": "2020 - born"})})

    def ask(given):
        names = Names(view.raw, view.parts, tokens, declared, {}, {}, {}, "persons", given)
        view.explain(names)
        return names.json()

    names = ask(None)
    old = next(p for p in view.parts if p.name == "old")
    age = next(p for p in view.parts if p.name == "age")
    assert names["chooser.old"]["parts"] == [old.index] and names["chooser.window"]["says"] == "Made by python code."
    assert old.tokens[0].ref == "chooser.age" and names["chooser.age"]["parts"] == [age.index]
    assert "".join(t["text"] for t in names[age.tokens[0].ref]["formula"]) == "2020 - born"
    # as another step's logsum spec, its own prepare: is not used
    names = ask({"old": "False"})
    assert not names["chooser.old"]["parts"] and names["chooser.old"]["formula"][0]["text"] == "False"


def test_a_prepared_1_that_a_step_fills_in_is_an_amount_and_a_yes_or_no_is_not(tmp_path):
    from choicegraph.core.packages.decl import Declarations, EntityDecl
    from choicegraph.ui.parts import Names

    prepare = '    occup: 1   # set by the step\n    joint: "False"\n    old: age >= 65\n'
    (tmp_path / "m.yaml").write_text(SPEC.replace("    old: age >= 65\n", prepare))
    view = read_model(tmp_path / "m.yaml", lambda name: None, "m.yaml")
    declared = Declarations(entities={"persons": EntityDecl("persons", "person_id", {}, {})})
    names = Names(view.raw, view.parts, tokens, declared, {}, {}, {}, "persons", None)

    def yes_no(text):
        return names.yes_no(ast.parse(text, mode="eval").body)

    assert not yes_no("chooser.occup") and not yes_no("chooser.occup * (chooser.old == 1)")
    assert yes_no("chooser.joint") and yes_no("chooser.old") and yes_no("1")


def test_a_column_of_the_lot_on_the_way_says_whose_it_is(tmp_path):
    ws = Workspace(make_lots(tmp_path, "{}"))
    path = tmp_path / "packages/trips/models/modes.yaml"
    path.write_text(path.read_text().replace("- is_PNR * p.pnr\n", "- is_PNR * p.pnr * via.pnr_spaces\n"))
    step = next(s for s in ws.steps()["steps"] if s["label"] == "tour_mode_choice")["id"]
    names = ws.step(step)["model"]["names"]
    assert "Of the zone chooser.pnr_zone" in names["via.pnr_spaces"]["says"]
    assert "from via" not in names["ov.DRIVE_TIME"]["says"] and "to chooser.pnr_zone" in names["ov.DRIVE_TIME"]["says"]


def test_a_name_in_a_count_of_other_rows_is_a_column_of_those_rows(tmp_path):
    from choicegraph.core.packages.decl import Declarations, EntityDecl, LinkDecl
    from choicegraph.ui.parts import Names

    spec = """unit: households
prepare:
  derived:
    adults: count(members, (age >= 18) and work.jobs > 0) + size
alternatives: [stay, go]
utilities:
  - p.b[alt] * chooser.adults
"""
    (tmp_path / "m.yaml").write_text(spec)
    view = read_model(tmp_path / "m.yaml", lambda name: None, "m.yaml")
    entities = {
        "households": EntityDecl("households", "hh_id", {}, {"size": "2"}),
        "persons": EntityDecl("persons", "person_id", {}, {"age": "2020 - born"}),
        "zones": EntityDecl("zones", "zone_id", {}, {"jobs": "1"}),
    }
    links = {
        "persons.household": LinkDecl("household", "persons", "households", back="members"),
        "persons.work": LinkDecl("work", "persons", "zones"),
    }
    declared = Declarations(entities=entities, links=links)
    written = {"persons rows": ["a.people"], "persons.born": ["a.born"]}
    names = Names(view.raw, view.parts, tokens, declared, {}, {}, written, "households", None)
    view.explain(names)
    [part] = [p for p in view.parts if p.name == "adults"]
    said = {t.text: names.found[t.ref] for t in part.tokens if t.ref}
    assert said["members"].says == "The rows of persons that belong to each row of households."
    assert {n: m.column for n, m in said.items() if m.column} == {
        "age": ("persons", "age"),
        "work.jobs": ("zones", "jobs"),
        "size": ("households", "size"),
    }
    assert names.sources("adults", part.text) == (["a.people", "a.born"], [])
