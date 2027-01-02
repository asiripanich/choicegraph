"""constants.yaml and c.name: named numbers that specs and formulas read, kept out of the kernels."""

import json
import shutil
from pathlib import Path

import numpy as np
import polars as pl
import pytest
import yaml

import choicegraph
from choicegraph import cli
from choicegraph.core import compile_kernels
from choicegraph.core.check.graph import describe
from choicegraph.core.settings import extends
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.status import status
from choicegraph.core.tables import constants as constants_file, table_formulas as cexpr
from choicegraph.core.tables.constants import Constants
from choicegraph.data import DataContext
from choicegraph.engine import compile_model
from choicegraph.errors import SpecError
from choicegraph.kernels import logsum_numba, logsum_plan
from choicegraph.schema import check
from choicegraph.spec import parse_spec
from citydata import copy_city

TESTS = Path(__file__).resolve().parent
FILE = TESTS / "data" / "constants" / "constants.yaml"
LITERALS = {"c.walk_limit": "3", "c.bike_limit": "12"}  # what the constants say, where the city's spec reads them
FORMULAS = {  # the city's literals that become constants
    "packages/travel/models/tour_mode.yaml": [
        ("od.dist <= 3", "od.dist <= c.walk_limit"),
        ("od.dist <= 12", "od.dist <= c.bike_limit"),
    ],
    "packages/travel/entities.yaml": [
        ("age >= 17 and", "age >= c.driving_age and"),
        ("age < 26 or age >= 65", "age < c.youth_age or age >= c.senior_age"),
    ],
}


def named_city(dest: Path, *packages: str) -> Path:
    """A copy of the test city whose spec and entities read constants (c.name) from its constants.yaml."""
    proj = copy_city(dest, *packages)
    for rel, edits in FORMULAS.items():
        text = (proj / rel).read_text()
        for was, now in edits:
            assert was in text, was
            text = text.replace(was, now)
        (proj / rel).write_text(text)
    shutil.copy(FILE, proj / "constants.yaml")
    return proj


def spec_path(proj: Path) -> Path:
    return proj / "packages" / "travel" / "models" / "tour_mode.yaml"


def with_literals(proj: Path) -> Path:
    """The mode spec with its constants written out as numbers (the same model, no c.name)."""
    text = spec_path(proj).read_text()
    for name, number in LITERALS.items():
        text = text.replace(name, number)
    spec_path(proj).write_text(text)
    return proj


def stopped(folder: Path, **options):
    cg = choicegraph.open(folder, options={**options, "households": 120})
    cg.run_until("tour_mode")
    return cg.model("tour_mode")


def sort(df: pl.DataFrame) -> pl.DataFrame:
    return df.sort("key", "alternative")


# ------------------------------------------------------------------ the file
def test_constants_are_numbers_and_tables_of_numbers(tmp_path):
    (tmp_path / "constants.yaml").write_text("a: 1\nb: 2.5\nt: {1: 5.5, 2: 9.5}\nu: {WALK: 1.0}\n")
    got = constants_file.read(tmp_path)
    assert got == {"a": 1, "b": 2.5, "t": {"1": 5.5, "2": 9.5}, "u": {"WALK": 1.0}}
    assert isinstance(got["a"], int)  # a whole number stays one


@pytest.mark.parametrize(
    "text, problem",
    [
        ("a: walk\n", "not 'walk'"),
        ("a: []\n", "empty list"),
        ("a: [1, walk]\n", "not both"),
        ("a: [WALK, NO]\n", "quote a word such as NO"),
        ("a: [[1]]\n", "numbers or words"),
        ("a: [1, 1]\n", "in the list twice"),
        ("a: true\n", "not True"),
        ("a: {}\n", "empty table"),
        ("a: {b/c: 1}\n", "may not hold"),
        ("c: 1\n", "not a valid constant name"),
        ("od: 1\n", "not a valid constant name"),
        ("- 1\n", "mapping of names"),
    ],
)
def test_a_constant_that_is_not_a_number_or_a_table_of_numbers_is_refused(tmp_path, text, problem):
    (tmp_path / "constants.yaml").write_text(text)
    with pytest.raises(SpecError, match=problem):
        constants_file.read(tmp_path)


