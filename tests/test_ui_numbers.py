"""A number changed in the app where `coefficients:` of project.yaml may give it: as a changed row, or where it stands."""

import random
from pathlib import Path

import pytest

from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.engine import KEY_SEP, index_patterns, load_coefficients
from choicegraph.ui.edits import EditError
from choicegraph.ui.workspace import Workspace
from citydata import copy_city, copy_with_destination

MODE = "travel.tour_mode"
TABLE = Path("models/tour_mode.csv")
CSV = f"packages/travel/{TABLE.as_posix()}"
CHANGED = "coefficients/tour_mode.csv"
HEAD = "name,index,value\n"
NAMED = f"\ncoefficients:\n  tour_mode: {CHANGED}\n"
PROJECT = "name: child\nextends: ../city   # the starter\n"


@pytest.fixture
def child(tmp_path):
    """A project that extends a copy of the city and has no files of its own."""
    copy_city(tmp_path / "city")
    return project(tmp_path / "child", PROJECT)


def project(root: Path, text: str, **files: str) -> Path:
    root.mkdir(exist_ok=True)
    (root / "project.yaml").write_text(text, encoding="utf-8")
    for name, said in files.items():
        (root / f"{name}.csv").write_text(said, encoding="utf-8")
    return root


def files_in(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.suffix in (".yaml", ".csv")}


def texts(root: Path) -> dict[str, str]:
    return {name: data.decode().replace("\r\n", "\n") for name, data in files_in(root).items()}


def put(ws: Workspace, cells: dict[str, str], step: str = MODE, file: str | None = None) -> dict:
    """Type numbers in the page's table: {"asc/low train": "0.5"}, the column last when it is not value."""
    rows = {r["key"]: r for r in ws.step(step, file)["model"]["rows"]}
    some = []
    for cell, value in cells.items():
        key, _, column = cell.partition(" ")
        row, column = rows[key], column or "value"
        some.append(
            {"line": row["line"], "expect": key, "column": column, "was": row["values"][column], "value": value}
        )
    return ws.edit(step, file, "set_cells", {"cells": some})


def numbers(ws: Workspace, step: str = MODE, file: str | None = None) -> dict[str, str]:
    """Every number of the page's table: {"asc/low train": "0.1"}."""
    rows = ws.step(step, file)["model"]["rows"]
    cells = ((r["key"], c, v) for r in rows for c, v in r["values"].items() if v)
    return {key if column == "value" else f"{key} {column}": value for key, column, value in cells}


def listed(ws: Workspace) -> list[tuple]:
    return [(c["name"], c["at"], c["was"], c["now"], c["file"]) for g in ws.changes()["groups"] for c in g["items"]]


def of_a_run(root: Path) -> dict[tuple, float]:
    """The numbers that a run reads: (name, keys, alternative) -> its value."""
    pkg = ProjectDecl.load(root).load_package("travel")
    table = load_coefficients(pkg.changed.get(TABLE) or pkg.find(TABLE))
    rows = table.select("name", "index", "alt", "value").rows()
    return {(name, keys, alt): value for name, index, alt, value in rows for keys in index_patterns(index)}


def on_the_page(ws: Workspace) -> dict[tuple, float]:
    out = {}
    for cell, value in numbers(ws).items():
        key, _, alt = cell.partition(" ")
        name, _, index = key.partition(KEY_SEP)
        out |= {(name, keys, alt): float(value) for keys in index_patterns(index)}
    return out


def test_a_starters_number_is_a_changed_row_and_goes_with_its_csv_and_its_line_once_it_is_the_starters_again(child):
    ws, before = Workspace(child), files_in(child)
    got = put(ws, {"b_cost": "-0.70", "asc/low train": "0.5"})
    assert texts(child) == {"project.yaml": PROJECT + NAMED, CHANGED: HEAD + "b_cost,,-0.70\nasc,low/train,0.5\n"}
    assert listed(ws) == [
        ("b_cost", "", "-0.35", "-0.70", CHANGED), ("asc", "Low, Train", "0.1", "0.5", CHANGED),
    ]  # fmt: skip
    model = got["step"]["model"]
    assert model["coefficients_shown"] == f"../city: {CSV}" and not model["coefficients_owned"]
    assert model["coefficients_changed"] == [{"file": CHANGED, "rows": 2}] and model["numbers_go_to"] == CHANGED

    put(ws, {"asc/low train": "0.10"})
    assert texts(child)[CHANGED] == HEAD + "b_cost,,-0.70\n" and len(listed(ws)) == 1
    put(ws, {"b_cost": "-0.35"})
    assert files_in(child) == before and listed(ws) == []


GIVEN = {
    "nothing": ("", ""),
    "a CSV": (
        "coefficients:\n  # ours\n  tour_mode: rows.csv   # from the survey\n",
        "# the survey\nname,index,value\nasc,low|high/train,0.7\nb_cost,,-0.70\n# after it\nwtp_ivt,bus,0.2\n",
    ),
    "values": ("coefficients:\n  tour_mode:\n    b_cost: -0.70   # dear\n    asc[*/train]: 0.7\n\n# the end\n", ""),
    "both": ("coefficients: {tour_mode: {file: rows.csv, b_pass: 1}}   # both\n", "name,value\nb_cost,-0.7\n"),
}


@pytest.mark.parametrize("own", [False, True], ids=["a starter's CSV", "its own CSV"])
@pytest.mark.parametrize("given", GIVEN)
@pytest.mark.parametrize("seed", range(2))
def test_after_any_edits_a_run_reads_what_the_page_shows_and_a_revert_gives_the_files_back(tmp_path, own, given, seed):
    root, (said, rows) = copy_city(tmp_path / "city"), GIVEN[given]
    text = (root / "project.yaml").read_text() if own else PROJECT
    root = project(root if own else tmp_path / "child", text + said, **{"rows": rows} if rows else {})
    if not own:
        text = PROJECT
    before, ws, r = files_in(root), Workspace(root), random.Random(seed)
    for _ in range(5):
        shown = numbers(ws)
        cells = r.sample(list(shown), r.choice([1, 1, 3]))
        typed = {c: r.choice(["", "0", f"{r.randrange(9)}.50", shown[c]]) for c in cells}
        put(ws, typed)
        assert numbers(ws) == {c: v for c, v in {**shown, **typed}.items() if v} or all(
            float(v) == float({**shown, **typed}[c]) for c, v in numbers(ws).items()
        )
        assert on_the_page(ws) == of_a_run(root)
        lines = (root / "project.yaml").read_text().splitlines()
        assert [x for x in text.splitlines() if x not in lines] == []
    edited = files_in(root)
    ws.undo({"all": True, "made_here": True})
    assert files_in(root) == before
    ws.undo({"bring_back": True})
    assert files_in(root) == edited
    ws.undo({"all": True})
    if own:
        assert files_in(root) == before
    else:
        assert on_the_page(ws) == of_a_run(tmp_path / "city") and "coefficients" not in texts(root)["project.yaml"]
