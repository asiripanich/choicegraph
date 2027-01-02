"""Tables and columns in the app: what each column holds, changed over the starter's (ui/tables.py)."""

import pytest
import yaml

from choicegraph.core.editing.spec_edits import EditError
from choicegraph.ui import settings_pages
from choicegraph.ui.project_view import Workspace
from citydata import child_of, copy_city

FILE = "packages/travel/entities.yaml"
AGE = ("persons", "attrs", "age")
STARTER = """
entities:
  zones: {key: zone_id, attrs: [parking_cost, is_cbd]}
  households:
    key: hh_id
    attrs: {income: , cars: {codes: [0, 1, 2]}}
    as: hh
    derived: {income_k: "clip(income / 1000, 10, 250)", income_group: "where(income_k < 60, 'low', 'high')"}
    links: {home_zone: {to: zones}}
    checks:
      - {that: income >= 0, level: warn, says: nobody owes money}
  persons:
    key: person_id
    attrs: {age: {type: int, min: 0, max: 120, unit: years}, has_licence: bool, worker: bool}
    as: person
    derived: {licensed_adult: age >= 17 and has_licence}
    links: {household: {to: households, back: members}}
"""


@pytest.fixture
def ws(tmp_path):
    parent = copy_city(tmp_path / "parent")
    file = parent / FILE
    said, own = yaml.safe_load(file.read_text()), yaml.safe_load(STARTER)
    file.write_text(yaml.safe_dump({"entities": {**said["entities"], **own["entities"]}}, sort_keys=False))
    return Workspace(child_of(parent, tmp_path / "child"))


def put(ws, *at, value, **more) -> dict:
    """The table's page once a thing of it is set, or a key of it."""
    return ws.edit("", FILE, "set_column", {"at": list(at), "value": value, "page": f"tables/{at[0]}", **more})["page"]


def said(ws) -> dict | None:
    """What the project's own file says, but for the keys of the tables."""
    file = ws.root / FILE
    if not file.exists():
        return None
    raw = yaml.safe_load(file.read_text(encoding="utf-8"))["entities"]
    assert all("key" in body for body in raw.values())
    return {table: {k: v for k, v in body.items() if k != "key"} for table, body in raw.items()}


def items(ws) -> list[dict]:
    return [i for g in ws.changes()["groups"] for i in g["items"]]


def thing(page: dict, part: str, name: str) -> dict:
    return next(x for x in page["parts"][part] if x["name"] == name)


def rows(page: dict, part: str, name: str) -> dict[str, dict]:
    return {r["path"][-1]: r for r in thing(page, part, name)["rows"]}


def test_a_table_shows_what_each_column_holds_and_who_says_so(ws):
    page = settings_pages.page(ws, "tables/persons")
    assert (page["page"], page["key"], page["file"]) == ("tables/persons", "person_id", FILE)
    assert {"zones", "households", "persons"} <= {t["name"] for t in page["tables"]}
    age = thing(page, "attrs", "age")
    assert (age["holds"], age["own"]) == ("whole number, 0 to 120, years", False)
    assert list(rows(page, "attrs", "age")) == ["type", "min", "max", "missing", "unit", "description"]
    assert list(rows(page, "attrs", "worker")) == ["type", "missing", "unit", "description"]
    assert "table persons" in age["used"]  # licensed_adult reads it
    assert thing(page, "links", "household")["holds"] == "households, seen from there as members"
    houses = settings_pages.page(ws, "tables/households")
    assert thing(houses, "attrs", "cars")["codes"] == ["0", "1", "2"]
    assert thing(houses, "checks", "income >= 0")["holds"] == "only says so"
    with pytest.raises(EditError, match="no table firms"):
        settings_pages.page(ws, "tables/firms")


def test_the_file_says_only_what_is_other_than_the_starter(ws):
    page = put(ws, *AGE, "max", value="110")
    assert said(ws) == {"persons": {"attrs": {"age": {"max": 110}}}}
    top = rows(page, "attrs", "age")["max"]
    assert (top["value"], top["below"], top["written"], top["from"]) == (110, 120, True, "this project")
    (item,) = items(ws)
    assert (item["name"], item["at"], item["was"], item["now"]) == ("persons.age", "largest", "120", "110")
    assert item["key"] == top["path"] and item["group"] == "page:tables"  # by which the page knows the row it is of
    put(ws, *AGE, "max", value="null")  # no limit, though the starter has one
    assert said(ws) == {"persons": {"attrs": {"age": {"max": None}}}}
    assert ws._loaded().declarations.entities["persons"].attrs["age"].max is None
    put(ws, *AGE, "max", value="120")
    assert said(ws) is None and items(ws) == []


def test_another_type_takes_along_what_does_not_go_with_it(ws):
    page = put(ws, *AGE, "type", value=[["1", "young"], ["2", ""]])
    assert said(ws)["persons"]["attrs"]["age"] == {
        "codes": {1: "young", 2: None},
        "type": None,
        "min": None,
        "max": None,
    }
    assert thing(page, "attrs", "age")["holds"] == "2 codes, years"
    put(ws, *AGE, "type", value=[["a", ""], ["b", ""]])
    assert said(ws)["persons"]["attrs"]["age"]["codes"] == ["a", "b"]
    put(ws, *AGE, "type", value="float")
    put(ws, *AGE, "type", value="")
    assert said(ws) is None
    put(ws, "zones", "attrs", "is_cbd", "type", value="bool")  # which the starter only names
    assert said(ws) == {"zones": {"attrs": {"is_cbd": {"type": "bool"}}}}
    with pytest.raises(EditError, match="two of the codes are the same"):
        put(ws, *AGE, "type", value=[["1", ""], ["1", ""]])