def test_a_constant_may_be_a_list_of_numbers_or_of_words(tmp_path):
    (tmp_path / "constants.yaml").write_text("codes: [1, 2]\nmodes: [walk, bike]\n")
    assert constants_file.read(tmp_path) == {"codes": [1, 2], "modes": ["walk", "bike"]}


LISTS = Constants({"short": ["walk", "bike"], "ages": [1, 2], "speed": 3})


def listed(*utilities: str, constants: Constants = LISTS):
    spec = parse_spec({"model": "m", "unit": "tours", "alternatives": ["a"], "utilities": list(utilities)})
    object.__setattr__(spec, "constants", constants)
    return compile_model(spec, {"b": 1.0})


def test_a_list_is_read_after_in_and_a_change_of_it_changes_the_utilities():
    tours = pl.DataFrame({"tour_id": [0, 1, 2], "mode": ["walk", "car", "bike"], "age": [1, 3, 2]})
    ctx = DataContext({"tours": tours}, {"tours": "tour_id"})
    model = listed("p.b * (chooser.mode in c.short)", "p.b * (chooser.age not in c.ages)")
    assert model.bind(ctx).utilities().ravel().tolist() == [1, 1, 1]
    other = model.with_constants({"short": ["car"], "ages": [3]})
    assert other.bind(ctx).utilities().ravel().tolist() == [1, 1, 1]
    assert model.with_constants({"ages": [3]}).bind(ctx).utilities().ravel().tolist() == [2, 0, 2]


@pytest.mark.parametrize(
    "utility, problem",
    [
        ("p.b * c.short", "read only after 'in'"),
        ("p.b * (chooser.age == c.ages)", "read only after 'in'"),
        ("p.b * (chooser.age in c.speed)", "must be a list"),
        ("p.b * (chooser.age in c.gone)", "does not have"),
    ],
)
def test_a_list_read_as_a_number_and_a_number_read_as_a_list_are_refused(utility, problem):
    with pytest.raises(SpecError, match=problem):
        listed(utility)


@pytest.mark.parametrize("changes", [{"short": 1}, {"short": [1]}, {"speed": [1]}])
def test_a_change_keeps_what_kind_of_value_a_constant_has(changes):
    with pytest.raises(SpecError, match="is "):
        LISTS.with_changes(changes)


def test_a_formula_of_a_table_reads_a_list():
    frame = pl.DataFrame({"mode": ["walk", "car"], "age": [1, 3]})
    for formula, want in (("mode in c.short", [True, False]), ("age not in c.ages", [False, True])):
        tree = cexpr.parse(formula)
        assert frame.select(cexpr.to_polars(tree, None, frame.schema, LISTS)).to_series().to_list() == want
        assert cexpr.list_misused(tree, LISTS) == ""
    assert "must be a list" in cexpr.list_misused(cexpr.parse("age in c.speed"), LISTS)
    assert "read only after" in cexpr.list_misused(cexpr.parse("age == c.ages"), LISTS)


def test_a_compiled_kernel_reads_a_list_as_the_engine_does(tmp_path, monkeypatch):
    monkeypatch.setattr(logsum_plan, "ROW_KERNEL_MIN_WORK", 0)
    proj = named_city(tmp_path / "city")
    path = spec_path(proj)
    text = path.read_text()
    assert "p.b_pass * transit_pass" in text
    path.write_text(text.replace("p.b_pass * transit_pass", "p.b_pass * (chooser.purpose not in c.unpaid)"))
    with (proj / "constants.yaml").open("a") as f:
        f.write("unpaid: [school, other]\n")
    model = stopped(proj)
    by_engine = model.utilities()
    spec = model.compiled.spec
    logsum_plan.plan_logsums(spec)  # it has a kernel, which holds the words
    _, refused = compile_kernels.find(compile_kernels.compiled_models(choicegraph.open(proj)))
    assert not refused
    got, want = (sort(u)["utility"].to_numpy() for u in (stopped(proj).utilities(), by_engine))
    assert np.allclose(got, want, equal_nan=True)


