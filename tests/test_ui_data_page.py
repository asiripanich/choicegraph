"""The pages Input tables, Skims and Map layers of the Project screen: the file of each table, which of its columns is which, the skims and the maps
(ui/data_page.py, ui/match_columns.py)."""

import polars as pl
import pytest

import filecity
from choicegraph.core.editing.spec_edits import EditError
from choicegraph.errors import SpecError
from choicegraph.ui import match_columns
from choicegraph.ui.project_view import Workspace
from choicegraph.ui.settings_pages import page

GUESSED = {"hh_id": "hhno", "home_zone": "home_taz", "cars": "autos", "income": "hh_income"}


@pytest.fixture
def mine(tmp_path):
    return filecity.make(tmp_path)


def table(answer: dict, name: str = "households") -> dict:
    return next(t for t in answer["tables"] if t["table"] == name)


def filled(answer: dict, name: str = "households") -> dict[str, str]:
    return {c["name"]: c["column"] for c in table(answer, name)["columns"]}


def put(ws: Workspace, op: str = "set_table", **args) -> dict:
    said = {"table": "households"} if op == "set_table" else {}
    return ws.edit("", None, op, {**said, **args, "page": "skims" if op == "set_skims" else "data"})["page"]


def text(root) -> str:
    return (root / "project.yaml").read_text(encoding="utf-8")


def problems(ws: Workspace) -> list[str]:
    return [p["text"] for p in ws.project()["problems"]]


# ---------------------------------------------------------------------- the files of the tables
def test_a_table_says_its_file_and_which_column_of_it_fills_each_that_the_models_need(mine):
    ws = Workspace(mine)
    data = page(ws, "data")
    zones, households = table(data, "zones"), table(data)
    assert [t["table"] for t in data["tables"]] == ["zones", "households", "persons"]
    assert (zones["file"], zones["from"], zones["there"], zones["path"]) == (
        "zones",
        "../city",
        True,
        "inputs/zones.csv",
    )
    assert filled(data, "zones") == {"zone_id": "TAZ", "parking_cost": "parking_cost"} and zones["matched"] == 2
    assert zones["has"][0] == ["TAZ", "401, 402, 403, 404, ..."]
    assert not households["there"] and households["matched"] == 0
    assert [t["text"] for t in data["lacks"]] == ["missing: inputs/households.parquet or .csv"]
    assert data["files"] == ["my_households.csv", "persons.csv", "zones.csv"] and data["folder"] == "inputs"


def test_a_file_with_other_column_names_is_matched_and_only_what_differs_is_written(mine):
    ws, before = Workspace(mine), text(mine)
    data = put(ws, input="my_households.csv", was="households")
    assert text(mine) == before + "inputs:\n  households: my_households.csv\n"
    assert table(data)["there"] and not any(filled(data).values())
    assert {c["name"]: c["guess"] for c in table(data)["columns"]} == GUESSED
    assert "my_households.csv has no 'HHID'" in problems(ws)[0]

    data = put(ws, columns=GUESSED)
    assert filled(data) == GUESSED and problems(ws) == []
    assert text(mine) == before + (
        "inputs:\n  households: {file: my_households.csv, rename: {hhno: hh_id, hh_income: income, autos: cars}, "
        "links: {home_zone: home_taz}}\n"
    )
    data = put(ws, columns={"income": "autos"})  # it was that of cars, which has none now
    assert filled(data) == {**GUESSED, "income": "autos", "cars": ""}
    assert "has no 'VEHICL'" in problems(ws)[0]
    assert filled(put(ws, columns={"income": "hh_income", "cars": "autos"})) == GUESSED

    data = put(ws, input="", was="my_households.csv")  # as the city has it, with the names that it has
    assert text(mine) == before and table(data)["from"] == "../city"


def test_the_file_is_all_that_changes_where_its_columns_have_the_same_names(mine):
    ws = Workspace(mine)
    pl.read_csv(mine.parent / "city/inputs/households.csv").write_parquet(mine / "inputs/later.parquet")
    data = put(ws, input="later")
    assert table(data)["matched"] == 4 and problems(ws) == []
    assert text(mine).endswith("inputs:\n  households: later\n")


def test_undo_gives_back_the_file_and_its_columns(mine):
    ws, before = Workspace(mine), text(mine)
    put(ws, input="my_households.csv")
    put(ws, columns=GUESSED)
    (group,) = ws.changes()["groups"]
    assert group["name"] == "Input tables" and group["items"][0]["key"][:2] == ["inputs", "households"]
    ws.undo({"items": [c["id"] for c in group["items"]]})
    assert text(mine) == before


