"""A number changed in the app where `coefficients:` of project.yaml may give it: as a changed row, or where it stands."""

import random
from pathlib import Path

import pytest

from choicegraph.core.editing.spec_edits import EditError
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.engine import KEY_SEP, index_patterns, load_coefficients
from choicegraph.errors import SpecError
from choicegraph.ui.project_view import Workspace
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


def test_a_value_of_project_yaml_changes_where_it_stands_and_one_of_several_numbers_gets_a_row(child):
    (child / "project.yaml").write_text(PROJECT + GIVEN["values"][0], encoding="utf-8")
    ws = Workspace(child)
    put(ws, {"b_cost": "-0.90"})
    assert texts(child) == {"project.yaml": PROJECT + GIVEN["values"][0].replace("b_cost: -0.70 ", "b_cost: -0.9 ")}
    assert listed(ws)[1] == ("asc", "Train, 2 numbers", "2 numbers", "0.7", "project.yaml")

    put(ws, {"asc/low train": "0.2"})  # asc[*/train] stands for the one of low too
    said = "coefficients:\n  tour_mode:\n    b_cost: -0.9   # dear\n    file: coefficients/tour_mode.csv\n\n# the end\n"
    assert texts(child) == {"project.yaml": PROJECT + said, CHANGED: HEAD + "asc,low/train,0.2\nasc,*/train,0.7\n"}
    (change,) = (c for g in ws.changes()["groups"] for c in g["items"] if c["here"] and c["name"] == "b_cost")
    ws.undo({"items": [change["id"]], "made_here": True})  # back to what it was when the app started
    assert "    b_cost: -0.7   # dear\n" in texts(child)["project.yaml"] and texts(child)[CHANGED].count("\n") == 3
    ws.undo({"all": True})
    assert texts(child) == {"project.yaml": PROJECT + "\n# the end\n"}


def test_a_projects_own_number_is_written_in_its_csv_but_where_a_changed_row_gives_it(tmp_path):
    root = copy_city(tmp_path / "city")
    text = (root / "project.yaml").read_text(encoding="utf-8")
    project(root, text + "coefficients: {tour_mode: rows.csv}\n", rows=HEAD + "b_cost,,-0.7\nasc,mid/train,0.7\n")
    csv, ws = (root / CSV).read_text(encoding="utf-8"), Workspace(root)
    got = put(ws, {"b_cost": "-0.6", "wtp_wait": "0.5", "asc/mid train": "1"})
    assert texts(root)["rows.csv"] == HEAD + "b_cost,,-0.6\nasc,mid/train,1\n"
    assert texts(root)[CSV] == csv.replace("wtp_wait,,0.45", "wtp_wait,,0.5") != csv
    assert "numbers_go_to" not in got["step"]["model"]
    assert listed(ws) == [
        ("wtp_wait", "", "0.45", "0.5", CSV), ("b_cost", "", "-0.7", "-0.6", "rows.csv"),
        ("asc", "Mid, Train", "0.7", "1", "rows.csv"),
    ]  # fmt: skip


def test_a_number_that_a_parent_changes_is_changed_over_it_and_the_parents_again_without_a_row(child):
    mid = project(child.parent / "mid", "extends: ../city\ncoefficients: {tour_mode: {b_cost: -0.7, b_pass: 1}}\n")
    text = f"extends: ../{mid.name}\n"
    (child / "project.yaml").write_text(text, encoding="utf-8")
    ws, before = Workspace(child), files_in(child)
    assert numbers(ws)["b_cost"] == "-0.7" and listed(ws) == []  # it is as this project's starter has it
    put(ws, {"b_cost": "-0.35"})  # and so not the number that the city's own CSV has
    assert texts(child) == {"project.yaml": text + NAMED, CHANGED: HEAD + "b_cost,,-0.35\n"}
    assert listed(ws) == [("b_cost", "", "-0.7", "-0.35", CHANGED)]
    assert ws.step(MODE)["model"]["coefficients_changed"] == [
        {"file": CHANGED, "rows": 1}, {"file": "../mid: project.yaml", "rows": 1},
    ]  # fmt: skip
    for edit in (lambda: put(ws, {"b_cost": ""}), lambda: ws.edit(MODE, None, "delete_row", {"expect": "b_pass"})):
        with pytest.raises(
            EditError, match=r"../mid: project.yaml gives this number too, .* cannot take its place; give it 0"
        ):
            edit()
    put(ws, {"b_cost": "-0.70"})
    assert files_in(child) == before