def test_a_child_project_overrides_one_name_of_its_parent_and_keeps_the_rest(tmp_path):
    parent = named_city(tmp_path / "parent")
    child = tmp_path / "child"
    child.mkdir()
    (child / "project.yaml").write_text(yaml.safe_dump({"extends": str(parent), "name": "child"}))
    (child / "constants.yaml").write_text("walk_limit: 2\n")
    decl = ProjectDecl.load(child)
    assert decl.constants.values["walk_limit"] == 2 and decl.constants.values["bike_limit"] == 12
    assert decl.constants.origins["walk_limit"] == "project.yaml" and decl.constants.origins["bike_limit"] == str(
        parent
    )
    rows = {key: (value, source) for key, value, source in extends.config_rows(decl)}
    assert rows["constants.walk_limit"] == ("2", "constants.yaml")  # `choicegraph config` names each source
    assert rows["constants.bike_limit"] == ("12", str(parent))


def test_a_child_changes_one_key_of_a_table_of_its_parent(tmp_path):
    parent, child = tmp_path / "parent", tmp_path / "child"
    for folder, text in ((parent, "fare: {bus: 2.5, rail: 4.0}\nwait: {1: 5}\n"), (child, "fare: {bus: 0}\nwait: 3\n")):
        folder.mkdir()
        (folder / "constants.yaml").write_text(text)
    got = constants_file.load([extends.Layer(child, "project.yaml"), extends.Layer(parent, "../parent")])
    assert got.values == {"fare": {"bus": 0, "rail": 4.0}, "wait": 3}  # a number in a table's place is the number
    assert got.origins == {"fare": "project.yaml", "wait": "project.yaml"}


def test_the_schema_covers_constants_yaml(tmp_path):
    f = tmp_path / "constants.yaml"
    f.write_text("a: 1\nt: {1: 2.5}\n")
    assert check(f, "constants") == []
    f.write_text("a: walk\n")
    assert check(f, "constants")


# ------------------------------------------------------------------ in a spec
def test_a_spec_reading_c_name_computes_the_utilities_of_the_same_spec_with_the_number(tmp_path):
    named, written = named_city(tmp_path / "named"), with_literals(named_city(tmp_path / "written"))
    a, b = stopped(named), stopped(written)
    assert sort(a.utilities()).equals(sort(b.utilities()))  # bit for bit
    assert sort(a.probabilities()).equals(sort(b.probabilities()))


def test_a_changed_constant_changes_the_utilities_and_with_constants_agrees_with_an_edited_file(tmp_path):
    proj = named_city(tmp_path / "city")
    m = stopped(proj)
    before = sort(m.probabilities())
    moved = m.with_constants({"walk_limit": 0.5})
    assert not sort(moved.probabilities()).equals(before)
    assert sort(m.probabilities()).equals(before)  # the call it came from is as it was
    (proj / "constants.yaml").write_text(
        (proj / "constants.yaml").read_text().replace("walk_limit: 3", "walk_limit: 0.5")
    )
    assert sort(moved.probabilities()).equals(sort(stopped(proj).probabilities()))  # as a project that has it
    assert sort(moved.with_constants({"walk_limit": 3}).probabilities()).equals(before)


def test_with_constants_names_the_closest_constant_and_keeps_a_number_a_number():
    c = Constants({"walk_limit": 3, "fares": {"a": 1.0}})
    with pytest.raises(SpecError, match="did you mean c.walk_limit"):
        c.with_changes({"walk_limt": 2})
    with pytest.raises(SpecError, match="one number"):
        c.with_changes({"walk_limit": {"a": 1}})
    with pytest.raises(SpecError, match="a table"):
        c.with_changes({"fares": 2})


def test_a_constant_the_project_lacks_is_an_error_naming_the_nearest(tmp_path):
    proj = named_city(tmp_path / "city")
    (proj / "constants.yaml").write_text(
        "walk_limt: 3\nbike_limit: 12\ndriving_age: 17\nyouth_age: 26\nsenior_age: 65\n"
    )
    with pytest.raises(SpecError, match="c.walk_limit, which constants.yaml does not have; did you mean c.walk_limt"):
        stopped(proj)