def test_what_does_not_load_is_refused_in_the_loaders_words(ws):
    for at, value, why in (
        ((*AGE, "max"), "-5", "min: 0 is above max: -5"),
        ((*AGE, "max"), "old", "expected a number"),
        (("persons", "derived", "licensed_adult"), "age >", "cannot parse"),
    ):
        with pytest.raises(EditError, match=why):
            put(ws, *at, value=value)
    with pytest.raises(EditError, match="persons has household already"):
        put(ws, "persons", "attrs", "household", value={}, new=True)
    with pytest.raises(EditError, match="does not say what a table"):
        ws.edit("", "packages/other/entities.yaml", "set_column", {"at": ["persons"], "value": None})
    assert said(ws) is None


def test_new_columns_formulas_links_checks_and_tables(ws):
    put(ws, "persons", "attrs", "ebike", value={"type": "bool", "unit": "", "description": "has one"}, new=True)
    put(ws, "persons", "attrs", "note", value={"type": None}, new=True)
    put(ws, "persons", "derived", "old", value="age > 80", new=True)
    put(ws, "persons", "links", "friend", value={"to": "persons"}, new=True)
    put(ws, "persons", "links", "friend", "missing", value=True)
    put(ws, "persons", "checks", "age < 111", value={"level": "warn", "says": "nobody is"}, new=True)
    put(ws, "persons", "checks", "age < 111", "level", value="error")
    ws.edit("", FILE, "set_column", {"at": ["firms"], "value": {"key": "firm_id"}, "new": True})
    assert said(ws) == {
        "persons": {
            "attrs": {"ebike": {"type": "bool", "description": "has one"}, "note": None},
            "derived": {"old": "age > 80"},
            "links": {"friend": {"to": "persons", "missing": "ok"}},
            "checks": [{"that": "age < 111", "says": "nobody is"}],
        },
        "firms": {},
    }
    found = items(ws)
    assert [i["name"] for i in found] == ["persons.ebike", "persons.note", "persons.old", "persons.friend", "check of persons: age < 111", "firms"]  # fmt: skip
    assert all(i["added"] for i in found)
    put(ws, "persons", "attrs", "note", value=None)  # Delete
    assert "note" not in said(ws)["persons"]["attrs"]
    for i in items(ws):
        ws.undo({"items": [i["id"]]})
    assert said(ws) is None


def test_a_formula_a_link_and_a_check_of_the_starter_change_and_come_back(ws):
    put(ws, "persons", "derived", "licensed_adult", value="age >= 18 and has_licence")
    put(ws, "persons", "links", "household", "missing", value=True)
    page = put(ws, "households", "checks", "income >= 0", "level", value="none")
    assert said(ws) == {
        "persons": {
            "derived": {"licensed_adult": "age >= 18 and has_licence"},
            "links": {"household": {"to": "households", "missing": "ok"}},
        },
        "households": {"checks": [{"that": "income >= 0", "level": "none"}]},
    }
    assert ws._loaded().declarations.entities["households"].checks == []
    off = thing(page, "checks", "income >= 0")
    assert off["holds"] == "not checked" and off["rows"][0]["value"] == "none"  # it stays on the page
    ws.undo({"step": "page:tables"})
    assert said(ws) is None and items(ws) == []


def test_the_projects_own_lines_and_comments_stay(ws):
    file = ws.root / FILE
    file.parent.mkdir(parents=True, exist_ok=True)
    text = "entities:\n  # mine\n  persons:\n    key: person_id\n    attrs: {age: {max: 99}, pet: str}   # from the survey\n"
    file.write_text(text, encoding="utf-8")
    assert [(i["name"], i["was"], i["now"], i["here"]) for i in items(ws)] == [("persons.age", "120", "99", False)]
    put(ws, *AGE, "min", value="5")
    assert "# mine" in file.read_text() and "# from the survey" in file.read_text()
    assert said(ws)["persons"]["attrs"] == {"age": {"max": 99, "min": 5}, "pet": "str"}
    ws.undo({"items": [i["id"] for i in items(ws) if i["here"]]})
    assert file.read_text(encoding="utf-8") == text
    ws.undo({"all": True})  # as the starter has it, but for what only the project has
    assert said(ws) == {"persons": {"attrs": {"pet": "str"}}}


def test_the_tables_keep_their_order_when_one_of_them_changes(ws):
    def names() -> list[str]:
        return [t["name"] for t in settings_pages.page(ws, "tables")["tables"]]

    before = names()
    put(ws, *AGE, "max", value="110")
    assert names() == before and before[0] == "zones"
    put(ws, "firms", value={"key": "firm_id"}, new=True)
    assert names() == [*before, "firms"]
