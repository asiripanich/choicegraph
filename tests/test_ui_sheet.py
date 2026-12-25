"""The one table of a model in `choicegraph ui`: what its columns and rows are, which number stands in each cell, and
the plain words for them."""

import pytest

from choicegraph.ui.hours import hours_of, lane
from choicegraph.ui.model import ModelView, Row
from choicegraph.ui.sheet import _Cells
from choicegraph.ui.words import Words, plain_name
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


def test_a_whole_number_with_a_decimal_point_is_the_same_key_as_in_a_run():
    # as in a CSV that pandas wrote from a column with an empty cell
    rows = [Row(k, "asc", k, n, {"value": v}, "", []) for n, (k, v) in enumerate([("1.0", "0.5"), ("2.0", "-1")])]
    cells = _Cells(ModelView("a.yaml", "a.yaml", None, [], None, None, ["value"], rows, []))
    assert (cells.at("asc", ("1",), None), cells.at("asc", ("2.0",), None)) == (0, 1)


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
    assert sheet("cdap", together["files"][0]["file"])["shape"] == "together"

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