def test_what_the_file_cannot_say_is_refused_and_nothing_is_written(mine):
    ws = Workspace(mine)
    with pytest.raises(EditError, match="the file of households is not there"):
        put(ws, columns=GUESSED)
    put(ws, input="my_households.csv")
    before = text(mine)
    with pytest.raises(EditError, match="the file has no column 'rent'"):
        put(ws, columns={"income": "rent"})
    with pytest.raises(EditError, match="the file has a column age of its own, which fills it"):
        put(ws, table="persons", columns={"age": "worker"})
    with pytest.raises(EditError, match="no table 'cars'"):
        put(ws, table="cars", input="x")
    with pytest.raises(EditError, match="changed"):
        put(ws, input="later", was="households")  # another window picked a file since
    assert text(mine) == before


def test_a_table_of_the_project_below_is_left_out_and_comes_back(mine):
    ws, before = Workspace(mine), text(mine)
    data = put(ws, out=True)
    assert text(mine) == before + "inputs:\n  households: null\n"
    assert table(data)["out"] and "no entry fills households" in problems(ws)[0]
    put(ws, input="my_households.csv")
    assert text(mine) == before + "inputs:\n  households: my_households.csv\n"


def test_a_new_table_goes_before_those_that_link_to_it(mine):
    city = mine.parent / "city"
    said = text(city)
    zones = "  zones: {file: zones, rename: {TAZ: zone_id}}\n"
    (city / "project.yaml").write_text(said.replace(zones, ""), encoding="utf-8")
    ws = Workspace(city)
    data = page(ws, "data")
    assert not table(data, "zones")["file"] and table(data, "zones")["needed"]
    put(ws, table="zones", input="zones")
    assert "inputs:\n  zones: zones\n  households:" in text(city)
    assert table(page(ws, "data"), "zones")["columns"][0]["guess"] == "TAZ"


def test_the_rest_of_an_entry_is_set_beside_a_file_that_was_written_alone(mine):
    ws = Workspace(mine)
    put(ws, input="my_households.csv")
    said = {"path": ["inputs", "households", "comment"], "value": "#", "was": None, "page": "data"}
    data = ws.edit("", "project.yaml", "set_key", said)["page"]
    assert text(mine).endswith("  households: {file: my_households.csv, comment: '#'}\n")
    assert next(r["value"] for r in table(data)["rows"] if r["path"][-1] == "comment") == "#"


def test_a_function_that_makes_the_table_may_fill_what_the_file_lacks(mine):
    (mine / "adapters.py").write_text("def homes(world, table):\n    return table\n", encoding="utf-8")
    ws = Workspace(mine)
    put(ws, input="my_households.csv")
    said = {"path": ["inputs", "households", "python"], "value": "adapters.py:homes", "was": None, "page": "data"}
    data = ws.edit("", "project.yaml", "set_key", said)["page"]
    row = next(r for r in table(data)["rows"] if r["path"][-1] == "python")
    assert row["control"]["choices"] == ["adapters.py:homes", "data.py:build"]
    assert table(data)["matched"] == 4 and {c["how"] for c in table(data)["columns"]} == {"adapters.py makes it"}


# ---------------------------------------------------------------------- which column is meant
@pytest.mark.parametrize(
    ("table_name", "target", "columns", "found"),
    [
        ("households", "household_id", ["HHID", "TAZ"], "HHID"),
        ("households", "household_id", ["id", "zone"], "id"),
        ("persons", "household", ["PERID", "hh_id"], "hh_id"),
        ("households", "home_zone_id", ["home_taz", "work_taz"], "home_taz"),
        ("households", "num_workers", ["workers", "persons"], "workers"),
        ("persons", "sex", ["gender", "age"], "gender"),
        ("persons", "age", ["wage", "stage"], None),
        ("households", "income", ["income_2010", "income_2020"], None),  # as likely, both
        ("zones", "TOTEMP", ["totemp", "TOTPOP"], "totemp"),
    ],
)  # fmt: skip
def test_the_likely_column_goes_by_the_words_that_other_files_use(table_name, target, columns, found):
    guess = match_columns.likely(table_name, {target: []}, {c: ["1"] for c in columns}, {target})
    assert guess.get(target) == found


def test_a_column_of_texts_is_not_taken_for_numbers():
    assert match_columns.likely("persons", {"age": []}, {"age_": ["young"]}, {"age"}) == {}
    assert match_columns.likely("persons", {"age": []}, {"age_": ["young"]}, set()) == {"age": "age_"}


def test_only_the_first_rows_of_a_file_are_read(tmp_path):
    file = tmp_path / "long.csv"
    file.write_text("a,b\n" + "1,x\n" * 5000, encoding="utf-8")
    assert {c: len(v) for c, v in match_columns.head(file).items()} == {
        "a": match_columns.ROWS,
        "b": match_columns.ROWS,
    }
    broken = tmp_path / "broken.parquet"
    broken.write_bytes(b"no table")
    assert match_columns.head(broken) is None and match_columns.head(tmp_path / "none.csv") is None
    assert match_columns.some(["1", "1", None, " ", "2", "3", "4", "5"]) == "1, 2, 3, 4, ..."
    assert match_columns.some(["284.0196500001", "1.50"]) == "284.0197, 1.50"