def test_check_names_the_nearest_constant_and_notes_one_nothing_reads(tmp_path):
    proj = named_city(tmp_path / "city")
    (proj / "constants.yaml").write_text((proj / "constants.yaml").read_text() + "spare: 1\n")
    g = describe(proj)
    assert g.problems == []
    assert any("c.spare is read by nothing" in n for n in g.notes) and not any("walk_limit" in n for n in g.notes)
    spec_path(proj).write_text(spec_path(proj).read_text().replace("c.bike_limit", "c.bike_limt"))
    g = describe(proj)
    assert any(
        "reads c.bike_limt, which constants.yaml does not have; did you mean c.bike_limit" in p for p in g.problems
    )
    assert cli.main(["check", str(proj)]) == 1


def test_a_constant_that_only_the_specs_of_logsums_read_counts_as_read(tmp_path):
    proj = named_city(tmp_path / "city")
    (proj / "constants.yaml").write_text((proj / "constants.yaml").read_text() + "inner: 1\ninnermost: 1\n")
    text = spec_path(proj).read_text()

    def spec(name, constant, logsum=None):
        out = text.replace("model: tour_mode", f"model: {name}").replace("c.walk_limit", f"c.{constant}")
        if logsum is not None:
            out = out.replace("utilities:\n", f"utilities:\n  - 0.1 * logsum.{logsum}\n")
            out += f"\nlogsums: {{{logsum}: {logsum}.yaml}}\n"
        (spec_path(proj).parent / f"{name}.yaml").write_text(out)

    spec("tour_mode", "walk_limit", logsum="inner")
    spec("inner", "inner", logsum="innermost")
    spec("innermost", "innermost")
    g = describe(proj)
    assert g.problems == [] and not any("c.inner" in n for n in g.notes)
    project = choicegraph.open(proj, options={"households": 40})
    (step,) = [s for s in project.declarations.packages["travel"].steps if s.label == "tour_mode"]
    assert {"walk_limit", "inner", "innermost"} <= set(
        step.constants(project._models)
    )  # what run.json keeps of the step


def spec_with(utility: str, alternatives=("a", "z"), **extra):
    return parse_spec(
        {"model": "m", "unit": "tours", "alternatives": list(alternatives), "utilities": [utility], **extra}
    )


def compiled(spec, constants, coefficients=None):
    object.__setattr__(spec, "constants", constants)
    return compile_model(spec, coefficients if coefficients is not None else {"b": 0.1})


def test_a_table_read_by_data_or_by_alternative_needs_its_keys():
    area = spec_with("p.b * c.wait[chooser.area]", keys={})
    with pytest.raises(SpecError, match="c.wait is a table of numbers by code"):
        compiled(spec_with("p.b * c.wait"), Constants({"wait": {"1": 5.5}}))
    with pytest.raises(SpecError, match="one number in constants.yaml"):
        compiled(spec_with("p.b * c.fare[chooser.area]"), Constants({"fare": 2}))
    ok = compiled(area, Constants({"wait": {"1": 5.5, "2": 9.5}}))
    assert ok.parameter("c.wait", ("2",)) == 9.5
    with pytest.raises(SpecError, match=r"constants.yaml has no value for c.wait\[7\]"):
        ok.parameter("c.wait", ("7",))
    by_alt = spec_with("p.b * c.factor[alt] * chooser.x")
    assert (
        compiled(by_alt, Constants({"factor": {"a": 1.0, "z": 2.0, "unused": 3.0}})).parameter("c.factor", ("z",))
        == 2.0
    )
    with pytest.raises(SpecError, match=r"no value for c.factor\[z\]"):
        compiled(spec_with("p.b * c.factor[alt] * chooser.x"), Constants({"factor": {"a": 1.0}}))


def test_a_constant_read_with_and_without_alt_is_an_error():
    spec = parse_spec(
        {
            "model": "m",
            "unit": "tours",
            "alternatives": ["a", "z"],
            "utilities": ["p.b * c.f[alt] * chooser.x", "c.f[chooser.area]"],
        }
    )
    with pytest.raises(SpecError, match="both with"):
        compiled(spec, Constants({"f": {"a": 1, "z": 2}}))


