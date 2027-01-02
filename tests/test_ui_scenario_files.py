"""What the files of a scenario hold (ui/scenario_files.py), a scenario made from the folder of a year, and which of its saved
runs an edit has put out of date (ui/scenario_runs.py)."""

import json
import shutil
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from choicegraph.cli import main
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.errors import ChoicegraphError
from choicegraph.omx import write_omx
from choicegraph.ui import scenario_files, scenario_runs, scenario_sheet
from choicegraph.ui.answers import Answers
from choicegraph.ui.project_view import Workspace
from citydata import copy_city

ROADS = ("CAR_TIME__AM", "CAR_TIME__PM", "CAR_DIST")


def table(path: Path, rows: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame = pl.DataFrame({"TAZ": range(1, rows + 1)})
    frame.write_parquet(path) if path.suffix == ".parquet" else frame.write_csv(path)


def matrices(path: Path, *names: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_omx(path, [1, 2], [(name, np.ones((2, 2), np.float32)) for name in names])


@pytest.fixture
def city(tmp_path):
    """The test city with its tables and skims in files, and the files of 2050 in a folder of their own."""
    root = copy_city(tmp_path / "city")
    project = root / "project.yaml"
    said = (
        "inputs: {zones: land_use.csv, households: households, persons: persons.csv}\nskims: [skims.omx, transit.omx]"
    )
    project.write_text(project.read_text(encoding="utf-8").replace("data: data.py:build", said), encoding="utf-8")
    (root / "scenarios").mkdir()
    files = {"land_use.csv": 40, "households.parquet": 1000, "persons.csv": 2500}
    future = {"land_use_2050.csv": 40, "Households.csv": 1300, "notes.csv": 3}
    for name, rows in {**files, **{f"2050/{f}": n for f, n in future.items()}}.items():
        table(root / "inputs" / name, rows)
    matrices(root / "inputs/skims.omx", *ROADS)
    matrices(root / "inputs/transit.omx", "BUS_TIME__AM", "RAIL_TIME__AM")
    matrices(root / "inputs/2050/transit_2050.omx", "BUS_TIME__AM", "TRAM_TIME__AM")
    return root


def edit(ws: Workspace, op: str, **args) -> dict:
    return ws.edit("", "", op, args)


def holds(sheet: dict, column: str = "") -> dict[str, str]:
    """What the files of a column hold by row, as the sheet says it; of the project itself without a name."""
    its = {r["id"]: r if not column else r["cells"].get(column) or r["below"].get(column) for r in sheet["rows"]}
    return {row: x["holds"] for row, x in its.items() if x and x.get("holds")}


def test_a_scenario_is_made_from_the_folder_of_a_year(city):
    ws = Workspace(city)
    assert scenario_sheet.sheet(ws)["offers"]["folders"] == ["2050"]
    found = scenario_sheet.folder(ws, "2050", "")
    # the file of each table by its name, whatever year or capitals it has, with an ending where the project's has one
    assert found["inputs"] == {"zones": "2050/land_use_2050.csv", "households": "2050/Households"}
    assert (found["lacks"], found["skims"]) == (["persons"], "skims.omx, 2050/transit_2050.omx")
    out = edit(ws, "new_scenario", name="2050", folder="2050")
    decl = ProjectDecl.load(city, scenario="2050")
    assert decl.inputs["persons"].file == "persons.csv" and decl.inputs["households"].file == "2050/Households"
    assert [store for store, *_ in decl.skims] == ["skims", "2050/transit_2050"]
    rows = {"inputs/zones": "40 rows", "inputs/households": "1,000 rows", "skim files/skims": "5 matrices"}
    assert holds(out["sheet"]) == rows
    of_2050 = {**rows, "inputs/households": "1,300 rows, 30% more"}
    of_2050["skim files/skims"] = "5 matrices, 1 replaced, 1 new, 1 gone"
    assert holds(out["sheet"], "scenario/2050") == of_2050
    out = edit(ws, "new_scenario", name="toll", extends="2050")
    assert holds(out["sheet"], "scenario/toll") == of_2050


def test_a_folder_of_networks_alone_makes_a_scenario_too_and_one_of_other_files_does_not(city):
    matrices(city / "inputs/bridge/roads.omx", "CAR_TIME__AM")
    table(city / "inputs/other/notes.csv", 3)
    ws = Workspace(city)
    assert scenario_files.folders(ws._loaded().decl) == ["2050", "bridge"]
    edit(ws, "new_scenario", name="year", folder="2050")
    # laid over the skims that the scenario has which it starts from
    out = edit(ws, "new_scenario", name="bridge", folder="bridge", extends="year")
    said = "extends: year\nskims: [skims.omx, 2050/transit_2050.omx, bridge/roads.omx]\n"
    assert (city / "scenarios/bridge.yaml").read_text(encoding="utf-8") == said
    assert holds(out["sheet"], "scenario/bridge")["skim files/skims"] == "5 matrices, 2 replaced, 1 new, 1 gone"
    for folder, why in {
        "other": "no file of other is called as one",
        "2051": "no folder 2051",
        "../..": "no folder",
    }.items():
        with pytest.raises(ChoicegraphError, match=why):
            edit(ws, "new_scenario", name="wrong", folder=folder)


@pytest.mark.parametrize(
    ("rows", "said"),
    [(1000, "1,000 rows"), (1001, "1,001 rows"), (1010, "1,010 rows, 1% more"), (400, "400 rows, 60% fewer"),
     (3000, "3,000 rows, 3 times as many"), (1, "1 row, 100% fewer"), (None, "")],
)  # fmt: skip
def test_a_table_says_how_many_rows_it_has_beside_the_projects(city, rows, said):
    if rows:
        table(city / "inputs/other.csv", rows)
    assert scenario_files.of_table(ProjectDecl.load(city), "households", "other.csv") == said


def test_a_run_is_out_of_date_once_a_file_that_its_scenario_reads_changes(tmp_path):
    root = copy_city(tmp_path / "city")
    (root / "constants.yaml").write_text("fuel: 18\n", encoding="utf-8")
    (root / "scenarios").mkdir()
    for name, said in {"2050": "options: {households: 30}\n", "toll": "extends: 2050\nconstants: {fuel: 30}\n"}.items():
        (root / f"scenarios/{name}.yaml").write_text(said, encoding="utf-8")
    assert main(["run", str(root), "--scenario", "toll", "-q", "--no-compile"]) == 0
    shutil.copytree(root / "runs/toll", root / "runs/stopped")
    marker = root / "runs/stopped/run.json"
    marker.write_text(marker.read_text(encoding="utf-8").replace('"finished"', '"stopped"', 1), encoding="utf-8")
    ws = Workspace(root)
    ask = lambda name: json.loads(Answers(ws).to_question("scenarios/stale", {"name": name})[1])
    assert (ask("toll"), ask("2050")) == ({"toll": ""}, {})
    before = scenario_runs._changed.cache_info().misses
    edit(ws, "new_scenario", name="other")
    edit(ws, "set_cell", column="scenario/other", row="constants/fuel", value="20")
    assert ask("toll") == {"toll": ""} and scenario_runs._changed.cache_info().misses == before  # not asked again
    edit(ws, "set_cell", column="scenario/2050", row="options/households", value="40")
    assert ask("toll") == {"toll": "changed for the whole run: households 30, now 40"}