# ---------------------------------------------------------------------- the skims
def layers(*files: list[str]) -> list[dict]:
    return [{"files": f, "small": ""} for f in files]


def test_skims_are_written_in_their_shortest_form(mine):
    ws, before = Workspace(mine), text(mine)

    def skims(**args) -> str:
        put(ws, "set_skims", **args)
        return text(mine).removeprefix(before)

    assert skims(layers=layers(["base"]), times=[["*_fare", "1.20"]], was="base") == (
        "skims:\n  store: base\n  times:\n    '*_fare': 1.2\n"
    )
    assert skims(layers=layers(["base"])) == ""  # as the city has them
    assert skims(layers=layers(["am.omx", "md.omx"])) == "skims:\n  store: am\n  omx: [am.omx, md.omx]\n"
    assert skims(layers=layers(["am.omx"])) == "skims: am.omx\n"
    assert skims(layers=layers(["am.omx"], ["trucks"]), times=[["dist", 2]]) == (
        "skims: [am.omx, trucks, {times: {dist: 2}}]\n"
    )
    small = [{"files": ["base"], "small": "maz"}]
    assert skims(layers=small) == "skims: {store: base, small_zones: maz}\n"
    assert page(ws, "skims")["skims"]["layers"] == small


def test_a_skim_file_that_is_not_there_is_said_on_the_page_of_the_skims_too(mine):
    ws = Workspace(mine)
    assert page(ws, "data")["lacks"] and not page(ws, "skims")["lacks"]  # a table is no matter of that page
    (said,) = put(ws, "set_skims", layers=layers(["night.omx"]))["lacks"]
    assert "night.omx" in said["text"] and said in page(ws, "data")["lacks"]


def test_skims_that_no_run_could_read_are_refused(mine):
    ws, before = Workspace(mine), text(mine)
    with pytest.raises(EditError, match="base is a folder of skims, not an OMX file"):
        put(ws, "set_skims", layers=layers(["base", "am.omx"]))
    with pytest.raises(EditError, match="'much' is not a number"):
        put(ws, "set_skims", layers=layers(["base"]), times=[["dist", "much"]])
    with pytest.raises(SpecError, match="lists the store base twice"):
        put(ws, "set_skims", layers=layers(["base"], ["base"]))
    with pytest.raises(EditError, match="skims"):
        put(ws, "set_skims", layers=layers(["am.omx"]), was="other")
    assert text(mine) == before


def test_a_number_for_some_skims_says_how_many_it_fits_and_that_a_step_writes_them(mine):
    ws = Workspace(mine)
    data = put(ws, "set_skims", layers=layers(["base"]), times=[["*_fare", 1.2], ["tram_*", 2]])
    fare, tram = data["skims"]["times"]
    assert (fare["pattern"], fare["number"], fare["fits"], fare["warn"]) == ("*_fare", "1.2", 3, "")
    assert tram["warn"] == "No skim is named tram_*."
    ws._loaded().graph.touched[0].writes.add(("skims", "bus_fare"))
    fare = page(ws, "skims")["skims"]["times"][0]
    assert "bus_fare is written by the step" in fare["warn"]


# ---------------------------------------------------------------------- the maps, and what brings files
def test_the_files_of_the_maps_and_the_commands_that_bring_them(mine):
    ws = Workspace(mine)
    said = {"files": ["shapes.geojson"], "command": "get {inputs}/shapes.geojson"}
    for path, value in ((["map", "zones"], "inputs/shapes.geojson"), (["fetch", "the shapes"], said)):
        data = ws.edit("", "project.yaml", "set_key", {"path": path, "value": value, "page": "data"})["page"]
    maps = page(ws, "maps")
    (bring,) = maps["for_maps"]
    assert bring["text"] == "missing: inputs/shapes.geojson" and bring["command"].endswith("inputs/shapes.geojson")
    assert [r["name"] for r in data["fetches"]] == ["the shapes", "Its files"]
    shapes = next(r for g in maps["groups"] for r in g["rows"] if r["path"] == ["map", "zones"])
    assert shapes["warn"] == "inputs/shapes.geojson is not there."
    (mine / "inputs/shapes.geojson").write_text(
        '{"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"TAZ": 401, "area": 2}, '
        '"geometry": {"type": "Point", "coordinates": [0, 0]}}]}',
        encoding="utf-8",
    )
    rows = {r["path"][-1]: r for g in page(ws, "maps")["groups"] for r in g["rows"]}
    assert rows["id"]["control"]["choices"] == ["TAZ", "area"] and "TAZ" in rows["zones"]["warn"]


def test_a_project_whose_data_a_function_makes_needs_no_file(tmp_path):
    from citydata import copy_city

    ws = Workspace(copy_city(tmp_path / "city"))
    data, skims = page(ws, "data"), page(ws, "skims")
    assert data["tables"] == data["lacks"] == skims["lacks"] == skims["skims"]["layers"] == []
    assert next(r for g in data["groups"] for r in g["rows"] if r["path"] == ["data"])["value"] == "data.py:build"