@pytest.mark.parametrize(
    ("extra", "utilities"),
    [
        ({"attributes": {"for alt in modes": {"time": "chooser.x / c.f[alt]"}}}, [1 + 3, 2 + 1.5]),
        ({"attributes": {"a": {"time": "chooser.x / c.f['a']"}}}, [1 + 3, 2]),
        ({"availability": {"for alt in modes": "chooser.x < 2 * c.f[alt]"}}, [-np.inf, 2]),
        ({"filter": "chooser.x > c.f['z']"}, [1, 2]),
        ({"utilities": ["p.b * (c.f[alt] - c.f['a'])"]}, [0, 1]),
    ],
    ids=["for alt in", "one alternative", "availability", "filter", "beside [alt]"],
)
def test_a_constant_read_by_alternative_may_be_read_with_its_key_written_out(extra, utilities):
    """c.f[alt] in an attribute is c.f['a'] and c.f['z'], one for each alternative."""
    time = ["p.b * time"] if "attributes" in extra else []
    for alternatives in (["a", "z"], ["z", "a"]):
        spec = {"model": "m", "unit": "tours", "sets": {"modes": alternatives}, "alternatives": alternatives}
        spec = {**spec, "utilities": ["p.b * c.f[alt]", *time], **extra}
        model = compiled(parse_spec(spec), Constants({"f": {"a": 1, "z": 2}}), {"b": 1.0})
        ctx = DataContext({"tours": pl.DataFrame({"tour_id": [1], "x": [3.0]})}, {"tours": "tour_id"})
        got = dict(zip(alternatives, model.bind(ctx).utilities()[0]))
        assert [got["a"], got["z"]] == utilities, alternatives


def test_c_is_the_constants_namespace_and_names_nothing_else():
    with pytest.raises(SpecError, match="not a valid attribute name"):
        spec_with("p.b * c", attributes={"c": "chooser.x"})
    with pytest.raises(SpecError, match="not a valid key name"):
        spec_with("p.b * chooser.x", keys={"c": "chooser.area"})


def test_a_constant_is_data_in_an_attribute_and_in_availability_and_shows_as_c_name():
    spec = spec_with(
        "p.b * scaled", attributes={"scaled": "min(chooser.x, c.scale)"}, availability={"a": "chooser.x < c.limit"}
    )
    model = compiled(spec, Constants({"scale": 2, "limit": 9}))
    assert model.spec.parameter_names() >= {"c.scale", "c.limit"}
    assert sorted(model.spec.effective) == ["b"]  # an attribute is data: its constant is not made a coefficient
    assert model.parameter("c.scale") == 2.0 and model.parameter("c.limit") == 9.0
    with pytest.raises(SpecError, match="data only"):
        spec_with("p.b * scaled", attributes={"scaled": "chooser.x * p.b"})


def test_a_constant_in_a_term_with_a_coefficient_is_one_effective_coefficient():
    spec = spec_with("p.b * c.scale * chooser.x")
    assert sorted(spec.effective) == ["b*c.scale"]
    model = compiled(spec, Constants({"scale": 4}))
    assert model.parameter("c.scale") == 4.0 and model.parameter("b") == 0.1
    assert "c.scale" not in set(model.coefficients["name"])  # never a coefficient: calibration cannot move it


def test_a_constant_in_the_supply_of_a_shadow_price():
    raw = {
        "model": "work",
        "unit": "persons",
        "alternatives": ["zone"],
        "alternatives_from": "zones",
        "utilities": ["p.b * dest.jobs"],
        "shadow_pricing": {
            "segment": "chooser.kind",
            "supply": "dest.jobs * c.filled * c.share[chooser.kind] * p.scale[chooser.kind]",
        },
    }
    table = pl.DataFrame({"name": ["b", "scale"], "index": ["", "u|v"], "value": [0.1, 1.0]})
    model = compiled(parse_spec(raw), Constants({"filled": 0.5, "share": {"u": 1, "v": 2}}), table)
    persons = pl.DataFrame({"id": [1, 2], "kind": ["u", "v"]})
    zones = pl.DataFrame({"zone_id": [1, 2], "jobs": [10.0, 30.0]})
    ctx = DataContext({"persons": persons, "zones": zones}, {"persons": "id", "zones": "zone_id"})
    assert model.bind(ctx).shadow_supply_rows(["u", "v"]).tolist() == [[5.0, 15.0], [10.0, 30.0]]
    with pytest.raises(SpecError, match="c.share is a table of numbers by code"):
        compiled(
            parse_spec({**raw, "shadow_pricing": {"supply": "dest.jobs * c.share"}}), Constants({"share": {"u": 1}})
        )


