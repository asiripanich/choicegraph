"""attrs: that say what a column holds, and the input checks made from them."""

import polars as pl
import pytest
import yaml

import choicegraph
from choicegraph import DataError, SpecError
from choicegraph.cli import main as cli
from choicegraph.core.check.graph import describe
from choicegraph.core.packages.columns import ColumnDecl, parse_attrs, parse_checks
from choicegraph.core.world.input_checks import column_problems
from projects import write_project

ENTITIES = """
entities:
  households:
    key: hh_id
    attrs: {size: {type: int, min: 1, max: 8, unit: persons}, income: {type: float}, note: }
    checks:
      - {that: size == count(members), says: size counts the members}
  persons:
    key: person_id
    attrs:
      age: {type: int, min: 0, max: 120, unit: years}
      ptype: {codes: {1: worker, 2: retired}}
      worker: bool
      plan: {codes: [M, N, H], missing: ok}
    links: {household: {to: households, back: members}}
    derived: {is_retired: ptype == 2}
    checks:
      - {that: not is_retired or age >= 65, level: warn, says: retirees are 65 or older}
"""
HH = {"hh_id": [1, 2], "size": [2, 1], "income": [10, 20], "note": [None, "x"]}
PEOPLE = {
    "person_id": [1, 2, 3],
    "age": [40, 70, 30],
    "ptype": [1, 2, 1],
    "worker": [True, False, True],
    "plan": [None, "M", "H"],
}


def project(tmp_path, households=(), persons=(), homes=(1, 1, 2), entities=ENTITIES):
    hh, people = {**HH, **dict(households)}, {**PEOPLE, **dict(persons)}
    data = f"""import polars as pl

def build(world, **_):
    world.add("households", pl.DataFrame({hh!r}, strict=False))
    world.add("persons", pl.DataFrame({people!r}, strict=False))
    world.link("persons.household", {people["person_id"]!r}, {list(homes)!r})
"""
    return write_project(tmp_path, data, entities, package="p")


def report(tmp_path, **kw):
    with pytest.raises(DataError) as exc:
        choicegraph.open(project(tmp_path, **kw))
    return str(exc.value).splitlines()


def test_good_inputs_pass_and_are_left_as_they_are(tmp_path, recwarn):
    cg = choicegraph.open(project(tmp_path))
    assert not recwarn.list
    assert cg.view("households")["income"].dtype == pl.Int64  # whole numbers will do for a float


def test_one_report_lists_every_problem(tmp_path):
    lines = report(
        tmp_path,
        households={"size": [9, 1], "income": ["a", "b"]},
        persons={"age": [-1, 121, None], "ptype": [1, 2, 9], "worker": [1, 0, 1], "plan": ["M", "x", None]},
        homes=(1, 1, 7),
    )
    assert lines[0] == "input checks found 10 problems:"
    assert [line.strip() for line in lines[1:]] == [
        "households.size: 1 row above 8, e.g. hh_id 1",
        "households.income: holds String, not float",
        "persons.age: 1 row with no value, e.g. person_id 3",
        "persons.age: 1 row below 0, e.g. person_id 1",
        "persons.age: 1 row above 120, e.g. person_id 2",
        "persons.ptype: 1 row with a value that is not one of its codes (9), e.g. person_id 3",
        "persons.worker: holds Int64, not bool",
        "persons.plan: 1 row with a value that is not one of its codes (x), e.g. person_id 2",
        "persons.household: 1 row points to households that don't exist (7), e.g. person_id 3",
        "households: 2 rows not 'size == count(members)': size counts the members, e.g. hh_id 1, 2",
    ]


def test_whole_numbers_stored_as_floats_are_int(tmp_path):
    choicegraph.open(project(tmp_path, persons={"age": [40.0, 70.0, 30.0], "ptype": [1.0, 2.0, 1.0]}))
    lines = report(tmp_path, persons={"age": [40.5, None, 30.0]})
    assert [line.strip() for line in lines[1:]] == [  # and not that person 2, who is retired, is not 65 or older
        "persons.age: 1 row with no value, e.g. person_id 2",
        "persons.age: 1 row not a whole number (40.5), e.g. person_id 1",
    ]


def test_a_warning_reports_and_carries_on(tmp_path):
    with pytest.warns(UserWarning, match="65 or older, e.g. person_id 2"):
        choicegraph.open(project(tmp_path, persons={"age": [40, 60, 30]}))
    lines = report(tmp_path, persons={"age": [40, 60, 130]})  # errors and warnings in one report
    assert len(lines) == 3 and lines[2].endswith("(warning)")


def test_a_check_and_the_page_of_tables_keep_the_spaces_of_a_label(tmp_path, capsys):
    entities = ENTITIES.replace("size == count(members), says", "\"note is  not 'two  words'\", says")
    entities = entities.replace("note is  not", "note  !=").replace(
        "ptype == 2}", "ptype == 2, both: \"household.note  == 'M  N'\"}"
    )
    lines = report(tmp_path, households={"note": ["two words", "two  words"]}, entities=entities)
    assert len(lines) == 2 and "households: 1 row not" in lines[1] and "hh_id 2" in lines[1]
    assert cli(["tables", str(tmp_path)]) == 0
    text = capsys.readouterr().out
    assert "`note != 'two  words'`" in text and "| `both` | `household.note == 'M  N'` |" in text


def test_a_formula_that_cannot_be_worked_out_is_reported(tmp_path):
    lines = report(tmp_path, persons={"age": ["a", "b", "c"]})
    assert "persons.age: holds String, not int" in lines[1]
    assert "could not be worked out" in lines[2]


