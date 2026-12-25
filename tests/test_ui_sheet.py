"""The one table of a model in `choicegraph ui`: what its columns and rows are, which number stands in each cell, and
the plain words for them."""

import ast
import re
from pathlib import Path

import pytest

from choicegraph._yaml import load_yaml
from choicegraph.extensions import activitysim
from choicegraph.ui.effects import effect_of
from choicegraph.ui.hours import by_hour_of, hours_of, lane, shape_of
from choicegraph.ui.words import Words, plain_name, words_for
from choicegraph.ui.workspace import Workspace

from citydata import copy_city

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


def test_the_tree_of_nests_has_a_scale_for_each_and_the_scales_are_not_called_unused(model):
    tree = model["tree"]
    assert [c["code"] for c in tree["children"]] == ["auto", "pt", "walk", "bike"]
    assert [c["code"] for c in tree["children"][1]["children"]] == ["train", "bus", "ferry"]
    assert all(value(model, c["cell"]) for c in tree["children"][:2]) and tree["cell"] is None
    assert model["sheet"]["unused"] == []


HOURS = hours_of([(a, b) for a in range(5, 9) for b in range(a, 9)])


@pytest.mark.parametrize(
    ("term", "by", "who", "first", "last", "factors"),
    [
        ("p.a * (alt.start == 6)", "start", "", 6, 6, []),
        ("p.a * (chooser.x == 1) * (alt.start < 7)", "start", "chooser.x == 1", 5, 6, []),
        ("p.a * (1 <= alt.duration) * (alt.duration <= 2)", "duration", "", 1, 2, []),
        ("p.a * early", "start", "", 5, 5, []),  # through the spec's own attribute
        ("p.a * max(alt.end - 6, 0)", "end", "", None, None, [0, 0, 1, 2]),
    ],
)
def test_a_term_of_a_schedule_is_tied_to_the_hours_it_holds_for(term, by, who, first, last, factors):
    got = lane(term, HOURS, {"early": "alt.start < 6"})
    assert (got.by, got.who, got.first, got.last, got.factors) == (by, who, first, last, factors)


@pytest.mark.parametrize("term", ["p.a * chooser.y", "p.a * (alt.start > 5) * (alt.end < 8)", "p.a * code.window(alt)"])
def test_a_term_that_reads_no_hour_or_two_of_them_is_tied_to_none(term):
    assert lane(term, HOURS, {}) is None


def test_plain_names_come_from_the_words_and_else_from_the_name_itself():
    assert plain_name("coef_age_16_plus_asc") == "Age 16 plus constant" and plain_name("walkToBus") == "Walk to bus"
    assert plain_name("asc") == "Constant" and plain_name("HHT") == "HHT"
    words = Words(names={"WALK": "On foot"}, codes={"ptype": {"1": "Full-time worker"}})
    assert words.name("WALK") == "On foot" and words.name("drive_alone") == "Drive alone"
    assert words.name("1", "person.ptype") == "Full-time worker" and words.name("1", "cars") == "1"


@pytest.mark.slow  # reads the whole MTC starter
def test_each_kind_of_mtc_model_has_its_table(tmp_path):
    (tmp_path / "project.yaml").write_text("name: kid\nextends: activitysim/mtc\n")
    ws = Workspace(tmp_path)

    def sheet(step: str, file: str | None = None) -> dict:
        return ws.step(f"activitysim.{step}", file)["model"]["sheet"]

    zones = sheet("workplace_location")
    assert zones["shape"] == "keys" and zones["key"] == "income_segment" and zones["columns"][0]["name"] == "All"
    clock = sheet("mandatory_tour_scheduling_work")
    assert clock["shape"] == "hours" and [p["by"] for p in clock["hours"]["parts"]] == ["start", "end", "duration"]
    together = ws.step("activitysim.cdap")
    assert [f["name"] for f in together["files"]] == ["Together", "Each person", "Sixth person on"]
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


@pytest.mark.parametrize(
    ("term", "sign", "amounts"),
    [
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
    ],
)
def test_the_effect_of_a_coefficient_is_worked_out_from_its_term(term, sign, amounts):
    signs = {"p.a": 1, "p.below": -1, "p.both": 0}
    got = effect_of(
        ast.parse(term, mode="eval").body,
        lambda n: ast.unparse(n) == "p.a",
        lambda n: signs[ast.unparse(n)],
        lambda n: isinstance(n, ast.Compare),
    )
    assert (got.sign, got.amounts) == (sign, amounts)


@pytest.mark.parametrize(
    ("factor", "shape"),
    [
        ("alt.start", {"is": "later", "at": None, "times": 1}),
        ("(5 - alt.start) / 2", {"is": "later", "at": None, "times": -0.5}),
        ("max(7 - alt.start, 0)", {"is": "before", "at": 7, "times": 1}),
        ("max(alt.start - 6, 0) * 2", {"is": "after", "at": 6, "times": 2}),
        ("sqrt(max(alt.start - 5, 0))", {"is": "sqrt_after", "at": 5, "times": 1}),
        ("clip(8 - alt.start, 0, 2)", {"is": "before", "at": 8, "times": 1, "most": 2}),
        ("abs(alt.start - 6)", {"is": "from", "at": 6, "times": 1}),
        ("(alt.start > 6) * 0.5", {"is": "same", "at": None, "times": 0.5}),
        ("alt.start ** 2", {}),  # no words for it: the page shows it as written
    ],
)
def test_what_a_number_for_each_hour_counts_is_said_in_words(factor, shape):
    got = lane(f"p.a * chooser.x * {factor}", HOURS, {})
    assert shape_of(HOURS["start"], got.factors) == pytest.approx(shape)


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


def test_terms_that_share_numbers_have_a_row_under_each_person_type(tmp_path):
    sheet = small_model(tmp_path)
    assert sheet["blocks"]["of"] == ["1", "2", "3", "3"] and sheet["rows"] == [[0], [1], [2], [3]]


def test_a_term_of_two_person_types_stands_under_neither(tmp_path):
    sheet = small_model(tmp_path, DAY.replace("ptype == 2)", "ptype == 2 or chooser.ptype == 1)"))
    assert sheet["blocks"] is None and sheet["rows"] == [[0, 1, 2], [3]]


STARTERS = sorted((Path(activitysim.__file__).parent / "projects").glob("*/project.yaml"))


@pytest.mark.slow  # reads every starter
@pytest.mark.parametrize("starter", [p.parent.name for p in STARTERS])
def test_every_value_of_a_key_has_a_word_or_none_has(tmp_path, starter):
    (tmp_path / "project.yaml").write_text(f"name: kid\nextends: activitysim/{starter}\n")
    ws = Workspace(tmp_path)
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