def test_a_number_of_the_model_that_a_logsum_reads_goes_under_that_model(tmp_path):
    copy_with_destination(tmp_path / "city")
    ws = Workspace(child := project(tmp_path / "child", PROJECT))
    put(ws, {"b_cost": "-0.5"}, "travel.tour_destination", "tour_mode.yaml")
    put(ws, {"b_ls/*": "0.8"}, "travel.tour_destination")
    assert texts(child) == {
        "project.yaml": PROJECT + NAMED + "  tour_destination: coefficients/tour_destination.csv\n",
        CHANGED: HEAD + "b_cost,,-0.5\n",
        "coefficients/tour_destination.csv": HEAD + "b_ls,*,0.8\n",
    }
    assert numbers(ws)["b_cost"] == "-0.5" and [g["step"] for g in ws.changes()["groups"]] == [
        "travel.tour_destination", MODE,
    ]  # fmt: skip


def test_what_no_changed_row_can_say_goes_to_the_projects_copy_of_the_csv_and_the_rows_stay(child):
    starter, ws = (child.parent / "city" / CSV).read_text(encoding="utf-8"), Workspace(child)
    put(ws, {"b_cost": "-0.5"})
    put(ws, {"asc/low bus": ""})
    ws.edit(MODE, None, "delete_row", {"expect": "wtp_xfer"})
    ws.edit(MODE, None, "add_rows", {"rows": [{"name": "b_new", "value": "1"}]})
    assert texts(child)[CHANGED] == HEAD + "b_cost,,-0.5\n" and "b_cost,,-0.35" in texts(child)[CSV]
    gone = [x for x in starter.splitlines() if x not in texts(child)[CSV].splitlines()]
    assert [x.split(",")[0] for x in gone] == ["asc", "wtp_xfer"]
    here = numbers(ws)
    assert (here["b_cost"], here["b_new"]) == ("-0.5", "1") and not {"asc/low bus", "wtp_xfer"} & here.keys()
    put(ws, {"asc/low bus": "0.9"})  # filled again: there, as a changed row for a blank cell would hide it
    assert "asc" not in texts(child)[CHANGED] and numbers(ws)["asc/low bus"] == "0.9"
    ws.undo({"all": True})
    assert texts(child) == {"project.yaml": PROJECT}


def test_undoing_a_setting_leaves_the_numbers_and_taking_a_step_out_leaves_them_for_when_it_is_back(child):
    ws = Workspace(child)
    ws.edit(MODE, None, "take_out_step", {})
    out = texts(child)["project.yaml"]
    ws.edit(MODE, None, "put_back_step", {})
    put(ws, {"b_cost": "-0.5"})
    ws.edit(MODE, None, "take_out_step", {})
    assert texts(child)["project.yaml"] != out and [c[0] for c in listed(ws)] == ["in the run"]
    (group,) = ws.changes()["groups"]
    ws.undo({"items": [group["items"][0]["id"]]})
    assert texts(child) == {"project.yaml": PROJECT + NAMED, CHANGED: HEAD + "b_cost,,-0.5\n"}
    ws.edit(MODE, None, "take_out_step", {})
    ws.undo({"all": True})
    assert texts(child) == {"project.yaml": PROJECT}