# ------------------------------------------------------------------ in a formula of a table
def test_a_derived_column_reads_a_constant_and_a_table_by_code():
    constants = Constants({"adult": 18, "fare": {"1": 2.5, "2": 4.0}})
    df = pl.DataFrame({"age": [10, 30, 18], "zone": [1, 2, 1]})

    def formula(text):
        return cexpr.to_polars(cexpr.parse(text), constants=constants)

    out = df.select(
        young=formula("age < c.adult"),
        fare=formula("c.fare[zone] * 2"),
    )
    assert out["young"].to_list() == [True, False, False] and out["fare"].to_list() == [5.0, 8.0, 5.0]
    assert cexpr.constants_read(cexpr.parse("c.fare[zone] + c.adult")) == {"fare", "adult"}
    assert cexpr.paths(cexpr.parse("c.adult + household.size")) == {"household.size"}  # c. is no link path
    with pytest.raises(SpecError, match="no value for the key '9'"):
        df.with_columns(zone=pl.lit(9)).select(formula("c.fare[zone]"))
    with pytest.raises(SpecError, match="constants.yaml has no 'adlt'"):
        formula("age < c.adlt")


def test_two_projects_open_at_once_each_read_their_own_constants(tmp_path):
    proj = named_city(tmp_path / "city")
    (proj / "scenarios").mkdir()
    (proj / "scenarios" / "older.yaml").write_text("constants: {driving_age: 40, youth_age: 60}\n")

    def columns(cg):
        return cg.view("persons").select("person_id", "licensed_adult", "has_transit_pass").sort("person_id")

    alone = columns(choicegraph.open(proj, options={"households": 60}))
    base = choicegraph.open(proj, options={"households": 60})
    older = choicegraph.open(
        proj, scenario="older", options={"households": 60}
    )  # opened before base works out its columns
    assert columns(base).equals(alone)
    assert older.view("persons").filter(pl.col("licensed_adult") & (pl.col("age") < 40)).height == 0
    assert not columns(older).equals(alone)


def test_a_derived_column_of_entities_yaml_reads_constants_and_check_checks_the_names(tmp_path):
    proj = named_city(tmp_path / "city")
    cg = choicegraph.open(proj, options={"households": 60})
    persons = cg.view("persons")
    assert persons.filter(pl.col("licensed_adult") & (pl.col("age") < 17)).height == 0
    assert persons.filter(pl.col("has_transit_pass") & (pl.col("age") >= 26) & (pl.col("age") < 65)).height == 0
    (proj / "constants.yaml").write_text(
        "walk_limit: 3\nbike_limit: 12\ndriving_age: 30\nyouth_age: 26\nsenior_age: 65\n"
    )
    older = choicegraph.open(proj, options={"households": 60}).view("persons")
    assert older.filter(pl.col("licensed_adult") & (pl.col("age") < 30)).height == 0
    assert older["licensed_adult"].sum() < persons["licensed_adult"].sum()  # the young adults are not licensed now
    (proj / "constants.yaml").write_text(
        "walk_limit: 3\nbike_limit: 12\ndriving_ag: 30\nyouth_age: 26\nsenior_age: 65\n"
    )
    problems = describe(proj).problems
    assert any(
        "persons.licensed_adult: reads c.driving_age, which constants.yaml does not have; did you mean c.driving_ag"
        in p
        for p in problems
    )


# ------------------------------------------------------------------ a saved run
@pytest.fixture()
def saved(tmp_path):
    proj = named_city(tmp_path / "city", "travel", "landuse", "housing")
    cg = choicegraph.open(proj, options={"households": 40, "firms": 20})
    cg.simulate()
    cg.save(tmp_path / "run")
    return proj, tmp_path / "run"


def test_a_saved_run_keeps_the_resolved_constants_and_what_each_step_read(saved):
    proj, run = saved
    kept = yaml.safe_load((run / "config" / "constants.yaml").read_text())
    assert kept == yaml.safe_load(FILE.read_text())
    state = json.loads((run / "run.json").read_text())["state"]["constants"]
    mode = state["steps"]["travel.tour_mode"]
    ages = ["driving_age", "senior_age", "youth_age"]  # read by the formulas of persons
    assert sorted(mode) == sorted(["bike_limit", *ages, "walk_limit"])
    assert mode["walk_limit"] == Constants({"walk_limit": 3}).digest("walk_limit")
    assert sorted(state["steps"]["travel.make_tours"]) == ages  # it reads persons, all of it
    assert state["steps"]["travel.accessibility"] == {}
    assert sorted(state["declared"]) == ages


