"""What `choicegraph check` says of a project that holds something nothing uses, or that it could not check: a package
no flow runs, a coefficient row or a label no term reads (core.check.unused_settings), a store of skims that is not there
(core.check.missing_files)."""

import polars as pl
import pytest

from choicegraph.core.check.graph import describe
from choicegraph.core.world.skim_catalog import build_catalog, parse_catalog
from choicegraph.errors import DataError
from citydata import copy_city


def _edit(path, old, new):
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


def test_a_package_no_flow_runs_is_a_problem(tmp_path):
    city = copy_city(tmp_path / "city", "travel", "landuse", "housing")
    _edit(city / "project.yaml", "run: [travel, landuse, housing]", "run: [travel, housing]")
    (problem,) = describe(city).problems
    assert problem.startswith("project.yaml: run: names no package landuse, so nothing runs packages/landuse")
    _edit(
        city / "project.yaml", "run: [travel, housing]", "run:\n  short: [travel, housing]\n  long: [travel, landuse]"
    )
    assert describe(city).problems == []  # another flow runs it


def test_a_coefficient_row_no_term_reads_is_a_note(tmp_path):
    city = copy_city(tmp_path / "city")
    models = city / "packages" / "travel" / "models"
    assert not [n for n in describe(city).notes if "no term reads" in n]
    with (models / "tour_mode.csv").open("a") as f:
        f.write("b_extra,,1.5\n")
    g = describe(city)
    assert not g.problems
    assert "packages/travel/models/tour_mode.csv: no term reads b_extra" in g.notes


def test_a_name_under_labels_that_no_term_reads_is_a_note(tmp_path):
    """Labels are only words for explain, so the model works without the term: here one is switched off."""
    city = copy_city(tmp_path / "city")
    spec = city / "packages" / "travel" / "models" / "tour_mode.yaml"
    spec.write_text(spec.read_text() + "labels:\n  dogs: [b_dogs]\n  waiting: [wiat, transfers]\n")
    _edit(spec, "  - p.b_pass * transit_pass\n", "  - p.b_pass * transit_pass\n  # - p.b_dogs * hh.dogs\n")
    g = describe(city)
    assert not g.problems
    assert [n for n in g.notes if "labels:" in n] == [
        "packages/travel/models/tour_mode.yaml: labels: dogs: no term reads b_dogs",
        "packages/travel/models/tour_mode.yaml: labels: waiting: no term reads wiat; did you mean 'wait'?",
    ]


def test_a_missing_coefficient_is_told_with_the_row_it_may_be(tmp_path):
    city = copy_city(tmp_path / "city")
    models = city / "packages" / "travel" / "models"
    _edit(models / "tour_mode.csv", "b_one_car,", "b_one_cars,")
    g = describe(city)
    assert any(
        "missing from file: ['b_one_car']; did you mean b_one_cars, a row that no term reads?" in p for p in g.problems
    )


def test_what_a_run_lacks_is_said_apart_from_the_problems(tmp_path):
    city = copy_city(tmp_path / "city")
    _edit(
        city / "project.yaml",
        "data: data.py:build\n",
        "data: data.py:build\nskims: skims\ninputs:\n  households: {file: households}\n"
        "  persons: {file: persons.csv}\n",
    )
    (city / "inputs").mkdir()
    pl.DataFrame({"hh_id": [1]}).write_csv(city / "inputs" / "households.csv")
    g = describe(city)
    assert not g.problems
    assert [str(t) for t in g.to_get] == ["missing: inputs/persons.csv"]
    assert "skims: there is no skim store at inputs/skims yet, so skim names were not checked" in g.notes
    elsewhere = describe(city, options={"inputs_dir": str(tmp_path)})  # the run's own options say where to look
    assert f"{tmp_path / 'households'}.parquet or .csv" in str(elsewhere.to_get[0])


def test_each_store_of_a_list_that_is_not_there_is_named_with_its_own_files(tmp_path):
    city = copy_city(tmp_path / "city")
    skims = "skims: [skims.omx, {store: tolls, omx: [am.omx, pm.omx]}, counted]\n"
    _edit(city / "project.yaml", "data: data.py:build\n", f"data: data.py:build\n{skims}")
    (city / "inputs").mkdir(exist_ok=True)
    (city / "inputs" / "am.omx").touch()
    first, second, third = [n for n in describe(city).notes if n.startswith("skims:")]
    assert "no skim store at inputs/skims, nor inputs/skims.omx to make it from" in first
    assert "no skim store at inputs/tolls, nor inputs/pm.omx to make it from" in second
    assert "there is no skim store at inputs/counted yet" in third


@pytest.mark.parametrize("skims", ["skims.omx", "../elsewhere/skims.omx"])
def test_a_skim_file_that_is_not_there_is_named_with_where_it_was_looked_for(tmp_path, skims):
    city = copy_city(tmp_path / "city")
    _edit(city / "project.yaml", "data: data.py:build\n", f"data: data.py:build\nskims: {skims}\n")
    shown = "elsewhere/skims.omx" if "/" in skims else "inputs/skims.omx"
    (note,) = [n for n in describe(city).notes if n.startswith("skims:")]
    assert note.startswith(
        f"skims: there is no skim store at {shown.removesuffix('.omx')}, nor {shown} to make it from"
    )
    with pytest.raises(DataError, match="skims.omx: the skim file is not there"):
        build_catalog(parse_catalog(skims, "project.yaml"), city, {}).build_stores()
    (city / "elsewhere").mkdir(exist_ok=True)
    (city / "inputs").mkdir(exist_ok=True)
    (city / "inputs" / skims).write_bytes(b"")  # not converted yet: only the store is missing
    assert any("there is no skim store at" in n for n in describe(city).notes)


def test_a_key_that_a_child_adds_to_a_table_of_constants_is_a_note_when_it_is_nearly_one_there(tmp_path):
    parent, child = copy_city(tmp_path / "city"), tmp_path / "child"
    (parent / "constants.yaml").write_text("fare: {bus: 1, rail: 2}\nwait: {1: 5, 11: 6}\n")
    child.mkdir()
    (child / "project.yaml").write_text("extends: ../city\n")

    def said(own: str) -> list[str]:
        (child / "constants.yaml").write_text(own)
        g = describe(child)
        assert not g.problems
        return [n for n in g.notes if "read by nothing" not in n]

    assert said("fare: {bsu: 0}\n") == [
        "constants.yaml: fare: bsu is a key that the table did not have, so it is added beside the others; did you mean 'bus'?"
    ]
    # a key that was there, a new one, one like a key that is given too, another code, and another constant
    for own in ("fare: {bus: 0, ferry: 3}\n", "fare: {bus: 0, bus2: 0}\n", "wait: {12: 7}\n", "fares: {bsu: 0}\n"):
        assert said(own) == []