def test_check_reports_codes_that_do_not_exist(tmp_path):
    bad = ENTITIES.replace("ptype == 2}", "ptype == 3, alone: household.size == 1 and plan == 'Z'}")
    bad = bad.replace("size == count(members)", "\"size >= count(members, ptype == '1')\"")
    problems = describe(project(tmp_path, entities=bad)).problems
    assert len(problems) == 3
    assert any("persons.is_retired: compares ptype with 3" in p and "(1, 2)" in p for p in problems)
    assert any("persons.alone: compares plan with 'Z'" in p for p in problems)
    assert any("households.checks[0]: compares ptype with '1'" in p for p in problems)


def test_check_reports_codes_in_a_spec(tmp_path):
    proj = project(tmp_path)
    pkg = proj / "packages" / "p"
    (pkg / "package.yaml").write_text("package: p\nsteps:\n  - {model: m.yaml, as: choice}\n")
    spec = {
        "model": "m",
        "unit": "persons",
        "filter": "chooser.ptype == 7",
        "alternatives": ["a", "b"],
        "utilities": ["p.x[alt] * (chooser.plan == 'Q')", "p.x[alt] * (chooser.plan == 'M')"],
        "coefficients": "m.csv",
    }
    (pkg / "m.yaml").write_text(yaml.safe_dump(spec))
    (pkg / "m.csv").write_text("name,a,b\nx,0,1\n")
    problems = [p for p in describe(proj).problems if "codes" in p]
    assert len(problems) == 2, describe(proj).problems
    assert "chooser.ptype with 7" in " ".join(problems) and "chooser.plan with 'Q'" in " ".join(problems)


@pytest.mark.parametrize("wrong, right", [("a", "b"), ("b", "a")])
def test_check_reports_codes_in_an_attribute_of_any_alternative(tmp_path, wrong, right):
    """Every alternative's utility has the same text; the attribute it names differs."""
    proj = project(tmp_path)
    pkg = proj / "packages" / "p"
    (pkg / "package.yaml").write_text("package: p\nsteps:\n  - {model: m.yaml, as: choice}\n")
    spec = {
        "model": "m",
        "unit": "persons",
        "alternatives": ["a", "b"],
        "attributes": {wrong: {"x": "chooser.ptype == 9"}, right: {"x": "chooser.ptype == 2"}},
        "utilities": ["p.b * where(x, 1, 2)"],
        "coefficients": "m.csv",
    }
    (pkg / "m.yaml").write_text(yaml.safe_dump(spec))
    (pkg / "m.csv").write_text("name,value\nb,1\n")
    problems = describe(proj).problems
    assert len(problems) == 1 and "compares chooser.ptype with 9, which is not one of the codes" in problems[0]


def test_packages_share_a_column(tmp_path):
    proj = project(tmp_path)
    other = proj / "packages" / "q"
    other.mkdir()
    (proj / "project.yaml").write_text("run: [p, q]\ndata: data.py:build\n")
    (other / "package.yaml").write_text("package: q\n")
    (other / "entities.yaml").write_text("entities: {persons: {key: person_id, attrs: [age]}}")
    assert choicegraph.open(proj).declarations.entities["persons"].attrs["age"].max == 120
    (other / "entities.yaml").write_text("entities: {persons: {key: person_id, attrs: {age: {type: int, max: 99}}}}")
    with pytest.raises(SpecError, match="age in q and .*say different things"):
        choicegraph.open(proj)


@pytest.mark.parametrize(
    "attrs, says",
    [
        ("{age: {type: number}}", "type: is one of"),
        ("{age: {typ: int}}", "unknown keys"),
        ("{age: {min: 0}}", "min: is for a column of type int or float"),
        ("{age: {type: int, min: 5, max: 1}}", "above max"),
        ("{age: {type: int, max: old}}", "max: is a number"),
        ("{plan: {codes: [yes, no]}}", "quote it"),
        ("{plan: {codes: [1, M]}}", "all whole numbers or all text"),
        ("{plan: {type: int, codes: [M]}}", "its codes are str"),
        ("{plan: {type: int, missing: true}}", "missing: takes ok"),
        ("{plan: {missing: ok}}", "needs a type"),
        ("[{age: int}]", "list of names"),
    ],
)
def test_bad_columns_are_refused(attrs, says):
    with pytest.raises(SpecError, match=says):
        parse_attrs(yaml.safe_load(attrs), "attrs")


def test_bad_checks_are_refused_and_names_stay_a_list():
    with pytest.raises(SpecError, match="level: is error or warn"):
        parse_checks([{"that": "a > 1", "level": "info"}], "checks")
    with pytest.raises(SpecError, match="that: formula"):
        parse_checks(["a > 1"], "checks")
    assert parse_attrs(["a", "b"], "attrs") == {"a": ColumnDecl(), "b": ColumnDecl()}


def test_tables_command_describes_the_columns(tmp_path, capsys):
    assert cli(["tables", str(project(tmp_path))]) == 0
    text = capsys.readouterr().out
    assert "| `age` | int | years | 0 to 120 | no |  |" in text
    assert "| `ptype` | int |  | 1 worker, 2 retired | no |  |" in text
    assert "- `household` links to `households`" in text and "| `is_retired` | `ptype == 2` |" in text


def test_not_a_number_is_a_missing_value():
    values, keys = pl.Series([1.0, float("nan")]), pl.Series("id", [7, 8])
    assert column_problems(values, keys, ColumnDecl("float")) == ["1 row with no value, e.g. id 8"]
    assert column_problems(values, keys, ColumnDecl("float", missing=True)) == []
    endless = pl.Series([float("inf"), float("-inf")])  # told once, not again as below min or above max
    assert column_problems(endless, keys, ColumnDecl("float", min=0, max=5)) == [
        "2 rows with an infinite value, e.g. id 7, 8"
    ]