def test_a_changed_constant_makes_stale_only_the_step_that_reads_it(saved):
    proj, run = saved
    assert status(run, proj).stale == []
    base = (proj / "constants.yaml").read_text()
    (proj / "constants.yaml").write_text(base.replace("walk_limit: 3", "walk_limit: 2"))
    own = [s for s in status(run, proj).stale if s.own]
    assert [(s.step, s.reason) for s in own] == [("tour_mode", "constant changed: c.walk_limit")]
    # the steps that read what tour_mode makes are stale after it, as they are for an edited spec
    assert {s.step for s in status(run, proj).stale if not s.own} >= {"accessibility"}
    (proj / "constants.yaml").write_text(base + "new: 5\n")
    assert status(run, proj).stale == []  # a constant nothing read changes nothing
    (proj / "constants.yaml").write_text(base.replace("driving_age: 17", "driving_age: 18"))
    own = {s.step: s.reason for s in status(run, proj).stale if s.own}  # those that read the licensed adults
    assert own == dict.fromkeys(("make_tours", "tour_mode"), "constant changed: c.driving_age")


def test_a_constant_that_only_python_reads_counts_as_read_and_makes_its_step_stale(tmp_path):
    proj = named_city(tmp_path / "city")
    constants, steps = proj / "constants.yaml", proj / "packages" / "travel" / "steps.py"
    constants.write_text(constants.read_text() + "toll: 5\nspare: 1\n")
    text = steps.read_text()
    reads = "\n    toll = step.declarations.constants.values['toll']\n    zones = step.table"
    steps.write_text(text.replace("\n    zones = step.table", reads))
    notes = "\n".join(describe(proj).notes)
    assert "c.spare is read by nothing" in notes and "c.toll" not in notes
    cg = choicegraph.open(proj, options={"households": 30})
    cg.simulate()
    cg.save(tmp_path / "run")
    constants.write_text(constants.read_text().replace("toll: 5", "toll: 6").replace("spare: 1", "spare: 2"))
    stale = status(tmp_path / "run", proj).stale
    assert stale and {s.reason for s in stale if s.own} == {"constant changed: c.toll"}


def test_a_resume_refuses_a_constant_a_step_already_run_read(tmp_path):
    proj = named_city(tmp_path / "city")
    cg = choicegraph.open(proj, options={"households": 40})
    cg.run_until("accessibility", save=tmp_path / "ck")
    file = proj / "constants.yaml"
    file.write_text(file.read_text().replace("driving_age: 17", "driving_age: 18"))
    # which the formula of persons.licensed_adult reads, and the model that reads the column
    says = "constants.yaml c.driving_age changed, read by travel.make_tours, travel.tour_mode"
    with pytest.raises(SpecError, match=says):
        choicegraph.resume(tmp_path / "ck", into=tmp_path / "rest")


# ------------------------------------------------------------------ no kernel is made for a new value
def test_changing_a_constant_makes_no_new_kernel(tmp_path, monkeypatch):
    """A constant is read from the coefficients array, never written into the kernel's text, by which it is cached."""
    monkeypatch.setattr(logsum_plan, "ROW_KERNEL_MIN_WORK", 0)  # the city's model is smaller than one worth a kernel
    proj = named_city(tmp_path / "city")

    def kernels() -> list[str]:
        found, refused = compile_kernels.find(compile_kernels.compiled_models(choicegraph.open(proj)))
        assert not refused
        return [logsum_numba.source(k.plan) for k in found if isinstance(k.plan, logsum_plan.LogsumPlan)]

    first = kernels()
    text = (proj / "constants.yaml").read_text()
    (proj / "constants.yaml").write_text(
        text.replace("walk_limit: 3", "walk_limit: 2.25").replace("bike_limit: 12", "bike_limit: 9")
    )
    assert first and kernels() == first and not any("2.25" in source for source in first)