def test_a_note_and_a_row_written_by_hand_beside_the_apps_stay_when_its_edits_go(child):
    ws = Workspace(child)
    put(ws, {"b_cost": "-0.5"})
    with (child / CHANGED).open("a", encoding="utf-8") as f:
        f.write("# from the survey\nb_pass,,1\n")
    assert [(c[0], c[3]) for c in listed(ws)] == [("b_cost", "-0.5"), ("b_pass", "1")]
    ws.undo({"all": True, "made_here": True})
    assert (
        texts(child)[CHANGED] == HEAD + "# from the survey\nb_pass,,1\n"
        and "coefficients:" in texts(child)["project.yaml"]
    )


def test_windows_line_ends_stay_in_project_yaml(child):
    path = child / "project.yaml"
    path.write_bytes(before := b"name: child\r\nextends: ../city\r\n")
    ws = Workspace(child)
    put(ws, {"b_cost": "-0.5"})
    assert path.read_bytes() == before + NAMED.replace("\n", "\r\n").encode()
    put(ws, {"b_cost": "-0.35"})
    assert files_in(child) == {"project.yaml": before}


def test_a_number_that_the_project_would_not_load_with_is_not_written(child):
    ws, before = Workspace(child), files_in(child)
    for text, says in (("1_000", "is not a number a run reads"), ("x", "is not a number"), ("inf", "not a finite")):
        with pytest.raises(EditError, match=says):
            put(ws, {"b_cost": text})
    with pytest.raises(EditError, match="b_cost was changed in the file while you typed: it is -0.35 now"):
        ws.edit(
            MODE, None, "set_cells", {"cells": [{"expect": "b_cost", "column": "value", "was": "-0.4", "value": "1"}]}
        )
    assert files_in(child) == before


GIVEN = {
    "nothing": ("", ""),
    "a CSV": (
        "coefficients:\n  # ours\n  tour_mode: rows.csv   # from the survey\n",
        "# the survey\nname,index,value\nasc,low|high/train,0.7\nb_cost,,-0.70\n# after it\nwtp_ivt,bus,0.2\n",
    ),
    "values": ("coefficients:\n  tour_mode:\n    b_cost: -0.70   # dear\n    asc[*/train]: 0.7\n\n# the end\n", ""),
    "both": ("coefficients: {tour_mode: {file: rows.csv, b_pass: 1}}   # both\n", "name,value\nb_cost,-0.7\n"),
}


def _cases(seeds: range, edits: int, *marks) -> list:
    return [
        pytest.param(given, own, seed, edits, marks=marks, id=f"{given}, {'its own CSV' if own else 'a starter'}, {seed}")
        for given in GIVEN for own in (False, True) for seed in seeds
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("given", "own", "seed", "edits"), [*_cases(range(1), 3), *_cases(range(1, 5), 8, pytest.mark.slow)]
)
def test_after_any_edits_a_run_reads_what_the_page_shows_and_a_revert_gives_the_files_back(
    tmp_path, given, own, seed, edits
):
    root, (said, rows) = copy_city(tmp_path / "city"), GIVEN[given]
    text = (root / "project.yaml").read_text() if own else PROJECT
    root = project(root if own else tmp_path / "child", text + said, **{"rows": rows} if rows else {})
    if not own:
        text = PROJECT
    before, ws, r = files_in(root), Workspace(root), random.Random(seed)
    for _ in range(edits):
        shown = numbers(ws)
        cells = r.sample(list(shown), r.choice([1, 1, 3]))
        typed = {c: r.choice(["", "0", f"{r.randrange(9)}.50", shown[c]]) for c in cells}
        try:
            put(ws, typed)
            read = of_a_run(root)
        except (EditError, SpecError) as no:  # a row of a model's CSV with no value left
            assert "has no value" in str(no)
            continue
        assert numbers(ws) == {c: v for c, v in {**shown, **typed}.items() if v} or all(
            float(v) == float({**shown, **typed}[c]) for c, v in numbers(ws).items()
        )
        assert on_the_page(ws) == read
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
