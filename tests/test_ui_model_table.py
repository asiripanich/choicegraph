"""The one table of a model in `choicegraph ui`: what its columns and rows are, which number stands in each cell, and
the plain words for them."""

import ast
import csv
import math
import re
from functools import cache
from pathlib import Path

import pytest

from choicegraph._yaml import load_yaml
from choicegraph.core.editing.spec_edits import edit_lines
from choicegraph.core.editing.spec_reader import ModelView, Row
from choicegraph.extensions import activitysim
from choicegraph.ui.coefficient_effect import effect_of
from choicegraph.ui.model_table import _Cells
from choicegraph.ui.plain_names import Words, plain_name, words_for
from choicegraph.ui.project_view import Workspace
from choicegraph.ui.schedule_hours import by_hour_of, hours_of, lane, reads_of, shape_of
from citydata import add_step, copy_city

STEP = "travel.tour_mode"


@pytest.fixture(scope="module")
def model(tmp_path_factory):
    return Workspace(copy_city(tmp_path_factory.mktemp("sheet") / "city")).step(STEP)["model"]


def value(model: dict, cell: int) -> str | None:
    """The number of a cell; a blank cell is -cell - 2, and -1 is no cell at all."""
    if cell == -1:
        return None
    n = cell if cell >= 0 else -cell - 2
    width = len(model["columns"])
    return model["rows"][n // width]["values"][model["columns"][n % width]]


def test_a_column_for_each_alternative_and_a_pick_for_each_key_with_the_number_a_run_reads(model):
    sheet = model["sheet"]
    assert sheet["shape"] == "alternatives"
    assert [c["id"] for c in sheet["columns"]] == [
        "drive_alone",
        "shared_ride",
        "train",
        "bus",
        "ferry",
        "walk",
        "bike",
    ]
    (pick,) = sheet["picks"]
    # asc has rows for low and high, and one for any other income group
    assert [o["id"] for o in pick["options"]] == ["low", "high", "*"]
    (asc,) = sheet["refs"][0]
    by_group = {o["id"]: [value(model, c) for c in asc["cells"][str(i)]] for i, o in enumerate(pick["options"])}
    assert by_group["*"] == ["", "-1.9", "-0.2", "-0.1", "0.2", "0.9", "-2.5"]
    assert by_group["high"][-1] == "-3.0" and by_group["low"][-1] == "-2.5"  # low has no number for bike: the row of *
    assert all(c < 0 for c in (cells[0] for cells in asc["cells"].values()))  # drive alone is the base: blank


def test_a_coefficient_that_is_not_read_by_alternative_is_one_number_for_the_row(model):
    refs = {r["name"]: r for some in model["sheet"]["refs"] for r in some}
    assert refs["b_cost"]["span"] == "wide" and [value(model, c) for c in refs["b_cost"]["cells"][""]] == ["-0.35"]
    assert refs["b_one_car"]["span"] == "each"


def test_a_whole_number_with_a_decimal_point_is_the_same_key_as_in_a_run():
    # as in a CSV that pandas wrote from a column with an empty cell
    rows = [Row(k, "asc", k, n, {"value": v}, "", []) for n, (k, v) in enumerate([("1.0", "0.5"), ("2.0", "-1")])]
    cells = _Cells(ModelView("a.yaml", "a.yaml", None, [], None, None, ["value"], rows, []))
    assert (cells.at("asc", ("1",), None), cells.at("asc", ("2.0",), None)) == (0, 1)


def test_a_lone_star_is_the_row_of_every_key_as_in_a_run():
    rows = [
        Row("1", "asc", "*", 0, {"car": "0.5", "bus": "0.1"}, "", []),
        Row("2", "asc", "work/*", 1, {"car": "", "bus": "0.2"}, "", []),
    ]
    cells = _Cells(ModelView("a.yaml", "a.yaml", None, [], None, None, ["car", "bus"], rows, []))
    assert [cells.at("asc", ("work", "am"), alt) for alt in ("car", "bus")] == [0, 3]
    assert [cells.at("asc", ("shop", "am"), alt) for alt in ("car", "bus")] == [0, 1]


def test_the_tree_of_nests_has_a_scale_for_each_and_the_scales_are_not_called_unused(model):
    tree = model["tree"]
    assert [c["code"] for c in tree["children"]] == ["auto", "pt", "walk", "bike"]
    assert [c["code"] for c in tree["children"][1]["children"]] == ["train", "bus", "ferry"]
    assert all(value(model, c["cell"]) for c in tree["children"][:2]) and tree["cell"] is None
    assert model["sheet"]["unused"] == []


def test_a_row_that_another_step_reads_from_the_same_csv_is_not_unused(tmp_path):
    city = copy_city(tmp_path / "city")
    models = city / "packages" / "travel" / "models"
    spec = (models / "tour_mode.yaml").read_text(encoding="utf-8")
    assert "\nutilities:\n" in spec
    other = spec.replace("\nutilities:\n", "\nutilities:\n  - p.b_theirs\n", 1)
    add_step(city, "  - model: models/other_mode.yaml\n", models={"other_mode.yaml": other})
    with (models / "tour_mode.csv").open("a", encoding="utf-8") as csv_file:
        csv_file.write("b_theirs,,1.0,\nb_nobody,,2.0,\n")
    model = Workspace(city).step(STEP)["model"]
    names = [row["name"] for row in model["rows"]]
    assert [names[i] for i in model["sheet"]["unused"]] == ["b_nobody"]
    assert [(names[x["row"]], x["steps"]) for x in model["sheet"]["elsewhere"]] == [("b_theirs", ["travel.other_mode"])]


HOURS = hours_of([(a, b) for a in range(5, 9) for b in range(a, 9)])


def test_a_term_of_a_schedule_is_tied_to_the_hours_it_holds_for():
    for term, by, who, first, last, factors in (
        ("p.a * (alt.start == 6)", "start", "", 6, 6, []),
        ("p.a * (chooser.x == 1) * (alt.start < 7)", "start", "chooser.x == 1", 5, 6, []),
        ("p.a * (1 <= alt.duration) * (alt.duration <= 2)", "duration", "", 1, 2, []),
        ("p.a * early", "start", "", 5, 5, []),  # through the spec's own attribute
        ("p.a * max(alt.end - 6, 0)", "end", "", None, None, [0, 0, 1, 2]),
    ):
        got = lane(term, HOURS, {"early": "alt.start < 6"})
        assert (got.by, got.who, got.first, got.last, got.factors) == (by, who, first, last, factors), term
    # one that reads no hour, or two of them, is tied to none
    for term in ("p.a * chooser.y", "p.a * (alt.start > 5) * (alt.end < 8)", "p.a * code.window(alt)"):
        assert lane(term, HOURS, {}) is None, term


LATE = {
    "late": "where(chooser.kind == 'shop', 6, where(chooser.kind == 'meal', 7, 99))",
    "is_meal": "chooser.kind == 'meal'",
    "code": "where(chooser.group == 2, 6, 8)",
}


def test_the_hours_of_a_term_may_differ_by_the_picked_key():
    for term, given, who, first, factors in (
        ("p.a[kind] * (alt.start >= late)", "shop", "", 6, []),
        ("p.a[kind] * (alt.start >= late)", "meal", "", 7, []),
        ("p.a[kind] * max(late - alt.start, 0) ** 2", "meal", "", None, [4, 1, 0, 0]),
        ("p.a * (is_meal and chooser.old) * (alt.start == 5)", "meal", "chooser.old", 5, []),
        ("p.a * where(chooser.kind == 'meal', alt.start, 0)", "meal", "", None, [5, 6, 7, 8]),
        ("p.a * (not is_meal or alt.start > 6)", "meal", "", 7, []),
        ("p.a * (alt.start == code)", 2, "", 6, []),  # a code is a number in the spec and text in the CSV
        ("p.a * (chooser.kind in ['shop', 'meal']) * (alt.start == 5)", "meal", "", 5, []),
        ("p.a * (chooser.kind not in ['shop']) * (alt.start == 5)", "meal", "", 5, []),
        ("p.a * (chooser.group in [1, 2]) * (alt.start == 6)", 2, "", 6, []),
        ("p.a * (alt.start in [late, late + 1])", "shop", "", 6, []),
        ("p.a * (1 - is_meal) * (alt.start == 5)", "shop", "", 5, []),
        ("p.a * -is_meal * (alt.start == 5)", "meal", "", None, [-1, 0, 0, 0]),
        ("p.a * (3 - is_meal) * chooser.old * (alt.start == 5)", "meal", "chooser.old", None, [2, 0, 0, 0]),
        ("p.a * (alt.start == max(late, 5) % 4 + 3)", "meal", "", 6, []),
    ):
        before = lane(term, HOURS, LATE)  # nothing is picked
        assert before is None or "chooser." in before.who, term
        got = lane(term, HOURS, LATE, {"chooser.kind": given, "chooser.group": given})
        assert (got.by, got.who, got.first, got.factors) == ("start", who, first, factors) and not got.nothing, term


def test_a_term_may_do_nothing_for_the_picked_key():
    for term in (
        "p.a[kind] * (alt.start > late + 2)",
        "p.a * (chooser.kind in ['meal', 'visit']) * (alt.start == 5)",
        "p.a * (chooser.kind not in ['shop']) * (alt.start == 5)",
        "p.a * (1 - (chooser.kind == 'shop')) * (alt.start == 5)",
        "p.a * -is_meal * (alt.start == 5)",
        "p.a * (is_meal / chooser.cars)",
    ):
        got = lane(term, HOURS, LATE, {"chooser.kind": "shop"})
        assert got is not None and got.nothing, term


def test_a_term_with_a_part_that_cannot_be_worked_out_is_tied_to_no_hour():
    for part in ("log(chooser.kind)", "(chooser.kind + 1)", "log(0)", "(1 / 0)"):
        assert lane(f"p.a * {part} * (alt.start == 5)", HOURS, LATE, {"chooser.kind": "shop"}) is None, part


def test_the_numbers_a_term_is_multiplied_by_count_in_each_hour():
    for term, factors in (
        ("p.a * 2 * (alt.start == 5)", [2, 0, 0, 0]),
        ("-(p.a * (alt.start == 5))", [-1, 0, 0, 0]),
        ("p.a * (alt.start == 5) / 2", [0.5, 0, 0, 0]),
        ("p.a * (alt.start // 2 == 3) * abs(alt.start - 8)", [0, 2, 1, 0]),
    ):
        assert lane(term, HOURS, {}).factors == factors, term


def test_the_names_a_term_reads_are_those_behind_its_attributes_and_not_its_keys():
    assert reads_of("p.a[chooser.kind] * (alt.start >= early)", {"early": "chooser.cars"}) >= {"chooser.cars"}
    assert "chooser.kind" not in reads_of("p.a[chooser.kind] * (alt.start >= early)", {"early": "chooser.cars"})


def test_plain_names_come_from_the_words_and_else_from_the_name_itself():
    assert plain_name("coef_age_16_plus_asc") == "Age 16 plus constant" and plain_name("walkToBus") == "Walk to bus"
    assert plain_name("asc") == "Constant" and plain_name("HHT") == "HHT"
    words = Words(names={"WALK": "On foot"}, codes={"ptype": {"1": "Full-time worker"}})
    assert words.name("WALK") == "On foot" and words.name("drive_alone") == "Drive alone"
    assert words.name("1", "person.ptype") == "Full-time worker" and words.name("1", "cars") == "1"


@pytest.fixture(scope="module")
def child_of(tmp_path_factory):
    """starter -> a project that extends it, open in the app: one for all tests, as a whole starter takes seconds to read."""

    @cache
    def made(starter: str) -> Workspace:
        root = tmp_path_factory.mktemp(starter)
        (root / "project.yaml").write_text(f"name: kid\nextends: activitysim/{starter}\n")
        return Workspace(root)

    return made


@pytest.mark.slow  # reads the whole MTC starter
def test_each_kind_of_mtc_model_has_its_table(child_of):
    ws = child_of("mtc")

    def sheet(step: str, file: str | None = None) -> dict:
        return ws.step(f"activitysim.{step}", file)["model"]["sheet"]

    zones = sheet("workplace_location")
    assert zones["shape"] == "keys" and zones["key"] == "income_segment" and zones["columns"][0]["name"] == "All"
    clock = sheet("mandatory_tour_scheduling_work")
    assert clock["shape"] == "hours" and [p["by"] for p in clock["hours"]["parts"]] == ["start", "end", "duration"]
    together = ws.step("activitysim.cdap")
    assert [f["name"] for f in together["files"]] == ["Interactions", "Individual", "Sixth person on"]
    pairs = sheet("cdap", together["files"][0]["file"])
    alone = sheet("cdap", together["files"][1]["file"])
    assert pairs["shape"] == "together"
    assert [t["name"] for t in pairs["types"]] == [o["name"] for o in alone["blocks"]["options"]]

    shares = sheet("trip_purpose")  # its keys are columns, never part of a row's name
    assert shares["shape"] == "shares"
    keys = {k["name"]: k["source"] for k in shares["keys"]}
    assert keys["depart_range_start"] == keys["depart_range_end"] == "tour.start"
    got = ws.edit(
        "activitysim.trip_purpose", None, "set_value",
        {"path": ["prepare", "derived", "primary_purpose"], "value": "tour.tour_type", "text": True},
    )  # fmt: skip
    keys = {k["name"]: k["source"] for k in got["step"]["model"]["sheet"]["keys"]}
    assert keys["primary_purpose"] == "tour.tour_type"
    assert ws.step("activitysim.trip_purpose")["problems"] == []
    (change,) = got["changes"]["groups"][0]["items"]
    assert change["name"] == "match by primary_purpose"
    ws.undo({"all": True})

    step = ws.step("activitysim.write_tables")  # a step without a model says what it reads, writes and is set to
    assert step["model"] is None and step["says"] and step["settings"]["groups"] and step["io"]["reads"]


def refs(model: dict) -> dict:
    return {r["name"]: r for some in model["sheet"]["refs"] for r in some}


def test_a_colour_follows_what_the_term_does_and_not_the_sign_of_the_number(model):
    by = refs(model)
    assert (by["b_one_car"]["sign"], by["b_one_car"]["amounts"]) == (1, [])  # times a yes or no: its size counts
    assert by["wtp_wait"]["sign"] == -1  # it multiplies b_cost, which is below 0
    assert "wait" in by["wtp_wait"]["amounts"]
    assert by["lambda_walk"]["sign"] == 0  # inside boxcox(): it makes nothing more or less likely


def test_a_row_of_one_number_says_where_its_term_is_0(model):
    by = refs(model)
    assert by["b_pass"]["off"] == ["drive_alone", "shared_ride", "walk", "bike"]  # transit_pass is of pt only
    assert by["b_cost"]["off"] == ["walk", "bike"] and by["asc"]["off"] == []


def test_the_effect_of_a_coefficient_is_worked_out_from_its_term():
    signs = {"p.a": 1, "p.below": -1, "p.both": 0}
    for term, sign, amounts in (
        ("p.a * (x > 1)", 1, []),
        ("-(p.a * minutes)", -1, ["minutes"]),
        ("y - p.a * 2", -1, []),
        ("p.a * p.below * minutes", -1, ["minutes"]),
        ("p.a * p.both", 0, []),
        ("minutes / p.a", 0, ["minutes"]),
        ("minutes * exp(p.a * cost)", 0, ["minutes", "cost"]),
        ("log(1 + p.a * jobs)", 1, ["jobs"]),
        ("where(x > 1, p.a, 0)", 1, []),
        ("p.a * log(1 + 0.5)", 1, []),
        ("p.a - p.a * minutes", 0, ["minutes"]),
    ):
        got = effect_of(
            ast.parse(term, mode="eval").body,
            lambda n: ast.unparse(n) == "p.a",
            lambda n: signs[ast.unparse(n)],
            lambda n: isinstance(n, ast.Compare),
        )
        assert (got.sign, got.amounts) == (sign, amounts), term


def test_what_a_number_for_each_hour_counts_is_said_in_words():
    for factor, shape in (
        ("alt.start", {"is": "later", "at": None, "times": 1}),
        ("(5 - alt.start) / 2", {"is": "later", "at": None, "times": -0.5}),
        ("max(7 - alt.start, 0)", {"is": "before", "at": 7, "times": 1}),
        ("max(alt.start - 6, 0) * 2", {"is": "after", "at": 6, "times": 2}),
        ("sqrt(max(alt.start - 5, 0))", {"is": "sqrt_after", "at": 5, "times": 1}),
        ("clip(8 - alt.start, 0, 2)", {"is": "before", "at": 8, "times": 1, "most": 2}),
        ("abs(alt.start - 6)", {"is": "from", "at": 6, "times": 1}),
        ("(alt.start > 6) * 0.5", {"is": "same", "at": None, "times": 0.5}),
        ("alt.start ** 2", {}),  # no words for it: the page shows it as written
    ):
        got = lane(f"p.a * chooser.x * {factor}", HOURS, {})
        assert shape_of(HOURS["start"], got.factors) == pytest.approx(shape), factor


def test_a_number_for_each_hour_without_words_shows_all_that_multiplies_it_by_hour():
    term = "p.a * chooser.x * squared * (alt.start > 6) / 2"
    assert by_hour_of(term, {"squared": "alt.start ** 2"}) == "squared * (alt.start > 6) * (1 / 2)"


def test_a_term_of_a_schedule_that_also_multiplies_an_amount_says_so():
    got = lane("p.a * chooser.minutes * (chooser.x == 1) * alt.start", HOURS, {})
    assert got.amounts == ["chooser.minutes"] and got.who == "chooser.minutes and chooser.x == 1"


DAY = """\
model: m
unit: persons
alternatives: [work, home]
coefficients: m.csv
keys:
  size: {from: chooser.size, values: [small]}
utilities:
  - p.b_old[alt] * (chooser.ptype == 1)
  - p.b_old[alt] * (chooser.ptype == 2)
  - p.b_old[alt] * (chooser.ptype == 3)
  - p.b_size[size, alt] * (chooser.ptype == 3)
"""


def small_model(tmp_path, terms: str = DAY) -> dict:
    """The table of a project of one model, with codes of its own for ptype."""
    package = tmp_path / "packages" / "p"
    (package / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("name: small\nrun: [p]\n")
    (package / "package.yaml").write_text("package: p\nsteps:\n  - model: models/m.yaml\n")
    (package / "entities.yaml").write_text(
        "entities:\n  persons:\n    key: person_id\n    attrs:\n"
        "      ptype: {type: int, codes: {1: baker, 2: miller, 3: smith}}\n      size: str\n"
    )
    (package / "words.yaml").write_text("codes:\n  ptype: {1: Clerk, 2: Porter, 3: Guard}\n  size: {small: Little}\n")
    (package / "models" / "m.yaml").write_text(terms)
    (package / "models" / "m.csv").write_text("name,index,work,home\nb_old,,1,\nb_size,small,2,\nb_size,*,3,\n")
    return Workspace(tmp_path).step("p.m")["model"]["sheet"]


def test_a_code_has_the_meaning_the_project_declares_and_a_package_of_the_project_may_have_words(tmp_path):
    sheet = small_model(tmp_path)
    assert [o["name"] for o in sheet["blocks"]["options"]] == ["Baker", "Miller", "Smith"]  # entities.yaml wins
    (size,) = sheet["picks"]
    assert [(o["id"], o["name"]) for o in size["options"]] == [("small", "Little")]  # `values:` has all: no "any other"
    # terms that share their numbers have a row each, under their person type
    assert sheet["blocks"]["of"] == ["1", "2", "3", "3"] and sheet["rows"] == [[0], [1], [2], [3]]


def test_a_term_of_two_person_types_stands_under_neither(tmp_path):
    sheet = small_model(tmp_path, DAY.replace("ptype == 2)", "ptype == 2 or chooser.ptype == 1)"))
    assert sheet["blocks"] is None and sheet["rows"] == [[0, 1, 2], [3]]


def test_a_term_that_is_switched_off_leaves_the_table_as_it_is_and_keeps_its_numbers(tmp_path):
    before = small_model(tmp_path / "on")
    sheet = small_model(tmp_path / "off", edit_lines(DAY, "switch_off", [{"index": 0}, {"index": 3}]))
    assert all(sheet[k] == before[k] for k in ("shape", "columns", "groups", "picks"))
    assert sheet["blocks"] == {**before["blocks"], "of": ["2", "3"], "off": ["1", "3"]}  # nothing else is under 1
    assert before["off"] == [] and [x["label"] for x in sheet["off"]] == ["B old", "B size"]
    (size,), (all_,) = sheet["off"][1]["refs"], before["refs"][3]
    assert size["cells"] == all_["cells"] and size["picks"] == [0]
    assert sheet["unused"] == before["unused"] == []


STARTERS = sorted((Path(activitysim.__file__).parent / "projects").glob("*/project.yaml"))


def test_what_a_key_is_stands_in_plain_words_before_its_buttons():
    words = words_for([Path(activitysim.__file__).parent])
    said = {k: words.key(k) for k in ("ptype", "chooser.primary_purpose", "purpose", "party")}
    assert said == {
        "ptype": "Person type",
        "chooser.primary_purpose": "Purpose",
        "purpose": "Purpose",
        "party": "Party",
    }


@pytest.mark.slow  # reads every starter
@pytest.mark.parametrize("starter", [p.parent.name for p in STARTERS])
def test_every_value_of_a_key_has_a_word_or_none_has(child_of, starter):
    ws = child_of(starter)
    loaded = ws.state().loaded
    assert loaded is not None
    for step in loaded.ids:
        sheet = (ws.step(step).get("model") or {}).get("sheet") or {}
        keys = [p["options"] for p in sheet.get("picks", [])]
        if sheet.get("shape") == "keys":
            keys.append(sheet["columns"])
        for options in keys:
            bare = [o["id"] for o in options if o["name"] == o["id"]]
            assert not bare or all(o["name"] == o["id"] or o["id"] in "*all" for o in options), (step, bare)
        if step == "activitysim.school_location" and starter == "sandag":
            named = {o["id"]: o["name"] for o in keys[-1]}
            assert named == {"1": "Preschool", "2": "Grade school", "3": "High school", "4": "University"}
        if step == "activitysim.mandatory_tour_scheduling_work" and starter == "sandag":
            each = [r for p in sheet["hours"]["parts"] for r in p["rows"] if r["common"] and r["each"]]
            assert len(each) == 5 and sheet["hours"]["common"] == "everyone"  # the bars count these too


def utility_by_hand(folder: Path, step: str, kind: str, hours: list[tuple[int, int]]) -> list[float]:
    """What the terms that hold for every tour of a kind add up to for each (start, end), from the spec and the CSV."""

    class Row(dict):
        __getattr__ = dict.__getitem__

    spec = load_yaml((folder / f"{step}.yaml").read_text(encoding="utf-8"))
    with open(folder / f"{step}.csv", encoding="utf-8", newline="") as f:
        numbers = {(r["name"], r["index"]): r["value"] for r in csv.DictReader(f) if r["value"].strip()}
    terms = []
    for text in spec["utilities"]:
        name, factor = re.fullmatch(r"p\.(\w+)(?:\[tour_type\])? \* (.+)", text).groups()
        if not re.search(r"chooser\.(?!tour_type\b)|person\.|logsum\.|free_time", factor):
            number = next(numbers.get((name, k)) for k in (kind, "*", "") if (name, k) in numbers)
            terms.append((float(number), factor))
    total = []
    for start, end in hours:
        known = {"alt": Row(start=start, end=end, duration=end - start), "chooser": Row(tour_type=kind)}
        known |= {"where": lambda c, a, b: a if c else b, "max": max, "min": min, "sqrt": math.sqrt}
        for name, text in spec["attributes"].items():
            if name != "free_time":
                known[name] = eval(str(text), known)
        total.append(sum(x * eval(factor, known) for x, factor in terms))
    return total


@pytest.mark.slow  # reads the whole SANDAG starter
@pytest.mark.parametrize("step", ["joint_tour_scheduling", "non_mandatory_tour_scheduling"])
def test_the_bars_of_a_sandag_schedule_count_every_term_that_holds_for_the_picked_tour_type(child_of, step):
    model = child_of("sandag").step(f"activitysim.{step}")["model"]
    sheet = model["sheet"]
    hours, options = sheet["hours"], [o["id"] for o in sheet["picks"][0]["options"]]
    assert hours["picks"] == [0] and len(hours["by_pick"]) == len(options)
    folder = Path(activitysim.__file__).parent / "projects" / "sandag" / "packages" / "activitysim" / "models"
    for kind in ("shopping", "othdiscr", "eatout"):
        pick = str(options.index(kind))
        table = hours["by_pick"][pick]
        adds = {by: dict.fromkeys(range(-1, 100), 0.0) for by in ("start", "end", "duration")}
        for part in table["parts"]:
            for row in (r for r in part["rows"] if r["common"]):
                runs = [(r["term"], r["from"], [1.0] * r["count"]) for r in row["runs"]]
                for term, first, factors in runs or [(row["terms"][0], 0, row["each"]["factors"])]:
                    (ref,) = sheet["refs"][term]
                    cells = ref["cells"]
                    x = float(value(model, cells.get(pick, cells.get(""))[0]) or 0)
                    for hour, factor in zip(part["hours"][first:], factors):
                        adds[part["by"]][hour] += x * factor
        got = [adds["start"][s] + adds["end"][e] + adds["duration"][e - s] for s, e in hours["pairs"]]
        assert got == pytest.approx(utility_by_hand(folder, step, kind, hours["pairs"]), abs=1e-9)
        # what is left over reads the logsum, the timetable or an hour of the chooser's own
        for i in table["rest"]:
            assert re.search(r"logsum\.|free_time|_pure_escort", model["terms"][i]["text"])


def test_a_schedule_has_the_hours_of_each_value_of_the_key_they_differ_by(tmp_path):
    package = tmp_path / "packages" / "p"
    (package / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("name: small\nrun: [p]\n")
    (package / "package.yaml").write_text("package: p\nsteps:\n  - model: models/m.yaml\n")
    (package / "entities.yaml").write_text(
        "entities:\n  tours:\n    key: tour_id\n    attrs: {kind: str, miles: float}\n"
    )
    (package / "models" / "m.yaml").write_text(
        "model: m\nunit: tours\nalternatives_from: tdd\nalternatives: [tdd]\nfiles: {tdd: tdd.csv}\n"
        "coefficients: m.csv\nkeys:\n  kind: {from: chooser.kind, values: [shop, meal]}\n"
        "attributes:\n  late: where(chooser.kind == 'shop', 6, 7)\nutilities:\n"
        "  - p.late[kind] * (alt.start >= late)\n  - p.six[kind] * (alt.start == 6)\n"
        "  - p.meal * (chooser.kind == 'meal' and alt.end >= late)\n  - p.free[kind] * tt.longest_free\n"
        "  - p.lunch * (chooser.kind == 'meal' and alt.start == 5)\n"
    )
    (package / "models" / "m.csv").write_text("name,index,value\nlate,*,1\nsix,*,2\nmeal,,3\nfree,*,4\nlunch,,5\n")
    (package / "models" / "tdd.csv").write_text("start,end\n5,6\n5,7\n6,7\n7,8\n")
    hours = Workspace(tmp_path).step("p.m")["model"]["sheet"]["hours"]
    assert hours["picks"] == [0]
    shop, meal = hours["by_pick"]["0"], hours["by_pick"]["1"]

    def runs(table):
        return {
            r["term"]: part["hours"][r["from"]] for part in table["parts"] for row in part["rows"] for r in row["runs"]
        }

    assert runs(shop) == {0: 6, 1: 6} and (shop["rest"], shop["off"]) == ([3], [2, 4])
    assert runs(meal) == {0: 7, 1: 6, 2: 7, 4: 5} and (meal["rest"], meal["off"]) == ([3], [])
    assert all(row["common"] for part in meal["parts"] for row in part["rows"])  # who is a meal is picked already
    assert hours["parts"] == shop["parts"]
    assert (hours["clock"], hours["lasts"]) == (
        {5: 5, 6: 6, 7: 7, 8: 8},
        1,
    )  # whole hours: the project says nothing else


@pytest.mark.parametrize(
    ("clock", "begins", "lasts"),
    [
        ("depart / 2 + 1", {5: 3.5, 6: 4, 7: 4.5, 8: 5}, 0.5),
        ("where(depart < 8, depart, 9)", {5: 5, 6: 6, 7: 7, 8: 9}, None),  # the last period begins an hour late
        ("nobody * 2", None, None),
    ],
)
def test_a_schedule_says_at_what_time_its_periods_begin(tmp_path, clock, begins, lasts):
    package = tmp_path / "packages" / "p"
    (package / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("name: small\nrun: [p]\n")
    (package / "package.yaml").write_text("package: p\nsteps:\n  - model: models/m.yaml\n")
    (package / "entities.yaml").write_text(
        "entities:\n  zones: {key: zone_id}\n  tours: {key: tour_id}\n  trips:\n    key: trip_id\n"
        f"    attrs: {{depart: int}}\n    derived: {{clock: '{clock}'}}\n"
        "    links: {origin: {to: zones}}\n"
    )
    (package / "models" / "m.yaml").write_text(
        "model: m\nunit: tours\nalternatives_from: tdd\nalternatives: [tdd]\nfiles: {tdd: tdd.csv}\n"
        "coefficients: m.csv\nutilities:\n  - p.late * (alt.start >= 6)\n"
    )
    (package / "models" / "m.csv").write_text("name,index,value\nlate,,1\n")
    (package / "models" / "tdd.csv").write_text("start,end\n5,6\n5,7\n6,7\n7,8\n")
    hours = Workspace(tmp_path).step("p.m")["model"]["sheet"]["hours"]
    assert (hours["clock"], hours["lasts"]) == (begins, lasts)


def test_the_travel_time_terms_of_an_imported_project_are_called_cost_too():
    """It has the extension's words alone, and its cost terms are written with the coefficient of time."""
    folder = Path(activitysim.__file__).parent
    assert words_for([folder]).terms["coef_ivt"] == "Travel time and cost"
    spec = folder.parents[2] / "tests/data/asim_configs/prototype_mtc/tour_mode_choice.csv"
    assert re.search(r"cost.*,coef_ivt", spec.read_text(encoding="utf-8"), re.IGNORECASE)


@pytest.mark.parametrize(("starter", "name"), [("mtc", "Travel time and cost"), ("sandag", "Travel time")])
def test_the_travel_time_term_is_called_cost_only_where_the_cost_is_in_it(starter, name):
    folder = Path(activitysim.__file__).parent
    package = folder / "projects" / starter / "packages" / "activitysim"
    assert words_for([package, folder]).terms["coef_ivt"] == name
    spec = load_yaml((package / "models" / "tour_mode_choice.yaml").read_text(encoding="utf-8"))
    ivt = [a["ivt"] for a in spec["attributes"].values() if isinstance(a, dict) and "ivt" in a]
    assert any("cost" in str(t).lower() for t in ivt) == (starter == "mtc")


def test_only_a_region_says_the_unit_of_distance(tmp_path):
    folder = Path(activitysim.__file__).parent
    shared = (folder / "words.yaml").read_text(encoding="utf-8")
    assert not re.findall(r"\b(?:miles?|km|kilomet\w+)\b", shared, re.IGNORECASE)  # an imported project has these alone
    assert words_for([folder]).data["od.DIST"] == "Distance to the zone"
    for starter in ("mtc", "sandag"):
        package = folder / "projects" / starter / "packages" / "activitysim"
        assert words_for([package, folder]).data["od.DIST"] == "Miles to the zone"
    (tmp_path / "words.yaml").write_text("data: {od.DIST: Kilometres to the zone}\n")
    assert words_for([tmp_path, package, folder]).data["od.DIST"] == "Kilometres to the zone"


# A coefficient that several terms read has one label for all of them: read every one of its terms before adding it
# here. (`Income, $30k to $75k` stood for a while beside a term of $75k to $125k.)
SHARED = {
    "coef_asc_county": "Lives in Solano, Napa or Sonoma",
    "coef_child_who_is_in_school_or_too_young_for_school_interaction_with_off_peak_accessibility_to_retail_N": (
        "Shops reached by car, off-peak"
    ),
    "coef_density_0_10_no_workers": "Density up to 10",
    "coef_density_10_up_no_workers": "Density above 10 (2+ cars)",
    "coef_hh_income_30_up": "Income, $30k to $125k",
    "coef_non_working_adult_retired_or_univ_student_interaction_with_off_peak_accessibility_to_all_employment_N": (
        "Shops reached by car, off-peak"
    ),
    "coef_retail_non_motor": "Shops reached on foot",
}


def test_a_label_for_several_terms_is_checked_against_each_of_them():
    folder = Path(activitysim.__file__).parent
    labels = words_for([folder]).terms
    found: dict[str, dict[str, None]] = {}
    for path in folder.glob("projects/*/packages/*/models/*.yaml"):
        spec = load_yaml(path.read_text(encoding="utf-8"))
        terms = spec.get("utilities") if isinstance(spec, dict) else None
        reads: dict[str, set[str]] = {}
        for term in terms if isinstance(terms, list) else ():
            for name in set(re.findall(r"\bp\.(\w+)", str(term))):
                reads.setdefault(name, set()).add(re.sub(r"p\.\w+", "", str(term)))
        for name, some in reads.items():
            key = next((k for k in (f"{spec.get('model')}.{name}", name) if k in labels), None)
            if len(some) > 1 and key:
                found.setdefault(key, {})[labels[key]] = None
    assert {k: next(iter(v)) for k, v in found.items()} == SHARED
